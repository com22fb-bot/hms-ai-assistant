"""Frenado de Yahoo ([LIMIT]), cortes repetidos y pausa provider_throttled con reanudación sola.

Datos sintéticos; no se conecta a buzones ni bases reales.
"""
from __future__ import annotations

import imaplib
from types import SimpleNamespace

import pytest

from app.services import guided_import_job_service as g
from app.services import yahoo_import as yi
from app.services import yahoo_imap
from app.services.brain_v1.analyzer import analyze
from app.services.yahoo_imap import YahooImapError
from tests.fake_supabase import FakeSupabase
from tests.test_paquete_h_escala_motor import _Server


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(yi, "_imap_sleep", lambda *_: None)
    monkeypatch.setattr(g.time, "sleep", lambda *_: None)


def _env(monkeypatch):
    server = _Server()
    db = FakeSupabase({"communication_messages": [], "communication_threads": []})
    monkeypatch.setattr(yi, "_open_mailbox_client", server.open)
    monkeypatch.setattr(yi, "_prepare_imap_secret", lambda e, p, **k: (e, p))
    monkeypatch.setattr(yi, "OAuthStorage", lambda: SimpleNamespace(client=db))
    monkeypatch.setattr(yi, "_get_or_create_thread", lambda **kw: {"id": "thread-1"})
    return server, db


def _sync(session=None):
    refs = [yahoo_imap.encode_yahoo_ref("INBOX", u) for u in ("3", "2", "1")]
    return yi.sync_yahoo_page(
        account={"id": "acc-1", "workspace_id": "ws-1", "email": "usuario@yahoo.com"},
        app_password="sintetica", refs=refs, offset=0, batch_size=80, imap_session=session,
    )


def test_limit_is_throttle_and_hint_is_read():
    err = YahooImapError("NO [LIMIT] UID FETCH Rate limit hit. Try again in 30 seconds", code="imap_failed")
    assert yi.is_throttle_error(err)
    assert yi.throttle_hint_seconds(err) == 30.0
    assert not yi.is_throttle_error(YahooImapError("NO [UNAVAILABLE] temporary failure", code="imap_failed"))


def test_pace_slows_down_and_recovers_gradually():
    pace = yi.ProviderPace(40)
    err = YahooImapError("NO [LIMIT] throttled", code="imap_failed")
    d1 = pace.throttle_delay(err)
    assert pace.chunk == 20
    d2 = pace.throttle_delay(err)
    assert pace.chunk == 10
    assert d2 >= d1 * 0.8
    for _ in range(5):
        pace.success()
    assert 10 < pace.chunk <= 40


def test_transient_limit_on_message_is_retried_and_not_counted(monkeypatch):
    _env(monkeypatch)
    original = yi._fetch_uid_message
    state = {"left": 2}

    def fetch(client, uid, *a, **k):
        if uid == "2" and state["left"] > 0:
            state["left"] -= 1
            raise YahooImapError("NO [LIMIT] rate limit", code="imap_failed")
        return original(client, uid, *a, **k)

    monkeypatch.setattr(yi, "_fetch_uid_message", fetch)
    monkeypatch.setattr(yi, "_fetch_uid_batch", lambda *a, **k: {})
    result = _sync({})
    assert result["errors"] == 0
    assert result["inserted"] == 3


def test_persistent_limit_defers_without_counting_errors(monkeypatch):
    _env(monkeypatch)
    original = yi._fetch_uid_message

    def fetch(client, uid, *a, **k):
        if uid == "2":
            raise YahooImapError("NO [LIMIT] rate limit", code="imap_failed")
        return original(client, uid, *a, **k)

    monkeypatch.setattr(yi, "_fetch_uid_message", fetch)
    monkeypatch.setattr(yi, "_fetch_uid_batch", lambda *a, **k: {})
    result = _sync({})
    assert result["errors"] == 0
    assert result["deferred_count"] >= 1
    assert result["inserted"] == 2
    assert result["download_failures"] == []


def test_repeated_disconnects_defer_rest_of_batch(monkeypatch):
    _env(monkeypatch)

    def always_disconnect(client, uids):
        client.dead = True
        raise imaplib.IMAP4.abort("corte persistente")

    monkeypatch.setattr(yi, "_fetch_uid_batch", always_disconnect)
    result = _sync({})
    assert result["errors"] == 0
    assert result["deferred_count"] == 3
    assert result["connection_lost"] is True


def _job_env(monkeypatch):
    db = FakeSupabase({"gmail_sync_jobs": [{
        "id": "job-1", "account_id": "acc-1", "workspace_id": "ws-1", "status": "running",
        "mode": "historical", "errors": 0, "metadata": {"guided_import": True},
    }], "admin_events": []})

    class Storage:
        client = db

    monkeypatch.setattr(g, "_storage", lambda: Storage())
    return db


def test_sustained_refusal_pauses_provider_throttled_and_auto_resumes(monkeypatch):
    db = _job_env(monkeypatch)
    scheduled = []
    monkeypatch.setattr(g, "_schedule_provider_resume", lambda job_id, account, cooldown: scheduled.append((job_id, cooldown)))
    account = {"id": "acc-1", "workspace_id": "ws-1", "provider": "yahoo"}
    page = {"deferred_count": 3, "provider_blocked": True}
    assert g._handle_provider_deferral("job-1", account, page, 0) is False
    assert db.tables["gmail_sync_jobs"][0]["status"] == "running"
    assert g._handle_provider_deferral("job-1", account, page, 0) is True
    job = db.tables["gmail_sync_jobs"][0]
    assert job["status"] == "paused"
    assert job["metadata"]["pause_reason"] == "provider_throttled"
    assert job["metadata"]["resumable"] is True
    assert job["metadata"]["auto_resume_at"]
    assert scheduled and scheduled[0][0] == "job-1"
    assert job["next_page_token"] == "0"

    started = []
    monkeypatch.setattr(g, "_start_thread", lambda job_id: started.append(job_id) or True)
    monkeypatch.setattr(g, "_remaining_imap_refs", lambda account, refs: list(refs))
    resumed = g._resume_incomplete_job(account, dict(job), None)
    assert resumed.get("resumed") is True
    assert db.tables["gmail_sync_jobs"][0]["status"] == "queued"
    assert started == ["job-1"]


def test_provider_pause_status_is_friendly(monkeypatch):
    db = _job_env(monkeypatch)
    job = db.tables["gmail_sync_jobs"][0]
    job["status"] = "paused"
    job["metadata"].update({"partial": True, "resumable": True, "pause_reason": "provider_throttled"})
    job["last_error"] = "provider_throttled: el proveedor de correo pidió ir más despacio"
    monkeypatch.setattr(g, "_guided_jobs", lambda _a: [dict(job)])
    monkeypatch.setattr(g, "_light_status_snapshot", lambda _a: None)
    monkeypatch.setattr(g, "_completed_initial_job", lambda _a: None)
    status = g.get_guided_import_status({"id": "acc-1", "workspace_id": "ws-1", "provider": "yahoo", "email": "usuario@correo.example"})
    assert status["failure"]["reason"] == "provider_throttled"
    assert "Yahoo nos pidió ir más despacio" in status["failure"]["message"]
    assert "provider_throttled" not in status["failure"]["message"]
    assert "provider_throttled" not in str(status["last_error"])


def test_watchdog_ignores_deferred_provider_issues():
    job = {"cases_processed": 100, "messages_inserted": 0, "metadata": {"download_errors": 0, "classification_errors": 0, "provider_deferred": 80}}
    assert g.watchdog_error_rate_exceeded(job) is False


@pytest.mark.parametrize("message", [
    {"sender": None, "subject": None, "body_text": None, "recipients": None, "received_at": None},
    {"sender": '"Nombre Apellido <persona@example.com>"', "subject": "Reserva confirmada", "body_text": "Tu reserva está confirmada"},
    {"sender": "Nombre sin correo", "subject": "Cita", "body_text": None, "snippet": None},
    {},
])
def test_analyzer_handles_missing_or_quoted_fields(message):
    result = analyze(dict(message))
    assert result is not None


def test_second_start_while_running_is_idempotent(monkeypatch):
    db = _job_env(monkeypatch)
    started = []
    monkeypatch.setattr(g, "_start_thread", lambda job_id: started.append(job_id) or True)
    monkeypatch.setattr(g, "_resume_if_needed", lambda job: None)
    result = g.start_guided_import(account={"id": "acc-1", "workspace_id": "ws-1", "provider": "yahoo"}, mode="initial")
    assert result["reused"] is True
    assert len(db.tables["gmail_sync_jobs"]) == 1
    assert started == []
