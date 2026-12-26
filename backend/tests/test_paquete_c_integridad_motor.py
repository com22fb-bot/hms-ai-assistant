"""Paquete C — Integridad del motor legacy: M4 (Determinismo), M2 (CONC-01) y C3 (OBS-05).

Todas las pruebas son 100 % sintéticas y reproducibles (sin red ni buzones reales).
"""
from __future__ import annotations

import logging
import random
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest

from app.services import case_engine as ce
from app.services import message_rules_service as mrs
from app.services import oauth_storage as os_mod
from app.services import safe_case_classifier as scc
from tests.fake_supabase import FakeSupabase


ACC = {
    "id": "acc-1",
    "workspace_id": "ws-1",
    "email": "usuario@ejemplo.test",
    "provider": "google",
}


class _OrderedFakeQuery:
    """Extensión de FakeSupabase que soporta order múltiple + unique parcial en intelligent_cases."""

    def __init__(self, db: "_IntegrityFakeDB", table: str):
        self._db = db
        self._table = table
        self._op = "select"
        self._payload: Any = None
        self._filters: list[tuple[str, str, Any]] = []
        self._orders: list[tuple[str, bool]] = []
        self._limit: int | None = None
        self._range: tuple[int, int] | None = None

    def select(self, *_a: Any, **_k: Any) -> "_OrderedFakeQuery":
        return self

    def insert(self, payload: Any, **_k: Any) -> "_OrderedFakeQuery":
        self._op = "insert"
        self._payload = payload
        return self

    def update(self, payload: Any, **_k: Any) -> "_OrderedFakeQuery":
        self._op = "update"
        self._payload = payload
        return self

    def delete(self) -> "_OrderedFakeQuery":
        self._op = "delete"
        return self

    def eq(self, col: str, val: Any) -> "_OrderedFakeQuery":
        self._filters.append(("eq", col, val))
        return self

    def in_(self, col: str, vals: Any) -> "_OrderedFakeQuery":
        self._filters.append(("in", col, list(vals)))
        return self

    def gte(self, col: str, val: Any) -> "_OrderedFakeQuery":
        self._filters.append(("gte", col, val))
        return self

    def lte(self, col: str, val: Any) -> "_OrderedFakeQuery":
        self._filters.append(("lte", col, val))
        return self

    def or_(self, expr: str) -> "_OrderedFakeQuery":
        self._filters.append(("or", expr, None))
        return self

    def order(self, col: str, desc: bool = False, **_k: Any) -> "_OrderedFakeQuery":
        self._orders.append((col, bool(desc)))
        return self

    def limit(self, n: int) -> "_OrderedFakeQuery":
        self._limit = int(n)
        return self

    def range(self, start: int, end: int) -> "_OrderedFakeQuery":
        self._range = (int(start), int(end))
        return self

    def _val(self, row: dict[str, Any], col: str) -> Any:
        if "->>" in col:
            parent, child = col.split("->>", 1)
            return (row.get(parent) or {}).get(child)
        return row.get(col)

    def _matches(self, row: dict[str, Any]) -> bool:
        for op, col, val in self._filters:
            if op == "eq":
                if self._val(row, col) != val:
                    return False
            elif op == "in":
                if self._val(row, col) not in val:
                    return False
            elif op == "gte":
                rv = self._val(row, col)
                if rv is None or str(rv) < str(val):
                    return False
            elif op == "lte":
                rv = self._val(row, col)
                if rv is None or str(rv) > str(val):
                    return False
            elif op == "or":
                # Reclamación CONC-01: permite reclamar si triage_category != 'classifying'
                if row.get("triage_category") == "classifying":
                    return False
        return True

    def execute(self) -> Any:
        with self._db._lock:
            if self._db.fail_on and self._db.fail_on(self._table, self._op, self._payload):
                raise RuntimeError(f"injected failure on {self._table}.{self._op}")
            rows = self._db.tables.setdefault(self._table, [])
            if self._op == "select":
                matched = [dict(r) for r in rows if self._matches(r)]
                for col, desc in reversed(self._orders):
                    matched.sort(
                        key=lambda r: (r.get(col) is None, str(r.get(col) or "")),
                        reverse=desc,
                    )
                if self._range is not None:
                    matched = matched[self._range[0] : self._range[1] + 1]
                if self._limit is not None:
                    matched = matched[: self._limit]
                return type("R", (), {"data": matched})()

            if self._op == "insert":
                items = self._payload if isinstance(self._payload, list) else [self._payload]
                inserted = []
                for item in items:
                    row = dict(item)
                    row.setdefault("id", str(uuid.uuid4()))
                    if self._table == "intelligent_cases" and self._db.enforce_unique_open_thread:
                        tid = row.get("primary_thread_id")
                        if tid and row.get("status") in ce._OPEN_STATUSES:
                            for existing in rows:
                                if (
                                    existing.get("account_id") == row.get("account_id")
                                    and existing.get("primary_thread_id") == tid
                                    and existing.get("status") in ce._OPEN_STATUSES
                                ):
                                    raise RuntimeError(
                                        '23505: duplicate key value violates unique constraint '
                                        '"uq_intelligent_cases_open_account_thread"'
                                    )
                    rows.append(row)
                    inserted.append(dict(row))
                return type("R", (), {"data": inserted})()

            if self._op == "update":
                updated = []
                for row in rows:
                    if self._matches(row):
                        row.update(self._payload)
                        updated.append(dict(row))
                return type("R", (), {"data": updated})()

            if self._op == "delete":
                kept, deleted = [], []
                for row in rows:
                    if self._matches(row):
                        deleted.append(dict(row))
                    else:
                        kept.append(row)
                self._db.tables[self._table] = kept
                return type("R", (), {"data": deleted})()

            return type("R", (), {"data": []})()


class _IntegrityFakeDB:
    """Fake Supabase thread-safe que emula conc01_commit_message atómico."""

    def __init__(
        self,
        *,
        messages: list[dict[str, Any]],
        cases: list[dict[str, Any]] | None = None,
        links: list[dict[str, Any]] | None = None,
        rules: list[dict[str, Any]] | None = None,
        enforce_unique_open_thread: bool = True,
    ):
        self._lock = threading.RLock()
        self.enforce_unique_open_thread = enforce_unique_open_thread
        self.fail_on: Any = None
        self.rpc_hook: Any = None
        self.tables: dict[str, list[dict[str, Any]]] = {
            "communication_accounts": [dict(ACC)],
            "communication_messages": [dict(m) for m in messages],
            "intelligent_cases": [dict(c) for c in (cases or [])],
            "case_messages": [dict(l) for l in (links or [])],
            "case_events": [],
            "case_notifications": [],
            "case_participants": [],
            "organizational_patterns": [],
            "message_classification_rules": [dict(r) for r in (rules or [])],
        }

    def table(self, name: str) -> _OrderedFakeQuery:
        return _OrderedFakeQuery(self, name)

    def rpc(self, name: str, params: dict[str, Any]) -> Any:
        db = self

        if name == "conc01_commit_messages_batch":
            class _BatchCall:
                def execute(self) -> Any:
                    if db.rpc_hook:
                        hook_res = db.rpc_hook(name, params)
                        if hook_res is not None:
                            return hook_res
                    results = []
                    for item in params["p_items"]:
                        result = db.rpc("conc01_commit_message", item).execute().data
                        status = "committed" if result.get("status") == "ok" else "claim_lost"
                        results.append({"id": str(item["p_message_id"]), "status": status})
                    return type("R", (), {"data": {"status": "ok", "results": results}})()
            return _BatchCall()

        class _RpcCall:
            def execute(self) -> Any:
                if db.rpc_hook:
                    hook_res = db.rpc_hook(name, params)
                    if hook_res is not None:
                        return hook_res
                with db._lock:
                    if name != "conc01_commit_message":
                        raise NotImplementedError(name)
                    mid = str(params["p_message_id"])
                    token = str(params["p_token"])
                    msg = next(
                        (m for m in db.tables["communication_messages"] if str(m["id"]) == mid),
                        None,
                    )
                    if not msg or msg.get("case_processed") or msg.get("triage_reason") != token:
                        return type("R", (), {"data": {"status": "claim_lost"}})()

                    # Snapshot para rollback atómico ante error en cualquier operación
                    snap = {t: [dict(r) for r in rs] for t, rs in db.tables.items()}
                    try:
                        for op in params["p_ops"]:
                            tbl = op["table"]
                            kind = op["kind"]
                            if kind == "insert":
                                db.table(tbl).insert(op["row"]).execute()
                            elif kind == "update":
                                q = db.table(tbl).update(op["set"])
                                for k, v in (op.get("where") or {}).items():
                                    q = q.eq(k, v)
                                q.execute()
                    except Exception:
                        db.tables = snap
                        raise
                    return type("R", (), {"data": {"status": "ok"}})()

        return _RpcCall()


def _install_storage(monkeypatch: pytest.MonkeyPatch, db: _IntegrityFakeDB) -> None:
    class _Storage:
        client = db

        def get_account(self, account_id: str) -> dict[str, Any] | None:
            return next(
                (a for a in db.tables["communication_accounts"] if a["id"] == account_id),
                None,
            )

    monkeypatch.setattr(os_mod, "OAuthStorage", lambda *a, **k: _Storage())
    monkeypatch.setattr(mrs, "OAuthStorage", lambda *a, **k: _Storage())


def _sample_mailbox() -> list[dict[str, Any]]:
    """Buzón sintético con hilos múltiples, empates de fecha, seguimiento y ruido."""
    return [
        {
            "id": "m-01",
            "account_id": "acc-1",
            "thread_id": "thr-factura",
            "sender": "Facturación <billing@proveedor.test>",
            "recipients": [{"email": "usuario@ejemplo.test"}],
            "subject": "Factura #88412 pendiente de pago",
            "body_text": "Por favor confirma el pago de la factura #88412 por $1,250.00.",
            "received_at": "2026-12-01T10:00:00+00:00",
            "labels": ["INBOX"],
            "direction": "inbound",
            "case_processed": False,
        },
        {
            "id": "m-02",
            "account_id": "acc-1",
            "thread_id": "thr-factura",
            "sender": "Facturación <billing@proveedor.test>",
            "recipients": [{"email": "usuario@ejemplo.test"}],
            "subject": "Re: Factura #88412 pendiente de pago",
            "body_text": "Recordatorio urgente: favor de enviar comprobante de pago #88412.",
            "received_at": "2026-12-03T10:00:00+00:00",
            "labels": ["INBOX"],
            "direction": "inbound",
            "case_processed": False,
        },
        {
            "id": "m-03",
            "account_id": "acc-1",
            "thread_id": "thr-contrato",
            "sender": "Legal <legal@cliente.test>",
            "recipients": [{"email": "usuario@ejemplo.test"}],
            "subject": "Firma de contrato 99102",
            "body_text": "Necesitamos que firmes y envíes el contrato 99102 hoy.",
            "received_at": "2026-12-02T12:00:00+00:00",
            "labels": ["INBOX"],
            "direction": "inbound",
            "case_processed": False,
        },
        {
            "id": "m-04",
            "account_id": "acc-1",
            "thread_id": "thr-cita",
            "sender": "Clínica <citas@clinica.test>",
            "recipients": [{"email": "usuario@ejemplo.test"}],
            "subject": "Confirma tu cita médica",
            "body_text": "Favor de confirmar asistencia a tu cita del jueves.",
            "received_at": "2026-12-02T12:00:00+00:00",  # Mismo timestamp que m-03 (empate)
            "labels": ["INBOX"],
            "direction": "inbound",
            "case_processed": False,
        },
        {
            "id": "m-05",
            "account_id": "acc-1",
            "thread_id": "thr-promo",
            "sender": "Ofertas <news@tienda.test>",
            "recipients": [{"email": "usuario@ejemplo.test"}],
            "subject": "50% de descuento hoy",
            "body_text": "Aprovecha nuestra promoción exclusiva. Unsubscribe.",
            "received_at": "2026-12-04T09:00:00+00:00",
            "labels": ["INBOX"],
            "direction": "inbound",
            "case_processed": False,
        },
        {
            "id": "m-06",
            "account_id": "acc-1",
            "thread_id": "thr-factura",
            "sender": "Usuario <usuario@ejemplo.test>",
            "recipients": [{"email": "billing@proveedor.test"}],
            "subject": "Re: Factura #88412 pendiente de pago",
            "body_text": "Ya transferí el pago, adjunto comprobante.",
            "received_at": "2026-12-05T15:00:00+00:00",
            "labels": ["SENT"],
            "direction": "outbound",
            "case_processed": False,
        },
    ]


def _canonical_snapshot(db: _IntegrityFakeDB) -> dict[str, Any]:
    cases_by_id = {c["id"]: c for c in db.tables["intelligent_cases"]}
    case_signatures = sorted(
        (
            c.get("primary_thread_id"),
            c.get("normalized_subject"),
            c.get("status"),
            c.get("waiting_on"),
            int(c.get("source_count") or 0),
            tuple(
                sorted(
                    l["message_id"]
                    for l in db.tables["case_messages"]
                    if l["case_id"] == c["id"]
                )
            ),
        )
        for c in cases_by_id.values()
    )
    msg_signatures = sorted(
        (m["id"], bool(m.get("case_processed")), m.get("triage_category"))
        for m in db.tables["communication_messages"]
    )
    return {"cases": case_signatures, "messages": msg_signatures}


# ---------------------------------------------------------------------------
# M4: Determinismo
# ---------------------------------------------------------------------------
def test_m4_determinismo_permutaciones_y_tamanos_de_lote(monkeypatch: pytest.MonkeyPatch):
    """El mismo buzón corrido múltiples veces con órdenes permutados y distintos
    tamaños de lote produce 100 % los mismos casos, vínculos y triage."""
    baseline: dict[str, Any] | None = None
    configs = [
        (0, 100, True),
        (1, 2, True),
        (2, 3, False),
        (3, 1, False),
        (4, 4, True),
        (5, 2, False),
    ]
    for seed, batch_limit, oldest_first in configs:
        msgs = _sample_mailbox()
        random.Random(seed).shuffle(msgs)
        db = _IntegrityFakeDB(messages=msgs)
        _install_storage(monkeypatch, db)

        for _ in range(10):
            res = scc.classify_pending_messages(
                account_id="acc-1",
                workspace_id="ws-1",
                limit=batch_limit,
                oldest_first=oldest_first,
            )
            assert res["errors"] == 0
            if res["found"] == 0:
                break

        snap = _canonical_snapshot(db)
        assert len(snap["cases"]) == 3
        if baseline is None:
            baseline = snap
        else:
            assert snap == baseline, f"Desviación en seed={seed} limit={batch_limit} oldest_first={oldest_first}"


def test_m4_desempate_determinista_casos_con_misma_actividad():
    """Ante dos casos abiertos con idéntico last_activity_at, la selección por
    hilo/asunto siempre elige el mismo caso (id ascendente) sin importar el orden devuelto."""
    c_b = {
        "id": "case-b",
        "workspace_id": "ws-1",
        "account_id": "acc-1",
        "primary_thread_id": "thr-tie",
        "status": "new",
        "last_activity_at": "2026-12-01T10:00:00+00:00",
    }
    c_a = {
        "id": "case-a",
        "workspace_id": "ws-1",
        "account_id": "acc-1",
        "primary_thread_id": "thr-tie",
        "status": "new",
        "last_activity_at": "2026-12-01T10:00:00+00:00",
    }
    # 1) Por hilo: orden SQL (.order(last_activity_at DESC).order(id ASC))
    db1 = _IntegrityFakeDB(messages=[], cases=[dict(c_b), dict(c_a)], enforce_unique_open_thread=False)
    db2 = _IntegrityFakeDB(messages=[], cases=[dict(c_a), dict(c_b)], enforce_unique_open_thread=False)
    found1 = ce._find_case_for_message(
        client=db1, account_id="acc-1", thread_id="thr-tie", normalized_subject="", workspace_id="ws-1"
    )
    found2 = ce._find_case_for_message(
        client=db2, account_id="acc-1", thread_id="thr-tie", normalized_subject="", workspace_id="ws-1"
    )
    assert found1 and found2
    assert found1["id"] == found2["id"] == "case-a"

    # 2) Por asunto corroborado (incluso si el cliente no aplica ORDER BY): desempate en Python
    s_b = {**c_b, "primary_thread_id": None, "normalized_subject": "factura 55112", "title": "Factura 55112", "requester_email": "p@prov.test"}
    s_a = {**c_a, "primary_thread_id": None, "normalized_subject": "factura 55112", "title": "Factura 55112", "requester_email": "p@prov.test"}
    u1 = FakeSupabase({"intelligent_cases": [dict(s_b), dict(s_a)]})
    u2 = FakeSupabase({"intelligent_cases": [dict(s_a), dict(s_b)]})
    sf1 = ce._find_case_for_message(
        client=u1, account_id="acc-1", thread_id=None, normalized_subject="factura 55112",
        workspace_id="ws-1", sender_email="p@prov.test", evidence_text="Factura 55112 pendiente",
    )
    sf2 = ce._find_case_for_message(
        client=u2, account_id="acc-1", thread_id=None, normalized_subject="factura 55112",
        workspace_id="ws-1", sender_email="p@prov.test", evidence_text="Factura 55112 pendiente",
    )
    assert sf1 and sf2
    assert sf1["id"] == sf2["id"] == "case-a"


# ---------------------------------------------------------------------------
# M2 (CONC-01): Impedir 2 casos duplicados en el mismo hilo sin caso
# ---------------------------------------------------------------------------
def test_m2_concurrencia_dos_trabajadores_mismo_hilo_crea_un_solo_caso(
    monkeypatch: pytest.MonkeyPatch,
):
    """Dos workers procesando simultáneamente dos mensajes distintos del mismo
    hilo sin caso crean exactamente 1 caso y vinculan ambos mensajes a él."""
    m1 = {
        "id": "m-conc-1",
        "account_id": "acc-1",
        "thread_id": "thr-shared",
        "sender": "Proveedor <ventas@prov.test>",
        "recipients": [{"email": "usuario@ejemplo.test"}],
        "subject": "Pago pendiente pedido 55001",
        "body_text": "Por favor realiza el pago pendiente del pedido 55001.",
        "received_at": "2026-12-10T10:00:00+00:00",
        "labels": ["INBOX"],
        "direction": "inbound",
        "case_processed": False,
    }
    m2 = {
        "id": "m-conc-2",
        "account_id": "acc-1",
        "thread_id": "thr-shared",
        "sender": "Proveedor <ventas@prov.test>",
        "recipients": [{"email": "usuario@ejemplo.test"}],
        "subject": "Re: Pago pendiente pedido 55001",
        "body_text": "Recordatorio: necesitamos confirmación del pago 55001 hoy.",
        "received_at": "2026-12-10T11:00:00+00:00",
        "labels": ["INBOX"],
        "direction": "inbound",
        "case_processed": False,
    }
    db = _IntegrityFakeDB(messages=[m1, m2], enforce_unique_open_thread=True)
    _install_storage(monkeypatch, db)

    barrier = threading.Barrier(2)

    def _run_worker(mid: str) -> dict[str, Any]:
        barrier.wait(timeout=5)
        return scc.classify_pending_messages(
            account_id="acc-1",
            workspace_id="ws-1",
            limit=1,
            message_ids=[mid],
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_run_worker, "m-conc-1")
        f2 = pool.submit(_run_worker, "m-conc-2")
        r1, r2 = f1.result(timeout=10), f2.result(timeout=10)

    assert r1["errors"] == 0 and r2["errors"] == 0
    assert len(db.tables["intelligent_cases"]) == 1
    case_id = db.tables["intelligent_cases"][0]["id"]
    linked_msgs = {
        l["message_id"]
        for l in db.tables["case_messages"]
        if l["case_id"] == case_id
    }
    assert linked_msgs == {"m-conc-1", "m-conc-2"}


def test_m2_colision_23505_entre_procesos_reintenta_y_vincula(
    monkeypatch: pytest.MonkeyPatch,
):
    """Simula carrera entre dos procesos distintos: el commit de m2 choca con
    uq_intelligent_cases_open_account_thread (23505) porque otro proceso acaba
    de insertar el caso del hilo; m2 reintenta, encuentra el caso y se vincula."""
    m1 = {
        "id": "m-xproc-1",
        "account_id": "acc-1",
        "thread_id": "thr-xproc",
        "sender": "Proveedor <ventas@prov.test>",
        "recipients": [{"email": "usuario@ejemplo.test"}],
        "subject": "Pago urgente factura 77112",
        "body_text": "Por favor confirma el pago de la factura 77112.",
        "received_at": "2026-12-10T10:00:00+00:00",
        "labels": ["INBOX"],
        "direction": "inbound",
        "case_processed": False,
    }
    m2 = {
        "id": "m-xproc-2",
        "account_id": "acc-1",
        "thread_id": "thr-xproc",
        "sender": "Proveedor <ventas@prov.test>",
        "recipients": [{"email": "usuario@ejemplo.test"}],
        "subject": "Re: Pago urgente factura 77112",
        "body_text": "Recordatorio urgente: favor de confirmar pago 77112.",
        "received_at": "2026-12-10T10:05:00+00:00",
        "labels": ["INBOX"],
        "direction": "inbound",
        "case_processed": False,
    }
    db = _IntegrityFakeDB(messages=[m1, m2], enforce_unique_open_thread=True)
    _install_storage(monkeypatch, db)

    injected = {"done": False}

    def _simulate_other_process_win(name: str, params: dict[str, Any]) -> Any:
        # En el primer commit de m2, otro proceso inserta primero el caso del hilo
        # justo antes de ejecutar el RPC -> el RPC choca con 23505.
        if (
            not injected["done"]
            and name == "conc01_commit_message"
            and params.get("p_message_id") == "m-xproc-2"
        ):
            injected["done"] = True
            db.tables["intelligent_cases"].append(
                {
                    "id": "case-winner",
                    "workspace_id": "ws-1",
                    "account_id": "acc-1",
                    "primary_thread_id": "thr-xproc",
                    "title": "Pago urgente factura 77112",
                    "normalized_subject": "pago urgente factura 77112",
                    "status": "new",
                    "priority": "high",
                    "risk_score": 50,
                    "source_count": 1,
                    "reminder_count": 0,
                    "last_activity_at": "2026-12-10T10:00:00+00:00",
                    "opened_at": "2026-12-10T10:00:00+00:00",
                    "metadata": {"source_message_id": "m-xproc-1"},
                }
            )
            db.tables["case_messages"].append(
                {"case_id": "case-winner", "message_id": "m-xproc-1", "is_primary": True}
            )
        return None

    db.rpc_hook = _simulate_other_process_win

    res = scc.classify_pending_messages(
        account_id="acc-1",
        workspace_id="ws-1",
        limit=1,
        message_ids=["m-xproc-2"],
    )
    assert injected["done"] is True
    assert res["errors"] == 0
    assert res["processed"] == 1
    assert res["created_cases"] == 0
    assert res["linked_cases"] == 1
    assert len(db.tables["intelligent_cases"]) == 1
    assert db.tables["intelligent_cases"][0]["id"] == "case-winner"
    linked = {l["message_id"] for l in db.tables["case_messages"]}
    assert linked == {"m-xproc-1", "m-xproc-2"}


# ---------------------------------------------------------------------------
# C3 (OBS-05): Nunca marcar case_processed=True si falla la escritura/rechazo
# ---------------------------------------------------------------------------
def test_c3_obs05_regla_no_marca_procesado_si_process_message_rechaza(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    """OBS-05: si process_message devuelve 'rejected', _apply_rule_to_message
    deja case_processed=False y registra advertencia en log."""
    msg = {
        "id": "m-rej-1",
        "account_id": "acc-1",
        "thread_id": "thr-rej",
        "sender": "Cliente <c@cliente.test>",
        "subject": "Urgente revisar",
        "body_text": "Por favor revisa esto.",
        "received_at": "2026-12-10T10:00:00+00:00",
        "case_processed": False,
    }
    rule = {
        "id": "rule-1",
        "name": "Regla accionable",
        "account_id": "acc-1",
        "workspace_id": "ws-1",
        "profile_id": "prof-1",
        "target_category": "action_required",
        "notify_push": False,
    }
    db = _IntegrityFakeDB(messages=[msg])
    monkeypatch.setattr(mrs, "process_message", lambda **kw: ("", "rejected"))

    with caplog.at_level(logging.WARNING, logger=mrs.logger.name):
        out = mrs._apply_rule_to_message(
            client=db,
            rule=rule,
            message=msg,
            workspace_id="ws-1",
            account_id="acc-1",
        )

    assert out["updated"] == 0
    assert out["cases_created"] == 0
    stored = db.tables["communication_messages"][0]
    assert stored["case_processed"] is False
    assert stored.get("processed_at") is None
    assert any("message_rule_apply_rejected" in rec.message for rec in caplog.records)


def test_c3_obs05_fallo_escritura_en_regla_y_reintento_limpio(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    """Si falla la escritura de case_messages al aplicar una regla, el mensaje
    queda case_processed=False con log claro y puede reintentarse limpiamente."""
    msg = {
        "id": "m-rule-fail",
        "account_id": "acc-1",
        "thread_id": "thr-rf",
        "sender": "Cliente <c@cliente.test>",
        "recipients": [{"email": "usuario@ejemplo.test"}],
        "subject": "Pago factura 11223",
        "body_text": "Favor de confirmar el pago de la factura 11223.",
        "received_at": "2026-12-10T10:00:00+00:00",
        "labels": ["INBOX"],
        "direction": "inbound",
        "case_processed": False,
    }
    rule = {
        "id": "rule-2",
        "name": "Regla facturas",
        "account_id": "acc-1",
        "workspace_id": "ws-1",
        "profile_id": "prof-1",
        "is_active": True,
        "priority": 1,
        "created_at": "2026-12-01T00:00:00+00:00",
        "match_type": "subject_contains",
        "match_value": "factura",
        "target_category": "action_required",
        "notify_push": False,
    }
    db = _IntegrityFakeDB(messages=[msg], rules=[rule])
    _install_storage(monkeypatch, db)
    db.fail_on = lambda table, op, _payload: table == "case_messages" and op == "insert"

    with caplog.at_level(logging.WARNING):
        res1 = mrs.apply_active_rules_to_unprocessed_messages(
            account_id="acc-1", workspace_id="ws-1", limit=10
        )

    assert res1["errors"] == 1
    assert res1["updated"] == 0
    assert db.tables["communication_messages"][0]["case_processed"] is False
    assert any("insert_case_message" in rec.message or "message_rule_apply_failed" in rec.message for rec in caplog.records)

    # Al recuperarse la BD, el reintento procesa el mensaje y reutiliza el caso sin duplicarlo.
    db.fail_on = None
    res2 = mrs.apply_active_rules_to_unprocessed_messages(
        account_id="acc-1", workspace_id="ws-1", limit=10
    )
    assert res2["errors"] == 0
    assert res2["updated"] == 1
    assert db.tables["communication_messages"][0]["case_processed"] is True
    assert len(db.tables["intelligent_cases"]) == 1
    assert len(db.tables["case_messages"]) == 1


def test_c3_classify_pending_fallo_escritura_deja_case_processed_false_y_loggea(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    """En classify_pending_messages, un fallo al escribir el caso/vínculo deja
    case_processed=False, registra log claro y permite reintento limpio."""
    msg = {
        "id": "m-cls-fail",
        "account_id": "acc-1",
        "thread_id": "thr-cf",
        "sender": "Proveedor <p@prov.test>",
        "recipients": [{"email": "usuario@ejemplo.test"}],
        "subject": "Factura #33445 pendiente de pago",
        "body_text": "Por favor confirma el pago de la factura #33445 por $980.00.",
        "received_at": "2026-12-10T10:00:00+00:00",
        "labels": ["INBOX"],
        "direction": "inbound",
        "case_processed": False,
    }
    db = _IntegrityFakeDB(messages=[msg])
    _install_storage(monkeypatch, db)
    db.fail_on = lambda table, op, _payload: table == "case_messages" and op == "insert"

    with caplog.at_level(logging.WARNING, logger=scc.logger.name):
        res1 = scc.classify_pending_messages(
            account_id="acc-1", workspace_id="ws-1", limit=10
        )

    assert res1["errors"] == 1
    assert res1["processed"] == 0
    stored = db.tables["communication_messages"][0]
    assert stored["case_processed"] is False
    assert stored["triage_category"] == scc.RETRY_CATEGORY
    assert len(db.tables["intelligent_cases"]) == 0
    assert any("classify_pending_messages failed" in rec.message for rec in caplog.records)

    # Reintento tras recuperarse la BD
    db.fail_on = None
    res2 = scc.classify_pending_messages(
        account_id="acc-1", workspace_id="ws-1", limit=10
    )
    assert res2["errors"] == 0
    assert res2["processed"] == 1
    assert db.tables["communication_messages"][0]["case_processed"] is True
    assert len(db.tables["intelligent_cases"]) == 1
    assert len(db.tables["case_messages"]) == 1
