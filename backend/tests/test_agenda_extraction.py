"""Agenda AGEN-01: extracción de fechas (es/en), interruptor, solo lectura
y prueba de que NUNCA llama la recuperación antigua ni escribe en el correo.
Todos los correos son sintéticos."""

import ast
import os
import pathlib
from datetime import datetime, timezone

os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_SECRET_KEY", "test-secret")

import pytest

from app.services import agenda_extraction as ag
from app.services.nucleo_prefs import sanitize_preferences

RECEIVED = "2026-12-14T16:00:00+00:00"  # lunes 14-dic-2026, 10:00 CDMX
ACCOUNT = {"id": "00000000-0000-0000-0000-0000000000a1", "workspace_id": "00000000-0000-0000-0000-0000000000b1"}
NOW = datetime(2026, 12, 14, 16, 0, tzinfo=timezone.utc)


class _Q:
    def __init__(self, db, table):
        self.db, self.table, self.filters, self.op, self.payload = db, table, [], "select", None
        self.limit_n = None

    def select(self, *_a, **_k):
        return self

    def eq(self, col, val):
        self.filters.append(lambda r, c=col, v=val: str(r.get(c)) == str(v))
        return self

    def gte(self, col, val):
        self.filters.append(lambda r, c=col, v=val: str(r.get(c)) >= v[:10])
        return self

    def lte(self, col, val):
        self.filters.append(lambda r, c=col, v=val: str(r.get(c))[:10] <= v[:10])
        return self

    def order(self, *_a, **_k):
        return self

    def limit(self, n):
        self.limit_n = n
        return self

    def upsert(self, payload, on_conflict=None):
        self.op, self.payload = "upsert", payload
        return self

    def update(self, payload):
        self.op = "update"
        return self

    def insert(self, payload):
        self.op = "insert"
        return self

    def delete(self):
        self.op = "delete"
        return self

    def execute(self):
        self.db.calls.append((self.table, self.op))
        if self.table in self.db.missing:
            raise RuntimeError("PGRST205 Could not find the table in the schema cache")
        if self.op == "upsert":
            rows = self.db.tables.setdefault(self.table, [])
            for item in self.payload:
                key = (item["account_id"], item["source_type"], item["source_id"], item["kind"])
                rows[:] = [r for r in rows if (r["account_id"], r["source_type"], r["source_id"], r["kind"]) != key]
                rows.append(dict(item))
            return type("R", (), {"data": self.payload})()
        if self.op != "select":
            raise AssertionError("escritura prohibida en " + self.table)
        rows = [r for r in self.db.tables.get(self.table, []) if all(f(r) for f in self.filters)]
        return type("R", (), {"data": rows[: self.limit_n or None]})()


class _DB:
    def __init__(self, tables, missing=()):
        self.tables, self.missing, self.calls = tables, set(missing), []

    def table(self, name):
        return _Q(self, name)


def _msg(i, subject, body):
    return {"id": f"00000000-0000-0000-0000-{i:012d}", "account_id": ACCOUNT["id"], "subject": subject,
            "body_text": body, "snippet": None, "received_at": RECEIVED, "direction": "inbound"}


FIXTURES = [
    ("Tu estado de cuenta", "Tu pago vence el 20 de diciembre. Paga antes para evitar intereses.", "due", "2026-12-20"),
    ("Your statement is ready", "Your payment is due on December 22, 2026.", "due", "2026-12-22"),
    ("Tu pedido va en camino", "Entrega estimada: 17 de diciembre.", "delivery", "2026-12-17"),
    ("Your package has shipped", "Estimated delivery: December 18.", "delivery", "2026-12-18"),
    ("Tu suscripción se renueva", "Tu plan se renueva el 19 de diciembre de 2026.", "renewal", "2026-12-19"),
    ("Your free trial ends soon", "Your free trial ends on December 21. Next charge on December 21.", "trial_end", "2026-12-21"),
    ("Confirmación de cita", "Tu cita es el 22 de diciembre a las 10:30.", "appointment", "2026-12-22"),
    ("Appointment reminder", "Your appointment is on December 23 at 4:00 pm.", "appointment", "2026-12-23"),
    ("Tu reservación", "Reservación confirmada del 26 de diciembre al 28 de diciembre en el hotel.", "reservation", "2026-12-26"),
]


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    ag.reset_scan_memory()
    monkeypatch.delenv(ag.ENV_FLAG, raising=False)
    monkeypatch.delenv(ag.DASHBOARD_FLAG, raising=False)
    yield
    ag.reset_scan_memory()


@pytest.mark.parametrize("subject,body,kind,day", FIXTURES)
def test_extracts_kind_and_date_es_en(subject, body, kind, day):
    items = ag.extract_agenda(subject, body, RECEIVED)
    assert items, subject
    item = items[0]
    assert item["kind"] == kind
    assert item["starts_at"].startswith(day)
    assert item["tz"] == "America/Mexico_City"
    assert item["starts_at"].endswith("-06:00")


def test_time_is_kept_for_appointments():
    item = ag.extract_agenda("Confirmación de cita", "Tu cita es el 22 de diciembre a las 10:30.", RECEIVED)[0]
    assert item["time_known"] is True
    assert "T10:30" in item["starts_at"]


def test_cancellation_and_change_are_marked():
    cancelled = ag.extract_agenda("Cita cancelada", "Tu cita del 22 de diciembre fue cancelada.", RECEIVED)
    assert cancelled and cancelled[0]["status"] == "cancelled"
    changed = ag.extract_agenda("Appointment rescheduled", "Your appointment has been rescheduled to December 29 at 9:00 am.", RECEIVED)
    assert changed and changed[0]["status"] == "changed"
    assert changed[0]["starts_at"].startswith("2026-12-29")


def test_no_signal_no_date():
    assert ag.extract_agenda("Hola", "Nos vemos pronto, saludos a la familia.", RECEIVED) == []
    assert ag.extract_agenda("Newsletter", "Ofertas de la semana del 20 de diciembre.", RECEIVED) == []


def test_flag_off_reads_no_mail_and_writes_nothing():
    db = _DB({
        "intelligent_cases": [{"id": "00000000-0000-0000-0000-00000000c001", "account_id": ACCOUNT["id"], "title": "Pago de tarjeta", "due_at": "2026-12-20T23:59:00-06:00", "event_at": None}],
        "communication_messages": [_msg(1, *FIXTURES[0][:2])],
    })
    out = ag.build_agenda(db, ACCOUNT, now=NOW, clock=0)
    assert out["extraction"] is False
    assert [i["kind"] for i in out["items"]] == ["due"]
    assert ("communication_messages", "select") not in db.calls
    assert all(op == "select" for _, op in db.calls)


def test_flag_on_scans_stored_mail_and_upserts_only_agenda(monkeypatch):
    monkeypatch.setenv(ag.ENV_FLAG, "true")
    db = _DB({"intelligent_cases": [], "communication_messages": [_msg(i, s, b) for i, (s, b, _k, _d) in enumerate(FIXTURES)], "agenda_items": []})
    out = ag.build_agenda(db, ACCOUNT, now=NOW, clock=0)
    assert out["extraction"] is True
    assert len(out["items"]) == len(FIXTURES)
    writes = [(t, op) for t, op in db.calls if op != "select"]
    assert writes and all(t == "agenda_items" and op == "upsert" for t, op in writes)
    # Idempotente: una segunda corrida dentro de 10 min no vuelve a leer correo.
    before = len([c for c in db.calls if c[0] == "communication_messages"])
    ag.build_agenda(db, ACCOUNT, now=NOW, clock=60)
    assert len([c for c in db.calls if c[0] == "communication_messages"]) == before


def test_flag_on_without_table_computes_in_memory(monkeypatch):
    monkeypatch.setenv(ag.ENV_FLAG, "true")
    db = _DB({"intelligent_cases": [], "communication_messages": [_msg(1, *FIXTURES[2][:2])]}, missing={"agenda_items"})
    out = ag.build_agenda(db, ACCOUNT, now=NOW, clock=0)
    assert [i["kind"] for i in out["items"]] == ["delivery"]


def test_cancelled_title_cancels_original():
    items = ag.merge_items([
        {"source_type": "message", "source_id": "a", "kind": "appointment", "status": "active", "starts_at": "2026-12-22T10:30:00-06:00", "title": "Cita dental"},
        {"source_type": "message", "source_id": "b", "kind": "appointment", "status": "cancelled", "starts_at": "2026-12-22T10:30:00-06:00", "title": "Cita dental"},
    ])
    assert {i["status"] for i in items} == {"cancelled"}


def test_dashboard_flag_defaults_on(monkeypatch):
    assert ag.new_dashboard_enabled() is True
    monkeypatch.setenv(ag.DASHBOARD_FLAG, "false")
    assert ag.new_dashboard_enabled() is False


def test_done_items_persist_in_preferences():
    clean = sanitize_preferences({"doneItems": {"thread:abc": "2026-12-15T10:00:00Z", 5: "x"}})
    assert clean["doneItems"] == {"thread:abc": "2026-12-15T10:00:00Z"}


def test_never_calls_forbidden_recovery_nor_brain_flag():
    source = pathlib.Path(ag.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert "_recover_recent_unprocessed" not in names
    assert "brain_v1_enabled" not in names
    assert "classify_pending_messages_v1" not in names
