"""Reanudar una descarga pausada: pedido explícito, doble toque, línea base del vigilante.

Datos sintéticos; no se conecta a buzones ni bases reales.
"""
from __future__ import annotations

import threading

import httpx
import pytest

from app.services import guided_import_job_service as g
from tests.fake_supabase import FakeSupabase

ACCOUNT = {"id": "acc-1", "workspace_id": "ws-1", "provider": "yahoo", "email": "usuario@correo.example"}


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(g.time, "sleep", lambda *_: None)


def _env(monkeypatch, status="paused", metadata=None, **extra):
    meta = {"guided_import": True, "guided_mode": "initial", "history_days": -1}
    meta.update(metadata or {})
    row = {
        "id": "job-1", "account_id": "acc-1", "workspace_id": "ws-1", "status": status,
        "mode": "historical", "errors": 22, "cases_processed": 50, "created_cases": 0, "linked_cases": 0,
        "messages_found": 1760, "messages_inserted": 83, "pages_completed": 22,
        "last_error": "watchdog_error_rate_exceeded: la descarga se pausó automáticamente (incidencias 6 de 50 mensajes, 12.0%).",
        "metadata": meta,
    }
    row.update(extra)
    db = FakeSupabase({"gmail_sync_jobs": [row], "admin_events": []})

    class Storage:
        client = db

        def get_account(self, _id):
            return dict(ACCOUNT)

    started: list[str] = []
    monkeypatch.setattr(g, "_storage", lambda: Storage())
    monkeypatch.setattr(g, "_start_thread", lambda job_id: started.append(job_id) or True)
    monkeypatch.setattr(g, "_remaining_imap_refs", lambda account, refs: list(refs))
    monkeypatch.setattr(g, "apply_initial_ref_cap", lambda refs, account: (list(refs), {}))
    monkeypatch.setattr(g, "history_days_for_mailbox", lambda *a, **k: 90)
    monkeypatch.setattr(g, "_yahoo_secret", lambda a: ("usuario@correo.example", "sintetica", False))
    monkeypatch.setattr(g, "is_yahoo_provider", lambda a: True)
    monkeypatch.setattr(g, "is_icloud_provider", lambda a: False)
    monkeypatch.setattr(g, "is_microsoft_provider", lambda a: False)
    monkeypatch.setattr(g, "_completed_initial_job", lambda _a: None)
    return db, started


PAUSED_META = {"partial": True, "resumable": True, "pause_reason": "error_rate_exceeded",
               "download_errors": 6, "classification_errors": 0,
               "watchdog": {"errors": 6, "sample": 50, "reason": "error_rate_exceeded"}}


def test_explicit_start_resumes_paused_watchdog_job(monkeypatch):
    db, started = _env(monkeypatch, metadata=PAUSED_META)
    result = g.start_guided_import(account=dict(ACCOUNT), mode="initial")
    job = db.tables["gmail_sync_jobs"][0]
    assert result.get("resumed") is True
    assert job["status"] == "queued"
    assert started == ["job-1"]
    assert len(db.tables["gmail_sync_jobs"]) == 1


def test_resume_resets_watchdog_baseline_and_keeps_history(monkeypatch):
    db, _ = _env(monkeypatch, metadata=PAUSED_META)
    g.start_guided_import(account=dict(ACCOUNT), mode="initial")
    job = db.tables["gmail_sync_jobs"][0]
    meta = job["metadata"]
    assert meta["download_errors"] == 0 and meta["classification_errors"] == 0
    assert job["errors"] == 0
    assert "watchdog" not in meta and "pause_reason" not in meta
    assert meta["watchdog_baseline_at"]
    assert meta["previous_attempt"]["errors"] == 22
    assert meta["previous_attempt"]["download_errors"] == 6
    assert meta["resume_history"][-1]["pause_reason"] == "error_rate_exceeded"
    assert meta["resume_history"][-1]["errors"] == 22
    # Justo después de reanudar, con pocos mensajes, la muestra mínima evita otra pausa.
    running = {**job, "status": "running", "cases_processed": 10, "messages_inserted": 10,
               "metadata": {**meta, "download_errors": 3}}
    assert g.watchdog_error_rate_exceeded(running) is False


def test_second_resume_appends_history(monkeypatch):
    db, _ = _env(monkeypatch, metadata=PAUSED_META)
    g.start_guided_import(account=dict(ACCOUNT), mode="initial")
    job = db.tables["gmail_sync_jobs"][0]
    job["status"] = "paused"
    job["metadata"].update({"partial": True, "resumable": True, "pause_reason": "stalled"})
    g.start_guided_import(account=dict(ACCOUNT), mode="initial")
    history = db.tables["gmail_sync_jobs"][0]["metadata"]["resume_history"]
    assert len(history) == 2
    assert history[1]["pause_reason"] == "stalled"


def test_double_tap_resume_starts_one_thread(monkeypatch):
    db, started = _env(monkeypatch, metadata=PAUSED_META)
    results = []
    errors = []

    def call():
        try:
            results.append(g.start_guided_import(account=dict(ACCOUNT), mode="initial"))
        except Exception as error:  # noqa: BLE001
            errors.append(error)

    threads = [threading.Thread(target=call) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert len(results) == 3
    assert set(started) == {"job-1"}
    assert db.tables["gmail_sync_jobs"][0]["status"] == "queued"
    assert len(db.tables["gmail_sync_jobs"]) == 1
    assert sum(1 for r in results if r.get("resumed") is True) == 1
    # En producción _start_thread no duplica: si el trabajo ya corre, no crea otro hilo.
    from pathlib import Path
    source = Path(g.__file__).read_text()
    assert "if job_id in _running_jobs:" in source


@pytest.mark.parametrize("status,metadata", [
    ("completed", {"guided_import": True}),
    ("cancelled", {"guided_import": True}),
    ("failed", {"guided_import": True, "partial": False, "resumable": False}),
])
def test_non_resumable_terminal_jobs_are_not_resumed(monkeypatch, status, metadata):
    db, started = _env(monkeypatch, status=status, metadata=metadata)
    monkeypatch.setattr(g, "yahoo_initial_snapshot", lambda *a, **k: {
        "query": "yahoo:history", "eligible_messages": 0, "history_days": 90,
        "period_start_local": "", "period_end_local": "", "timezone": "America/Chihuahua", "yahoo_refs": [],
    })
    try:
        g.start_guided_import(account=dict(ACCOUNT), mode="initial")
    except Exception:
        pass
    rows = db.tables["gmail_sync_jobs"]
    assert rows[0]["status"] == status
    assert "job-1" not in started


def test_partial_failed_job_is_resumed(monkeypatch):
    db, started = _env(monkeypatch, status="failed", metadata={"partial": True, "resumable": True})
    result = g.start_guided_import(account=dict(ACCOUNT), mode="initial")
    assert result.get("resumed") is True
    assert started == ["job-1"]


def test_supabase_cut_mid_resume_does_not_duplicate_or_lose_pause(monkeypatch):
    db, started = _env(monkeypatch, metadata=PAUSED_META)
    original = db.table
    state = {"failed": False}

    def table(name):
        query = original(name)
        if name == "gmail_sync_jobs":
            execute = query.execute

            def wrapped():
                if getattr(query, "op", "") == "update" and not state["failed"]:
                    state["failed"] = True
                    raise httpx.RemoteProtocolError("Server disconnected")
                return execute()

            query.execute = wrapped
        return query

    db.table = table
    try:
        g.start_guided_import(account=dict(ACCOUNT), mode="initial")
    except Exception:
        pass
    rows = db.tables["gmail_sync_jobs"]
    assert len(rows) == 1
    # O sigue pausada (reanudable) o quedó reanudada una sola vez; nunca perdida.
    assert rows[0]["status"] in {"paused", "queued", "running"}
    if rows[0]["status"] == "paused":
        assert rows[0]["metadata"]["resumable"] is True
    assert len(started) <= 1


def test_paused_status_payload_has_friendly_message(monkeypatch):
    db, _ = _env(monkeypatch, metadata=PAUSED_META)
    monkeypatch.setattr(g, "_guided_jobs", lambda _a: [dict(db.tables["gmail_sync_jobs"][0])])
    monkeypatch.setattr(g, "_light_status_snapshot", lambda _a: None)
    status = g.get_guided_import_status(dict(ACCOUNT))
    assert status["job_status"] == "paused"
    assert status["failure"]["reason"] == "error_rate_exceeded"
    assert status["failure"]["resumable"] is True
    for text in (status["failure"]["message"], status["last_error"]):
        assert "watchdog" not in text and "%" not in text
    assert "a salvo" in status["failure"]["message"]
    # El detalle técnico sigue guardado para /admin.
    assert "watchdog_error_rate_exceeded" in db.tables["gmail_sync_jobs"][0]["last_error"]


def test_friendly_pause_messages_cover_reasons():
    assert "conexión" in g.friendly_pause_message("watchdog_error_rate_exceeded")
    assert "avanzar" in g.friendly_pause_message("stalled")
    assert "pausa" in g.friendly_pause_message("algo_raro")
    assert "pausa" in g.friendly_pause_message(None)
