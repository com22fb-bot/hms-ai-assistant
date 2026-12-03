"""Ronda 2C — R2-C4: alta concurrente del mismo hilo sin event_key (Postgres 17 desechable).

Datos 100% sintéticos (dominios *.example). Requiere CONC01_PG_DSN; sin DSN se omite.
Reutiliza el arnés y el orden de confirmación determinista de la ronda 2B.
"""
from __future__ import annotations

import threading
import uuid

import pytest

from tests.conc01.test_conc01_ronda2b_pg import (
    ACC, ACC2, ALERT_BODY, ALERT_FROM, ALERT_SUBJ, BODY, DSN, SENDER, SUBJ, WS, WS2,
    _api_client, _case_state, _case_with_warmup, _claim, _classify, _msg, _one, _q, _rpc, _run, env,
)
from tests.conc01.test_conc01_real_pg import _thread  # noqa: F401

pytestmark = pytest.mark.skipif(not DSN, reason="CONC01_PG_DSN no definido")

COTIZ_A = "Favor de enviar la cotización del pedido 88 hoy, es urgente."
COTIZ_B = "Favor de enviar la cotización del pedido 88 hoy, es urgente. ¿Me confirmas?"


def _new_thread_pair(admin, *, thread_i=950, acc=ACC, to="me@yahoo.com", prefix="c4"):
    a = _msg(admin, thread_i=thread_i, sender=SENDER, subject="Nuevo pedido 88", body=COTIZ_A,
             minutes_ago=20, ext=f"{prefix}:a", acc=acc, to=to)
    b = _msg(admin, thread_i=thread_i, sender=SENDER, subject="RE: Nuevo pedido 88", body=COTIZ_B,
             minutes_ago=10, ext=f"{prefix}:b", acc=acc, to=to)
    return a, b


# ---------------------------------------------------------------- R2-C4
@pytest.mark.parametrize("orden", ["a_primero", "b_primero"])
def test_r2c4_alta_concurrente_mismo_hilo_un_solo_caso(env, orden):
    admin = env["admin"]
    _case_with_warmup(env)  # patrón ya creado: el fallo no puede ocultarse detrás de un 23505
    a, b = _new_thread_pair(admin)
    order = [a, b] if orden == "a_primero" else [b, a]
    _run(env, [([a], ACC, WS), ([b], ACC, WS)], order=order)
    second = _one(admin, "select case_processed, triage_category, triage_reason from communication_messages where id=%s", order[1])
    assert second["case_processed"] is False and second["triage_category"] == "retry_pending", second
    assert "40001" in (second["triage_reason"] or "") or "mismo hilo" in (second["triage_reason"] or "")
    assert _one(admin, "select count(*) c from case_messages where message_id=%s", order[1])["c"] == 0
    _classify([order[1]])
    rows = _q(admin, "select c.id, count(cm.id) n from intelligent_cases c "
                     "join case_messages cm on cm.case_id=c.id "
                     "join communication_messages m on m.id=cm.message_id "
                     "where m.id = any(%s::uuid[]) group by 1", [a, b])
    assert len(rows) == 1 and rows[0]["n"] == 2, rows
    row, links, newest, pending = _case_state(admin, rows[0]["id"])
    assert pending == 0 and links == 2 and row["source_count"] == 2 and row["last_activity_at"] == newest


def test_r2c4_tres_trabajadores_mismo_hilo(env):
    admin = env["admin"]
    _case_with_warmup(env)
    ms = [_msg(admin, thread_i=951, sender=SENDER, subject="Pedido 91" if i == 0 else "RE: Pedido 91",
               body=f"{COTIZ_A} seguimiento {i}", minutes_ago=30 - i, ext=f"c4t:{i}") for i in range(3)]
    _run(env, [([m], ACC, WS) for m in ms], order=ms)
    first = _q(admin, "select triage_category t, triage_reason r from communication_messages where id = any(%s::uuid[])", ms)
    assert sorted(r["t"] for r in first) == ["action_required", "retry_pending", "retry_pending"]
    reasons = [r["r"] or "" for r in first if r["t"] == "retry_pending"]
    assert all("40001" in x or "mismo hilo" in x for x in reasons), reasons
    _classify(ms)
    rows = _q(admin, "select c.id, count(cm.id) n from intelligent_cases c "
                     "join case_messages cm on cm.case_id=c.id where cm.message_id = any(%s::uuid[]) group by 1", ms)
    assert len(rows) == 1 and rows[0]["n"] == 3
    assert _one(admin, "select source_count s from intelligent_cases where id=%s", rows[0]["id"])["s"] == 3
    assert _one(admin, "select count(*) c from communication_messages where not case_processed")["c"] == 0


def test_r2c4_mismo_mensaje_dos_trabajadores_idempotente(env):
    admin = env["admin"]
    a, _b = _new_thread_pair(admin, thread_i=952, prefix="c4i")
    # Solo el primero crea el caso; el mismo id en paralelo no duplica.
    _run(env, [([a], ACC, WS), ([a], ACC, WS)])
    _classify([a])
    assert _one(admin, "select count(*) c from case_messages where message_id=%s", a)["c"] == 1
    assert _one(admin, "select count(*) c from intelligent_cases")["c"] == 1
    assert _one(admin, "select source_count s from intelligent_cases")["s"] == 1
    assert _one(admin, "select count(*) c from communication_messages where not case_processed")["c"] == 1  # b aún no


def test_r2c4_hilos_distintos_no_se_unen(env):
    admin = env["admin"]
    a1 = _msg(admin, thread_i=953, sender=SENDER, subject="Nuevo pedido 88", body=COTIZ_A,
              minutes_ago=20, ext="c4h1:a")
    a2 = _msg(admin, thread_i=954, sender="Cliente Dos <cliente@empresa-dos.example>",
              subject="Nuevo pedido 99", body="Favor de enviar la cotización del pedido 99 hoy, es urgente.",
              minutes_ago=19, ext="c4h2:a")
    # Un mensaje de cada hilo en paralelo: dos casos, ninguno queda en reintento.
    res, errors = _run(env, [([a1], ACC, WS), ([a2], ACC, WS)], order=[a1, a2])
    assert not errors and not any(r["errors"] for r in res), res
    rows = _q(admin, "select c.primary_thread_id::text t, count(cm.id) n from intelligent_cases c "
                     "join case_messages cm on cm.case_id=c.id where cm.message_id = any(%s::uuid[]) group by 1", [a1, a2])
    assert len(rows) == 2 and all(r["n"] == 1 for r in rows)
    assert _one(admin, "select count(*) c from communication_messages where triage_category='retry_pending'")["c"] == 0


def test_r2c4_cuentas_y_workspaces_distintos_no_se_unen(env):
    admin = env["admin"]
    admin.conn().execute("insert into workspaces values (%s)", (WS2,))
    admin.conn().execute("insert into communication_accounts (id, workspace_id, email) values (%s,%s,'otro@yahoo.com')", (ACC2, WS2))
    # Misma clave de hilo numérica (thread_i) en otra cuenta: el arnés crea hilos distintos.
    # Para forzar el MISMO thread_id (colisión de identificador), reutilizamos el hilo de A en B.
    a = _msg(admin, thread_i=955, sender=SENDER, subject="Nuevo pedido 88", body=COTIZ_A,
             minutes_ago=20, ext="c4w:a")
    tid = _one(admin, "select thread_id from communication_messages where id=%s", a)["thread_id"]
    mid = str(uuid.uuid4())
    admin.conn().execute(
        "insert into communication_messages (id,account_id,thread_id,external_message_id,sender,recipients,subject,body_text,snippet,received_at,direction)"
        " values (%s,%s,%s,%s,%s,jsonb_build_array(%s::text),%s,%s,%s, now() - interval '10 minutes','inbound')",
        (mid, ACC2, tid, "c4w:b", SENDER, "otro@yahoo.com", "Nuevo pedido 88", COTIZ_A, COTIZ_A[:200]))
    res, errors = _run(env, [([a], ACC, WS), ([mid], ACC2, WS2)], order=[a, mid])
    assert not errors and not any(r["errors"] for r in res), res
    rows = _q(admin, "select c.workspace_id::text ws, c.account_id::text acc, count(cm.id) n "
                     "from intelligent_cases c join case_messages cm on cm.case_id=c.id "
                     "where cm.message_id = any(%s::uuid[]) group by 1,2", [a, mid])
    got = sorted((r["ws"], r["acc"], r["n"]) for r in rows)
    assert got == sorted([(WS, ACC, 1), (WS2, ACC2, 1)]), got
    assert _one(admin, "select count(*) c from communication_messages where not case_processed")["c"] == 0


def test_r2c4_mismo_buzon_distinto_destinatario_sigue_siendo_un_caso(env):
    """El vinculador de hilo no usa destinatarios: el mismo buzón + hilo es un solo caso."""
    admin = env["admin"]
    _case_with_warmup(env)
    a = _msg(admin, thread_i=956, sender=SENDER, subject="Nuevo pedido 88", body=COTIZ_A,
             minutes_ago=20, ext="c4d:a", to="me@yahoo.com")
    b = _msg(admin, thread_i=956, sender=SENDER, subject="RE: Nuevo pedido 88", body=COTIZ_B,
             minutes_ago=10, ext="c4d:b", to="otra@yahoo.com")
    _run(env, [([a], ACC, WS), ([b], ACC, WS)], order=[a, b])
    second = _one(admin, "select triage_category t, triage_reason r from communication_messages where id=%s", b)
    assert second["t"] == "retry_pending"
    assert "40001" in (second["r"] or "") or "mismo hilo" in (second["r"] or "")
    _classify([a, b])
    rows = _q(admin, "select c.id, count(cm.id) n from intelligent_cases c "
                     "join case_messages cm on cm.case_id=c.id where cm.message_id = any(%s::uuid[]) group by 1", [a, b])
    assert len(rows) == 1 and rows[0]["n"] == 2


def test_r2c4_caso_cerrado_del_mismo_hilo_no_bloquea_el_alta(env):
    admin = env["admin"]
    a, b = _new_thread_pair(admin, thread_i=957, prefix="c4c")
    _classify([a])
    admin.conn().execute("update intelligent_cases set status='closed' where id in (select case_id from case_messages where message_id=%s)", (a,))
    res = _classify([b])
    assert res["errors"] == 0, res
    assert _one(admin, "select count(*) c from intelligent_cases")["c"] == 2
    assert _one(admin, "select case_processed, triage_category from communication_messages where id=%s", b)["triage_category"] != "retry_pending"


def test_r2c4_hilo_mas_event_key_no_interbloquea_y_queda_un_caso(env):
    """Un mensaje con event_key y otro del mismo hilo sin ella: orden de bloqueo hilo→evento."""
    admin = env["admin"]
    _case_with_warmup(env)
    # Misma thread_i: mismo hilo. Uno es alerta (event_key), el otro cotización (sin clave).
    alerta = _msg(admin, thread_i=958, sender=ALERT_FROM, subject=ALERT_SUBJ, body=ALERT_BODY,
                  minutes_ago=20, ext="c4x:a")
    cotiz = _msg(admin, thread_i=958, sender=SENDER, subject="RE: Pedido 88", body=COTIZ_A,
                 minutes_ago=10, ext="c4x:b")
    _run(env, [([alerta], ACC, WS), ([cotiz], ACC, WS)], order=[alerta, cotiz])
    pending = _one(admin, "select count(*) c from communication_messages where not case_processed")["c"]
    if pending:
        _classify([alerta, cotiz])
    rows = _q(admin, "select c.id, count(cm.id) n from intelligent_cases c "
                     "join case_messages cm on cm.case_id=c.id where cm.message_id = any(%s::uuid[]) group by 1",
              [alerta, cotiz])
    assert len(rows) == 1 and rows[0]["n"] == 2, rows
    assert _one(admin, "select count(*) c from communication_messages where not case_processed")["c"] == 0


# ---------------------------------------------------------------- RPC adversarial (falla cerrado)
def test_r2c4_rpc_hilo_ajeno_o_cuenta_ajena_se_rechaza(env):
    admin = env["admin"]
    m, token = _claim(env, admin)
    tid = _one(admin, "select thread_id from communication_messages where id=%s", m)["thread_id"]
    other_thread = str(_thread(admin, 970))
    row = {"id": str(uuid.uuid4()), "workspace_id": WS, "account_id": ACC, "title": "x",
           "primary_thread_id": str(tid)}
    # Hilo de la guarda distinto al del mensaje.
    guard = {"thread_id": other_thread, "account_id": ACC, "seen_thread": [], "statuses": ["new"]}
    with pytest.raises(Exception) as e:
        _rpc(env, m, token, [{"table": "intelligent_cases", "kind": "insert_guarded", "row": {**row, "primary_thread_id": other_thread}, "guard": guard}])
    assert "22023" in str(e.value)
    # Cuenta distinta a p_account_id.
    guard = {"thread_id": str(tid), "account_id": ACC2, "seen_thread": [], "statuses": ["new"]}
    with pytest.raises(Exception) as e:
        _rpc(env, m, token, [{"table": "intelligent_cases", "kind": "insert_guarded", "row": row, "guard": guard}])
    assert "22023" in str(e.value)
    assert _one(admin, "select count(*) c from intelligent_cases")["c"] == 0


def test_r2c4_rpc_guarda_sin_clave_ni_hilo_se_rechaza(env):
    admin = env["admin"]
    m, token = _claim(env, admin)
    row = {"id": str(uuid.uuid4()), "workspace_id": WS, "account_id": ACC, "title": "x"}
    with pytest.raises(Exception) as e:
        _rpc(env, m, token, [{"table": "intelligent_cases", "kind": "insert_guarded", "row": row,
                              "guard": {"statuses": ["new"], "seen": []}}])
    assert "22023" in str(e.value)
    assert _one(admin, "select count(*) c from intelligent_cases")["c"] == 0


# ---------------------------------------------------------------- migración 002
def test_r2c_migracion_002_idempotente_rollback_a_001_y_falla_cerrado(env):
    from tests.conc01.test_conc01_real_pg import ROOT, RPC_V2_SQL
    admin = env["admin"]
    v3 = ROOT / "supabase/migrations/20261130_002_conc01_thread_guard.sql"
    rb = ROOT / "supabase/rollbacks/20261130_002_conc01_thread_guard_rollback.sql"
    if not v3.exists():
        pytest.skip("migración 002 no presente (control negativo sobre bf1c0af)")
    src = lambda: _one(admin, "select prosrc from pg_proc where proname='conc01_commit_message'")["prosrc"]  # noqa: E731
    acl = lambda: _one(admin, "select proacl::text a from pg_proc where proname='conc01_commit_message'")["a"]  # noqa: E731
    data = lambda: _q(admin, "select * from intelligent_cases order by id")  # noqa: E731
    a, b = _new_thread_pair(admin, thread_i=980, prefix="c4m")
    # Aún no procesados: solo medimos que el REPLACE no toca datos.
    before_data, v3_src, v3_acl = data(), src(), acl()
    assert "conc01:thread:" in v3_src
    admin.conn().execute(v3.read_text())
    assert src() == v3_src and acl() == v3_acl and data() == before_data
    admin.conn().execute(rb.read_text())  # vuelve a 001
    rb_src = src()
    admin.conn().execute(RPC_V2_SQL.read_text())
    assert src() == rb_src and "conc01:thread:" not in rb_src and data() == before_data
    # Código 2C (guarda de hilo) con la función 001: falla CERRADO, 0 altas.
    _classify([a])
    r = _one(admin, "select case_processed, triage_category from communication_messages where id=%s", a)
    assert r["case_processed"] is False and r["triage_category"] == "retry_pending"
    assert _one(admin, "select count(*) c from intelligent_cases")["c"] == 0
    admin.conn().execute(v3.read_text())
    _classify([a, b])
    assert _one(admin, "select count(*) c from intelligent_cases")["c"] == 1
    assert _one(admin, "select count(*) c from case_messages")["c"] == 2
    assert _one(admin, "select count(*) c from communication_messages where not case_processed")["c"] == 0
