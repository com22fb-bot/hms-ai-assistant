"""Correo automático: interruptor, límite por minuto, trabajo activo,
reconexión sin bucle y prueba de que NUNCA llama la recuperación antigua."""

import ast
import os

os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_SECRET_KEY", "test-secret")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "test-secret")
import pathlib

import pytest
from fastapi import HTTPException

from app.api import guided_import as api
from app.services import auto_mail_refresh as amr
from app.services import automatic_mail_scheduler as sched
from app.services import guided_import_job_service as jobs
from app.services.nucleo_prefs import sanitize_preferences

ACCOUNT = {"id": "acc-1", "workspace_id": "ws-1", "provider": "gmail", "status": "active"}
FORBIDDEN = "_recover_recent_unprocessed"


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    amr.reset_rate_limit()

    def boom(**_):
        raise AssertionError("el correo automático no debe llamar " + FORBIDDEN)

    monkeypatch.setattr(sched, FORBIDDEN, boom)
    monkeypatch.setattr(sched, "start_automatic_mail_scheduler", lambda *a, **k: (_ for _ in ()).throw(AssertionError("scheduler")))
    monkeypatch.delenv("HMS_AUTO_SYNC_ENABLED", raising=False)
    yield
    amr.reset_rate_limit()


def _wire(monkeypatch, *, account=None, active=None, latest=None, start=None):
    calls = {"start": 0}
    monkeypatch.setattr(api, "_mailbox_account", lambda: dict(account or ACCOUNT))
    monkeypatch.setattr(api, "_google_credentials", lambda a: object())
    monkeypatch.setattr(jobs, "_active_guided_job", lambda _id: active)
    monkeypatch.setattr(jobs, "_guided_jobs", lambda _id: [latest] if latest else [])

    def fake_start(**kw):
        calls["start"] += 1
        assert kw["mode"] == "incremental"
        if start:
            return start(**kw)
        return {"id": "job-%d" % calls["start"], "status": "queued"}

    monkeypatch.setattr(api, "start_guided_import", fake_start)
    return calls


def test_kill_switch_off_by_default(monkeypatch):
    monkeypatch.delenv(amr.ENV_FLAG, raising=False)
    calls = _wire(monkeypatch)
    assert api.import_auto() == {"status": "disabled"}
    assert calls["start"] == 0


def test_starts_incremental_then_rate_limits_one_per_minute(monkeypatch):
    monkeypatch.setenv(amr.ENV_FLAG, "true")
    calls = _wire(monkeypatch)
    first = api.import_auto()
    assert first["status"] == "started" and first["job"]["id"] == "job-1"
    second = api.import_auto()
    assert second["status"] == "rate_limited" and 1 <= second["retry_after_seconds"] <= 61
    assert calls["start"] == 1


def test_rate_limit_uses_latest_job_and_expires(monkeypatch):
    monkeypatch.setenv(amr.ENV_FLAG, "1")
    seen = {}

    def latest(_id):
        return {"created_at": "2026-12-15T12:00:00+00:00"}

    base = amr._parse_ts("2026-12-15T12:00:00+00:00")
    start = lambda: seen.setdefault("n", 0) or {"id": "j"}
    out = amr.auto_refresh(ACCOUNT, start_incremental=start, active_job=lambda _: None, latest_job=latest, clock=lambda: base + 30)
    assert out["status"] == "rate_limited"
    out = amr.auto_refresh(ACCOUNT, start_incremental=start, active_job=lambda _: None, latest_job=latest, clock=lambda: base + 61)
    assert out["status"] == "started"


def test_active_job_is_reused_not_stacked(monkeypatch):
    monkeypatch.setenv(amr.ENV_FLAG, "true")
    calls = _wire(monkeypatch, active={"id": "running", "status": "running"})
    out = api.import_auto()
    assert out == {"status": "already_active", "job": {"id": "running", "status": "running"}}
    assert calls["start"] == 0


def test_needs_reauth_account_is_not_retried(monkeypatch):
    monkeypatch.setenv(amr.ENV_FLAG, "true")
    calls = _wire(monkeypatch, account={**ACCOUNT, "status": "needs_reauth"})
    assert api.import_auto() == {"status": "reconnect_required", "reason": "needs_reauth"}
    assert calls["start"] == 0


def test_yahoo_required_maps_to_reconnect(monkeypatch):
    monkeypatch.setenv(amr.ENV_FLAG, "true")
    yahoo = {**ACCOUNT, "provider": "yahoo"}

    def refuse(**_):
        raise HTTPException(status_code=401, detail={"status": "yahoo_required", "message": "x"})

    _wire(monkeypatch, account=yahoo, start=refuse)
    assert api.import_auto() == {"status": "reconnect_required", "reason": "yahoo_required"}


def test_initial_import_pending_is_skipped(monkeypatch):
    monkeypatch.setenv(amr.ENV_FLAG, "true")

    def pending(**_):
        raise ValueError("Primero completa la importación inicial.")

    _wire(monkeypatch, start=pending)
    assert api.import_auto()["status"] == "skipped"


def test_preference_interval_allowed_values():
    assert sanitize_preferences({})["autoRefreshMinutes"] == 5
    for value in (1, 5, 15, 30):
        assert sanitize_preferences({"autoRefreshMinutes": value})["autoRefreshMinutes"] == value
    for bad in (0, 2, 60, "x", None, -1):
        assert sanitize_preferences({"autoRefreshMinutes": bad})["autoRefreshMinutes"] == 5


def test_new_path_never_references_legacy_recovery_or_scheduler():
    """Prueba estática: ni el módulo nuevo, ni el endpoint, ni el servicio de
    importación guiada importan el programador antiguo ni su recuperación."""
    root = pathlib.Path(__file__).resolve().parents[1] / "app"
    for rel in ("services/auto_mail_refresh.py", "api/guided_import.py", "services/guided_import_job_service.py"):
        tree = ast.parse((root / rel).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                assert node.id != FORBIDDEN, rel
            if isinstance(node, ast.Attribute):
                assert node.attr != FORBIDDEN, rel
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names = [a.name for a in node.names] + [getattr(node, "module", "") or ""]
                assert not any("automatic_mail_scheduler" in n or n == FORBIDDEN for n in names), rel
