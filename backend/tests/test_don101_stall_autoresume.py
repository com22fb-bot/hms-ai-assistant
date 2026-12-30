"""DON-101: pausa por falta de avance se reanuda sola; esperas IMAP renuevan el latido."""
from __future__ import annotations

from datetime import timedelta

from app.services import guided_import_job_service as g
from app.services import yahoo_import as y
from tests.fake_supabase import FakeSupabase

ACCOUNT = {"id": "acc-1", "workspace_id": "ws-1", "provider": "yahoo", "email": "usuario@correo.example"}


def _wire(monkeypatch, reason, paused_age_s, meta_extra=None):
    meta = {
        "guided_import": True, "guided_mode": "initial", "partial": True, "resumable": True,
        "pause_reason": reason,
        "watchdog": {"reason": reason, "paused_at": g._iso(g._now() - timedelta(seconds=paused_age_s))},
    }
    meta.update(meta_extra or {})
    row = {
        "id": "job-1", "account_id": "acc-1", "workspace_id": "ws-1", "status": "paused",
        "mode": "historical", "retry_count": 0, "max_retries": 3,
        "heartbeat_at": g._iso(g._now() - timedelta(seconds=paused_age_s)), "metadata": meta,
    }
    db = FakeSupabase({"gmail_sync_jobs": [row], "admin_events": []})

    class Storage:
        client = db

        def get_account(self, _id):
            return dict(ACCOUNT)

    resumed: list[str] = []
    monkeypatch.setattr(g, "_storage", lambda: Storage())
    monkeypatch.setattr(g, "_enabled", lambda: True)
    monkeypatch.setattr(g, "_resume_incomplete_job", lambda account, job, exclude: resumed.append(job["id"]) or job)
    g._running_jobs.discard("job-1")
    return db, resumed


def test_stalled_pause_auto_resumes_after_wait(monkeypatch):
    db, resumed = _wire(monkeypatch, "stalled", 180)
    out = g._recover_guided_jobs_once()
    assert out["stalled_resumed"] == 1
    assert resumed == ["job-1"]
    assert db.tables["gmail_sync_jobs"][0]["metadata"]["stall_auto_resumes"] == 1


def test_stalled_pause_waits_before_resume(monkeypatch):
    _, resumed = _wire(monkeypatch, "stalled", 30)
    g._recover_guided_jobs_once()
    assert resumed == []


def test_repeated_stalls_back_off(monkeypatch):
    _, resumed = _wire(monkeypatch, "stalled", 180, {"stall_auto_resumes": 1})
    g._recover_guided_jobs_once()
    assert resumed == []


def test_error_rate_pause_is_not_auto_resumed(monkeypatch):
    _, resumed = _wire(monkeypatch, "error_rate_exceeded", 3600)
    g._recover_guided_jobs_once()
    assert resumed == []


def test_watchdog_counts_heartbeat_as_alive():
    wd = g._JobWatchdog("job-1")
    jobs = iter([
        {"status": "running", "heartbeat_at": "a", "messages_found": 80},
        {"status": "running", "heartbeat_at": "b", "messages_found": 80},
    ])
    original = g._job
    g._job = lambda _id: next(jobs)
    try:
        assert wd.check_once(now=0.0) is None
        assert wd.check_once(now=g.watchdog_stall_seconds() - 1) is None
        assert wd.last_progress == g.watchdog_stall_seconds() - 1
    finally:
        g._job = original


