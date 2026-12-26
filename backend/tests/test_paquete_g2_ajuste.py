"""Pruebas unitarias y de regresión sintéticas — Paquete G2 (0 incidencias + ~100% exactitud).

Sin datos personales reales ni secretos: todos los correos, dominios e IDs son sintéticos.
"""
from __future__ import annotations

import os

os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "test-service-role-key")

import threading
import time
from types import SimpleNamespace
from unittest import mock

import pytest

from app.services import (
    case_engine,
    conc01_fenced_writes,
    payment_signals,
    safe_case_classifier,
)


# ---------------------------------------------------------------------------
# Bloque 1 — 0 incidencias y 0 mensajes atorados en 'classifying'
# ---------------------------------------------------------------------------


class _FakeTableQuery:
    def __init__(self, store: dict[str, dict], table: str, mode: str, payload=None):
        self.store = store
        self.table = table
        self.mode = mode
        self.payload = payload
        self.filters: list[tuple[str, str, object]] = []

    def select(self, *_a, **_kw):
        return self

    def eq(self, col: str, val: object):
        self.filters.append(("eq", col, val))
        return self

    def in_(self, col: str, vals: list):
        self.filters.append(("in", col, list(vals)))
        return self

    def or_(self, *_a, **_kw):
        return self

    def order(self, *_a, **_kw):
        return self

    def limit(self, *_a, **_kw):
        return self

    def gte(self, *_a, **_kw):
        return self

    def lte(self, *_a, **_kw):
        return self

    def neq(self, *_a, **_kw):
        return self

    def is_(self, *_a, **_kw):
        return self

    def _matches(self, row: dict) -> bool:
        for op, col, val in self.filters:
            if op == "eq" and row.get(col) != val:
                return False
            if op == "in" and row.get(col) not in val:
                return False
        return True

    def execute(self):
        if self.table != "communication_messages":
            return SimpleNamespace(data=[])
        if self.mode == "select":
            return SimpleNamespace(data=[dict(r) for r in self.store.values() if self._matches(r)])
        if self.mode == "update":
            updated = []
            for row in self.store.values():
                if self._matches(row):
                    row.update(self.payload)
                    updated.append(dict(row))
            return SimpleNamespace(data=updated)
        return SimpleNamespace(data=[])


class _FakeWorkerClient:
    def __init__(self, parent: "_FakeMultiThreadClient", worker_idx: int):
        self.parent = parent
        self.worker_idx = worker_idx
        self.closed = False

    def table(self, name: str):
        parent = self.parent

        class _T:
            def select(self, *a, **kw):
                return _FakeTableQuery(parent.messages, name, "select")

            def update(self, payload, **_kw):
                return _FakeTableQuery(parent.messages, name, "update", payload)

        return _T()

    def close(self):
        self.closed = True


class _FakeMultiThreadClient:
    def __init__(self, messages: list[dict]):
        self.messages = {str(m["id"]): dict(m) for m in messages}
        self._lock = threading.Lock()
        self.worker_clients: list[_FakeWorkerClient] = []

    def new_worker_client(self) -> _FakeWorkerClient:
        with self._lock:
            wc = _FakeWorkerClient(self, len(self.worker_clients) + 1)
            self.worker_clients.append(wc)
            return wc

    def table(self, name: str):
        parent = self

        class _T:
            def select(self, *a, **kw):
                return _FakeTableQuery(parent.messages, name, "select")

            def update(self, payload, **_kw):
                return _FakeTableQuery(parent.messages, name, "update", payload)

        return _T()


def test_g2_1_sequential_fallback_retry_and_claim_release(monkeypatch):
    """Respaldo secuencial: (a) no crea clientes ni hilos adicionales,
    (b) fallo transitorio después del commit NO suma a errors,
    (c) fallo transitorio recuperado en reintento NO suma a errors,
    (d) fallo persistente libera la reserva y NO deja el mensaje en 'classifying'."""
    msgs = [
        {
            "id": f"m-{i}",
            "account_id": "acc-1",
            "workspace_id": "ws-1",
            "sender": f"newsletter{i}@promo.ejemplo.test",
            "subject": f"Oferta semanal {i}",
            "body_text": "Descuento exclusivo de temporada",
            "labels": ["CATEGORY_PROMOTIONS"],
            "case_processed": False,
            "received_at": f"2026-12-01T10:0{i}:00Z",
        }
        for i in range(6)
    ]
    fake_db = _FakeMultiThreadClient(msgs)
    monkeypatch.setenv("BATCH_CLASSIFY_ENABLED", "true")
    monkeypatch.setenv("BATCH_CLASSIFY_COMMIT_WORKERS", "4")
    monkeypatch.setenv("BATCH_COMMIT_RPC_ENABLED", "false")
    monkeypatch.setattr(safe_case_classifier.time, "sleep", lambda _s: None)

    seen_clients_by_thread: dict[int, set[int]] = {}
    attempts_by_msg: dict[str, int] = {}
    lock = threading.Lock()

    def _fake_commit(worker_client, message_id, token, ops, *, workspace_id, account_id):
        tid = threading.get_ident()
        with lock:
            seen_clients_by_thread.setdefault(tid, set()).add(id(worker_client))
            attempts_by_msg[message_id] = attempts_by_msg.get(message_id, 0) + 1
            attempt = attempts_by_msg[message_id]
        # El respaldo usa el cliente existente, en el mismo hilo.
        assert worker_client is fake_db
        time.sleep(0.01)

        if message_id == "m-1" and attempt == 1:
            # Simula HTTP 200 en Postgres seguido de corte de lectura en httpx
            fake_db.messages[message_id].update(ops[0]["set"])
            raise RuntimeError("httpx.ReadError: connection reset after commit")

        if message_id == "m-1" and attempt > 1:
            raise conc01_fenced_writes.ClaimLost("ya confirmado")

        if message_id == "m-2" and attempt == 1:
            # Simula fallo transitorio antes de guardar: el intento 2 debe triunfar
            raise RuntimeError("httpx.RemoteProtocolError: transient")

        if message_id == "m-3":
            # Simula fallo persistente en los 3 intentos: debe liberar la reserva
            raise RuntimeError("httpx.ConnectError: persistent network error")

        fake_db.messages[message_id]["case_processed"] = True
        fake_db.messages[message_id]["triage_category"] = "promotional"
        fake_db.messages[message_id]["triage_reason"] = "ok"
        return {"status": "ok"}

    monkeypatch.setattr(conc01_fenced_writes, "commit_fenced", _fake_commit)
    monkeypatch.setattr(safe_case_classifier, "_region_summary_for_batch", lambda *a, **kw: None)
    monkeypatch.setattr(
        "app.services.oauth_storage.OAuthStorage",
        lambda: SimpleNamespace(
            client=fake_db,
            get_account=lambda aid: {
                "id": aid,
                "workspace_id": "ws-1",
                "email_address": "dueno@ejemplo.test",
            },
        ),
    )

    result = safe_case_classifier.classify_pending_messages(
        account_id="acc-1",
        workspace_id="ws-1",
        limit=100,
    )

    # (a) Sin clientes adicionales ni hilos concurrentes.
    assert fake_db.worker_clients == []
    assert set(seen_clients_by_thread) == {threading.get_ident()}

    # (b) y (c) m-1 (guardado antes del corte) y m-2 (reintento exitoso) contaron como OK.
    # Tras agotar reintentos en m-3 se detiene el respaldo para no saturar Supabase.
    assert result["without_case"] == 3
    assert result["errors"] == 3
    for mid in ("m-4", "m-5"):
        assert fake_db.messages[mid]["triage_category"] == "unreviewed"
        assert fake_db.messages[mid]["case_processed"] is False
    assert attempts_by_msg["m-1"] == 2  # El reintento fenced reconoce el commit previo
    assert attempts_by_msg["m-2"] == 2
    assert attempts_by_msg["m-3"] == 3

    # (d) m-3 NO quedó atorado en 'classifying'
    assert fake_db.messages["m-3"]["triage_category"] == "unreviewed"
    assert fake_db.messages["m-3"]["triage_reason"] is None
    assert fake_db.messages["m-3"]["case_processed"] is False


# ---------------------------------------------------------------------------
# Bloque 2 — Eliminar falso positivo de cursor[bot] / PRs de GitHub
# ---------------------------------------------------------------------------


def test_g2_2_github_pr_bot_notifications_never_trigger_payment_case():
    cases = [
        (
            "cursor[bot] <notifications@github.com>",
            "Re: [org-ejemplo/mi-app] fix: pago no autorizado en cobros (PR #201)",
            "cursor[bot] left a comment: revisa la regla de pago no autorizado.",
        ),
        (
            "github-actions[bot] <notifications@github.com>",
            "[org-ejemplo/mi-app] Run failed: test payment failed",
            "Workflow run failed while testing unpaid invoice handling.",
        ),
        (
            "dependabot[bot] <notifications@github.com>",
            "[org-ejemplo/mi-app] Bump stripe from 1.0 to 2.0 (PR #88)",
            "Fixes payment failed error in SDK.",
        ),
        (
            "Dev Team <notifications@github.com>",
            "Re: [org-ejemplo/mi-app] Trial Plan Alert tests (PR #99)",
            "Your trial has expired test fixture.",
        ),
    ]
    for sender, subject, body in cases:
        short_text = f"{subject}\n{body}"
        assert not payment_signals.payment_failed(short_text, sender=sender, subject=subject)
        assert not payment_signals.service_pause_or_trial_alert(short_text, sender=sender, subject=subject)
        cat, _score, _reason, actionable = safe_case_classifier.classify_message(
            {
                "id": "gh-pr-1",
                "sender": sender,
                "subject": subject,
                "body_text": body,
                "labels": ["INBOX"],
            },
            existing_case=None,
        )
        assert actionable is False, f"No debía abrir caso para {sender} / {subject} (cat={cat})"


def test_g2_2_real_github_billing_and_security_still_open_cases():
    # Facturación real de GitHub sigue abriendo caso de pago
    cat_bill, _s, _r, act_bill = safe_case_classifier.classify_message(
        {
            "id": "gh-bill-1",
            "sender": "GitHub Billing <billing@github.com>",
            "subject": "Payment failed for your GitHub subscription",
            "body_text": "We couldn't process your payment. Please update your payment method.",
            "labels": ["INBOX"],
        },
        existing_case=None,
    )
    assert cat_bill == "action_required" and act_bill is True

    # Alerta real de seguridad de GitHub (token/OAuth) sigue abriendo caso
    cat_sec, _s2, _r2, act_sec = safe_case_classifier.classify_message(
        {
            "id": "gh-sec-1",
            "sender": "GitHub <noreply@github.com>",
            "subject": "[GitHub] A fine-grained personal access token has been added to your account",
            "body_text": "A fine-grained personal access token was added to your account.",
            "labels": ["INBOX"],
        },
        existing_case=None,
    )
    assert cat_sec == "action_required" and act_sec is True


# ---------------------------------------------------------------------------
# Bloque 3 — Paridad en _find_case_in_preloaded + unificación de casos partidos
# ---------------------------------------------------------------------------


def test_g2_3_google_oauth_github_oauth_and_railway_trial_event_keys_unify():
    # Google OAuth: asunto con y sin correo + variantes de nombre de app ("Grok" vs "Grok Bot", "Yahoo" vs "Yahoo Mail")
    ek_grok_1 = case_engine.event_key_for(
        "no-reply@accounts.google.com",
        "Alerta de seguridad\nPermitiste que Grok acceda a tu Cuenta de Google",
        recipient_emails=["usuario@ejemplo.test"],
    )
    ek_grok_2 = case_engine.event_key_for(
        "no-reply@accounts.google.com",
        "Alerta de seguridad para usuario@ejemplo.test\nPermitiste que Grok Bot acceda a tu Cuenta de Google",
        recipient_emails=["usuario@ejemplo.test"],
    )
    assert ek_grok_1 is not None and ek_grok_2 is not None
    assert ek_grok_1[0] == ek_grok_2[0]
    assert ek_grok_1[1] >= 180

    ek_yahoo_1 = case_engine.event_key_for(
        "no-reply@accounts.google.com",
        "Alerta de seguridad\nPermitiste que Yahoo acceda a tu Cuenta de Google",
        recipient_emails=["usuario@ejemplo.test"],
    )
    ek_yahoo_2 = case_engine.event_key_for(
        "no-reply@accounts.google.com",
        "Security alert for usuario@ejemplo.test\nYou granted Yahoo Mail access to your Google Account",
        recipient_emails=["usuario@ejemplo.test"],
    )
    assert ek_yahoo_1 is not None and ek_yahoo_2 is not None
    assert ek_yahoo_1[0] == ek_yahoo_2[0]
    assert ek_yahoo_1[0] != ek_grok_1[0]

    # GitHub token + third-party OAuth/GitHub app (Resend) comparten el mismo event_key
    ek_gh_pat = case_engine.event_key_for(
        "noreply@github.com",
        "[GitHub] A fine-grained personal access token has been added to your account",
    )
    ek_gh_oauth = case_engine.event_key_for(
        "noreply@github.com",
        "[GitHub] A third-party OAuth application (Resend) was added to your account",
    )
    ek_gh_app = case_engine.event_key_for(
        "noreply@github.com",
        "[GitHub] A third-party GitHub application (Resend) was authorized for your account",
    )
    assert ek_gh_pat is not None and ek_gh_oauth is not None and ek_gh_app is not None
    assert ek_gh_pat[0] == ek_gh_oauth[0] == ek_gh_app[0] == "github.com:security_token"
    assert ek_gh_pat[1] >= 180

    # Railway Trial Plan Alert: dos avisos distintos comparten el mismo event_key
    ek_rw_1 = case_engine.event_key_for(
        "no-reply@railway.app",
        "Trial Plan Alert\nYour free trial ends soon. Upgrade to keep projects running.",
    )
    ek_rw_2 = case_engine.event_key_for(
        "no-reply@railway.app",
        "Trial Plan Alert\nYour Railway Trial Plan has expired.",
    )
    assert ek_rw_1 is not None and ek_rw_2 is not None
    assert ek_rw_1[0] == ek_rw_2[0] == "railway.app:trial_alert"


def test_g2_3_find_case_in_preloaded_parity_event_key_and_outbound_followup():
    open_cases = [
        {
            "id": "case-oauth-1",
            "workspace_id": "ws-1",
            "account_id": "acc-1",
            "primary_thread_id": "th-oauth-1",
            "normalized_subject": "alerta de seguridad",
            "requester_email": "no-reply@accounts.google.com",
            "opened_at": "2026-08-01T10:00:00Z",
            "last_activity_at": "2026-08-01T10:00:00Z",
            "metadata": {
                "event_key": "google.com:security_access:usuario-ejemplo-test:grok",
                "event_recipients": ["usuario@ejemplo.test"],
            },
        },
        {
            "id": "case-soporte-1",
            "workspace_id": "ws-1",
            "account_id": "acc-1",
            "primary_thread_id": "th-soporte-1",
            "normalized_subject": "acceso a cuenta de correo soporte",
            "requester_email": "soporte@proveedor.test",
            "opened_at": "2026-12-01T10:00:00Z",
            "last_activity_at": "2026-12-05T10:00:00Z",
            "metadata": {},
        },
    ]

    # 1. Emparejamiento por event_key en caché precargado (>30 días, dentro de 180 días)
    found_ek = safe_case_classifier._find_case_in_preloaded(
        open_cases=open_cases,
        reply_case_map={},
        account_id="acc-1",
        workspace_id="ws-1",
        thread_id="th-oauth-2",
        normalized_subject="alerta de seguridad para usuario@ejemplo.test",
        reply_ids=[],
        sender_email="no-reply@accounts.google.com",
        evidence_text="Alerta de seguridad\nPermitiste que Grok acceda a tu Cuenta de Google",
        received_at="2026-11-20T10:00:00Z",
        event_key="google.com:security_access:usuario-ejemplo-test:grok",
        window_days=180,
        recipient_emails=["usuario@ejemplo.test"],
    )
    assert found_ek is not None
    assert found_ek["id"] == "case-oauth-1"
    assert found_ek["_link_mechanism"] == "event_key"

    # 2. Seguimiento enviado por el dueño (outbound) con mismo asunto y destinatario del caso
    found_out = safe_case_classifier._find_case_in_preloaded(
        open_cases=open_cases,
        reply_case_map={},
        account_id="acc-1",
        workspace_id="ws-1",
        thread_id="th-sent-followup-diferente",
        normalized_subject="acceso a cuenta de correo soporte",
        reply_ids=[],
        sender_email="dueno@ejemplo.test",
        evidence_text="Re: Acceso a cuenta de correo soporte\nPor favor confirmen si ya habilitaron el acceso.",
        received_at="2026-12-06T12:00:00Z",
        recipient_emails=["ayuda@proveedor.test"],
        is_outbound=True,
    )
    assert found_out is not None
    assert found_out["id"] == "case-soporte-1"

    # 3. Respuesta de soporte en un hilo ya abierto se vincula al caso en vez de quedar suelta en review
    cat_rep, _sc, _rs, act_rep = safe_case_classifier.classify_message(
        {
            "id": "m-soporte-reply",
            "sender": "Agente Soporte <soporte@proveedor.test>",
            "subject": "Re: Acceso a cuenta de correo soporte",
            "body_text": "Por el momento no podemos aprobar tu solicitud de acceso.",
            "labels": ["INBOX", "CATEGORY_PERSONAL"],
        },
        existing_case={**open_cases[1], "_link_mechanism": "thread"},
    )
    assert act_rep is True, f"Respuesta en hilo de caso abierto debía vincularse (cat={cat_rep})"


def test_g2_3_same_batch_cache_sync_prevents_splitting_within_batch(monkeypatch):
    """Cuando el 1.er mensaje del lote crea un caso, el 2.º mensaje del mismo tema/hilo
    en el MISMO lote encuentra el caso recién creado en el caché precargado."""
    msgs = [
        {
            "id": "m-batch-1",
            "account_id": "acc-1",
            "workspace_id": "ws-1",
            "thread_id": "th-rw-1",
            "internet_message_id": "<rw-1@railway.app>",
            "sender": "Railway <no-reply@railway.app>",
            "subject": "Trial Plan Alert",
            "body_text": "Your free trial ends soon. Upgrade now.",
            "labels": ["INBOX"],
            "case_processed": False,
            "received_at": "2026-12-10T10:00:00Z",
        },
        {
            "id": "m-batch-2",
            "account_id": "acc-1",
            "workspace_id": "ws-1",
            "thread_id": "th-rw-2",
            "internet_message_id": "<rw-2@railway.app>",
            "sender": "Railway <no-reply@railway.app>",
            "subject": "Trial Plan Alert",
            "body_text": "Your Railway Trial Plan has expired.",
            "labels": ["INBOX"],
            "case_processed": False,
            "received_at": "2026-12-12T10:00:00Z",
        },
    ]
    fake_db = _FakeMultiThreadClient(msgs)
    monkeypatch.setenv("BATCH_CLASSIFY_ENABLED", "true")
    monkeypatch.setenv("BATCH_CLASSIFY_COMMIT_WORKERS", "1")

    seen_existing_ids: list[str | None] = []

    def _fake_process_message(*, client, workspace_id, account_id, message, triage_category, escalate=True):
        if message["id"] == "m-batch-1":
            created_case = {
                "id": "case-rw-1",
                "workspace_id": workspace_id,
                "account_id": account_id,
                "primary_thread_id": "th-rw-1",
                "normalized_subject": "trial plan alert",
                "requester_email": "no-reply@railway.app",
                "opened_at": "2026-12-10T10:00:00Z",
                "last_activity_at": "2026-12-10T10:00:00Z",
                "metadata": {"event_key": "railway.app:trial_alert"},
            }
            return created_case, "created"
        return {"id": "case-rw-1"}, "linked"

    orig_classify = safe_case_classifier.classify_message

    def _spy_classify(msg, *, existing_case, **kw):
        seen_existing_ids.append(existing_case["id"] if existing_case else None)
        return orig_classify(msg, existing_case=existing_case, **kw)

    monkeypatch.setattr(case_engine, "process_message", _fake_process_message)
    monkeypatch.setattr(safe_case_classifier, "classify_message", _spy_classify)
    monkeypatch.setattr(conc01_fenced_writes, "commit_fenced", lambda *a, **kw: {"status": "ok"})
    monkeypatch.setattr(safe_case_classifier, "_region_summary_for_batch", lambda *a, **kw: None)
    monkeypatch.setattr(
        "app.services.oauth_storage.OAuthStorage",
        lambda: SimpleNamespace(
            client=fake_db,
            get_account=lambda aid: {
                "id": aid,
                "workspace_id": "ws-1",
                "email_address": "dueno@ejemplo.test",
            },
        ),
    )

    res = safe_case_classifier.classify_pending_messages(
        account_id="acc-1",
        workspace_id="ws-1",
        limit=100,
    )
    assert res["created_cases"] == 1
    assert res["linked_cases"] == 1
    assert seen_existing_ids == [None, "case-rw-1"]


# ---------------------------------------------------------------------------
# Bloque 4 — 3 falsos negativos reales + credenciales de Google como 'notice'
# ---------------------------------------------------------------------------


def test_g2_4_youtube_paused_membership_detected_before_social():
    for subject, body in (
        (
            "Se pausó tu membresía de YouTube Premium",
            "Tu membresía de YouTube Premium se pausó porque no pudimos cobrarla.",
        ),
        (
            "Tu membresía de YouTube Premium está pausada",
            "Revisa tu suscripción para seguir viendo videos sin anuncios.",
        ),
        (
            "Your YouTube Premium membership has been paused",
            "Your membership has been paused. Check your billing settings.",
        ),
    ):
        cat, _sc, _rs, actionable = safe_case_classifier.classify_message(
            {
                "id": "yt-pause-1",
                "sender": "YouTube <no-reply@youtube.com>",
                "subject": subject,
                "body_text": body,
                "labels": ["INBOX", "CATEGORY_SOCIAL"],
            },
            existing_case=None,
        )
        assert cat == "action_required" and actionable is True, f"Falló para {subject}"


def test_g2_4_railway_expired_trial_plan_alert_detected_before_automated():
    cat, _sc, _rs, actionable = safe_case_classifier.classify_message(
        {
            "id": "rw-trial-1",
            "sender": "Railway <no-reply@railway.app>",
            "subject": "Trial Plan Alert",
            "body_text": "Your Railway Trial Plan has expired and your services will be paused.",
            "labels": ["INBOX", "CATEGORY_UPDATES"],
        },
        existing_case=None,
    )
    assert cat == "action_required" and actionable is True


def test_g2_4_cursor_unrecognized_device_detected_opens_security_case():
    for subject, body in (
        (
            "Dispositivo No Reconocido Detectado",
            "Se inició sesión en tu cuenta desde un dispositivo no reconocido.",
        ),
        (
            "Unrecognized Device Detected",
            "A sign-in to your account occurred from an unrecognized device.",
        ),
    ):
        cat, _sc, _rs, actionable = safe_case_classifier.classify_message(
            {
                "id": "cur-dev-1",
                "sender": "Cursor <no-reply@mail.cursor.com>",
                "subject": subject,
                "body_text": body,
                "labels": ["INBOX"],
            },
            existing_case=None,
        )
        assert cat == "action_required" and actionable is True, f"Falló para {subject}"
        ek = case_engine.event_key_for("no-reply@mail.cursor.com", f"{subject}\n{body}")
        assert ek is not None and ek[0] == "cursor.com:security_alert"


def test_g2_4_google_credential_changes_stay_notice_without_case():
    """Decisión explícita de Héctor: cambios de credenciales de Google quedan solo como aviso (notice)."""
    notices = [
        (
            "Alerta de seguridad",
            "Se creó una contraseña de aplicación para acceder a tu Cuenta de Google.",
        ),
        (
            "Alerta de seguridad",
            "Se quitó una contraseña de aplicación de tu Cuenta de Google.",
        ),
        (
            "Alerta de seguridad",
            "Se agregó una llave de acceso a tu Cuenta de Google.",
        ),
        (
            "Alerta de seguridad",
            "Se cambió tu contraseña de Google recientemente.",
        ),
    ]
    for subject, body in notices:
        cat, _sc, _rs, actionable = safe_case_classifier.classify_message(
            {
                "id": "g-cred-1",
                "sender": "Google <no-reply@accounts.google.com>",
                "subject": subject,
                "body_text": body,
                "labels": ["INBOX"],
            },
            existing_case=None,
        )
        assert cat == "notice" and actionable is False, f"Debía quedar notice para: {body} (got {cat}, {actionable})"
