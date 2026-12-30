"""Contrato de estados: todos los valores válidos y el respaldo tolerante."""
from __future__ import annotations

import copy
import logging
import os
import re
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_SECRET_KEY", "test-secret-key-not-real")
os.environ.setdefault("OAUTH_ENCRYPTION_KEY", "test-oauth-encryption-key-32chars!!")

from app.api import agenda, cases, guided_import, messages, reclassification, sync_jobs
from app.schemas import status_values as sv
from app.services import (
    case_repository,
    message_repository,
    message_triage_repository,
)

ACCOUNT = "00000000-0000-0000-0000-000000000001"
CASE = "00000000-0000-0000-0000-000000000002"
MESSAGE = "00000000-0000-0000-0000-000000000003"
NOW = "2026-12-30T12:00:00+00:00"
OPEN = ["new", "analyzing", "in_progress", "delegated", "waiting_internal",
        "waiting_external", "scheduled", "needs_review"]
CLOSED = ["resolved", "closed", "archived", "no_action"]


def case_row(status="new", **extra):
    return {
        "id": CASE, "workspace_id": ACCOUNT, "account_id": ACCOUNT, "title": "Cita de prueba",
        "case_type": "meeting", "status": status, "priority": "normal", "risk_score": 10,
        "confidence": 0.9, "waiting_on": "internal", "opened_at": NOW, "last_activity_at": NOW,
        "created_at": NOW, "updated_at": NOW, "source_count": 1, "reminder_count": 0,
        "metadata": {}, "event_at": "2027-01-02T15:00:00+00:00", **extra,
    }


class Query:
    def __init__(self, db, table):
        self.db, self.table = db, table
        self.filters = []
        self.patch = None
        self.cap = None

    def select(self, *_a, **_k):
        return self

    def eq(self, key, value):
        self.filters.append(lambda r: r.get(key) == value)
        return self

    def in_(self, key, values):
        vals = list(values)
        self.filters.append(lambda r: r.get(key) in vals)
        return self

    def is_(self, key, _value):
        self.filters.append(lambda r: r.get(key) is None)
        return self

    def ilike(self, key, pattern):
        text = pattern.strip("%").lower()
        self.filters.append(lambda r: text in str(r.get(key) or "").lower())
        return self

    def lt(self, key, value):
        self.filters.append(lambda r: r.get(key) is not None and str(r[key]) < str(value))
        return self

    def gte(self, key, value):
        self.filters.append(lambda r: r.get(key) is not None and str(r[key]) >= str(value))
        return self

    def or_(self, expr):
        match = re.fullmatch(r"status\.is\.null,status\.not\.in\.\(([^)]*)\)", expr)
        assert match, expr
        excluded = match.group(1).split(",")
        self.filters.append(lambda r: r.get("status") not in excluded)
        return self

    def order(self, *_a, **_k):
        return self

    def limit(self, n):
        self.cap = n
        return self

    def range(self, *_a):
        return self

    def update(self, patch):
        self.patch = dict(patch)
        self.db.writes.append((self.table, dict(patch)))
        return self

    def execute(self):
        rows = [r for r in self.db.tables.setdefault(self.table, []) if all(f(r) for f in self.filters)]
        if self.patch is not None:
            for r in rows:
                r.update(self.patch)
        if self.cap is not None:
            rows = rows[:self.cap]
        return SimpleNamespace(data=copy.deepcopy(rows), count=len(rows))


class DB:
    def __init__(self, status="new", **extra):
        self.writes = []
        self.tables = {
            "intelligent_cases": [case_row(status, **extra)],
            "case_messages": [{"case_id": CASE, "message_id": MESSAGE, "relation_type": "evidence",
                               "is_primary": True, "linked_at": NOW}],
            "communication_messages": [{
                "id": MESSAGE, "account_id": ACCOUNT, "subject": "Cita de prueba", "sender": "a@example.test",
                "received_at": NOW, "normalized_subject": "cita", "direction": "inbound",
                "triage_category": "action_required", "case_processed": False,
            }],
        }

    def table(self, name):
        return Query(self, name)

    def rpc(self, name, params):
        assert name == "hms_mail_threads"
        rows = self.tables["communication_messages"]
        selected = [
            {**r, "latest_message_id": r["id"], "total_count": len(rows)}
            for r in rows
            if params["p_triage_category"] in (None, r.get("triage_category"))
        ]
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=copy.deepcopy(selected), count=len(selected)))


@pytest.fixture
def setup(monkeypatch):
    monkeypatch.setenv("BRAIN_V1_LLM_FALLBACK", "false")

    def install(status="new", **extra):
        db = DB(status, **extra)
        storage = SimpleNamespace(client=db)
        account = {"id": ACCOUNT, "workspace_id": ACCOUNT}
        context = (storage, account)
        monkeypatch.setattr(case_repository, "_context", lambda: context)
        monkeypatch.setattr(message_triage_repository, "require_google_account", lambda: (None, account))
        monkeypatch.setattr(message_triage_repository, "OAuthStorage", lambda: storage)
        monkeypatch.setattr(
            message_repository, "_context",
            lambda: (storage, SimpleNamespace(user=SimpleNamespace(id=ACCOUNT)), account),
        )
        monkeypatch.setattr(message_repository, "_favorite_map", lambda **_k: {})
        from app.services import body_storage
        monkeypatch.setattr(body_storage, "offload_enabled", lambda: False)
        monkeypatch.setattr(body_storage, "hydrate_bodies", lambda *_a, **_k: None)
        app = FastAPI()
        for module in (cases, messages, sync_jobs, guided_import, reclassification, agenda):
            app.include_router(module.router)
        return db, TestClient(app)

    return install


@pytest.mark.parametrize("status", OPEN + CLOSED)
def test_every_case_status_through_endpoints(setup, monkeypatch, caplog, status):
    db, client = setup(status)
    before = copy.deepcopy(db.tables)

    listing = client.get("/cases", params={"limit": 200})
    assert listing.status_code == 200, listing.text
    item = listing.json()["cases"][0]
    assert item["status"] == status
    assert item["event_at"].startswith("2027-01-02T15:00:00")

    filtered = client.get("/cases", params={"status": status})
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 1

    is_open = status in OPEN
    assert client.get("/cases", params={"status": "open"}).json()["total"] == int(is_open)
    assert client.get("/cases", params={"status": "done"}).json()["total"] == int(not is_open)
    other = "closed" if status != "closed" else "new"
    assert client.get("/cases", params={"status": other}).json()["cases"] == []

    detail = client.get(f"/cases/{CASE}")
    assert detail.status_code == 200, detail.text
    assert detail.json()["status"] == status

    dash = client.get("/cases/dashboard")
    assert dash.status_code == 200, dash.text
    metrics = dash.json()["metrics"]
    assert metrics["total_open"] == int(is_open)
    assert [c["status"] for c in dash.json()["attention"]] == ([status] if is_open else [])
    for key in ("scheduled", "needs_review", "no_action", "unknown"):
        assert metrics[key] == int(status == key)

    related = client.get(f"/messages/stored/{MESSAGE}/conversation")
    assert related.status_code == 200, related.text
    assert related.json()["messages"][0]["related_cases"][0]["status"] == status
    assert {k: v for k, v in db.tables.items() if v} == before
    assert db.writes == []

    monkeypatch.setattr(cases, "require_data_mutations_enabled", lambda *_a: None)
    monkeypatch.setattr(case_repository, "create_case_event", lambda **_k: None)
    patched = client.patch(f"/cases/{CASE}", json={"status": status})
    assert patched.status_code == 200, patched.text
    assert patched.json()["status"] == status

    from app.services import case_user_actions
    monkeypatch.setattr(cases, "apply_user_action", lambda **_k: None)
    action = client.post(f"/cases/{CASE}/user-action", json={"action": "unsnooze"})
    assert action.status_code == 200, action.text
    assert action.json()["status"] == status
    assert case_user_actions.build_user_action_patch(
        "done", case_row(status), now=__import__("datetime").datetime(2026, 12, 30)
    )["status"] == "resolved"
    assert "unknown response value" not in caplog.text


@pytest.mark.parametrize("unknown", ["future_state", "", None, 42, ["x"]])
def test_unknown_case_status_falls_back_without_changing_data(setup, caplog, unknown):
    db, client = setup(unknown)
    before = copy.deepcopy(db.tables)
    with caplog.at_level(logging.WARNING):
        listing = client.get("/cases")
        detail = client.get(f"/cases/{CASE}")
        dash = client.get("/cases/dashboard")
        related = client.get(f"/messages/stored/{MESSAGE}")
    for response in (listing, detail, dash, related):
        assert response.status_code == 200, response.text
    assert listing.json()["cases"][0]["status"] == "unknown"
    assert detail.json()["status"] == "unknown"
    assert dash.json()["attention"][0]["status"] == "unknown"
    assert dash.json()["metrics"]["unknown"] == 1
    assert dash.json()["metrics"]["total_open"] == 1
    assert related.json()["related_cases"][0]["status"] == "unknown"
    assert "unknown response value field=case.status" in caplog.text
    assert "future_state" not in caplog.text
    filtered = client.get("/cases", params={"status": "unknown"})
    assert filtered.json()["total"] == 1
    assert {k: v for k, v in db.tables.items() if v} == before
    assert db.writes == []


def test_unknown_priority_waiting_and_event_date(setup, monkeypatch):
    db, client = setup("scheduled", priority="future", waiting_on=None, event_at="not-a-date")
    response = client.get("/cases")
    assert response.status_code == 200, response.text
    item = response.json()["cases"][0]
    assert (item["priority"], item["waiting_on"], item["event_at"]) == ("unknown", "unknown", None)
    monkeypatch.setattr(cases, "require_data_mutations_enabled", lambda *_a: None)
    # El respaldo es solo de lectura: el cliente no puede escribirlo en la base.
    assert client.patch(f"/cases/{CASE}", json={"status": "unknown"}).status_code == 422
    assert db.writes == []


@pytest.mark.parametrize("previous", ["scheduled", "needs_review"])
def test_reopen_restores_brain_status(previous):
    from datetime import datetime, timezone
    from app.services.case_user_actions import build_user_action_patch

    now = datetime(2026, 12, 30, tzinfo=timezone.utc)
    done = build_user_action_patch("done", case_row(previous), now=now)
    reopened = build_user_action_patch("reopen", {**case_row(previous), **done}, now=now)
    assert reopened["status"] == previous


def test_schema_matches_database_contract():
    root = Path(__file__).resolve().parents[2]
    migration = (root / "supabase/migrations/20261012_005_brain_v1_states_dates.sql").read_text()
    add = migration.split("\nbegin;", 1)[1].split("add constraint", 1)[1]
    first = add.split(";", 1)[0]
    assert set(re.findall(r"'([a-z_]+)'", first)) == sv.CASE_STATUSES


@pytest.mark.parametrize("status", sorted(sv.JOB_STATUSES) + ["future_job_state"])
def test_job_endpoints(setup, monkeypatch, caplog, status):
    _, client = setup()
    job = {"id": "job-1", "status": status, "mode": "historical"}
    original = copy.deepcopy(job)
    monkeypatch.setattr(sync_jobs, "list_sync_jobs", lambda **_k: [job])
    monkeypatch.setattr(sync_jobs, "get_active_sync_job", lambda: job)
    monkeypatch.setattr(sync_jobs, "get_sync_job", lambda *_a: job)
    monkeypatch.setattr(guided_import, "_mailbox_account", lambda: {"id": ACCOUNT}, raising=False)
    monkeypatch.setattr(guided_import, "get_guided_import_status", lambda *_a: {
        "status": "ok", "job_status": status, "active": job, "latest": job, "phase": "ready"})
    expected = status if status in sv.JOB_STATUSES else "unknown"
    with caplog.at_level(logging.WARNING):
        listing = client.get("/gmail/sync-jobs")
        active = client.get("/gmail/sync-jobs/active")
        detail = client.get("/gmail/sync-jobs/job-1")
        imported = client.get(guided_import.router.prefix + "/status")
    for r in (listing, active, detail, imported):
        assert r.status_code == 200, r.text
    assert listing.json()["jobs"][0]["status"] == expected
    assert active.json()["job"]["status"] == expected
    assert detail.json()["job"]["status"] == expected
    assert imported.json()["job_status"] == expected
    assert imported.json()["active"]["status"] == expected
    assert job == original
    assert ("unknown response value" in caplog.text) == (expected == "unknown")


@pytest.mark.parametrize("category", sorted(sv.TRIAGE_CATEGORIES) + ["future_category"])
def test_message_categories(setup, caplog, category):
    db, client = setup()
    db.tables["communication_messages"][0]["triage_category"] = category
    expected = category if category in sv.TRIAGE_CATEGORIES else "unknown"
    with caplog.at_level(logging.WARNING):
        summary = client.get("/messages/triage-summary")
        threads = client.get("/messages/threads", params={} if expected == "unknown" else {"triage_category": category})
        stored = client.get("/messages/stored")
        one = client.get(f"/messages/stored/{MESSAGE}")
    for r in (summary, threads, stored, one):
        assert r.status_code == 200, r.text
    counts = {c["key"]: c["count"] for c in summary.json()["categories"]}
    assert counts[expected] == 1
    assert threads.json()["conversations"][0]["triage_category"] == expected
    assert stored.json()["conversations"][0]["triage_category"] == expected
    assert one.json()["triage_category"] == expected
    assert db.tables["communication_messages"][0]["triage_category"] == category
    assert db.writes == []
    assert ("unknown response value" in caplog.text) == (expected == "unknown")


@pytest.mark.parametrize("direction", sorted(sv.MESSAGE_DIRECTIONS) + ["future_direction"])
def test_message_directions(setup, direction):
    db, client = setup()
    db.tables["communication_messages"][0]["direction"] = direction
    response = client.get(f"/messages/stored/{MESSAGE}")
    assert response.status_code == 200, response.text
    assert response.json()["direction"] == (direction if direction in sv.MESSAGE_DIRECTIONS else "unknown")


@pytest.mark.parametrize("value", ["active", "changed", "cancelled", "future_agenda"])
def test_agenda_and_reclassification(setup, monkeypatch, value):
    db, client = setup()
    monkeypatch.setattr(agenda, "require_google_account", lambda: (None, {"id": ACCOUNT}))
    monkeypatch.setattr(agenda, "OAuthStorage", lambda: SimpleNamespace(client=db))
    monkeypatch.setattr(agenda.agenda_extraction, "build_agenda", lambda *_a, **_k: {
        "status": "ok", "items": [{"status": value, "title": "Cita"}]})
    response = client.get("/agenda")
    assert response.status_code == 200, response.text
    assert response.json()["items"][0]["status"] == (value if value in sv.AGENDA_STATUSES else "unknown")

    monkeypatch.setattr(reclassification, "_execute_with_hms_context", lambda _r, fn: fn())
    for status in sorted(sv.RECLASSIFICATION_STATUSES) + ["future_run"]:
        monkeypatch.setattr(reclassification, "get_reclassification_status",
                            lambda status=status: {"status": "ok", "run": {"status": status}})
        result = client.get("/reclassification/status")
        assert result.status_code == 200, result.text
        assert result.json()["run"]["status"] == (status if status in sv.RECLASSIFICATION_STATUSES else "unknown")


def _openai_error(kind):
    import openai

    request = httpx.Request("POST", "https://api.openai.test/v1")
    if kind == "generic":
        return openai.APIError("temporary", request, body=None)
    if kind == "connection":
        return openai.APIConnectionError(request=request)
    if kind == "timeout":
        return openai.APITimeoutError(request=request)
    code = {"rate": 429, "server": 500, "unavailable": 503, "bad": 400, "auth": 401}[kind]
    cls = {429: openai.RateLimitError, 500: openai.InternalServerError, 503: openai.InternalServerError,
           400: openai.BadRequestError, 401: openai.AuthenticationError}[code]
    return cls("error", response=httpx.Response(code, request=request), body=None)


@pytest.mark.parametrize("kind", ["generic", "connection", "timeout", "rate", "server", "unavailable",
                                  "supabase", "bad", "auth", "permanent_db"])
def test_transient_errors_leave_message_pending(monkeypatch, kind):
    from postgrest.exceptions import APIError as PostgrestError
    from app.services.brain_v1 import engine

    monkeypatch.setattr(engine.time, "sleep", lambda *_a: None)
    db = DB()
    if kind in ("supabase", "permanent_db"):
        error = PostgrestError({"message": "error", "code": "503" if kind == "supabase" else "23505",
                                "details": None, "hint": None})
    else:
        error = _openai_error(kind)

    def fail(*_a, **_k):
        raise error

    monkeypatch.setattr(engine, "analyze", fail)
    result = engine.classify_pending_messages_v1(
        client=db, account_id=ACCOUNT, workspace_id=ACCOUNT,
        messages=[copy.deepcopy(db.tables["communication_messages"][0])], user_verified=True,
    )
    row = db.tables["communication_messages"][0]
    if kind in ("bad", "auth", "permanent_db"):
        assert row["case_processed"] is True
        assert row["triage_category"] == "review"
    else:
        assert row["case_processed"] is False
        assert result["deferred"] == 1
        assert db.writes == []
    assert UUID(row["id"])
