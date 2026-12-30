"""DON-102: inicio idempotente, middleware sin disfrazar errores, reintentos
IMAP por mensaje, motivo saneado, vigilante y entorno de incidentes.

Datos sintéticos; no se conecta a buzones ni bases reales.
"""
from __future__ import annotations

import imaplib
import ssl
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.middleware import authentication_context as ac
from app.middleware.authentication_context import AuthenticationContextMiddleware
from app.services import guided_import_job_service as g
from app.services import resilience
from app.services import system_incident_service as incidents
from app.services import yahoo_import as yi
from app.services import yahoo_imap
from app.services.yahoo_imap import YahooImapError
from tests.fake_supabase import FakeSupabase, UniqueViolation
from tests.test_paquete_h_escala_motor import _Server


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(g.time, "sleep", lambda *_: None)
    monkeypatch.setattr(yi, "_imap_sleep", lambda *_: None)


# ------------------------------------------------------------------ inicio idempotente
ACCOUNT = {"id": "acc-1", "workspace_id": "ws-1", "provider": "yahoo", "email": "usuario@yahoo.com"}
BLOCKING = ("queued", "running", "paused", "interrupted")


class _ApiError(Exception):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def _start_env(monkeypatch, rows=None):
    db = FakeSupabase({"gmail_sync_jobs": list(rows or [])})
    original_unique = db._check_unique

    def unique(table, row, existing):
        original_unique(table, row, existing)
        if table == "gmail_sync_jobs" and row.get("status") in BLOCKING:
            for other in existing:
                if (other.get("id") != row.get("id") and other.get("account_id") == row.get("account_id")
                        and other.get("status") in BLOCKING):
                    raise UniqueViolation('duplicate key value violates unique constraint "uq_gmail_sync_jobs_active_account" (23505)')

    db._check_unique = unique

    class Storage:
        client = db

    started: list[str] = []
    race = {"on": False}
    monkeypatch.setattr(g, "_storage", lambda: Storage())
    monkeypatch.setattr(g, "_start_thread", lambda job_id: started.append(job_id) or True)
    monkeypatch.setattr(g, "history_days_for_mailbox", lambda *a, **k: 90)
    monkeypatch.setattr(g, "_yahoo_secret", lambda a: ("usuario@yahoo.com", "sintetica", False))
    monkeypatch.setattr(g, "is_yahoo_provider", lambda a: True)
    monkeypatch.setattr(g, "is_icloud_provider", lambda a: False)
    monkeypatch.setattr(g, "is_microsoft_provider", lambda a: False)

    def snapshot(*a, **k):
        # Mientras se inventaría, otra petición crea el trabajo (carrera real).
        if race["on"] and not db.tables["gmail_sync_jobs"]:
            db.tables["gmail_sync_jobs"].append({
                "id": "job-otro", "account_id": "acc-1", "workspace_id": "ws-1", "status": "running",
                "mode": "historical", "metadata": {"guided_import": True, "guided_mode": "initial"},
            })
        return {
            "query": "yahoo:history", "eligible_messages": 2, "history_days": 90,
            "period_start_local": "", "period_end_local": "", "timezone": "America/Chihuahua",
            "yahoo_refs": [yahoo_imap.encode_yahoo_ref("INBOX", "1"), yahoo_imap.encode_yahoo_ref("INBOX", "2")],
        }

    monkeypatch.setattr(g, "yahoo_initial_snapshot", snapshot)
    monkeypatch.setattr(g, "apply_initial_ref_cap", lambda refs, account: (list(refs), {}))
    return SimpleNamespace(db=db, started=started, race=race)


def test_double_start_race_returns_existing_job_as_reused(monkeypatch):
    env = _start_env(monkeypatch)
    env.race["on"] = True
    result = g.start_guided_import(account=dict(ACCOUNT), mode="initial")
    assert result["reused"] is True
    assert result["id"] == "job-otro"
    assert len(env.db.tables["gmail_sync_jobs"]) == 1
    assert env.started == ["job-otro"]


def test_start_conflict_with_paused_job_resumes_it_when_user_asks(monkeypatch):
    paused = {
        "id": "job-pausado", "account_id": "acc-1", "workspace_id": "ws-1", "status": "paused",
        "mode": "historical",
        "metadata": {"guided_import": True, "guided_mode": "initial", "partial": False, "resumable": False},
    }
    env = _start_env(monkeypatch, rows=[paused])
    monkeypatch.setattr(g, "_find_resumable_job", lambda *a, **k: None)
    result = g.start_guided_import(account=dict(ACCOUNT), mode="initial")
    # Pedido explícito del usuario: el trabajo pausado se reanuda, no se devuelve tal cual.
    assert result["id"] == "job-pausado"
    assert result.get("resumed") is True
    assert env.db.tables["gmail_sync_jobs"][0]["status"] == "queued"
    assert env.started == ["job-pausado"]
    assert len(env.db.tables["gmail_sync_jobs"]) == 1


def test_start_insert_transient_error_after_commit_reuses_committed_row(monkeypatch):
    env = _start_env(monkeypatch)
    db = env.db
    original_table = db.table
    state = {"failed": False}

    def table(name):
        query = original_table(name)
        if name == "gmail_sync_jobs":
            original_execute = query.execute

            def execute():
                result = original_execute()
                if query.op == "insert" and not state["failed"]:
                    state["failed"] = True
                    raise httpx.RemoteProtocolError("Server disconnected")
                return result

            query.execute = execute
        return query

    db.table = table
    result = g.start_guided_import(account=dict(ACCOUNT), mode="initial")
    assert result["reused"] is True
    assert len(db.tables["gmail_sync_jobs"]) == 1


def test_start_normal_creates_one_job(monkeypatch):
    env = _start_env(monkeypatch)
    result = g.start_guided_import(account=dict(ACCOUNT), mode="initial")
    assert result["reused"] is False
    assert len(env.started) == 1


def test_unique_violation_detection():
    assert resilience.is_unique_violation(UniqueViolation("duplicate key"))
    assert resilience.is_unique_violation(_ApiError("conflict", code="23505"))
    assert resilience.is_unique_violation(_ApiError("{'code': '23505'}"))
    wrapped = RuntimeError("fallo")
    wrapped.__cause__ = UniqueViolation("duplicate key value")
    assert resilience.is_unique_violation(wrapped)
    assert not resilience.is_unique_violation(ValueError("otro"))


# ------------------------------------------------------------------ middleware
class _User:
    donexto_verified = True


def _app(monkeypatch, endpoint, auth_error=None):
    def auth(_request):
        if auth_error:
            raise auth_error
        return _User()

    monkeypatch.setattr(ac, "authenticate_request", auth)
    monkeypatch.setattr(ac, "resolve_workspace_context", lambda request, user: object())
    monkeypatch.setattr(ac, "set_request_context", lambda ctx: "tok")
    monkeypatch.setattr(ac, "reset_request_context", lambda tok: None)
    app = FastAPI()
    app.add_api_route("/gmail/import/start", endpoint, methods=["POST"])
    app.add_middleware(AuthenticationContextMiddleware)
    return TestClient(app, raise_server_exceptions=False)


def test_endpoint_exception_is_not_masked_as_identity_error(monkeypatch, caplog):
    def boom():
        raise UniqueViolation("duplicate key value violates unique constraint")

    client = _app(monkeypatch, boom)
    response = client.post("/gmail/import/start")
    assert response.status_code == 500
    assert "identity_error" not in response.text
    assert "contexto seguro" not in response.text
    assert "UniqueViolation" in caplog.text
    assert "endpoint exception" in caplog.text


def test_identity_failure_still_returns_identity_error(monkeypatch):
    client = _app(monkeypatch, lambda: {"ok": True}, auth_error=RuntimeError("supabase caído"))
    response = client.post("/gmail/import/start")
    assert response.status_code == 500
    assert response.json()["detail"]["status"] == "identity_error"


def test_identity_http_errors_keep_their_status(monkeypatch):
    client = _app(monkeypatch, lambda: {"ok": True}, auth_error=HTTPException(status_code=401, detail="no"))
    assert client.post("/gmail/import/start").status_code == 401


def test_endpoint_http_exception_keeps_status(monkeypatch):
    def bad():
        raise HTTPException(status_code=422, detail={"status": "invalid_guided_import"})

    client = _app(monkeypatch, bad)
    assert client.post("/gmail/import/start").status_code == 422


# ------------------------------------------------------------------ IMAP por mensaje
def _imap_env(monkeypatch):
    server = _Server()
    db = FakeSupabase({"communication_messages": [], "communication_threads": []})
    monkeypatch.setattr(yi, "_open_mailbox_client", server.open)
    monkeypatch.setattr(yi, "_prepare_imap_secret", lambda e, p, **k: (e, p))
    monkeypatch.setattr(yi, "OAuthStorage", lambda: SimpleNamespace(client=db))
    monkeypatch.setattr(yi, "_get_or_create_thread", lambda **kw: {"id": "thread-1"})
    monkeypatch.delenv("IMAP_RECONNECT_BACKOFF_SECONDS", raising=False)
    return server, db


def _sync():
    refs = [yahoo_imap.encode_yahoo_ref("INBOX", u) for u in ("3", "2", "1")]
    return yi.sync_yahoo_page(
        account={"id": "acc-1", "workspace_id": "ws-1", "email": "usuario@yahoo.com"},
        app_password="sintetica", refs=refs, offset=0, batch_size=80,
    )


def _flaky_fetch(monkeypatch, failures, error_factory):
    """Falla las primeras lecturas individuales del UID 2."""
    original = yi._fetch_uid_message
    state = {"left": failures, "calls": 0}

    def fetch(client, uid, *a, **k):
        if uid == "2":
            state["calls"] += 1
            if state["left"] > 0:
                state["left"] -= 1
                raise error_factory()
        return original(client, uid, *a, **k)

    monkeypatch.setattr(yi, "_fetch_uid_message", fetch)
    monkeypatch.setattr(yi, "_fetch_uid_batch", lambda *a, **k: {})
    return state


def _yahoo_empty():
    err = YahooImapError("Yahoo no devolvió el mensaje 2.", code="imap_failed")
    err.__cause__ = yi.ImapStructureError("sin respuesta")
    return err


def test_transient_message_failure_is_retried_and_not_counted(monkeypatch):
    server, db = _imap_env(monkeypatch)
    state = _flaky_fetch(monkeypatch, 2, _yahoo_empty)
    result = _sync()
    assert result["errors"] == 0
    assert result["inserted"] == 3
    assert result["fetch_retries_recovered"] >= 1
    assert state["calls"] >= 3
    # DON-101: si la conexión sigue abierta, el reintento usa la misma sesión
    # (volver a iniciar sesión por mensaje provocaba "[LIMIT] LOGIN Rate limit hit").
    assert len(server.connections) == 1


def test_message_failing_retries_is_recovered_in_later_pass(monkeypatch):
    server, db = _imap_env(monkeypatch)
    # Con hasta 5 intentos por mensaje, 3 fallas transitorias se recuperan en el mismo mensaje.
    _flaky_fetch(monkeypatch, 3, _yahoo_empty)
    result = _sync()
    assert result["errors"] == 0
    assert result["inserted"] == 3
    # DON-101: máximo 3 intentos por mensaje; la 3.ª falla pasa a la pasada posterior.
    assert result["later_pass_refs"] >= 1
    assert result["pending_retry_refs"] == []


def test_definitive_failure_stores_sanitized_reason_and_stays_retriable(monkeypatch):
    server, db = _imap_env(monkeypatch)

    def throttled():
        return YahooImapError(
            "NO [UNAVAILABLE] temporary failure for usuario@yahoo.com 'asunto privado'", code="imap_failed"
        )

    _flaky_fetch(monkeypatch, 99, throttled)
    result = _sync()
    assert result["errors"] == 1
    assert result["inserted"] == 2
    failure = result["download_failures"][0]
    assert failure["uid"] == "2"
    assert failure["stage"] == "fetch_or_parse"
    assert failure["error_type"] == "YahooImapError"
    assert failure["imap_response"] == "UNAVAILABLE"
    assert failure["later_pass"] is True
    text = str(failure) + str(result["error_details"])
    assert "usuario@yahoo.com" not in text
    assert "asunto privado" not in text
    assert result["pending_retry_refs"] == [yahoo_imap.encode_yahoo_ref("INBOX", "2")]
    stored = {m["external_message_id"] for m in db.tables["communication_messages"]}
    assert "yahoo:INBOX:2" not in stored


def test_non_transient_message_error_is_counted_once_without_later_pass(monkeypatch):
    server, db = _imap_env(monkeypatch)
    _flaky_fetch(monkeypatch, 99, lambda: ValueError("dato inválido"))
    result = _sync()
    assert result["errors"] == 1
    assert result["later_pass_refs"] == 0
    assert result["download_failures"][0]["error_type"] == "ValueError"


@pytest.mark.parametrize("error", [
    ConnectionResetError("reset"),
    TimeoutError("timed out"),
    imaplib.IMAP4.abort("BYE"),
    ssl.SSLEOFError("eof"),
])
def test_transient_imap_classification(error):
    assert resilience.is_transient_imap_error(error)


def test_bye_and_throttle_text_are_transient():
    assert resilience.is_transient_imap_error(imaplib.IMAP4.error("BYE Server logging out"))
    assert resilience.is_transient_imap_error(YahooImapError("NO [LIMIT] Too many simultaneous connections"))
    assert not resilience.is_transient_imap_error(ValueError("dato inválido"))


# ------------------------------------------------------------------ vigilante
def test_watchdog_counts_only_definitive_download_errors():
    base = {"cases_processed": 100, "messages_inserted": 100, "messages_found": 100}
    recovered = {**base, "metadata": {"download_errors": 0, "fetch_retries_recovered": 5, "later_pass_refs": 3}}
    assert g.watchdog_error_rate_exceeded(recovered) is False
    definitive = {**base, "metadata": {"download_errors": 3}}
    assert g.watchdog_error_rate_exceeded(definitive) is True
    assert "definitivos" in g._watchdog_counts.__doc__


# ------------------------------------------------------------------ incidentes
def test_incident_environment_follows_railway(monkeypatch):
    for key in ("HMS_ENVIRONMENT", "RAILWAY_ENVIRONMENT_NAME", "RAILWAY_ENVIRONMENT",
                "RAILWAY_ENVIRONMENT_ID", "RAILWAY_PROJECT_ID", "RAILWAY_SERVICE_ID"):
        monkeypatch.delenv(key, raising=False)
    assert incidents.runtime_environment() == "development"
    monkeypatch.setenv("RAILWAY_ENVIRONMENT_NAME", "production")
    assert incidents.runtime_environment() == "production"
    monkeypatch.delenv("RAILWAY_ENVIRONMENT_NAME")
    monkeypatch.setenv("RAILWAY_SERVICE_ID", "svc")
    assert incidents.runtime_environment() == "production"


def test_record_incident_writes_runtime_environment(monkeypatch):
    db = FakeSupabase({"system_incidents": []})

    class Storage:
        client = db

    monkeypatch.setattr(incidents, "OAuthStorage", Storage)
    monkeypatch.setattr(incidents, "get_request_context_or_none", lambda: None)
    monkeypatch.setenv("RAILWAY_ENVIRONMENT_NAME", "production")
    incidents.record_incident(component="backend/api", event_type="http_5xx", summary="x")
    assert db.tables["system_incidents"][0]["environment"] == "production"
