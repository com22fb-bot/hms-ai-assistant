"""DON-101: un despliegue que reinicia el backend no deja la descarga guiada en running sin hilo."""
from __future__ import annotations

from datetime import timedelta

import pytest

from app.services import guided_import_job_service as g
from tests.fake_supabase import FakeSupabase

ACCOUNT = {"id": "acc-1", "workspace_id": "ws-1", "provider": "yahoo", "email": "usuario@correo.example"}


def _wire(monkeypatch, status, heartbeat_age_s, last_error=None):
    row = {
        "id": "job-1", "account_id": "acc-1", "workspace_id": "ws-1", "status": status,
        "mode": "historical", "retry_count": 0, "max_retries": 3,
        "heartbeat_at": g._iso(g._now() - timedelta(seconds=heartbeat_age_s)),
        "last_error": last_error,
        "metadata": {"guided_import": True, "guided_mode": "initial"},
    }
    db = FakeSupabase({"gmail_sync_jobs": [row], "admin_events": []})

    class Storage:
        client = db

        def get_account(self, _id):
            return dict(ACCOUNT)

    started: list[str] = []
    monkeypatch.setattr(g, "_storage", lambda: Storage())
    monkeypatch.setattr(g, "_start_thread", lambda job_id: started.append(job_id) or True)
    monkeypatch.setattr(g, "_enabled", lambda: True)
    monkeypatch.setattr(g, "_schedule_provider_resume", lambda *a, **k: None)
    g._running_jobs.discard("job-1")
    return db, started


def test_stale_running_job_after_restart_is_restarted(monkeypatch):
    db, started = _wire(monkeypatch, "running", 600)
    out = g._recover_guided_jobs_once()
    assert out["stale_restarted"] == 1
    assert started == ["job-1"]


def test_recent_running_job_is_left_alone(monkeypatch):
    _, started = _wire(monkeypatch, "running", 120)
    g._recover_guided_jobs_once()
    assert started == []


def test_running_job_alive_in_this_process_is_left_alone(monkeypatch):
    _, started = _wire(monkeypatch, "running", 1200)
    g._running_jobs.add("job-1")
    try:
        g._recover_guided_jobs_once()
    finally:
        g._running_jobs.discard("job-1")
    assert started == []


def test_interrupted_server_disconnected_is_restarted_not_failed(monkeypatch):
    # "Server disconnected" también puede venir de la base de datos: no se marca
    # como freno del proveedor, pero el servidor lo reinicia solo.
    db, started = _wire(monkeypatch, "interrupted", 300, last_error="Server disconnected")
    out = g._recover_guided_jobs_once()
    assert out["interrupted_restarted"] == 1
    assert started == ["job-1"]
