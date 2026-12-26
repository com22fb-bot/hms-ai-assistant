"""Confirmación SQL por lote y reintentos de Supabase. Datos 100 % sintéticos."""
from __future__ import annotations

import os

os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_SECRET_KEY", "test-secret-key-not-real")

import threading
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest
from postgrest.exceptions import APIError

from app.services import (
    guided_import_job_service as g,
    oauth_storage,
    safe_case_classifier as sc,
)
from tests import motor_legacy_world as mw
from tests.test_paquete_h_escala_motor import jobs_env  # noqa: F401, F811


def api_error(code, message="error sintético"):
    return APIError({"code": code, "message": message, "hint": None, "details": None})


@pytest.fixture
def env(monkeypatch):
    now = datetime.now(timezone.utc)
    messages = [
        mw.msg(
            f"m-{i}", mw.A1, f"promo{i}@tienda.example",
            f"Oferta semanal {i}", "Descuento exclusivo de temporada",
            (now - timedelta(minutes=i)).isoformat(),
            labels=["CATEGORY_PROMOTIONS"],
        )
        for i in range(80)
    ]
    db = mw.world(messages)

    class Storage:
        client = db

        def get_account(self, account_id):
            return next(dict(a) for a in db.tables["communication_accounts"] if a["id"] == account_id)

    monkeypatch.setattr(oauth_storage, "OAuthStorage", lambda *a, **k: Storage())
    monkeypatch.setenv("BATCH_CLASSIFY_ENABLED", "true")
    monkeypatch.setenv("BRAIN_V1_ENABLED", "false")
    monkeypatch.delenv("BATCH_COMMIT_RPC_ENABLED", raising=False)
    monkeypatch.setattr(sc, "classify_message", lambda *a, **k: ("informational", 0, "Aviso sintético", False))
    monkeypatch.setattr(sc, "_region_summary_for_batch", lambda *a, **k: None)

    sleeps = []
    monkeypatch.setattr(sc.time, "sleep", lambda seconds: sleeps.append(seconds))
    state = SimpleNamespace(db=db, calls=[], threads=[], sleeps=sleeps, faults=[])
    original = db.rpc

    def rpc(name, params):
        state.calls.append((name, params))
        state.threads.append(threading.get_ident())
        if state.faults:
            target, error, after = state.faults[0]
            if target == name:
                state.faults.pop(0)

                def fail():
                    if after:
                        original(name, params).execute()
                    raise error

                return SimpleNamespace(execute=fail)
        return original(name, params)

    monkeypatch.setattr(db, "rpc", rpc)

    def no_workers(*_a, **_k):
        raise AssertionError("no debe crear clientes ni hilos de confirmación")

    monkeypatch.setattr(sc, "_make_worker_client", no_workers)

    def run():
        return sc.classify_pending_messages(account_id=mw.A1, workspace_id=mw.W1, limit=80)

    state.run = run
    state.names = lambda: [name for name, _ in state.calls]
    return state


def rows(env):
    return env.db.tables["communication_messages"]


def test_80_messages_commit_in_one_sequential_rpc(env, monkeypatch):
    started = []
    original_start = threading.Thread.start

    def track(thread):
        started.append(thread.name)
        return original_start(thread)

    monkeypatch.setattr(threading.Thread, "start", track)
    result = env.run()

    assert env.names() == ["conc01_commit_messages_batch"]
    assert len(env.calls[0][1]["p_items"]) == 80
    assert set(env.threads) == {threading.get_ident()}
    assert started == []
    assert result["processed"] == 80
    assert result["without_case"] == 80
    assert result["errors"] == 0
    assert all(r["case_processed"] and r["triage_category"] == "informational" for r in rows(env))
    assert all(r["processed_at"] and r["triaged_at"] for r in rows(env))


@pytest.mark.parametrize("after_commit", [False, True])
@pytest.mark.parametrize("error_type", [
    httpx.RemoteProtocolError, httpx.WriteError, httpx.ReadError, httpx.ConnectError,
])
def test_transient_batch_error_is_retried_idempotently(env, error_type, after_commit):
    env.faults.append(("conc01_commit_messages_batch", error_type("Server disconnected"), after_commit))
    result = env.run()

    assert env.names() == ["conc01_commit_messages_batch"] * 2
    assert env.calls[0][1] == env.calls[1][1]
    assert env.sleeps == [0.5]
    assert result["processed"] == 80
    assert result["errors"] == 0
    assert result["lost_claims"] == 0
    assert all(r["case_processed"] for r in rows(env))


@pytest.mark.parametrize("code", ["PGRST202", "42883"])
def test_missing_batch_rpc_falls_back_sequentially(env, code):
    env.faults.append((
        "conc01_commit_messages_batch",
        api_error(code, "function public.conc01_commit_messages_batch(jsonb) does not exist"),
        False,
    ))
    result = env.run()

    assert env.names() == ["conc01_commit_messages_batch"] + ["conc01_commit_message"] * 80
    assert set(env.threads) == {threading.get_ident()}
    assert result["processed"] == 80
    assert result["errors"] == 0


def test_disabled_flag_uses_sequential_fallback(env, monkeypatch):
    monkeypatch.setenv("BATCH_COMMIT_RPC_ENABLED", "false")
    result = env.run()
    assert env.names() == ["conc01_commit_message"] * 80
    assert result["processed"] == 80


def test_persistent_failure_stops_after_two_retries_and_releases_claims(env):
    for _ in range(3):
        env.faults.append((
            "conc01_commit_messages_batch", httpx.RemoteProtocolError("Server disconnected"), False,
        ))
    result = env.run()

    assert env.names() == ["conc01_commit_messages_batch"] * 3
    assert env.sleeps == [0.5, 1.5]
    assert result["errors"] == 80
    assert result["processed"] == 0
    assert all(
        not r["case_processed"] and r["triage_category"] == "unreviewed" and r["triage_reason"] is None
        for r in rows(env)
    )


def test_permission_error_does_not_fallback_or_retry(env):
    env.faults.append(("conc01_commit_messages_batch", api_error("42501", "permission denied"), False))
    result = env.run()
    assert env.names() == ["conc01_commit_messages_batch"]
    assert result["errors"] == 80
    assert not any(r["case_processed"] for r in rows(env))


def test_lost_claim_is_not_overwritten(env, monkeypatch):
    original = env.db.rpc

    def steal(name, params):
        if name == "conc01_commit_messages_batch":
            row = rows(env)[0]
            row["triage_reason"] = "classifying:11111111-1111-4111-8111-111111111111"
        return original(name, params)

    monkeypatch.setattr(env.db, "rpc", steal)
    result = env.run()
    assert result["processed"] == 79
    assert result["lost_claims"] == 1
    assert rows(env)[0]["case_processed"] is False
    assert rows(env)[0]["triage_reason"] == "classifying:11111111-1111-4111-8111-111111111111"


def _inject_job_fault(monkeypatch, db, operation, *, after=False, times=1):
    original_table = db.table
    state = {"remaining": times, "injected": 0}

    def table(name):
        query = original_table(name)
        if name != "gmail_sync_jobs":
            return query
        original_execute = query.execute

        def execute():
            payload = query.payload if isinstance(query.payload, dict) else {}
            heartbeat = query.op == "update" and "heartbeat_at" in payload and "pages_completed" in payload
            matches = (
                (operation == "read" and query.op == "select")
                or (operation == "update" and query.op == "update" and payload.get("status") == "running"
                    and "started_at" in payload)
                or (operation == "heartbeat" and heartbeat)
            )
            if matches and state["remaining"] > 0:
                state["remaining"] -= 1
                state["injected"] += 1
                if after:
                    original_execute()
                raise httpx.RemoteProtocolError("Server disconnected")
            return original_execute()

        query.execute = execute
        return query

    monkeypatch.setattr(db, "table", table)
    return state


@pytest.mark.parametrize("operation,after", [
    ("read", False), ("update", False), ("heartbeat", False), ("heartbeat", True),
])
def test_guided_import_retries_transient_job_errors(jobs_env, monkeypatch, operation, after):
    env = jobs_env
    env.fail = False
    sleeps = []
    monkeypatch.setattr(g.time, "sleep", lambda seconds: sleeps.append(seconds))
    fault = _inject_job_fault(monkeypatch, env.db, operation, after=after)

    g._run_job("job-1")

    job = env.db.tables["gmail_sync_jobs"][0]
    assert fault["injected"] == 1
    assert job["status"] == "completed"
    assert job.get("retry_count", 0) == 0
    assert job["pages_completed"] == 2
    assert job["messages_inserted"] == 4
    assert 1.0 in sleeps


def test_guided_import_retries_page_without_interrupting(jobs_env, monkeypatch):
    env = jobs_env
    env.fail = False
    original = g.sync_yahoo_page
    attempts = []
    sleeps = []
    monkeypatch.setattr(g.time, "sleep", lambda seconds: sleeps.append(seconds))

    def page(**kw):
        attempts.append(kw["offset"])
        if len(attempts) <= 2:
            raise httpx.RemoteProtocolError("Server disconnected")
        return original(**kw)

    monkeypatch.setattr(g, "sync_yahoo_page", page)
    g._run_job("job-1")

    job = env.db.tables["gmail_sync_jobs"][0]
    assert attempts == [0, 0, 0, 2]
    assert job["status"] == "completed"
    assert job["messages_inserted"] == 4
    assert [s for s in sleeps if s in (1.0, 3.0)] == [1.0, 3.0]


def test_guided_import_interrupts_only_after_retries_exhausted(jobs_env, monkeypatch):
    env = jobs_env
    attempts = []

    def page(**kw):
        attempts.append(kw["offset"])
        raise httpx.RemoteProtocolError("Server disconnected")

    monkeypatch.setattr(g, "sync_yahoo_page", page)
    g._run_job("job-1")
    job = env.db.tables["gmail_sync_jobs"][0]
    assert len(attempts) == 3
    assert job["status"] == "interrupted"
    assert job["last_error"] == "Server disconnected"


def test_guided_import_does_not_retry_permanent_database_error(jobs_env, monkeypatch):
    env = jobs_env
    attempts = []

    def page(**kw):
        attempts.append(1)
        raise api_error("23514", "check violation")

    monkeypatch.setattr(g, "sync_yahoo_page", page)
    g._run_job("job-1")
    assert len(attempts) == 1
    assert env.db.tables["gmail_sync_jobs"][0]["status"] == "interrupted"


def test_few_missing_messages_do_not_stop_remaining_pages(jobs_env):
    env = jobs_env
    env.fail = True
    g._run_job("job-1")
    job = env.db.tables["gmail_sync_jobs"][0]
    assert len(env.calls) == 2
    assert job["messages_inserted"] == 2
    assert job["metadata"]["download_errors"] == 2
    # Sigue siendo reanudable para recuperar únicamente los faltantes.
    assert job["metadata"]["partial"] is True
    assert job["metadata"]["resumable"] is True


def test_transient_postgrest_error_is_retried():
    from app.services.supabase_retry import retry_supabase

    calls = []

    def operation():
        calls.append(1)
        if len(calls) < 3:
            raise api_error("PGRST001", "Could not connect to the database")
        return "ok"

    assert retry_supabase(operation, delays=(0, 0)) == "ok"
    assert len(calls) == 3


@pytest.mark.parametrize("after_insert", [False, True])
def test_yahoo_bulk_insert_recovers_transient_disconnect(monkeypatch, after_insert):
    from app.services import yahoo_import as yi
    from tests.fake_supabase import FakeSupabase

    db = FakeSupabase({"communication_messages": []})
    original = db.table
    state = {"failed": False}

    class Insert:
        def __init__(self, query):
            self.query = query

        def execute(self):
            if not state["failed"]:
                state["failed"] = True
                if after_insert:
                    for row in self.query.payload:
                        db.tables["communication_messages"].append(
                            {"id": "id-" + row["external_message_id"], **row}
                        )
                raise httpx.RemoteProtocolError("Server disconnected")
            return self.query.execute()

    def table(name):
        query = original(name)
        insert = query.insert

        def wrapped(payload, **kw):
            q = insert(payload, **kw)
            if isinstance(payload, list):
                if state["failed"]:
                    class Multi:
                        def execute(self):
                            created = []
                            for row in payload:
                                created.extend(original(name).insert(row).execute().data)
                            return SimpleNamespace(data=created)
                    return Multi()
                return Insert(q)
            return q

        query.insert = wrapped
        return query

    monkeypatch.setattr(db, "table", table)
    monkeypatch.setattr(yi.time, "sleep", lambda _s: None)
    payload = [
        {"account_id": "acc-1", "external_message_id": f"yahoo:INBOX:{i}"}
        for i in range(3)
    ]
    response = yi._insert_yahoo_message_rows(db, "acc-1", payload)
    assert [r["external_message_id"] for r in response.data] == [
        r["external_message_id"] for r in payload
    ]
    assert len(db.tables["communication_messages"]) == 3
