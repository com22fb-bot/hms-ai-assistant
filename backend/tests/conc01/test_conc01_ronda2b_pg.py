"""Ronda 2B — regresión de concurrencia R2-C1, R2-C2 y R2-C3 (hilos + Postgres 17 local desechable).

Datos 100% sintéticos (dominios *.example). Requiere CONC01_PG_DSN; sin DSN se omite.
El orden de confirmación es DETERMINISTA: los dos trabajadores leen y preparan sus escrituras
y, solo después, confirma uno y, cuando su transacción ya está confirmada, el otro.
"""
from __future__ import annotations

import threading
import time
import uuid

import pytest

from tests.conc01.test_conc01_real_pg import ACC, DSN, WS, _api_client, _thread, env  # noqa: F401  (fixture)

pytestmark = pytest.mark.skipif(not DSN, reason="CONC01_PG_DSN no definido")

WS2 = "15c1e9b8-0000-4000-8000-000000000002"
ACC2 = "d493c747-0000-4000-8000-000000000002"
SENDER = "Cliente Uno <cliente@empresa-uno.example>"
SUBJ = "Solicitud de cotización urgente pedido 77"
BODY = "Favor de enviar la cotización hoy, tenemos pago pendiente."
ALERT_FROM = "Alertas <alertas@banco-dos.example>"
ALERT_SUBJ = "Alerta de seguridad: intento de acceso"
ALERT_BODY = ("Detectamos un intento de acceso a tu cuenta desde un dispositivo no reconocido. "
              "¿Fuiste tú? Confirma o bloquea tu cuenta.")


def _msg(admin, *, thread_i, sender, subject, body, minutes_ago, ext, acc=ACC, to="me@yahoo.com"):
    mid = str(uuid.uuid4())
    admin.conn().execute(
        "insert into communication_messages (id,account_id,thread_id,external_message_id,sender,recipients,subject,body_text,snippet,received_at,direction)"
        " values (%s,%s,%s,%s,%s,jsonb_build_array(%s::text),%s,%s,%s, now() - (%s || ' minutes')::interval,'inbound')",
        (mid, acc, _thread(admin, thread_i), ext, sender, to, subject, body, body[:200], str(minutes_ago)))
    return mid


def _q(admin, sql, *a):
    return admin.conn().execute(sql, a).fetchall()


def _one(admin, sql, *a):
    return admin.conn().execute(sql, a).fetchone()


def _classify(mids, acc=ACC, ws=WS):
    from app.services.safe_case_classifier import classify_pending_messages
    return classify_pending_messages(account_id=acc, workspace_id=ws, limit=50, message_ids=mids)


def _ordered_commit_hook(admin, order):
    """Todos leen; luego confirman en `order`, cada uno tras quedar confirmado (o en reintento) el anterior."""
    ready = threading.Barrier(len(order), timeout=15)
    gated: set[str] = set()
    lock = threading.Lock()

    def settled(mid):
        r = _one(admin, "select case_processed, triage_category from communication_messages where id=%s", mid)
        return r["case_processed"] or r["triage_category"] == "retry_pending"

    def hook(table, op, payload):
        if op != "rpc" or table != "conc01_commit_message":
            return
        mid = str(payload["p_message_id"])
        with lock:
            if mid not in order or mid in gated:
                return  # solo la primera confirmación de cada mensaje (no la marca de error)
            gated.add(mid)
        ready.wait()
        for prev in order[: order.index(mid)]:
            deadline = time.time() + 15
            while not settled(prev) and time.time() < deadline:
                time.sleep(0.02)
    return hook


def _run(env, jobs, order=None):
    """jobs: [(mids, acc, ws)] en hilos simultáneos; order: orden de confirmación (ids)."""
    if order:
        env["hooks"].append(_ordered_commit_hook(env["admin"], order))
    start = threading.Barrier(len(jobs))
    results, errors = [None] * len(jobs), []

    def work(i, mids, acc, ws):
        start.wait()
        try:
            results[i] = _classify(mids, acc, ws)
        except BaseException as e:  # noqa: BLE001
            errors.append(repr(e))
    ts = [threading.Thread(target=work, args=(i, *j)) for i, j in enumerate(jobs)]
    [t.start() for t in ts]
    [t.join(60) for t in ts]
    if order:
        env["hooks"].pop()
    return results, errors


def _case_with_warmup(env):
    """Caso existente con su patrón organizacional ya creado (evita la colisión 23505 del patrón)."""
    admin = env["admin"]
    m0 = _msg(admin, thread_i=900, sender=SENDER, subject=SUBJ, body=BODY, minutes_ago=60, ext="r2b:0")
    _classify([m0])
    w = _msg(admin, thread_i=900, sender=SENDER, subject="RE: " + SUBJ, body="¿Tienes novedades de la cotización?", minutes_ago=40, ext="r2b:w")
    _classify([w])
    case = _q(admin, "select id from intelligent_cases")
    assert len(case) == 1
    return str(case[0]["id"])


def _two_replies(admin):
    m_old = _msg(admin, thread_i=900, sender=SENDER, subject="RE: " + SUBJ, body="¿Me confirmas la cotización?", minutes_ago=20, ext="r2b:1")
    m_new = _msg(admin, thread_i=900, sender=SENDER, subject="RE: " + SUBJ, body="Sigo esperando la cotización, ¿la envías hoy?", minutes_ago=10, ext="r2b:2")
    return m_old, m_new


def _case_state(admin, cid):
    row = _one(admin, "select source_count, reminder_count, last_activity_at, risk_score from intelligent_cases where id=%s", cid)
    links = _one(admin, "select count(*) c from case_messages where case_id=%s", cid)["c"]
    newest = _one(admin, "select max(m.received_at) m from communication_messages m join case_messages cm on cm.message_id=m.id where cm.case_id=%s", cid)["m"]
    pending = _one(admin, "select count(*) c from communication_messages where not case_processed")["c"]
    return row, links, newest, pending


# ---------------------------------------------------------------- R2-C1: source_count
@pytest.mark.parametrize("orden", ["antiguo_primero", "nuevo_primero"])
def test_r2c1_source_count_no_pierde_incrementos(env, orden):
    admin = env["admin"]
    cid = _case_with_warmup(env)
    m_old, m_new = _two_replies(admin)
    order = [m_old, m_new] if orden == "antiguo_primero" else [m_new, m_old]
    res, errors = _run(env, [([m_old], ACC, WS), ([m_new], ACC, WS)], order=order)
    assert not errors and not any(r["errors"] for r in res), res
    row, links, _, pending = _case_state(admin, cid)
    assert pending == 0
    assert links == 4
    assert row["source_count"] == links, (row, links)


def test_r2c1_ocho_trabajadores_mismo_caso(env):
    admin = env["admin"]
    cid = _case_with_warmup(env)
    mids = [_msg(admin, thread_i=900, sender=SENDER, subject="RE: " + SUBJ, body=f"Seguimiento {i} de la cotización, ¿la envías?",
                 minutes_ago=30 - i, ext=f"r2b:8:{i}") for i in range(8)]
    b = threading.Barrier(8, timeout=15)

    def all_commit_together(table, op, payload):
        if op == "rpc" and table == "conc01_commit_message":
            try:
                b.wait()
            except threading.BrokenBarrierError:
                pass
    env["hooks"].append(all_commit_together)
    res, errors = _run(env, [([m], ACC, WS) for m in mids])
    env["hooks"].pop()
    assert not errors and not any(r["errors"] for r in res), res
    row, links, newest, pending = _case_state(admin, cid)
    assert pending == 0 and links == 10
    assert row["source_count"] == links
    assert row["last_activity_at"] == newest


# ---------------------------------------------------------------- R2-C3: last_activity_at
@pytest.mark.parametrize("orden", ["antiguo_primero", "nuevo_primero"])
def test_r2c3_actividad_mas_reciente_no_se_pierde_ni_retrocede(env, orden):
    admin = env["admin"]
    cid = _case_with_warmup(env)
    before = _case_state(admin, cid)[0]["last_activity_at"]
    m_old, m_new = _two_replies(admin)
    order = [m_old, m_new] if orden == "antiguo_primero" else [m_new, m_old]
    res, errors = _run(env, [([m_old], ACC, WS), ([m_new], ACC, WS)], order=order)
    assert not errors and not any(r["errors"] for r in res), res
    row, _, newest, pending = _case_state(admin, cid)
    assert pending == 0
    assert row["last_activity_at"] >= before  # nunca retrocede
    assert row["last_activity_at"] == newest  # el avance más reciente no se pierde


# ---------------------------------------------------------------- R2-C2: event_key
def _old_alert(env):
    admin = env["admin"]
    old = _msg(admin, thread_i=909, sender=ALERT_FROM, subject=ALERT_SUBJ, body=ALERT_BODY, minutes_ago=60 * 24 * 40, ext="r2b:old")
    _classify([old])
    rows = _q(admin, "select id from intelligent_cases")
    assert len(rows) == 1
    return str(rows[0]["id"])


@pytest.mark.parametrize("orden", ["a_primero", "b_primero"])
def test_r2c2_alta_concurrente_misma_clave_un_solo_caso(env, orden):
    admin = env["admin"]
    old_case = _old_alert(env)  # alerta de hace 40 días: fuera de ventana, caso legítimo aparte
    a = _msg(admin, thread_i=910, sender=ALERT_FROM, subject=ALERT_SUBJ, body=ALERT_BODY, minutes_ago=30, ext="r2b:a")
    b = _msg(admin, thread_i=911, sender=ALERT_FROM, subject=ALERT_SUBJ, body=ALERT_BODY, minutes_ago=25, ext="r2b:b")
    order = [a, b] if orden == "a_primero" else [b, a]
    _run(env, [([a], ACC, WS), ([b], ACC, WS)], order=order)
    # Error y reintento: el segundo detecta el conflicto (40001), no escribe nada y queda en reintento.
    second = _one(admin, "select case_processed, triage_category, triage_reason from communication_messages where id=%s", order[1])
    assert second["case_processed"] is False and second["triage_category"] == "retry_pending", second
    assert "40001" in (second["triage_reason"] or "") or "misma clave" in (second["triage_reason"] or "")
    assert _one(admin, "select count(*) c from case_messages where message_id=%s", order[1])["c"] == 0
    _classify([order[1]])  # reintento: lee el caso ya confirmado y se vincula
    rows = _q(admin, "select c.id, count(cm.id) n from intelligent_cases c left join case_messages cm on cm.case_id=c.id group by 1")
    assert len(rows) == 2, rows  # el antiguo + UNO nuevo
    new = [r for r in rows if str(r["id"]) != old_case]
    assert new[0]["n"] == 2
    assert _one(admin, "select source_count s from intelligent_cases where id=%s", old_case)["s"] == 1  # el antiguo intacto
    assert _one(admin, "select count(*) c from communication_messages where not case_processed")["c"] == 0


def test_r2c2_claves_y_workspaces_distintos_no_se_bloquean_ni_se_unen(env):
    admin = env["admin"]
    admin.conn().execute("insert into workspaces values (%s)", (WS2,))
    admin.conn().execute("insert into communication_accounts (id, workspace_id, email) values (%s,%s,'otro@yahoo.com')", (ACC2, WS2))
    _old_alert(env)
    a = _msg(admin, thread_i=910, sender=ALERT_FROM, subject=ALERT_SUBJ, body=ALERT_BODY, minutes_ago=30, ext="r2b:a")
    c = _msg(admin, thread_i=912, sender="Alertas <alertas@banco-tres.example>", subject=ALERT_SUBJ, body=ALERT_BODY, minutes_ago=29, ext="r2b:c")
    d = _msg(admin, thread_i=913, sender=ALERT_FROM, subject=ALERT_SUBJ, body=ALERT_BODY, minutes_ago=28, ext="r2b:d",
             acc=ACC2, to="otro@yahoo.com")
    res, errors = _run(env, [([a], ACC, WS), ([c], ACC, WS), ([d], ACC2, WS2)], order=[a, c, d])
    assert not errors and not any(r["errors"] for r in res), res
    rows = _q(admin, "select c.workspace_id::text ws, c.metadata->>'event_key' k, count(cm.id) n from intelligent_cases c "
                     "join case_messages cm on cm.case_id=c.id where cm.message_id = any(%s::uuid[]) group by 1,2", [a, c, d])
    got = sorted((r["ws"], r["k"], r["n"]) for r in rows)
    assert got == sorted([(WS, "banco-dos.example:security_alert", 1), (WS, "banco-tres.example:security_alert", 1),
                          (WS2, "banco-dos.example:security_alert", 1)]), got
    assert _one(admin, "select count(*) c from communication_messages where not case_processed")["c"] == 0


def test_r2c2_caso_visto_e_incompatible_no_bloquea_el_alta(env):
    """Un caso abierto de la misma clave y ventana, ya evaluado y rechazado (destinatario distinto),
    no provoca conflicto: la guarda solo detecta casos confirmados DESPUÉS de la lectura."""
    admin = env["admin"]
    x = _msg(admin, thread_i=914, sender=ALERT_FROM, subject=ALERT_SUBJ, body=ALERT_BODY, minutes_ago=60, ext="r2b:x", to="otra@yahoo.com")
    _classify([x])
    y = _msg(admin, thread_i=915, sender=ALERT_FROM, subject=ALERT_SUBJ, body=ALERT_BODY, minutes_ago=30, ext="r2b:y")
    res = _classify([y])
    assert res["errors"] == 0, res
    r = _one(admin, "select case_processed, triage_category from communication_messages where id=%s", y)
    assert r["case_processed"] is True and r["triage_category"] != "retry_pending"
    assert _one(admin, "select count(*) c from intelligent_cases")["c"] == 2


# ---------------------------------------------------------------- idempotencia e invariantes
def test_r2b_mismo_mensaje_dos_trabajadores_idempotente(env):
    admin = env["admin"]
    cid = _case_with_warmup(env)
    m = _msg(admin, thread_i=900, sender=SENDER, subject="RE: " + SUBJ, body="¿Me confirmas la cotización?", minutes_ago=5, ext="r2b:r")
    _run(env, [([m], ACC, WS), ([m], ACC, WS)])
    _classify([m])  # repetición secuencial
    row, links, newest, pending = _case_state(admin, cid)
    assert pending == 0 and links == 3
    assert _one(admin, "select count(*) c from case_messages where message_id=%s", m)["c"] == 1
    assert row["source_count"] == links and row["last_activity_at"] == newest


# ---------------------------------------------------------------- RPC: validaciones (falla cerrado)
def _claim(env, admin):
    from app.services.safe_case_classifier import _claim_message_token
    m = _msg(admin, thread_i=920, sender=SENDER, subject="x", body="x", minutes_ago=1, ext="r2b:rpc")
    token = _claim_message_token(_api_client(env), m)
    assert token
    return m, token


def _rpc(env, m, token, ops, ws=WS):
    return _api_client(env).rpc("conc01_commit_message", {"p_message_id": m, "p_workspace_id": ws, "p_account_id": ACC,
                                                          "p_token": token, "p_ops": ops}).execute().data


@pytest.mark.parametrize("op,codigo", [
    ({"kind": "update_atomic", "increment": {"status": 1}}, "42501"),
    ({"kind": "update_atomic", "increment": {"source_count": -1}}, "42501"),
    ({"kind": "update_atomic", "increment": {"source_count": "1"}}, "42501"),
    ({"kind": "update_atomic", "greatest": {"workspace_id": WS2}}, "42501"),
    ({"kind": "update_atomic", "set": {"source_count": 99}}, "42501"),
    ({"kind": "update_atomic", "set": {"account_id": ACC2}}, "42501"),
])
def test_r2b_rpc_update_atomico_rechaza_columnas_no_permitidas(env, op, codigo):
    admin = env["admin"]
    cid = _case_with_warmup(env)
    before = _one(admin, "select * from intelligent_cases where id=%s", cid)
    m, token = _claim(env, admin)
    with pytest.raises(Exception) as e:
        _rpc(env, m, token, [{"table": "intelligent_cases", "where": {"id": cid}, **op}])
    assert codigo in str(e.value)
    assert _one(admin, "select * from intelligent_cases where id=%s", cid) == before


def test_r2b_rpc_update_atomico_no_toca_casos_de_otro_workspace(env):
    admin = env["admin"]
    admin.conn().execute("insert into workspaces values (%s)", (WS2,))
    admin.conn().execute("insert into communication_accounts (id, workspace_id, email) values (%s,%s,'otro@yahoo.com')", (ACC2, WS2))
    foreign = str(uuid.uuid4())
    admin.conn().execute("insert into intelligent_cases (id, workspace_id, account_id, title, source_count) values (%s,%s,%s,'ajeno',5)",
                         (foreign, WS2, ACC2))
    m, token = _claim(env, admin)
    out = _rpc(env, m, token, [{"table": "intelligent_cases", "kind": "update_atomic", "where": {"id": foreign},
                                "increment": {"source_count": 1}, "greatest": {"risk_score": 99}}])
    assert out["status"] == "ok" and out["applied"] == 0
    r = _one(admin, "select source_count, risk_score from intelligent_cases where id=%s", foreign)
    assert r["source_count"] == 5 and r["risk_score"] == 0


def test_r2b_rpc_guarda_inconsistente_se_rechaza(env):
    admin = env["admin"]
    m, token = _claim(env, admin)
    row = {"id": str(uuid.uuid4()), "workspace_id": WS, "account_id": ACC, "title": "x",
           "metadata": {"event_key": "banco-dos.example:security_alert"}}
    guard = {"event_key": "otra.example:security_alert", "lower": "2026-01-01T00:00:00+00:00",
             "upper": "2026-12-31T00:00:00+00:00", "seen": [], "statuses": ["new"]}
    with pytest.raises(Exception) as e:
        _rpc(env, m, token, [{"table": "intelligent_cases", "kind": "insert_guarded", "row": row, "guard": guard}])
    assert "22023" in str(e.value)
    assert _one(admin, "select count(*) c from intelligent_cases")["c"] == 0


# ---------------------------------------------------------------- migración: idempotencia, rollback, orden de despliegue
def test_r2b_migracion_idempotente_rollback_verbatim_y_falla_cerrado(env):
    from tests.conc01.test_conc01_real_pg import ROOT, RPC_SQL
    admin = env["admin"]
    v2 = ROOT / "supabase/migrations/20261130_001_conc01_atomic_case_updates.sql"
    rb = ROOT / "supabase/rollbacks/20261130_001_conc01_atomic_case_updates_rollback.sql"
    src = lambda: _one(admin, "select prosrc from pg_proc where proname='conc01_commit_message'")["prosrc"]  # noqa: E731
    acl = lambda: _one(admin, "select proacl::text a from pg_proc where proname='conc01_commit_message'")["a"]  # noqa: E731
    cid = _case_with_warmup(env)
    data = lambda: _q(admin, "select * from intelligent_cases order by id")  # noqa: E731
    # El fixture puede haber aplicado 20261130_002; este test aísla 001.
    admin.conn().execute(v2.read_text())
    before_data, v2_src, v2_acl = data(), src(), acl()
    admin.conn().execute(v2.read_text())  # reaplicar: idempotente
    assert src() == v2_src and acl() == v2_acl and data() == before_data
    admin.conn().execute(rb.read_text())  # rollback: función de 20261031 tal cual, datos intactos
    rb_src = src()
    admin.conn().execute(RPC_SQL.read_text())
    assert src() == rb_src and "update_atomic" not in rb_src and data() == before_data
    # Código nuevo con la función anterior (orden de despliegue incorrecto): falla CERRADO.
    m = _msg(admin, thread_i=900, sender=SENDER, subject="RE: " + SUBJ, body="¿Me confirmas la cotización?", minutes_ago=5, ext="r2b:fc")
    _classify([m])
    r = _one(admin, "select case_processed, triage_category from communication_messages where id=%s", m)
    assert r["case_processed"] is False and r["triage_category"] == "retry_pending"
    assert _one(admin, "select count(*) c from case_messages where message_id=%s", m)["c"] == 0
    assert data() == before_data  # ningún contador incompleto
    admin.conn().execute(v2.read_text())
    _classify([m])  # con la migración, el reintento completa
    row, links, newest, pending = _case_state(admin, cid)
    assert pending == 0 and row["source_count"] == links == 3 and row["last_activity_at"] == newest
