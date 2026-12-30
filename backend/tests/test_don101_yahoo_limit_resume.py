"""DON-101: freno de Yahoo al iniciar sesión, reanudación automática y avance estable.

Datos sintéticos; no se conecta a buzones ni bases reales.
"""
from __future__ import annotations

from datetime import timedelta

import pytest

from app.services import guided_import_job_service as g
from app.services import yahoo_import as y
from app.services.yahoo_imap import YahooImapError, classify_yahoo_app_error
from tests.fake_supabase import FakeSupabase

ACCOUNT = {"id": "acc-1", "workspace_id": "ws-1", "provider": "yahoo", "email": "usuario@correo.example"}


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(g.time, "sleep", lambda *_: None)
    monkeypatch.setattr(y, "_imap_sleep", lambda *_: None)


# --- clasificación de errores -------------------------------------------------

def test_login_limit_is_throttled_not_auth():
    err = classify_yahoo_app_error("[LIMIT] LOGIN Rate limit hit.", "secreta")
    assert err.code == "throttled"
    assert "no pudo autenticar" not in str(err)
    assert y.is_login_throttle_error(err)
    assert not y._is_auth_failure(err)
    assert g._is_provider_throttle_exception(err)
    assert g._is_provider_throttle_exception(y.ProviderThrottled(err))


def test_login_unavailable_is_throttled():
    err = classify_yahoo_app_error("[UNAVAILABLE] LOGIN Server unavailable.", "secreta")
    assert err.code == "throttled"
    assert g._is_provider_throttle_exception(y.ProviderThrottled(err))


def test_real_auth_failure_stays_auth():
    err = classify_yahoo_app_error("[AUTHENTICATIONFAILED] Invalid credentials", "abcdefghijklmnop")
    assert err.code in {"wrong_password", "app_password_required"}
    assert y._is_auth_failure(err)
    assert not y.is_login_throttle_error(err)
    assert not g._is_provider_throttle_exception(err)


def test_connection_reset_during_login_is_login_throttle():
    assert y.is_login_throttle_error(ConnectionResetError("connection reset by peer"))
    assert y.is_login_throttle_error(YahooImapError("server disconnected", code="network"))
    # Un corte de red no es un freno explícito: sigue la ruta de conexión.
    assert not g._is_provider_throttle_exception(ConnectionResetError("connection reset by peer"))


def test_mid_fetch_limit_is_throttle_not_auth():
    err = YahooImapError("UID FETCH failed: [LIMIT] Rate limit hit", code="imap_failed")
    assert y.is_throttle_error(err)
    assert not y._is_auth_failure(err)


def test_login_limit_raises_provider_throttled(monkeypatch):
    calls = {"n": 0}

    def boom(*_a, **_k):
        calls["n"] += 1
        raise classify_yahoo_app_error("[LIMIT] LOGIN Rate limit hit.", "secreta")

    monkeypatch.setattr(y, "_open_mailbox_client", boom)
    monkeypatch.setattr(y, "_existing_message_ids", lambda **_k: set())
    monkeypatch.setattr(y, "get_supabase_client", lambda: None, raising=False)
    with pytest.raises(y.ProviderThrottled):
        y.sync_yahoo_page(
            account=dict(ACCOUNT),
            app_password="sintetica",
            refs=["Inbox\x1f1"],
            offset=0,
        )
    assert calls["n"] == 1  # un solo LOGIN por ventana de enfriamiento


def test_login_auth_failure_is_not_retried_as_throttle(monkeypatch):
    calls = {"n": 0}

    def boom(*_a, **_k):
        calls["n"] += 1
        raise classify_yahoo_app_error("[AUTHENTICATIONFAILED] Invalid credentials", "abcdefghijklmnop")

    monkeypatch.setattr(y, "_open_mailbox_client", boom)
    monkeypatch.setattr(y, "_existing_message_ids", lambda **_k: set())
    monkeypatch.setattr(y, "get_supabase_client", lambda: None, raising=False)
    with pytest.raises(YahooImapError) as info:
        y.sync_yahoo_page(
            account=dict(ACCOUNT),
            app_password="sintetica",
            refs=["Inbox\x1f1"],
            offset=0,
        )
    assert not isinstance(info.value, y.ProviderThrottled)
    assert calls["n"] == 1


# --- enfriamiento y reanudación automática ------------------------------------

def test_cooldown_backoff_with_jitter_and_cap(monkeypatch):
    monkeypatch.delenv("IMPORT_PROVIDER_COOLDOWN_SECONDS", raising=False)
    monkeypatch.setattr(g.random, "uniform", lambda a, b: 0.0)
    assert [g._provider_cooldown_seconds(i) for i in range(6)] == [120, 300, 600, 1200, 1800, 1800]
    monkeypatch.setattr(g.random, "uniform", lambda a, b: 0.2)
    assert g._provider_cooldown_seconds(0) == pytest.approx(144)
    assert g._provider_cooldown_seconds(9) == pytest.approx(2160)


def _db(status, metadata=None, **extra):
    meta = {"guided_import": True, "guided_mode": "initial", "history_days": -1}
    meta.update(metadata or {})
    row = {
        "id": "job-1", "account_id": "acc-1", "workspace_id": "ws-1", "status": status,
        "mode": "historical", "retry_count": 1, "max_retries": 3, "errors": 0,
        "cases_processed": 0, "messages_found": 80, "messages_inserted": 0,
        "unique_estimate": 16969, "heartbeat_at": g._iso(g._now() - timedelta(minutes=10)),
        "metadata": meta,
    }
    row.update(extra)
    return FakeSupabase({"gmail_sync_jobs": [row], "admin_events": [], "communication_messages": []})


def _wire(monkeypatch, db):
    class Storage:
        client = db

        def get_account(self, _id):
            return dict(ACCOUNT)

    started: list[str] = []
    resumed: list[str] = []
    monkeypatch.setattr(g, "_storage", lambda: Storage())
    monkeypatch.setattr(g, "_start_thread", lambda job_id: started.append(job_id) or True)
    monkeypatch.setattr(g, "_enabled", lambda: True)

    def fake_resume(account, job, exclude):
        resumed.append(str(job["id"]))
        for row in db.tables["gmail_sync_jobs"]:
            if row["id"] == job["id"]:
                row["status"] = "queued"
        return job

    monkeypatch.setattr(g, "_resume_incomplete_job", fake_resume)
    monkeypatch.setattr(g, "_schedule_provider_resume", lambda *a, **k: None)
    return started, resumed


def test_interrupted_login_limit_becomes_provider_pause(monkeypatch):
    db = _db("interrupted", {"provider_deferred": 78},
             last_error="Yahoo IMAP no pudo autenticar. b'[LIMIT] LOGIN Rate limit hit.'")
    started, _ = _wire(monkeypatch, db)
    out = g._recover_guided_jobs_once()
    job = db.tables["gmail_sync_jobs"][0]
    assert out["throttle_paused"] == 1
    assert job["status"] == "paused"
    assert job["metadata"]["pause_reason"] == "provider_throttled"
    assert job["metadata"]["auto_resume_at"]
    assert job["metadata"]["provider_deferred"] == 78
    assert job["retry_count"] == 1
    assert started == []


def test_due_provider_pause_auto_resumes_without_retry_count(monkeypatch):
    due = g._iso(g._now() - timedelta(seconds=5))
    db = _db("paused", {"pause_reason": "provider_throttled", "auto_resume_at": due, "partial": True, "resumable": True})
    _, resumed = _wire(monkeypatch, db)
    out = g._recover_guided_jobs_once()
    job = db.tables["gmail_sync_jobs"][0]
    assert out["throttled_resumed"] == 1
    assert resumed == ["job-1"]
    assert job["retry_count"] == 1
    assert job["metadata"]["provider_throttle_resumes"] == 1


def test_provider_pause_not_due_waits(monkeypatch):
    later = g._iso(g._now() + timedelta(minutes=5))
    db = _db("paused", {"pause_reason": "provider_throttled", "auto_resume_at": later})
    _, resumed = _wire(monkeypatch, db)
    g._recover_guided_jobs_once()
    assert resumed == []
    assert db.tables["gmail_sync_jobs"][0]["status"] == "paused"


def test_interrupted_other_error_restarts(monkeypatch):
    db = _db("interrupted", {}, last_error="boom inesperado")
    started, _ = _wire(monkeypatch, db)
    out = g._recover_guided_jobs_once()
    assert out["interrupted_restarted"] == 1
    assert started == ["job-1"]


def test_interrupted_auth_failure_is_not_treated_as_throttle(monkeypatch):
    db = _db("interrupted", {}, last_error="[AUTHENTICATIONFAILED] Invalid credentials")
    _wire(monkeypatch, db)
    out = g._recover_guided_jobs_once()
    assert out["throttle_paused"] == 0
    assert db.tables["gmail_sync_jobs"][0]["status"] == "interrupted" or out["interrupted_restarted"] == 1


def test_watchdog_pause_is_not_auto_resumed(monkeypatch):
    db = _db("paused", {"pause_reason": "error_rate_exceeded", "partial": True, "resumable": True})
    _, resumed = _wire(monkeypatch, db)
    g._recover_guided_jobs_once()
    assert resumed == []


# --- avance estable entre reanudaciones ---------------------------------------

def test_resume_keeps_counters_and_inventory_total(monkeypatch):
    db = _db("paused", {"partial": True, "resumable": True, "pause_reason": "stalled",
                        "yahoo_refs": ["Inbox\x1f1", "Sent\x1f2"], "resume_history": [{"messages_found": 80}]},
             messages_found=1760, messages_inserted=83, cases_processed=50, unique_estimate=16969)
    db.tables["communication_messages"] = [{"id": str(i), "account_id": "acc-1"} for i in range(5)]

    class Storage:
        client = db

        def get_account(self, _id):
            return dict(ACCOUNT)

    monkeypatch.setattr(g, "_storage", lambda: Storage())
    monkeypatch.setattr(g, "_start_thread", lambda job_id: True)
    monkeypatch.setattr(g, "_remaining_imap_refs", lambda account, refs: list(refs))
    monkeypatch.setattr(g, "apply_initial_ref_cap", lambda refs, account: (list(refs), {"initial_available": len(refs)}))
    g._resume_incomplete_job(dict(ACCOUNT), db.tables["gmail_sync_jobs"][0], None)
    job = db.tables["gmail_sync_jobs"][0]
    assert job["messages_found"] == 1760
    assert job["messages_inserted"] == 83
    assert job["cases_processed"] == 50
    assert job["metadata"]["inventory_total"] == 16969 + 5
    assert job["metadata"]["watchdog_baseline_processed"] == 50
    # El vigilante mide solo este intento.
    assert g._watchdog_counts({**job, "status": "running"})["processed"] == 0


def test_status_exposes_stable_total_and_phase(monkeypatch):
    db = _db("interrupted", {"resume_history": [{"messages_found": 80}], "resume_count": 1, "provider_deferred": 78},
             last_error="Yahoo IMAP no pudo autenticar. b'[LIMIT] LOGIN Rate limit hit.'")
    db.tables["communication_messages"] = [{"id": str(i), "account_id": "acc-1"} for i in range(2709)]
    _wire(monkeypatch, db)
    monkeypatch.setattr(g, "_guided_jobs", lambda _a: [dict(db.tables["gmail_sync_jobs"][0])])
    monkeypatch.setattr(g, "_light_status_snapshot", lambda _a: None)
    monkeypatch.setattr(g, "_stored_imap_count", lambda _a: 2709)
    monkeypatch.setattr(g, "_completed_initial_job", lambda _a: None)
    status = g.get_guided_import_status(dict(ACCOUNT))
    p = status["progress"]
    assert p["inventory_total"] == 19678
    assert p["total"] == 19678
    assert p["stored"] == 2709
    assert p["processed_total"] == 2709
    assert p["deferred"] == 78
    assert status["download_phase"] == "throttled"
