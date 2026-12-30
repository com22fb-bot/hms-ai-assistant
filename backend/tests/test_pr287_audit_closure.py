"""Cierre de auditoría DON-102: privacidad, registros, reintentos, upserts y varios dispositivos."""
from __future__ import annotations

import ast
import json
import logging
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException

from app.services import (
    case_engine,
    case_repository,
    gmail_sync_job_service,
    guided_import_job_service as g,
    preferences_service,
    safe_case_classifier as scc,
    yahoo_import,
)
from app.services.import_upsert import MESSAGE_CONFLICT, THREAD_CONFLICT, insert_ignore_conflicts
from tests.fake_supabase import FakeSupabase

APP = Path(__file__).resolve().parents[1] / "app"


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    import time
    monkeypatch.setattr(time, "sleep", lambda *_: None)


@pytest.mark.parametrize("previous", [None, "retry_pending"])
def test_classifier_stores_only_error_class_and_location(monkeypatch, caplog, previous):
    from tests import test_paquete_c_integridad_motor as c

    monkeypatch.setenv("BRAIN_V1", "0")
    msg = dict(c._sample_mailbox()[0])
    if previous:
        msg["triage_category"] = previous
    db = c._IntegrityFakeDB(messages=[msg])
    c._install_storage(monkeypatch, db)
    secret = "privado@correo.example contenido confidencial"

    def boom(*_a, **_k):
        raise AttributeError(secret)

    monkeypatch.setattr(case_engine, "process_message", boom)
    with caplog.at_level(logging.WARNING):
        out = scc.classify_pending_messages(account_id="acc-1", workspace_id="ws-1")
    row = db.tables["communication_messages"][0]
    assert out["errors"] == 1
    assert "AttributeError en clasificación" in row["triage_reason"]
    assert "privado@" not in row["triage_reason"]
    assert secret not in json.dumps(out, default=str)
    assert secret not in caplog.text
    assert row["case_processed"] is bool(previous)


def test_yahoo_read_failures_are_logged_without_content(caplog):
    class Client:
        def table(self, _name):
            raise ValueError("contenido privado")

    with caplog.at_level(logging.WARNING):
        assert yahoo_import._batch_existing_threads(Client(), "acc-1", ["t1"]) == {}
    assert "yahoo_threads_read failed err=ValueError" in caplog.text
    assert "contenido privado" not in caplog.text


@pytest.mark.parametrize("name", ["yahoo_import.py", "guided_import_job_service.py"])
def test_no_generic_silent_exception_handlers(name):
    tree = ast.parse((APP / "services" / name).read_text())
    silent = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler) and isinstance(node.type, ast.Name) and node.type.id == "Exception":
            if all(isinstance(x, (ast.Pass, ast.Return, ast.Continue, ast.Break, ast.Assign)) for x in node.body):
                silent.append(node.lineno)
    assert silent == []


class FlakyDB:
    """Falla las primeras escrituras/lecturas indicadas y luego delega."""
    def __init__(self, db, failures=1, tables=None, error=None, commit_before_fail=False):
        self.db = db
        self.failures = failures
        self.tables = tables
        self.error = error
        self.commit_before_fail = commit_before_fail
        self.failed = 0

    def table(self, name):
        query = self.db.table(name)
        original = query.execute

        def execute():
            if self.failures > 0 and (self.tables is None or name in self.tables):
                self.failures -= 1
                self.failed += 1
                if self.commit_before_fail:
                    original()
                raise self.error or httpx.RemoteProtocolError("Server disconnected")
            return original()

        query.execute = execute
        return query


def test_sync_job_detail_retries_transient_cut(monkeypatch):
    from app.api import sync_jobs

    db = FakeSupabase({"gmail_sync_jobs": [{"id": "job-1", "workspace_id": "ws-1", "status": "paused"}]})
    flaky = FlakyDB(db, failures=2)
    monkeypatch.setattr(gmail_sync_job_service, "_storage", lambda: SimpleNamespace(client=flaky))
    monkeypatch.setattr(
        gmail_sync_job_service, "get_request_context_or_none",
        lambda: SimpleNamespace(workspace_id="ws-1"),
    )
    assert sync_jobs.job_detail("job-1")["job"]["id"] == "job-1"
    assert flaky.failed == 2
    with pytest.raises(HTTPException) as exc:
        sync_jobs.job_detail("missing")
    assert exc.value.status_code == 404


class Chain:
    def __init__(self, state, table):
        self.state, self.table = state, table

    def __getattr__(self, _name):
        return lambda *a, **k: self

    def execute(self):
        st = self.state
        if self.table == "case_notifications" and st["failures"]:
            st["failures"] -= 1
            raise httpx.ReadError("connection reset")
        return SimpleNamespace(data=[], count=0)


def test_dashboard_retries_only_failed_query(monkeypatch):
    state = {"failures": 1}
    client = SimpleNamespace(table=lambda name: Chain(state, name))
    monkeypatch.setattr(case_repository, "_context", lambda: (
        SimpleNamespace(client=client), {"id": "acc-1", "workspace_id": "ws-1"}))
    out = case_repository.dashboard()
    assert out["status"] == "ok"
    assert state["failures"] == 0

    state["failures"] = 10
    with pytest.raises(httpx.ReadError):
        case_repository.dashboard()
    assert state["failures"] == 7


def _prefs(monkeypatch, initial=None, **kwargs):
    db = FakeSupabase(initial or {
        "donexto_preferences": [],
        "donexto_alert_rules": [],
        "profiles": [{"id": "p1", "metadata": {"keep": 1}}],
    })
    flaky = FlakyDB(db, **kwargs)
    monkeypatch.setattr(preferences_service, "OAuthStorage", lambda: SimpleNamespace(client=flaky))
    monkeypatch.setattr(preferences_service, "require_request_context", lambda: SimpleNamespace(
        user=SimpleNamespace(id="p1"), workspace_id="ws-1"))
    return db, flaky


def test_preferences_save_is_idempotent_after_lost_response(monkeypatch):
    db, flaky = _prefs(monkeypatch, failures=1, tables={"donexto_preferences"}, commit_before_fail=True)
    rule = {"id": "r1", "kind": "sender", "value": "ana@example.com", "enabled": True}
    preferences_service.store_preferences({"theme": "nucleo", "alertRules": [rule, dict(rule)]})
    preferences_service.store_preferences({"theme": "nucleo", "alertRules": [rule]})
    assert len(db.tables["donexto_preferences"]) == 1
    assert len(db.tables["donexto_alert_rules"]) == 1
    assert db.tables["profiles"][0]["metadata"]["keep"] == 1
    preferences_service.store_preferences({"theme": "nucleo", "alertRules": []})
    assert db.tables["donexto_alert_rules"] == []


def test_preferences_persistent_failure_is_logged_and_friendly(monkeypatch, caplog):
    from app.api import preferences

    _prefs(monkeypatch, failures=100, tables={"donexto_preferences"},
           error=httpx.RemoteProtocolError("contenido privado"))
    with caplog.at_level(logging.WARNING), pytest.raises(HTTPException) as exc:
        preferences.write_preferences(preferences.PreferencesBody(preferences={}))
    assert exc.value.status_code == 503
    assert "RemoteProtocolError" in caplog.text
    assert "contenido privado" not in caplog.text
    assert "contenido privado" not in str(exc.value.detail)


@pytest.mark.parametrize("table,key,conflict", [
    ("communication_messages", "external_message_id", MESSAGE_CONFLICT),
    ("communication_threads", "external_thread_id", THREAD_CONFLICT),
])
def test_import_upsert_keeps_existing_rows_and_separates_accounts(table, key, conflict):
    db = FakeSupabase({table: [
        {"id": "old", "account_id": "a1", key: "x", "case_processed": True},
    ]})
    rows = [
        {"account_id": "a1", key: "x", "case_processed": False},
        {"account_id": "a2", key: "x", "case_processed": False},
    ]
    out = insert_ignore_conflicts(db, table, rows, conflict)
    assert len(out.data) == 1 and out.data[0]["account_id"] == "a2"
    assert insert_ignore_conflicts(db, table, rows, conflict).data == []
    assert len(db.tables[table]) == 2
    assert db.tables[table][0]["case_processed"] is True


def test_yahoo_single_lost_response_retry_does_not_duplicate(monkeypatch):
    db = FakeSupabase({"communication_messages": []})
    flaky = FlakyDB(db, failures=1, commit_before_fail=True)
    rows = [{"account_id": "a1", "external_message_id": "m1"},
            {"account_id": "a1", "external_message_id": "m2"}]
    out = yahoo_import._insert_yahoo_message_rows(flaky, "a1", rows)
    assert len(db.tables["communication_messages"]) == 2
    assert len(out.data) == 2


def test_two_devices_read_same_server_state_after_resume_and_cancel(monkeypatch):
    from tests import test_resume_paused_import as r

    db, started = r._env(monkeypatch, metadata=r.PAUSED_META)
    monkeypatch.setattr(g, "_light_status_snapshot", lambda _a: None)
    first = g.get_guided_import_status(dict(r.ACCOUNT))
    second = g.get_guided_import_status(dict(r.ACCOUNT))
    for field in ("phase", "job_status", "resumable", "active"):
        assert first[field] == second[field]
    assert first["job_status"] == "paused"
    assert started == []  # solo consultar nunca reanuda una pausa del vigilante

    g.start_guided_import(account=dict(r.ACCOUNT), mode="initial")
    first = g.get_guided_import_status(dict(r.ACCOUNT))
    second = g.get_guided_import_status(dict(r.ACCOUNT))
    assert first["active"] and second["active"]
    assert first["job_status"] == second["job_status"] == "queued"
    for field in ("expected", "downloaded", "classified", "created_cases"):
        assert first["progress"][field] == second["progress"][field]

    g.cancel_guided_import(dict(r.ACCOUNT))
    other = g.get_guided_import_status(dict(r.ACCOUNT))
    assert other["active"] is None
    assert other["job_status"] == "cancelled"
