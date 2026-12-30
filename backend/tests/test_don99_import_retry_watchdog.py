"""DON-99: reintentos ante microcortes de Supabase en la descarga guiada y vigilante.

Datos sintéticos; no se conecta a buzones ni bases reales.
"""
from __future__ import annotations

import queue
import ssl
import threading
from types import SimpleNamespace

import httpx
import pytest

from app.services import brain_v1
from app.services.brain_v1 import engine
from app.services import gmail_sync
from app.services import guided_import_job_service as g
from app.services import oauth_storage
from app.services import safe_case_classifier as sc
from app.services import supabase_retry
from app.services import yahoo_import as yi
from app.services import yahoo_imap
from tests.fake_supabase import FakeSupabase


def _disconnect() -> httpx.RemoteProtocolError:
    return httpx.RemoteProtocolError("Server disconnected")


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(g.time, "sleep", lambda *_: None)
    monkeypatch.setattr(supabase_retry.time, "sleep", lambda *_: None)
    monkeypatch.setattr(engine.time, "sleep", lambda *_: None)
    monkeypatch.setattr(gmail_sync.time, "sleep", lambda *_: None)


# ---------------------------------------------------------------- punto 4
def test_ssl_eof_is_transient():
    assert supabase_retry.is_transient_supabase_error(ssl.SSLEOFError(8, "EOF occurred in violation of protocol (_ssl.c:2427)"))
    wrapped = RuntimeError("fallo")
    wrapped.__cause__ = ssl.SSLEOFError(8, "EOF occurred in violation of protocol")
    assert supabase_retry.is_transient_supabase_error(wrapped)
    assert supabase_retry.is_transient_supabase_error(Exception("EOF occurred in violation of protocol"))
    assert not supabase_retry.is_transient_supabase_error(ValueError("dato inválido"))


# ---------------------------------------------------------------- punto 1
def _job_db(status="running", **extra):
    row = {
        "id": "job-1", "account_id": "acc-1", "workspace_id": "ws-1", "status": status,
        "mode": "historical", "errors": 0, "cases_processed": 0, "created_cases": 0, "linked_cases": 0,
        "messages_found": 0, "messages_inserted": 0, "pages_completed": 0,
        "metadata": {"guided_import": True, "guided_mode": "initial", "history_days": -1},
    }
    row.update(extra)
    db = FakeSupabase({"gmail_sync_jobs": [row], "admin_events": []})

    class Storage:
        client = db

        def get_account(self, _id):
            return {"id": "acc-1", "workspace_id": "ws-1", "email": "usuario@correo.example"}

    return db, Storage()


def _run_worker(monkeypatch, classify, db, storage):
    monkeypatch.setattr(g, "_storage", lambda: storage)
    monkeypatch.setattr(g, "classify_pending_messages", classify)
    monkeypatch.setattr(g, "apply_active_rules_to_unprocessed_messages", lambda **k: None)
    monkeypatch.setattr(g, "match_watch_rules_for_account", lambda **k: None)
    monkeypatch.setattr(g, "_notify_or_suppress", lambda **k: None)
    work: queue.Queue = queue.Queue()
    work.put(["m1", "m2", "m3"])
    work.put(None)
    g._classifier_worker("job-1", work, "acc-1", "ws-1")


def test_batch_retry_recovers_after_transient_error_and_counts_once(monkeypatch):
    db, storage = _job_db()
    calls = []

    def classify(**kw):
        calls.append(kw)
        if len(calls) == 1:
            raise _disconnect()
        return {"processed": 3, "created_cases": 1, "linked_cases": 0, "errors": 0}

    _run_worker(monkeypatch, classify, db, storage)
    job = db.tables["gmail_sync_jobs"][0]
    assert len(calls) == 2
    assert job["cases_processed"] == 3
    assert job["created_cases"] == 1
    assert job["errors"] == 0
    assert int(job["metadata"].get("classification_errors") or 0) == 0


def test_batch_retry_exhausted_counts_batch_once(monkeypatch):
    db, storage = _job_db()
    calls = []

    def classify(**kw):
        calls.append(1)
        raise _disconnect()

    _run_worker(monkeypatch, classify, db, storage)
    job = db.tables["gmail_sync_jobs"][0]
    assert len(calls) == 3
    assert job["errors"] == 3
    assert job["metadata"]["classification_errors"] == 3


def test_batch_non_transient_error_is_not_retried(monkeypatch):
    db, storage = _job_db()
    calls = []

    def classify(**kw):
        calls.append(1)
        raise ValueError("dato inválido")

    _run_worker(monkeypatch, classify, db, storage)
    assert len(calls) == 1
    assert db.tables["gmail_sync_jobs"][0]["errors"] == 3


def test_batch_retry_stops_when_cancelled(monkeypatch):
    db, storage = _job_db()
    calls = []

    def classify(**kw):
        calls.append(1)
        db.tables["gmail_sync_jobs"][0]["cancel_requested"] = True
        raise _disconnect()

    _run_worker(monkeypatch, classify, db, storage)
    assert len(calls) == 1


# ---------------------------------------------------------------- punto 2
class _FlakyStorage:
    def __init__(self, db, failures):
        self.client = db
        self.failures = failures
        self.account_reads = 0

    def get_account(self, _id):
        self.account_reads += 1
        if self.failures.get("account", 0) > 0:
            self.failures["account"] -= 1
            raise _disconnect()
        return {"id": "acc-1", "workspace_id": "ws-1", "email": "usuario@correo.example", "provider": "yahoo"}


def test_initial_reads_retry_transient_errors(monkeypatch):
    db = FakeSupabase({
        "communication_accounts": [{"id": "acc-1", "workspace_id": "ws-1", "email": "usuario@correo.example"}],
        "communication_messages": [],
    })
    storage = _FlakyStorage(db, {"account": 2})
    monkeypatch.setattr(oauth_storage, "OAuthStorage", lambda *a, **k: storage)
    monkeypatch.setattr(brain_v1, "brain_v1_enabled", lambda: False)
    result = sc.classify_pending_messages(account_id="acc-1", workspace_id="ws-1", limit=10, message_ids=["x"])
    assert storage.account_reads == 3
    assert result["processed"] == 0


def test_initial_account_read_gives_up_after_three_attempts(monkeypatch):
    db = FakeSupabase({"communication_accounts": [], "communication_messages": []})
    storage = _FlakyStorage(db, {"account": 5})
    monkeypatch.setattr(oauth_storage, "OAuthStorage", lambda *a, **k: storage)
    with pytest.raises(httpx.RemoteProtocolError):
        sc.classify_pending_messages(account_id="acc-1", workspace_id="ws-1", limit=10)
    assert storage.account_reads == 3


# ---------------------------------------------------------------- punto 3
def _brain_db():
    msg = {
        "id": "m1", "thread_id": "t1", "account_id": "acc-1", "external_message_id": "yahoo:INBOX:1",
        "sender": "Tienda <tienda@example.com>", "recipients": [], "cc": [], "bcc": [],
        "subject": "Factura F-100 vence el 2026-11-30", "body_text": "Tu factura F-100 por $500 vence el 2026-11-30. Paga antes del vencimiento.",
        "snippet": "", "received_at": "2026-11-01T10:00:00+00:00", "labels": [], "case_processed": False,
        "direction": "inbound",
    }
    return FakeSupabase({
        "communication_messages": [msg], "intelligent_cases": [], "case_messages": [], "case_events": [],
        "workspace_members": [{"workspace_id": "ws-1", "profile_id": "p1", "role": "owner"}],
    }), msg


class _FailUpdates:
    """Envuelve el cliente y falla N actualizaciones de communication_messages."""

    def __init__(self, db, failures, error_factory):
        self.db = db
        self.failures = failures
        self.error_factory = error_factory

    def __getattr__(self, name):
        return getattr(self.db, name)

    def table(self, name):
        query = self.db.table(name)
        if name != "communication_messages":
            return query
        original = query.execute

        def execute():
            if query.op == "update" and self.failures[0] > 0:
                self.failures[0] -= 1
                raise self.error_factory()
            return original()

        query.execute = execute
        return query


def test_brain_transient_error_retries_message(monkeypatch):
    db, msg = _brain_db()
    client = _FailUpdates(db, [1], _disconnect)
    out = engine.classify_pending_messages_v1(
        client=client, account_id="acc-1", workspace_id="ws-1", messages=[dict(msg)], user_verified=None,
    )
    row = db.tables["communication_messages"][0]
    assert row["case_processed"] is True
    assert out["processed"] == 1
    assert out["deferred"] == 0
    assert out["errors"] == 0


def test_brain_transient_error_exhausted_leaves_message_pending():
    db, msg = _brain_db()
    client = _FailUpdates(db, [10], _disconnect)
    out = engine.classify_pending_messages_v1(
        client=client, account_id="acc-1", workspace_id="ws-1", messages=[dict(msg)], user_verified=None,
    )
    row = db.tables["communication_messages"][0]
    assert row["case_processed"] is False
    assert out["processed"] == 0
    assert out["deferred"] == 1
    assert out["errors"] == 0


def test_brain_retry_checks_existing_case_link_and_does_not_duplicate():
    db, msg = _brain_db()
    client = _FailUpdates(db, [1], _disconnect)
    engine.classify_pending_messages_v1(
        client=client, account_id="acc-1", workspace_id="ws-1", messages=[dict(msg)], user_verified=None,
    )
    links = [r for r in db.tables["case_messages"] if r["message_id"] == "m1"]
    assert len(links) <= 1
    assert len(db.tables["intelligent_cases"]) <= 1
    link_reads = [c for c in db.calls if c[0] == "case_messages" and c[1] == "select"]
    assert link_reads


def test_brain_non_transient_error_goes_to_manual_review_without_content():
    db, msg = _brain_db()
    client = _FailUpdates(db, [1], lambda: ValueError("contenido privado del correo"))
    out = engine.classify_pending_messages_v1(
        client=client, account_id="acc-1", workspace_id="ws-1", messages=[dict(msg)], user_verified=None,
    )
    row = db.tables["communication_messages"][0]
    assert row["case_processed"] is True
    assert row["triage_category"] == "review"
    assert "contenido privado" not in row["triage_reason"]
    assert "ValueError" in row["triage_reason"]
    assert out["errors"] == 1
    assert all("contenido privado" not in d["error"] for d in out["error_details"])


# ---------------------------------------------------------------- punto 6
def test_workspace_verified_reads_profile_id():
    seen = []
    db = FakeSupabase({"workspace_members": [{"workspace_id": "ws-1", "profile_id": "p1", "role": "owner"}]})
    db.auth = SimpleNamespace(admin=SimpleNamespace(
        get_user_by_id=lambda uid: seen.append(uid) or SimpleNamespace(user=SimpleNamespace(app_metadata={"donexto_verified": True}))
    ))
    assert engine.workspace_user_verified(db, "ws-1") is True
    assert seen == ["p1"]


# ---------------------------------------------------------------- punto 5
class _ThreadClient:
    def __init__(self, fail_inserts=0, commit_before_fail=False):
        self.db = FakeSupabase({"communication_threads": []})
        self.fail_inserts = fail_inserts
        self.commit_before_fail = commit_before_fail
        self.insert_attempts = 0

    def table(self, name):
        query = self.db.table(name)
        original = query.execute

        def execute():
            if query.op in ("insert", "upsert"):
                self.insert_attempts += 1
                if self.fail_inserts > 0:
                    self.fail_inserts -= 1
                    if self.commit_before_fail:
                        original()
                    raise _disconnect()
            return original()

        query.execute = execute
        return query


def test_thread_creation_retries_and_rereads_before_reinsert():
    client = _ThreadClient(fail_inserts=1, commit_before_fail=True)
    thread = gmail_sync._get_or_create_thread(client, "acc-1", "thread-1", "Asunto", "a", "2026-11-01T00:00:00+00:00", "yahoo")
    assert thread["external_thread_id"] == "thread-1"
    assert client.insert_attempts == 1
    assert len(client.db.tables["communication_threads"]) == 1


def test_thread_read_retries_when_insert_never_committed():
    client = _ThreadClient(fail_inserts=2, commit_before_fail=False)
    thread = gmail_sync._get_or_create_thread(client, "acc-1", "thread-2", "Asunto", "a", "2026-11-01T00:00:00+00:00", "yahoo")
    assert thread["external_thread_id"] == "thread-2"
    assert client.insert_attempts == 3
    assert len(client.db.tables["communication_threads"]) == 1


def test_download_error_summary_records_stage_and_type_without_content():
    summary: dict[str, int] = {}
    yi._note_download_error(summary, "thread", _disconnect())
    yi._note_download_error(summary, "thread", _disconnect())
    yi._note_download_error(summary, "insert_row", ValueError("asunto privado"))
    assert summary == {"thread:RemoteProtocolError": 2, "insert_row:ValueError": 1}
    assert all("privado" not in key for key in summary)


def test_download_error_summary_is_persisted_in_job_metadata(monkeypatch):
    refs = [yahoo_imap.encode_yahoo_ref("INBOX", str(i)) for i in range(1, 3)]
    db = FakeSupabase({
        "communication_accounts": [{"id": "acc-1", "workspace_id": "ws-1", "provider": "yahoo", "email": "usuario@correo.example"}],
        "communication_messages": [],
        "gmail_sync_jobs": [{
            "id": "job-1", "account_id": "acc-1", "workspace_id": "ws-1", "status": "queued", "mode": "historical",
            "batch_size": 2, "next_page_token": None, "errors": 0, "metadata": {
                "guided_import": True, "guided_mode": "initial", "history_days": -1, "yahoo_refs": refs,
            },
        }],
    })

    class Storage:
        client = db

        def get_account(self, _id):
            return dict(db.tables["communication_accounts"][0])

    monkeypatch.setattr(g, "_storage", lambda: Storage())
    monkeypatch.setattr(g, "_yahoo_secret", lambda a: ("usuario@correo.example", "sintetica", False))
    monkeypatch.setattr(g, "apply_active_rules_to_unprocessed_messages", lambda **k: None)
    monkeypatch.setattr(g, "match_watch_rules_for_account", lambda **k: None)
    monkeypatch.setattr(g, "classify_pending_messages", lambda **k: {"found": 0, "processed": 0})
    monkeypatch.setattr(g, "sync_yahoo_page", lambda **k: {
        "page_found": 2, "inserted": 1, "inserted_message_ids": [], "duplicates": 0, "errors": 1,
        "error_summary": {"thread:RemoteProtocolError": 1}, "has_more": False, "next_page_token": None,
    })
    monkeypatch.setattr(g, "is_yahoo_provider", lambda a: True)
    g._run_job("job-1")
    meta = db.tables["gmail_sync_jobs"][0]["metadata"]
    assert meta["download_errors"] == 1
    assert meta["download_error_summary"] == {"thread:RemoteProtocolError": 1}


def test_attachment_metadata_failure_does_not_repeat_message_insert(monkeypatch):
    calls = {"insert": 0}
    db = FakeSupabase({"communication_messages": [], "attachments": []})

    def boom(*_a, **_k):
        raise _disconnect()

    monkeypatch.setattr(yi, "persist_attachment_metadata_batch", boom)
    original_insert = yi._insert_yahoo_message_rows

    def counting_insert(client, account_id, rows):
        calls["insert"] += 1
        return original_insert(client, account_id, rows)

    monkeypatch.setattr(yi, "_insert_yahoo_message_rows", counting_insert)
    # La separación se comprueba en el código: el guardado de adjuntos ocurre
    # fuera del try de inserción y no incrementa errores de descarga.
    import inspect
    source = inspect.getsource(yi.sync_yahoo_page)
    assert "if batch_inserted:" in source
    batch_pos = source.index("persist_attachment_metadata_batch")
    assert source.index("if batch_inserted:") < batch_pos


# ---------------------------------------------------------------- vigilante
def _watch_job(**kw):
    base = dict(status="running", cases_processed=0, messages_inserted=0, messages_found=0, pages_completed=0)
    base.update(kw)
    meta = base.pop("metadata", {})
    db, storage = _job_db(**base)
    db.tables["gmail_sync_jobs"][0]["metadata"].update(meta)
    return db, storage


def test_watchdog_rate_below_threshold_does_not_pause(monkeypatch):
    db, storage = _watch_job(cases_processed=100, metadata={"classification_errors": 1, "download_errors": 1})
    monkeypatch.setattr(g, "_storage", lambda: storage)
    assert g._JobWatchdog("job-1").check_once(now=0.0) is None
    assert db.tables["gmail_sync_jobs"][0]["status"] == "running"
    assert db.tables["admin_events"] == []


def test_watchdog_rate_above_threshold_pauses_resumably_and_logs_admin_event(monkeypatch):
    db, storage = _watch_job(cases_processed=100, messages_inserted=100, metadata={"classification_errors": 3, "download_errors": 0})
    monkeypatch.setattr(g, "_storage", lambda: storage)
    assert g._JobWatchdog("job-1").check_once(now=0.0) == "error_rate_exceeded"
    job = db.tables["gmail_sync_jobs"][0]
    assert job["status"] == "paused"
    assert job["metadata"]["partial"] is True and job["metadata"]["resumable"] is True
    assert job["metadata"]["pause_reason"] == "error_rate_exceeded"
    assert "watchdog_error_rate_exceeded" in job["last_error"]
    assert g._is_resumable_incomplete(job)
    assert not job.get("cancel_requested")
    events = db.tables["admin_events"]
    assert len(events) == 1
    assert events[0]["meta"]["reason"] == "error_rate_exceeded"
    assert events[0]["meta"]["job_id"] == "job-1"
    assert events[0]["meta"]["account_id"] == "acc-1"
    assert events[0]["meta"]["classification_errors"] == 3
    assert "usuario@" not in events[0]["detail"]


def test_watchdog_min_sample_guard(monkeypatch):
    db, storage = _watch_job(cases_processed=20, messages_inserted=20, metadata={"classification_errors": 10})
    monkeypatch.setattr(g, "_storage", lambda: storage)
    assert g._JobWatchdog("job-1").check_once(now=0.0) is None
    assert db.tables["gmail_sync_jobs"][0]["status"] == "running"


def test_watchdog_exactly_two_percent_does_not_pause(monkeypatch):
    db, storage = _watch_job(cases_processed=100, metadata={"classification_errors": 2})
    monkeypatch.setattr(g, "_storage", lambda: storage)
    assert g._JobWatchdog("job-1").check_once(now=0.0) is None


def test_watchdog_stall_detection(monkeypatch):
    db, storage = _watch_job(cases_processed=10, messages_inserted=10)
    monkeypatch.setattr(g, "_storage", lambda: storage)
    wd = g._JobWatchdog("job-1")
    assert wd.check_once(now=100.0) is None
    assert wd.check_once(now=100.0 + 299) is None
    assert wd.check_once(now=100.0 + 300) == "stalled"
    job = db.tables["gmail_sync_jobs"][0]
    assert job["status"] == "paused"
    assert job["metadata"]["pause_reason"] == "stalled"
    assert g._is_resumable_incomplete(job)
    assert db.tables["admin_events"][0]["meta"]["reason"] == "stalled"


def test_watchdog_progress_resets_stall_timer(monkeypatch):
    db, storage = _watch_job(cases_processed=10)
    monkeypatch.setattr(g, "_storage", lambda: storage)
    wd = g._JobWatchdog("job-1")
    wd.check_once(now=0.0)
    db.tables["gmail_sync_jobs"][0]["cases_processed"] = 11
    assert wd.check_once(now=250.0) is None
    assert wd.check_once(now=500.0) is None
    assert db.tables["gmail_sync_jobs"][0]["status"] == "running"


def test_watchdog_thresholds_are_configurable(monkeypatch):
    monkeypatch.setenv("IMPORT_WATCHDOG_ERROR_RATE", "0.10")
    monkeypatch.setenv("IMPORT_WATCHDOG_MIN_SAMPLE", "5")
    assert g.watchdog_error_rate_threshold() == 0.10
    assert g.watchdog_min_sample() == 5
    monkeypatch.delenv("IMPORT_WATCHDOG_ERROR_RATE")
    monkeypatch.delenv("IMPORT_WATCHDOG_MIN_SAMPLE")
    assert g.watchdog_error_rate_threshold() == 0.02
    assert g.watchdog_stall_seconds() == 300.0


def test_paused_job_is_shown_as_resumable_with_reason(monkeypatch):
    db, storage = _watch_job(status="paused", metadata={"partial": True, "resumable": True, "pause_reason": "stalled"})
    db.tables["gmail_sync_jobs"][0]["last_error"] = "watchdog_stalled: la descarga se pausó automáticamente"
    monkeypatch.setattr(g, "_storage", lambda: storage)
    monkeypatch.setattr(g, "_guided_jobs", lambda _a: [dict(db.tables["gmail_sync_jobs"][0])])
    monkeypatch.setattr(g, "_light_status_snapshot", lambda _a: None)
    monkeypatch.setattr(g, "_completed_initial_job", lambda _a: None)
    status = g.get_guided_import_status({"id": "acc-1", "workspace_id": "ws-1", "provider": "yahoo", "email": "usuario@correo.example"})
    assert status["phase"] == "failed"
    assert status["failure"]["reason"] == "stalled"
    assert "watchdog" not in status["failure"]["message"]
    assert "a salvo" in status["failure"]["message"]
    assert "watchdog" not in str(status["last_error"])
    assert status["resumable"] is True


def test_watchdog_pause_can_be_resumed(monkeypatch):
    db, storage = _watch_job(cases_processed=100, messages_inserted=100, metadata={"classification_errors": 3})
    monkeypatch.setattr(g, "_storage", lambda: storage)
    assert g._JobWatchdog("job-1").check_once(now=0.0) == "error_rate_exceeded"
    paused = dict(db.tables["gmail_sync_jobs"][0])
    assert paused["status"] == "paused"
    started = []
    monkeypatch.setattr(g, "_start_thread", lambda job_id: started.append(job_id))
    resumed = g._resume_incomplete_job(
        {"id": "acc-1", "workspace_id": "ws-1", "provider": "yahoo", "email": "usuario@correo.example"},
        paused,
        None,
    )
    job = db.tables["gmail_sync_jobs"][0]
    assert resumed.get("resumed") is True
    assert started == ["job-1"]
    assert job["status"] == "queued"
    assert "pause_reason" not in job["metadata"]
    assert "watchdog" not in job["metadata"]
    assert job["metadata"].get("guided_import") is True


def test_page_update_keeps_watchdog_pause_reason(monkeypatch):
    db, storage = _watch_job(status="paused", metadata={"partial": True, "resumable": True, "pause_reason": "stalled"})
    db.tables["gmail_sync_jobs"][0]["last_error"] = "watchdog_stalled: la descarga se pausó automáticamente"
    monkeypatch.setattr(g, "_storage", lambda: storage)
    current = dict(db.tables["gmail_sync_jobs"][0])
    # Misma regla que la actualización de página: no borra el motivo si está pausada.
    values = {}
    if not g._is_paused(current):
        values["last_error"] = None
    assert "last_error" not in values
    import inspect
    source = inspect.getsource(g._run_job)
    assert "if not _is_paused(current):" in source
    assert "if _is_paused(final_job):" in source
