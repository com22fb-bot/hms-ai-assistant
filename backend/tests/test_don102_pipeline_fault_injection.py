"""DON-102: prueba de punta a punta del proceso principal con fallas inyectadas.

Inicio (doble inicio / choque 409) -> descarga IMAP real del código con servidor
IMAP sintético (cortes, tiempos agotados, BYE) -> inserción con microcortes de
Supabase -> clasificación -> estado final. Verifica que no se pierden ni se
marcan mal correos y que los conteos cuadran.

Datos sintéticos; no se conecta a buzones ni bases reales.
"""
from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest

from app.services import guided_import_job_service as g
from app.services import yahoo_import as yi
from app.services import yahoo_imap
from app.services.yahoo_imap import YahooImapError
from tests.fake_supabase import FakeSupabase, UniqueViolation
from tests.test_paquete_h_escala_motor import _Server, _mail

ACCOUNT = {"id": "acc-1", "workspace_id": "ws-1", "provider": "yahoo", "email": "usuario@yahoo.com", "status": "active"}
UIDS = tuple(str(i) for i in range(1, 13))
BLOCKING = ("queued", "running", "paused", "interrupted")


@pytest.fixture
def pipeline(monkeypatch):
    refs = [yahoo_imap.encode_yahoo_ref("INBOX", u) for u in reversed(UIDS)]
    db = FakeSupabase({
        "communication_accounts": [dict(ACCOUNT)],
        "communication_messages": [],
        "communication_threads": [],
        "intelligent_cases": [],
        "admin_events": [],
        "gmail_sync_jobs": [{
            "id": "job-1", "account_id": "acc-1", "workspace_id": "ws-1",
            "status": "queued", "mode": "historical", "batch_size": 4,
            "next_page_token": None, "created_at": "2026-12-30T00:00:00+00:00",
            "unique_estimate": len(refs), "errors": 0,
            "metadata": {"guided_import": True, "guided_mode": "initial", "history_days": -1, "yahoo_refs": refs},
        }],
    })
    original_unique = db._check_unique

    def unique(table, row, existing):
        original_unique(table, row, existing)
        if table == "gmail_sync_jobs" and row.get("status") in BLOCKING:
            for other in existing:
                if (other.get("id") != row.get("id") and other.get("account_id") == row.get("account_id")
                        and other.get("status") in BLOCKING):
                    raise UniqueViolation("duplicate key (23505)")

    db._check_unique = unique

    class Storage:
        client = db

        def get_account(self, _id):
            return dict(db.tables["communication_accounts"][0])

    server = _Server(UIDS)
    monkeypatch.setattr(g, "_storage", lambda: Storage())
    monkeypatch.setattr(g, "_yahoo_secret", lambda a: ("usuario@yahoo.com", "sintetica", False))
    monkeypatch.setattr(g, "apply_active_rules_to_unprocessed_messages", lambda **k: None)
    monkeypatch.setattr(g, "match_watch_rules_for_account", lambda **k: None)
    monkeypatch.setattr(g, "_notify_or_suppress", lambda **k: None)
    monkeypatch.setattr(g.time, "sleep", lambda *_: None)
    monkeypatch.setattr(yi, "_open_mailbox_client", server.open)
    monkeypatch.setattr(yi, "_prepare_imap_secret", lambda e, p, **k: (e, p))
    monkeypatch.setattr(yi, "OAuthStorage", lambda: SimpleNamespace(client=db))
    monkeypatch.setattr(yi, "_imap_sleep", lambda *_: None)
    started: list[str] = []
    monkeypatch.setattr(g, "_start_thread", lambda job_id: started.append(job_id) or True)

    classified: list[str] = []

    def classify(**kw):
        ids = kw.get("message_ids")
        if ids is None:
            pending = [m["id"] for m in db.tables["communication_messages"] if not m.get("case_processed")]
            ids = pending[: int(kw.get("limit") or 500)]
        done = 0
        for mid in ids:
            for m in db.tables["communication_messages"]:
                if m["id"] == mid and not m.get("case_processed"):
                    m["case_processed"] = True
                    classified.append(mid)
                    done += 1
        return {"found": done, "processed": done, "errors": 0, "created_cases": 0, "linked_cases": 0}

    monkeypatch.setattr(g, "classify_pending_messages", classify)
    return SimpleNamespace(db=db, server=server, started=started, classified=classified, refs=refs)


def _job(env):
    return next(j for j in env.db.tables["gmail_sync_jobs"] if j["id"] == "job-1")


def _stored(env):
    return [m["external_message_id"] for m in env.db.tables["communication_messages"]]


def test_pipeline_survives_imap_resets_timeouts_and_bye(pipeline):
    env = pipeline
    env.server.fail_on.extend([
        ("structure", ConnectionResetError("reset")),
        ("sections", TimeoutError("timed out")),
        ("structure", imap_abort()),
    ])
    g._run_job("job-1")
    job = _job(env)
    stored = _stored(env)
    assert len(stored) == len(set(stored)) == len(UIDS)
    assert job["status"] == "completed", job.get("last_error")
    assert int(job["metadata"].get("download_errors") or 0) == 0
    assert int(job.get("errors") or 0) == 0
    assert len(env.classified) == len(UIDS)


def imap_abort():
    import imaplib
    return imaplib.IMAP4.abort("BYE connection closed")


def test_pipeline_transient_supabase_disconnect_on_page_write_loses_nothing(pipeline, monkeypatch):
    env = pipeline
    # Microcorte DESPUÉS de guardar el avance de página (escritura confirmada
    # pero respuesta perdida) y otro ANTES de guardar: ninguno debe duplicar
    # conteos ni perder correos.
    original = g._update_job
    state = {"left": 2}

    def update(job_id, values):
        if state["left"] > 0 and values.get("pages_completed"):
            if state["left"] == 2:
                state["left"] -= 1
                original(job_id, values)
                raise httpx.RemoteProtocolError("Server disconnected")
            state["left"] -= 1
            raise httpx.RemoteProtocolError("Server disconnected")
        return original(job_id, values)

    monkeypatch.setattr(g, "_update_job", update)
    g._run_job("job-1")
    job = _job(env)
    stored = _stored(env)
    print("JOB", job["status"], job.get("last_error"), len(stored), job["metadata"].get("download_errors"), job["metadata"].get("download_error_summary"))
    assert state["left"] == 0
    assert job["pages_completed"] == 3
    assert int(job["messages_found"]) == len(UIDS)
    assert len(stored) == len(set(stored)) == len(UIDS)
    assert job["status"] == "completed", job.get("last_error")
    assert int(job["metadata"].get("download_errors") or 0) == 0


def test_pipeline_double_start_conflict_returns_running_job(pipeline, monkeypatch):
    env = pipeline
    monkeypatch.setattr(g, "history_days_for_mailbox", lambda *a, **k: 90)
    monkeypatch.setattr(g, "is_yahoo_provider", lambda a: True)
    monkeypatch.setattr(g, "is_icloud_provider", lambda a: False)
    monkeypatch.setattr(g, "is_microsoft_provider", lambda a: False)
    _job(env)["status"] = "running"
    # La comprobación previa no ve el trabajo (carrera): el INSERT choca con 409.
    monkeypatch.setattr(g, "_active_guided_job", lambda *_: None)
    monkeypatch.setattr(g, "_completed_initial_job", lambda *_: None)
    monkeypatch.setattr(g, "_find_resumable_job", lambda *a, **k: None)
    monkeypatch.setattr(g, "yahoo_initial_snapshot", lambda *a, **k: {
        "query": "q", "eligible_messages": len(env.refs), "history_days": 90,
        "period_start_local": "", "period_end_local": "", "timezone": "America/Chihuahua",
        "yahoo_refs": list(env.refs),
    })
    monkeypatch.setattr(g, "apply_initial_ref_cap", lambda refs, account: (list(refs), {}))
    result = g.start_guided_import(account=dict(ACCOUNT), mode="initial")
    assert result["reused"] is True and result["id"] == "job-1"
    assert len(env.db.tables["gmail_sync_jobs"]) == 1


def test_pipeline_definitive_yahoo_failures_are_partial_retriable_and_reconcile(pipeline, monkeypatch):
    env = pipeline
    original = yi._fetch_uid_message

    def fetch(client, uid, *a, **k):
        if uid in {"5", "6"}:
            raise YahooImapError("NO [UNAVAILABLE] temporary failure", code="imap_failed")
        return original(client, uid, *a, **k)

    monkeypatch.setattr(yi, "_fetch_uid_message", fetch)
    monkeypatch.setattr(yi, "_fetch_uid_batch", lambda *a, **k: {})
    g._run_job("job-1")
    job = _job(env)
    stored = set(_stored(env))
    assert len(stored) == len(UIDS) - 2
    assert "yahoo:INBOX:5" not in stored and "yahoo:INBOX:6" not in stored
    meta = job["metadata"]
    assert meta["download_errors"] == 2
    assert job["status"] == "failed" and meta["partial"] is True and meta["resumable"] is True
    assert sorted(meta["download_retry_refs"]) == sorted(
        [yahoo_imap.encode_yahoo_ref("INBOX", "5"), yahoo_imap.encode_yahoo_ref("INBOX", "6")]
    )
    assert {f["uid"] for f in meta["download_failures"]} == {"5", "6"}
    assert all("@" not in str(f) for f in meta["download_failures"])

    # Reanudar: solo bajan los faltantes y el trabajo termina completo.
    monkeypatch.setattr(yi, "_fetch_uid_message", original)
    job.update(status="paused")
    resumed = g.start_guided_import(account=dict(ACCOUNT), mode="initial")
    assert resumed["id"] == "job-1"
    g._run_job("job-1")
    job = _job(env)
    stored = _stored(env)
    assert len(stored) == len(set(stored)) == len(UIDS)
    assert job["status"] == "completed", job.get("last_error")


def test_pipeline_watchdog_pauses_only_on_definitive_failures(pipeline, monkeypatch):
    env = pipeline
    monkeypatch.setenv("IMPORT_WATCHDOG_MIN_SAMPLE", "5")
    original = yi._fetch_uid_message

    def fetch(client, uid, *a, **k):
        if uid in {"2", "4", "6", "8"}:
            raise YahooImapError("NO [UNAVAILABLE] temporary failure", code="imap_failed")
        return original(client, uid, *a, **k)

    monkeypatch.setattr(yi, "_fetch_uid_message", fetch)
    monkeypatch.setattr(yi, "_fetch_uid_batch", lambda *a, **k: {})
    g._run_job("job-1")
    job = _job(env)
    # 4 fallas definitivas de 12 (> 2 %): el vigilante o el cierre parcial dejan el
    # trabajo reanudable, nunca completado, y nada se pierde.
    assert job["status"] in {"paused", "failed"}
    assert job["metadata"].get("resumable") is True
    assert len(set(_stored(env))) == len(UIDS) - 4
