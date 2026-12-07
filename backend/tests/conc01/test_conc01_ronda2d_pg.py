"""Ronda 2D — OBS-RUTAS-DIRECTAS: las rutas que antes escribían directo, en Postgres 17 real.

Rutas activas cubiertas (puntos de entrada reales, no la RPC suelta):
  * case_engine.process_pending_messages  (api/cases.py, api/gmail.py, gmail_sync_job_service.py)
  * message_rules_service.apply_rule_to_existing  (api/messages.py: alta de regla)
  * message_rules_service.apply_active_rules_to_unprocessed_messages
    (automatic_mail_scheduler.py, guided_import_job_service.py)
  * safe_case_classifier.classify_pending_messages (ya protegida; se mezcla con las anteriores)

Datos 100% sintéticos (dominios *.example). Requiere CONC01_PG_DSN; sin DSN se omite.
Carrera determinista: cada trabajador espera en una barrera justo en su PRIMERA escritura de
intelligent_cases (directa en el código anterior; acumulada en BufferedClient en el nuevo),
es decir, después de haber leído. Así el control negativo reproduce la carrera real.
"""
from __future__ import annotations

import threading
import time
import uuid

import pytest

from tests.conc01.test_conc01_ronda2b_pg import (
    ACC, ACC2, ALERT_BODY, ALERT_FROM, ALERT_SUBJ, DSN, SENDER, WS, WS2,
    _classify, _msg, _one, _q, env,  # noqa: F401  (fixture)
)

pytestmark = pytest.mark.skipif(not DSN, reason="CONC01_PG_DSN no definido")

ACC3 = "d493c747-0000-4000-8000-000000000003"  # segunda cuenta del MISMO workspace
COT = "Favor de enviar la cotización del pedido {n} hoy, es urgente."
RULES_SQL = """
create table if not exists message_classification_rules (
  id uuid primary key default gen_random_uuid(), profile_id uuid, workspace_id uuid, account_id uuid,
  name text, match_type text, match_value text, secondary_value text, target_category text,
  notify_push boolean default false, is_active boolean default true, priority int default 100,
  created_at timestamptz default now(), updated_at timestamptz default now());
alter table communication_messages add column if not exists classification_rule_id uuid;
"""


@pytest.fixture()
def env2d(env, monkeypatch):
    import app.services.case_engine as ce
    import app.services.message_rules_service as mrs
    import app.services.oauth_storage as oauth_storage

    admin = env["admin"]
    admin.conn().execute(RULES_SQL)
    admin.conn().execute("truncate message_classification_rules")
    admin.conn().execute("insert into workspaces values (%s) on conflict do nothing", (WS2,))
    admin.conn().execute("insert into communication_accounts (id, workspace_id, email) values"
                         " (%s,%s,'otro@empresa-dos.example'), (%s,%s,'me2@yahoo.com') on conflict do nothing",
                         (ACC2, WS2, ACC3, WS))
    # Los módulos importan OAuthStorage por nombre: se apunta a la BD desechable.
    monkeypatch.setattr(ce, "OAuthStorage", oauth_storage.OAuthStorage)
    monkeypatch.setattr(mrs, "OAuthStorage", oauth_storage.OAuthStorage)
    monkeypatch.setattr(mrs, "create_notification", lambda **k: None)
    monkeypatch.setenv("HMS_CASE_ENGINE_ENABLED", "true")
    env["ctx"] = {}
    return env


# ------------------------------------------------------------------ trabajadores reales
def _legacy(acc=ACC, ws=WS):
    from app.services.case_engine import process_pending_messages
    return process_pending_messages(limit=50, account_id=acc, workspace_id=ws)


def _rule(acc=ACC, ws=WS, value="empresa-uno.example", mtype="sender_domain"):
    return {"id": str(uuid.uuid4()), "profile_id": str(uuid.uuid4()), "account_id": acc, "workspace_id": ws,
            "name": "Clientes", "match_type": mtype, "match_value": value, "target_category": "action_required",
            "notify_push": False}


def _rules_existing(rule):
    from app.services.message_rules_service import apply_rule_to_existing
    return apply_rule_to_existing(rule=rule)


def _rules_active(admin, acc=ACC, ws=WS, value="empresa-uno.example"):
    from app.services.message_rules_service import apply_active_rules_to_unprocessed_messages
    if not _one(admin, "select count(*) c from message_classification_rules where account_id=%s", acc)["c"]:
        admin.conn().execute(
            "insert into message_classification_rules (workspace_id, account_id, name, match_type, match_value,"
            " target_category) values (%s,%s,'Clientes','sender_domain',%s,'action_required')", (ws, acc, value))
    return apply_active_rules_to_unprocessed_messages(account_id=acc, workspace_id=ws, limit=50)


def _barrier_hook(n, timeout=4.0):
    """Barrera en la PRIMERA escritura de intelligent_cases de cada trabajador (tras leer)."""
    b = threading.Barrier(n, timeout=timeout)
    seen: set[int] = set()
    lock = threading.Lock()

    def hook(table, op, payload):
        if table != "intelligent_cases" or op not in ("insert", "update"):
            return
        me = threading.get_ident()
        with lock:
            if me in seen:
                return
            seen.add(me)
        try:
            b.wait()
        except threading.BrokenBarrierError:
            pass
    return hook


def _race(env, jobs, *, barrier=True):
    """jobs: callables sin argumentos, todos a la vez; devuelve (resultados, errores)."""
    if barrier:
        env["hooks"].append(_barrier_hook(len(jobs)))
    start = threading.Barrier(len(jobs))
    results, errors = [None] * len(jobs), []

    def work(i, fn):
        start.wait()
        try:
            results[i] = fn()
        except BaseException as e:  # noqa: BLE001
            errors.append(repr(e))
    ts = [threading.Thread(target=work, args=(i, fn)) for i, fn in enumerate(jobs)]
    [t.start() for t in ts]
    [t.join(90) for t in ts]
    if barrier:
        env["hooks"].pop()
    return results, errors


def _invariants(admin):
    """Invariantes C1–C4 sobre TODA la BD de prueba."""
    pending = _one(admin, "select count(*) c from communication_messages where not case_processed")["c"]
    dup_links = _q(admin, "select message_id from case_messages group by 1 having count(*) > 1")
    orphans = _q(admin, "select c.id from intelligent_cases c where not exists"
                        " (select 1 from case_messages cm where cm.case_id=c.id)")
    bad_counts = _q(admin, "select c.id, c.source_count, count(cm.id) n from intelligent_cases c"
                           " join case_messages cm on cm.case_id=c.id group by 1,2 having c.source_count <> count(cm.id)")
    bad_activity = _q(admin, "select c.id from intelligent_cases c join case_messages cm on cm.case_id=c.id"
                             " join communication_messages m on m.id=cm.message_id group by c.id, c.last_activity_at"
                             " having c.last_activity_at < max(m.received_at)")
    stuck = _one(admin, "select count(*) c from communication_messages where triage_category='classifying'"
                        " or triage_reason like 'classifying:%%'")["c"]
    return {"pending": pending, "dup_links": dup_links, "orphans": orphans, "bad_counts": bad_counts,
            "bad_activity": bad_activity, "stuck_claims": stuck}


def _assert_clean(admin):
    inv = _invariants(admin)
    assert inv == {"pending": 0, "dup_links": [], "orphans": [], "bad_counts": [], "bad_activity": [],
                   "stuck_claims": 0}, inv


def _cases_of(admin, mids):
    return _q(admin, "select distinct cm.case_id from case_messages cm where cm.message_id = any(%s::uuid[])", mids)


def _drain(fn, passes=3):
    for _ in range(passes):
        fn()


def _seed_existing_case(env, thread_i=700, n=7):
    admin = env["admin"]
    m0 = _msg(admin, thread_i=thread_i, sender=SENDER, subject=f"Pedido {n}", body=COT.format(n=n),
              minutes_ago=120, ext=f"2d:{thread_i}:0")
    _classify([m0])
    cid = _q(admin, "select case_id from case_messages where message_id=%s", m0)[0]["case_id"]
    return str(cid)


# ================================================================== 1 / C4: mismo hilo
ROUTES = {
    "legacy": lambda env: (lambda: _legacy()),
    "reglas_existentes": lambda env: (lambda r=_rule(): _rules_existing(r)),
    "reglas_activas": lambda env: (lambda: _rules_active(env["admin"])),
}


@pytest.mark.parametrize("ruta", sorted(ROUTES))
def test_2d_c4_mismo_hilo_dos_trabajadores_un_caso(env2d, ruta):
    admin = env2d["admin"]
    a = _msg(admin, thread_i=710, sender=SENDER, subject="Pedido 10", body=COT.format(n=10), minutes_ago=20, ext="2d:c4:a")
    b = _msg(admin, thread_i=710, sender=SENDER, subject="RE: Pedido 10", body=COT.format(n=10) + " ¿Me confirmas?",
             minutes_ago=10, ext="2d:c4:b")
    job = ROUTES[ruta](env2d)
    _race(env2d, [job, job])
    _drain(job)
    assert len(_cases_of(admin, [a, b])) == 1
    _assert_clean(admin)


def test_2d_c4_tres_rutas_distintas_mismo_hilo(env2d):
    """13: legacy + reglas + clasificador seguro a la vez sobre el mismo hilo."""
    admin = env2d["admin"]
    ms = [_msg(admin, thread_i=711, sender=SENDER, subject="Pedido 11" if i == 0 else "RE: Pedido 11",
               body=COT.format(n=11) + f" seguimiento {i}", minutes_ago=30 - i, ext=f"2d:mix:{i}") for i in range(3)]
    r = _rule()
    _race(env2d, [lambda: _legacy(), lambda: _rules_existing(r), lambda: _classify(ms)])
    _drain(lambda: (_legacy(), _classify(ms)))
    assert len(_cases_of(admin, ms)) == 1
    _assert_clean(admin)


# ================================================================== 2 / C2: mismo event_key
@pytest.mark.parametrize("ruta", sorted(ROUTES))
def test_2d_c2_misma_clave_evento_dos_hilos_un_caso(env2d, ruta):
    admin = env2d["admin"]
    a = _msg(admin, thread_i=720, sender=ALERT_FROM, subject=ALERT_SUBJ, body=ALERT_BODY, minutes_ago=20, ext="2d:c2:a")
    b = _msg(admin, thread_i=721, sender=ALERT_FROM, subject=ALERT_SUBJ, body=ALERT_BODY, minutes_ago=10, ext="2d:c2:b")
    job = (lambda r=_rule(value="banco-dos.example"): _rules_existing(r)) if ruta == "reglas_existentes" else \
          (lambda: _rules_active(admin, value="banco-dos.example")) if ruta == "reglas_activas" else ROUTES[ruta](env2d)
    _race(env2d, [job, job])
    _drain(job)
    assert len(_cases_of(admin, [a, b])) == 1
    _assert_clean(admin)


# ================================================================== 3 / C1 + 4 / C3
@pytest.mark.parametrize("ruta", ["legacy", "reglas_activas"])
def test_2d_c1_c3_incrementos_y_actividad_fuera_de_orden(env2d, ruta):
    admin = env2d["admin"]
    cid = _seed_existing_case(env2d, thread_i=730, n=30)
    before = _one(admin, "select last_activity_at from intelligent_cases where id=%s", cid)["last_activity_at"]
    # Llegan fuera de orden: el más NUEVO tiene id/orden de proceso menor en un trabajador.
    ms = [_msg(admin, thread_i=730, sender=SENDER, subject="RE: Pedido 30", body=f"Seguimiento {i}, ¿la envías?",
               minutes_ago=50 - 10 * i, ext=f"2d:c1:{i}") for i in range(4)]
    job = ROUTES[ruta](env2d)
    _race(env2d, [job, job, job, job])
    _drain(job)
    row = _one(admin, "select source_count, last_activity_at from intelligent_cases where id=%s", cid)
    assert row["source_count"] == 5, row
    assert row["last_activity_at"] >= before
    _assert_clean(admin)


def test_2d_c1_ruta_legacy_mas_clasificador_mismo_caso(env2d):
    admin = env2d["admin"]
    cid = _seed_existing_case(env2d, thread_i=731, n=31)
    ms = [_msg(admin, thread_i=731, sender=SENDER, subject="RE: Pedido 31", body=f"Seguimiento {i}, ¿la envías?",
               minutes_ago=40 - i, ext=f"2d:c1m:{i}") for i in range(4)]
    _race(env2d, [lambda: _legacy(), lambda: _classify(ms), lambda: _rules_active(admin)])
    _drain(lambda: (_legacy(), _classify(ms)))
    assert _one(admin, "select source_count s from intelligent_cases where id=%s", cid)["s"] == 5
    _assert_clean(admin)


# ================================================================== 5 / 6 / 7: aislamiento
def test_2d_hilos_distintos_sin_bloqueo_indebido(env2d):
    admin = env2d["admin"]
    a = _msg(admin, thread_i=740, sender=SENDER, subject="Pedido 40", body=COT.format(n=40), minutes_ago=20, ext="2d:h:a")
    b = _msg(admin, thread_i=741, sender="Otra <ventas@empresa-tres.example>", subject="Pedido 41",
             body=COT.format(n=41), minutes_ago=10, ext="2d:h:b")
    # Patrones ya creados: el único conflicto posible sería un bloqueo lógico indebido.
    _legacy()
    admin.conn().execute("delete from case_messages; delete from case_events; delete from case_participants;"
                         " delete from intelligent_cases; update communication_messages set case_processed=false")
    res, errors = _race(env2d, [lambda: _legacy(), lambda: _legacy()])
    assert not errors and sum(r["errors"] for r in res) == 0, res
    assert len(_cases_of(admin, [a, b])) == 2
    _assert_clean(admin)


def test_2d_cuentas_y_workspaces_distintos_sin_contaminacion(env2d):
    admin = env2d["admin"]
    mine = _msg(admin, thread_i=750, sender=SENDER, subject="Pedido 50", body=COT.format(n=50), minutes_ago=20, ext="2d:x:1")
    other_acc = _msg(admin, thread_i=750, sender=SENDER, subject="RE: Pedido 50", body=COT.format(n=50),
                     minutes_ago=15, ext="2d:x:2", acc=ACC3, to="me2@yahoo.com")
    other_ws = _msg(admin, thread_i=750, sender=SENDER, subject="RE: Pedido 50", body=COT.format(n=50),
                    minutes_ago=10, ext="2d:x:3", acc=ACC2, to="otro@empresa-dos.example")
    _race(env2d, [lambda: _legacy(ACC, WS), lambda: _legacy(ACC3, WS), lambda: _legacy(ACC2, WS2)])
    _drain(lambda: (_legacy(ACC, WS), _legacy(ACC3, WS), _legacy(ACC2, WS2)))
    rows = _q(admin, "select c.workspace_id, c.account_id, cm.message_id from intelligent_cases c"
                     " join case_messages cm on cm.case_id=c.id")
    by_msg = {str(r["message_id"]): (str(r["workspace_id"]), str(r["account_id"])) for r in rows}
    assert by_msg[mine] == (WS, ACC) and by_msg[other_acc] == (WS, ACC3) and by_msg[other_ws] == (WS2, ACC2), by_msg
    assert len({r["message_id"] for r in rows}) == 3 and len(_cases_of(admin, [mine, other_acc, other_ws])) == 3
    _assert_clean(admin)


# ================================================================== 8: destinatarios incompatibles
def test_2d_mismo_buzon_destinatarios_incompatibles_no_se_fusionan(env2d):
    admin = env2d["admin"]
    a = _msg(admin, thread_i=760, sender=ALERT_FROM, subject=ALERT_SUBJ, body=ALERT_BODY, minutes_ago=20,
             ext="2d:r:a", to="me@yahoo.com")
    b = _msg(admin, thread_i=761, sender=ALERT_FROM, subject=ALERT_SUBJ, body=ALERT_BODY, minutes_ago=10,
             ext="2d:r:b", to="alias-distinto@yahoo.com")
    _race(env2d, [lambda: _legacy(), lambda: _legacy()])
    _drain(_legacy)
    assert len(_cases_of(admin, [a, b])) == 2
    _assert_clean(admin)


# ================================================================== 9: caso cerrado
def test_2d_caso_cerrado_y_evento_nuevo_crea_otro_caso(env2d):
    admin = env2d["admin"]
    cid = _seed_existing_case(env2d, thread_i=770, n=70)
    admin.conn().execute("update intelligent_cases set status='closed' where id=%s", (cid,))
    ms = [_msg(admin, thread_i=770, sender=SENDER, subject="RE: Pedido 70", body=COT.format(n=70) + f" nuevo {i}",
               minutes_ago=10 - i, ext=f"2d:cl:{i}") for i in range(2)]
    _race(env2d, [lambda: _legacy(), lambda: _legacy()])
    _drain(_legacy)
    new = _cases_of(admin, ms)
    assert len(new) == 1 and str(new[0]["case_id"]) != cid
    assert _one(admin, "select source_count s from intelligent_cases where id=%s", cid)["s"] == 1
    _assert_clean(admin)


# ================================================================== 10: 40001 / 23505
def test_2d_conflictos_40001_y_23505_revierten_y_reintentan(env2d):
    admin = env2d["admin"]
    # Sin patrón previo: dos hilos del mismo remitente chocan en organizational_patterns (23505)
    # y el mismo hilo choca en la guarda (40001). Ningún conflicto deja escrituras parciales.
    a = _msg(admin, thread_i=780, sender=SENDER, subject="Pedido 80", body=COT.format(n=80), minutes_ago=30, ext="2d:k:a")
    b = _msg(admin, thread_i=780, sender=SENDER, subject="RE: Pedido 80", body=COT.format(n=80), minutes_ago=20, ext="2d:k:b")
    c = _msg(admin, thread_i=781, sender=SENDER, subject="Pedido 81", body=COT.format(n=81), minutes_ago=10, ext="2d:k:c")
    res, _ = _race(env2d, [lambda: _legacy(), lambda: _legacy(), lambda: _legacy()])
    details = " ".join(d["error"] for r in res if r for d in r["error_details"])
    assert any(code in details for code in ("40001", "23505")), res
    # Tras el conflicto: nada parcial (sin casos huérfanos ni vínculos sueltos).
    inv = _invariants(admin)
    assert inv["orphans"] == [] and inv["dup_links"] == [] and inv["bad_counts"] == [] and inv["stuck_claims"] == 0
    _drain(_legacy)
    assert len(_cases_of(admin, [a, b])) == 1 and len(_cases_of(admin, [a, b, c])) == 2
    _assert_clean(admin)


# ================================================================== 11: fallo intermedio
@pytest.mark.parametrize("ruta", ["legacy", "reglas_activas"])
def test_2d_fallo_intermedio_rollback_completo(env2d, monkeypatch, ruta):
    import app.services.case_engine as ce
    admin = env2d["admin"]
    a = _msg(admin, thread_i=790, sender=SENDER, subject="Pedido 90", body=COT.format(n=90), minutes_ago=10, ext="2d:f:a")
    calls = {"n": 0}
    real = ce.create_case_event

    def boom(**kw):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("fallo sintético después de acumular el caso")
        return real(**kw)
    monkeypatch.setattr(ce, "create_case_event", boom)
    job = ROUTES[ruta](env2d)
    try:
        job()
    except RuntimeError:
        assert ruta != "legacy"
    assert _one(admin, "select count(*) c from intelligent_cases")["c"] == 0
    assert _one(admin, "select count(*) c from case_messages")["c"] == 0
    row = _one(admin, "select case_processed, triage_category, triage_reason from communication_messages where id=%s", a)
    assert row["case_processed"] is False and not str(row["triage_reason"] or "").startswith("classifying:"), row
    job()
    assert len(_cases_of(admin, [a])) == 1
    _assert_clean(admin)


def test_2d_fallo_sql_en_la_transaccion_no_deja_parciales(env2d):
    """El fallo ocurre DENTRO de la RPC (disparador en case_messages): rollback total."""
    from tests.conc01.test_conc01_real_pg import GATE_SQL, BUSINESS_TABLES
    admin = env2d["admin"]
    admin.conn().execute(GATE_SQL)
    for t in BUSINESS_TABLES:
        admin.conn().execute(f"drop trigger if exists conc01_gate on {t}; create trigger conc01_gate before insert or"
                             f" update on {t} for each row execute function conc01_test_gate()")
    a = _msg(admin, thread_i=791, sender=SENDER, subject="Pedido 91", body=COT.format(n=91), minutes_ago=10, ext="2d:fs:a")
    admin.conn().execute("insert into conc01_fail values ('case_messages'); select setval('conc01_fail_seq', 1, false)")
    r1 = _legacy()
    assert r1["errors"] == 1 and _one(admin, "select count(*) c from intelligent_cases")["c"] == 0
    admin.conn().execute("delete from conc01_fail")
    _legacy()
    assert len(_cases_of(admin, [a])) == 1
    _assert_clean(admin)


# ================================================================== 12: entradas forjadas
def test_2d_workspace_ajeno_se_rechaza_sin_escrituras(env2d):
    from fastapi import HTTPException
    admin = env2d["admin"]
    _msg(admin, thread_i=800, sender=SENDER, subject="Pedido 100", body=COT.format(n=100), minutes_ago=10, ext="2d:fg:a")
    with pytest.raises(HTTPException):
        _legacy(ACC, WS2)  # cuenta de WS con workspace ajeno
    r = _rules_existing(_rule(acc=ACC, ws=WS2))  # regla forjada: workspace ajeno
    assert r["cases_created"] == 0
    assert _one(admin, "select count(*) c from intelligent_cases")["c"] == 0
    assert _one(admin, "select count(*) c from intelligent_cases where workspace_id=%s", WS2)["c"] == 0


def test_2d_mensaje_de_otra_cuenta_no_se_reclama_ni_se_toca(env2d):
    import app.services.message_rules_service as mrs
    admin = env2d["admin"]
    foreign = _msg(admin, thread_i=801, sender=SENDER, subject="Pedido 101", body=COT.format(n=101), minutes_ago=10,
                   ext="2d:fg:b", acc=ACC2, to="otro@empresa-dos.example")
    before = _one(admin, "select * from communication_messages where id=%s", foreign)
    msg = dict(before)
    r = mrs._apply_rule_to_message(client=__import__("app.services.oauth_storage", fromlist=["x"]).OAuthStorage().client,
                                   rule=_rule(), message=msg, workspace_id=WS, account_id=ACC)
    assert r["updated"] == 0 and r["cases_created"] == 0
    after = _one(admin, "select * from communication_messages where id=%s", foreign)
    assert dict(after) == dict(before)
    assert _one(admin, "select count(*) c from intelligent_cases")["c"] == 0


def test_2d_process_message_sin_cliente_protegido_falla_cerrado(env2d):
    """Ninguna ruta puede volver a escribir directo: un cliente real sin BufferedClient se rechaza."""
    import app.services.case_engine as ce
    import app.services.oauth_storage as oauth_storage
    admin = env2d["admin"]
    a = _msg(admin, thread_i=802, sender=SENDER, subject="Pedido 102", body=COT.format(n=102), minutes_ago=10, ext="2d:fg:c")
    row = dict(_one(admin, "select * from communication_messages where id=%s", a))
    raw = oauth_storage.OAuthStorage().client
    raw.supports_atomic_ops = True  # instancia forjada: no basta, se exige el tipo
    raw.conc01_direct_writes_ok = True
    with pytest.raises(RuntimeError, match="escrituras protegidas"):
        ce.process_message(client=raw, workspace_id=WS, account_id=ACC, message=row)
    assert _one(admin, "select count(*) c from intelligent_cases")["c"] == 0
    assert _one(admin, "select case_processed p from communication_messages where id=%s", a)["p"] is False


def test_2d_testigo_vencido_no_se_restaura(env2d):
    """Una reclamación muerta previa no puede revalidarse al liberar."""
    admin = env2d["admin"]
    a = _msg(admin, thread_i=803, sender=SENDER, subject="Pedido 103", body=COT.format(n=103), minutes_ago=10, ext="2d:fg:d")
    dead = f"classifying:{uuid.uuid4()}"
    admin.conn().execute("update communication_messages set triage_category='classifying', triage_reason=%s,"
                         " triaged_at=now() - interval '1 day' where id=%s", (dead, a))
    _legacy()
    row = _one(admin, "select case_processed, triage_category, triage_reason from communication_messages where id=%s", a)
    assert row["case_processed"] is True and row["triage_reason"] != dead and row["triage_category"] != "classifying"
    _assert_clean(admin)


# ================================================================== migraciones faltantes
def test_2d_rutas_directas_sin_002_o_sin_rpc_fallan_cerrado(env2d):
    from tests.conc01.test_conc01_real_pg import ROOT, RPC_V3_SQL
    admin = env2d["admin"]
    rb = ROOT / "supabase/rollbacks/20261130_002_conc01_thread_guard_rollback.sql"
    a = _msg(admin, thread_i=810, sender=SENDER, subject="Pedido 110", body=COT.format(n=110), minutes_ago=10, ext="2d:m:a")
    admin.conn().execute(rb.read_text())  # solo 001: la guarda de hilo no existe
    r = _legacy()
    assert r["errors"] == 1 and _one(admin, "select count(*) c from intelligent_cases")["c"] == 0
    row = _one(admin, "select case_processed, triage_reason from communication_messages where id=%s", a)
    assert row["case_processed"] is False and not str(row["triage_reason"] or "").startswith("classifying:")
    with pytest.raises(Exception, match="guarda"):
        _rules_active(admin)  # la ruta de reglas propaga el error (como antes), sin escribir
    assert _one(admin, "select count(*) c from intelligent_cases")["c"] == 0
    assert not str(_one(admin, "select triage_reason r from communication_messages where id=%s", a)["r"]
                    or "").startswith("classifying:")
    # Sin la función: nada se escribe; la reclamación queda hasta vencer el lease (falla cerrado).
    admin.conn().execute("drop function conc01_commit_message(uuid,uuid,uuid,text,jsonb)")
    admin.conn().execute("update communication_messages set triage_category='unreviewed', triage_reason=null")
    r = _legacy()
    assert r["errors"] == 1 and _one(admin, "select count(*) c from intelligent_cases")["c"] == 0
    assert _one(admin, "select case_processed p from communication_messages where id=%s", a)["p"] is False
    # Se reinstala 001+002 y vence el lease: se procesa una sola vez.
    from tests.conc01.test_conc01_real_pg import RPC_V2_SQL
    admin.conn().execute(RPC_V2_SQL.read_text())
    admin.conn().execute(RPC_V3_SQL.read_text())
    admin.conn().execute("grant execute on function conc01_commit_message(uuid,uuid,uuid,text,jsonb) to conc01_anon")
    admin.conn().execute("update communication_messages set triaged_at = now() - interval '1 day' where id=%s", (a,))
    _legacy()
    assert len(_cases_of(admin, [a])) == 1
    _assert_clean(admin)


# ================================================================== Bugbot 2D: escritura previa a la reclamación
@pytest.mark.parametrize("ruta", ["reglas_existentes", "reglas_activas"])
def test_2d_regla_no_pisa_la_reclamacion_viva_de_otro_trabajador(env2d, ruta):
    """La regla no escribe nada antes de reclamar: el testigo del otro trabajador sobrevive y
    su confirmación protegida sigue siendo válida (sin perder ni duplicar el caso)."""
    import app.services.oauth_storage as oauth_storage
    from app.services.case_engine import process_message
    from app.services.conc01_fenced_writes import BufferedClient, commit_fenced, release_claim_payload
    from app.services.safe_case_classifier import _claim_message_token
    admin = env2d["admin"]
    a = _msg(admin, thread_i=820, sender=SENDER, subject="Pedido 120", body=COT.format(n=120), minutes_ago=10, ext="2d:bb:a")
    snap = dict(_one(admin, "select * from communication_messages where id=%s", a))
    other = oauth_storage.OAuthStorage().client
    token = _claim_message_token(other, a)  # otro trabajador (p. ej. process_pending_messages)
    assert token
    r = ROUTES[ruta](env2d)()
    assert r["skipped_claimed"] == 1 and r["cases_created"] == 0, r
    row = _one(admin, "select triage_reason, case_processed from communication_messages where id=%s", a)
    assert row["triage_reason"] == token and row["case_processed"] is False
    # El dueño de la reclamación confirma con éxito: un solo caso, nada perdido.
    buf = BufferedClient(other)
    process_message(client=buf, workspace_id=WS, account_id=ACC, message=snap)
    buf.table("communication_messages").update(release_claim_payload(snap)).eq("id", a).execute()
    commit_fenced(other, a, token, buf.ops, workspace_id=WS, account_id=ACC)
    assert len(_cases_of(admin, [a])) == 1
    _assert_clean(admin)


def test_2d_regla_con_lectura_vieja_reabre_el_mensaje_ya_terminado(env2d):
    """Bugbot 2D («Stale flag skips rule reopen»): la regla leyó el mensaje como pendiente, otro
    trabajador lo terminó antes; la regla igual se aplica (sin depender del valor en memoria)."""
    import app.services.message_rules_service as mrs
    import app.services.oauth_storage as oauth_storage
    admin = env2d["admin"]
    a = _msg(admin, thread_i=830, sender=SENDER, subject="Pedido 130", body=COT.format(n=130), minutes_ago=10, ext="2d:st:a")
    stale = dict(_one(admin, "select * from communication_messages where id=%s", a))
    assert stale["case_processed"] is False
    _legacy()  # otro trabajador lo termina
    assert _one(admin, "select case_processed p from communication_messages where id=%s", a)["p"] is True
    rule = _rule()
    r = mrs._apply_rule_to_message(client=oauth_storage.OAuthStorage().client, rule=rule, message=stale,
                                   workspace_id=WS, account_id=ACC)
    assert r.get("skipped_claimed") is None and r["updated"] == 1, r
    row = _one(admin, "select case_processed, triage_category, classification_rule_id from communication_messages"
                      " where id=%s", a)
    assert row["case_processed"] is True and row["triage_category"] == "action_required"
    assert str(row["classification_rule_id"]) == rule["id"]
    assert len(_cases_of(admin, [a])) == 1
    _assert_clean(admin)
