"""Pruebas unitarias y de regresión sintéticas — Paquete G (Velocidad + Detección de casos).

Sin datos personales reales ni secretos: todos los correos y dominios son sintéticos.
"""
from __future__ import annotations

import os
os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "test-service-role-key")

import email
import time
from types import SimpleNamespace
from unittest import mock

import pytest

from app.services import (
    attachment_meta,
    case_engine,
    conc01_fenced_writes,
    motor_paquete_d,
    payment_signals,
    safe_case_classifier,
    yahoo_imap,
    yahoo_import,
)
from app.services.message_rules_service import apply_active_rules_to_unprocessed_messages


# ---------------------------------------------------------------------------
# Bloque A — Velocidad
# ---------------------------------------------------------------------------


def test_a1_virtual_duplicate_gmail_folders_excluded():
    assert yahoo_imap.is_virtual_duplicate_imap_folder(
        "[Gmail]/Importantes", "\\HasNoChildren", mailbox_provider="gmail_imap"
    )
    assert yahoo_imap.is_virtual_duplicate_imap_folder(
        "[Gmail]/Destacados", "\\HasNoChildren", mailbox_provider="gmail_imap"
    )
    assert yahoo_imap.is_virtual_duplicate_imap_folder(
        "[Gmail]/Important", "\\Important", mailbox_provider="gmail_imap"
    )
    assert yahoo_imap.is_virtual_duplicate_imap_folder(
        "[Gmail]/Starred", "\\Flagged", mailbox_provider="gmail_imap"
    )
    assert yahoo_imap.is_virtual_duplicate_imap_folder(
        "[Gmail]/All Mail", "\\All", mailbox_provider="gmail_imap"
    )
    # Carpetas reales nunca se excluyen
    assert not yahoo_imap.is_virtual_duplicate_imap_folder(
        "INBOX", "\\Inbox", mailbox_provider="gmail_imap"
    )
    assert not yahoo_imap.is_virtual_duplicate_imap_folder(
        "[Gmail]/Enviados", "\\Sent", mailbox_provider="gmail_imap"
    )
    # Carpeta personalizada "Important" en otro proveedor sin bandera \Important no se excluye
    assert not yahoo_imap.is_virtual_duplicate_imap_folder(
        "Important", "\\HasNoChildren", mailbox_provider="yahoo"
    )


def test_a1_external_thread_id_uses_rfc5322_root_reference():
    msg_c = email.message_from_string(
        "Message-ID: <msg-c@ejemplo.test>\r\n"
        "In-Reply-To: <msg-b@ejemplo.test>\r\n"
        "References: <msg-a@ejemplo.test> <msg-b@ejemplo.test>\r\n"
        "Subject: Re: Re: Hilo largo\r\n\r\nHola"
    )
    msg_b = email.message_from_string(
        "Message-ID: <msg-b@ejemplo.test>\r\n"
        "In-Reply-To: <msg-a@ejemplo.test>\r\n"
        "References: <msg-a@ejemplo.test>\r\n"
        "Subject: Re: Hilo largo\r\n\r\nHola"
    )
    msg_a = email.message_from_string(
        "Message-ID: <msg-a@ejemplo.test>\r\n"
        "Subject: Hilo largo\r\n\r\nHola"
    )
    assert yahoo_import._external_thread_id(msg_a, "fb-a") == "msg-a@ejemplo.test"
    assert yahoo_import._external_thread_id(msg_b, "fb-b") == "msg-a@ejemplo.test"
    assert yahoo_import._external_thread_id(msg_c, "fb-c") == "msg-a@ejemplo.test"


def test_a3_bulk_thread_creation_and_attachment_batch():
    calls: list[tuple[str, str, int]] = []

    class _Query:
        def __init__(self, table_name: str, op: str, payload=None):
            self.table_name = table_name
            self.op = op
            self.payload = payload

        def execute(self):
            n = len(self.payload) if isinstance(self.payload, list) else 1
            calls.append((self.table_name, self.op, n))
            if self.table_name == "communication_threads" and isinstance(self.payload, list):
                return SimpleNamespace(
                    data=[
                        {"id": f"th-{i}", "external_thread_id": row["external_thread_id"]}
                        for i, row in enumerate(self.payload)
                    ]
                )
            return SimpleNamespace(data=self.payload if isinstance(self.payload, list) else [self.payload])

    class _Table:
        def __init__(self, name: str):
            self.name = name

        def insert(self, payload):
            return _Query(self.name, "insert", payload)

        def upsert(self, payload, on_conflict=None, ignore_duplicates=False, **_kw):
            assert on_conflict == "account_id,external_thread_id"
            assert ignore_duplicates is True
            return _Query(self.name, "upsert", payload)

    class _Client:
        def table(self, name: str):
            return _Table(name)

    db = _Client()
    staged = [
        (f"gmail_imap:INBOX:{i}", "inbox", f"tkey-{i}", f"Asunto {i}", "a@ejemplo.test", "2026-12-01T00:00:00Z", {})
        for i in range(10)
    ]
    cache: dict[str, dict] = {}
    yahoo_import._batch_create_missing_threads(db, "acc-1", "gmail_imap", staged, cache)
    assert len(cache) == 10
    assert calls == [("communication_threads", "upsert", 10)]

    metas = [
        (f"msg-{i}", [attachment_meta.AttachmentMeta(filename=f"doc{i}.pdf", mime_type="application/pdf", size=1024)])
        for i in range(5)
    ]
    saved = attachment_meta.persist_attachment_metadata_batch(db, metas)
    assert saved == 5
    assert calls[-1] == ("attachments", "insert", 5)


def test_a4_configurable_imap_page_and_chunk_sizes(monkeypatch):
    monkeypatch.delenv("IMAP_PAGE_SIZE", raising=False)
    monkeypatch.delenv("IMAP_FETCH_CHUNK", raising=False)
    assert yahoo_import.imap_page_size() == 80
    assert yahoo_import._fetch_chunk_size() == 40

    monkeypatch.setenv("IMAP_PAGE_SIZE", "100")
    monkeypatch.setenv("IMAP_FETCH_CHUNK", "50")
    assert yahoo_import.imap_page_size() == 100
    assert yahoo_import._fetch_chunk_size() == 50

    # Clamp upper bound safely
    monkeypatch.setenv("IMAP_PAGE_SIZE", "999")
    monkeypatch.setenv("IMAP_FETCH_CHUNK", "999")
    assert yahoo_import.imap_page_size() == 100
    assert yahoo_import._fetch_chunk_size() == 50


def test_a2_rules_short_circuit_skips_message_fetch_when_no_rules():
    queries: list[str] = []

    class _Q:
        def __init__(self, tbl: str):
            self.tbl = tbl

        def select(self, *a, **k): return self
        def eq(self, *a, **k): return self
        def in_(self, *a, **k): return self
        def gte(self, *a, **k): return self
        def order(self, *a, **k): return self
        def limit(self, *a, **k): return self

        def execute(self):
            queries.append(self.tbl)
            return SimpleNamespace(data=[])

    class _Client:
        def table(self, name: str):
            return _Q(name)

    with mock.patch("app.services.message_rules_service.OAuthStorage", lambda: SimpleNamespace(client=_Client())):
        res = apply_active_rules_to_unprocessed_messages(
            account_id="acc-1", workspace_id="ws-1", message_ids=["m1", "m2"]
        )
    assert res["rules"] == 0
    assert queries == ["message_classification_rules"]


# ---------------------------------------------------------------------------
# Bloque B — Detección de casos
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sender,subject,body",
    [
        ("CloudHost <hello@notify.cloudhost.test>", "Projects paused due to unpaid invoice", "Your projects were paused due to an unpaid invoice."),
        ("Play Store <play-noreply@store.test>", "Se suspendió la suscripción a Streaming debido a un error de pago", "Hubo un error de pago en tu suscripción."),
        ("Editor AI <hi@editor.test>", "Couldn't process payment", "Couldn't process payment for your monthly plan."),
        ("YouTube <noreply-purchases@youtube.com>", "Actualización obligatoria: Se pausó tu membresía de YouTube Premium", "Se pausó tu membresía. ¡Restablécela hoy!"),
        ("YouTube <noreply-purchases@youtube.com>", "Se canceló tu membresía de YouTube Premium. ¡Restablécela hoy mismo!", "Se canceló tu membresía de YouTube Premium. ¡Restablécela!"),
        ("DBCloud <noreply@dbcloud.test>", "Your DBCloud Project app-prod is going to be paused.", "Your project app-prod is going to be paused due to inactivity."),
        ("WorkflowApp <info@workflow.test>", "Your trial expires today", "Your free trial expires today. Upgrade to keep running."),
        ("Slack <feedback@slack.com>", "La versión de prueba gratuita de Slack Pro termina en 7 días", "Tu prueba termina en 7 días."),
    ],
)
def test_b1_payment_failed_suspension_and_trial_alerts_open_case_before_social_and_automated(sender, subject, body):
    msg = {
        "sender": sender,
        "subject": subject,
        "body_text": body,
        "labels": ["GMAIL_IMAP", "INBOX"],
        "direction": "inbound",
    }
    cat, score, _reason, actionable = safe_case_classifier.classify_message(msg, existing_case=None)
    assert cat == "action_required"
    assert actionable is True
    assert score >= 80


@pytest.mark.parametrize(
    "sender,subject,body,expected_topic",
    [
        (
            "Google <no-reply@accounts.google.com>",
            "Alerta de seguridad para cuenta1@ejemplo.test",
            "Permitiste que AppSync acceda a algunos de los datos de tu Cuenta de Google. Si no le otorgaste acceso, revisa la actividad.",
            "security_access",
        ),
        (
            "Google <no-reply@accounts.google.com>",
            "Security alert",
            "You granted DemoTool access to your Google Account. If you didn't grant access, check activity.",
            "security_access",
        ),
        (
            "GitHub <noreply@github.com>",
            "[GitHub] A fine-grained personal access token has been added to your account",
            "A fine-grained personal access token has been added to your account.",
            "security_token",
        ),
        (
            "GitHub <noreply@github.com>",
            "[GitHub] A third-party OAuth application has been added to your account",
            "A third-party OAuth application has been added to your account.",
            "security_token",
        ),
        (
            "Infra <security@infra.test>",
            "Urgent: Infra Security Disclosure - Rotate Credentials",
            "Security disclosure: rotate your credentials immediately.",
            "security_disclosure",
        ),
    ],
)
def test_b2_real_security_alerts_open_case_and_group_by_account_app(sender, subject, body, expected_topic):
    msg = {
        "sender": sender,
        "subject": subject,
        "body_text": body,
        "labels": ["GMAIL_IMAP", "INBOX"],
        "direction": "inbound",
    }
    cat, _score, _reason, actionable = safe_case_classifier.classify_message(msg, existing_case=None)
    assert cat == "action_required"
    assert actionable is True

    text = f"{subject}\n{body}"
    assert case_engine.event_topic(text) == expected_topic
    key_tuple = case_engine.event_key_for(sender, text)
    assert key_tuple is not None
    assert expected_topic in key_tuple[0]


def test_b2_google_oauth_grouping_key_separates_app_and_groups_same_app():
    k1 = case_engine.event_key_for(
        "no-reply@accounts.google.com",
        "Alerta de seguridad para cuenta1@ejemplo.test\nPermitiste que AppAlpha acceda a tus datos.",
    )
    k2 = case_engine.event_key_for(
        "no-reply@accounts.google.com",
        "Alerta de seguridad para cuenta1@ejemplo.test\nPermitiste que AppAlpha acceda a tus datos otra vez.",
    )
    k3 = case_engine.event_key_for(
        "no-reply@accounts.google.com",
        "Alerta de seguridad para cuenta1@ejemplo.test\nPermitiste que AppBeta acceda a tus datos.",
    )
    assert k1 == k2
    assert k1 != k3


@pytest.mark.parametrize(
    "sender,subject,body",
    [
        ("Google <noreply@google.com>", "Código de verificación de Google", "Tu código de verificación es 123456."),
        ("Link <noreply@link.com>", "Tu código de verificación de Link: 514 223", "Usa el código 514 223 para iniciar sesión."),
        ("App <noreply@miapp.test>", "Your sign-in link", "Click here to sign in to your account."),
    ],
)
def test_b2_otp_and_routine_signin_links_stay_non_actionable(sender, subject, body):
    msg = {
        "sender": sender,
        "subject": subject,
        "body_text": body,
        "labels": ["GMAIL_IMAP", "INBOX"],
        "direction": "inbound",
    }
    cat, _score, _reason, actionable = safe_case_classifier.classify_message(msg, existing_case=None)
    assert actionable is False
    assert cat in {"notice", "automated", "informational"}


@pytest.mark.parametrize(
    "subject,should_open",
    [
        ("Monitor caído: https://app.ejemplo.test=403", True),
        ("Monitor: respaldo semanal FALLÓ", True),
        ("Monitor: alerta de respaldos (Cloud)", True),
        ("Soporte: cliente@ejemplo.test pide hablar con una persona (asistencia)", True),
        ("Re: [org/repo] ops: alerta de respaldos diarios", False),
    ],
)
def test_b3_urgent_operational_alerts(subject, should_open):
    msg = {
        "sender": "Alertas <noreply@ejemplo.test>",
        "subject": subject,
        "body_text": "Detalle del evento operativo.",
        "labels": ["GMAIL_IMAP", "INBOX"],
        "direction": "inbound",
    }
    cat, _score, _reason, actionable = safe_case_classifier.classify_message(msg, existing_case=None)
    assert actionable is should_open
    if should_open:
        assert cat == "action_required"


def test_b4_renewal_family_excludes_promos_and_paid_receipts():
    # Promoción deportiva con letra chica de auto-renewal NO debe abrir caso
    promo_msg = {
        "sender": "SportPass <promo@my.sportpass.test>",
        "subject": "ALL OF THE LIGHTS. LESS OF THE PRICE.",
        "body_text": "Get VideoPass for just $29.99 and watch it LIVE. Includes auto-renewal until next season.",
        "labels": ["GMAIL_IMAP", "INBOX"],
        "direction": "inbound",
    }
    _cat, _score, _reason, actionable = safe_case_classifier.classify_message(promo_msg, existing_case=None)
    assert actionable is False

    # Recibo ya pagado de tienda de apps con mención de suscripción con renovación automática -> aviso (L9), sin caso
    receipt_msg = {
        "sender": "AppStore <play-noreply@store.test>",
        "subject": "El recibo de tu pedido de AppStore del 7 ago 2026",
        "body_text": "Gracias. Compraste una suscripción. Suscripción con renovación automática. Número de pedido: 12345.",
        "labels": ["GMAIL_IMAP", "INBOX"],
        "direction": "inbound",
    }
    cat_r, _score_r, _reason_r, actionable_r = safe_case_classifier.classify_message(receipt_msg, existing_case=None)
    assert actionable_r is False
    assert cat_r in {"notice", "automated", "informational"}

    # Renovación real próxima sí abre caso
    real_renewal = {
        "sender": "Seguros <avisos@aseguradora.test>",
        "subject": "Tu póliza vence pronto",
        "body_text": "Recordatorio: tu póliza vence el 30 de diciembre. Renueva antes del 30 para mantener cobertura.",
        "labels": ["GMAIL_IMAP", "INBOX"],
        "direction": "inbound",
    }
    cat_ok, _s, _r, act_ok = safe_case_classifier.classify_message(real_renewal, existing_case=None)
    assert act_ok is True
    assert cat_ok == "action_required"


def test_b5_normalize_subject_strips_external_gateway_tags():
    assert (
        case_engine.normalize_subject("Re: Re: [E] Follow-up: API Access (App 123)")
        == case_engine.normalize_subject("Follow-up: API Access (App 123)")
    )
    assert (
        case_engine.normalize_subject("Re: [External] Re: Solicitud de acceso")
        == case_engine.normalize_subject("Solicitud de acceso")
    )


def test_b5_buffered_client_deduplicates_case_participants_inserts():
    inner = SimpleNamespace(table=lambda name: None)
    buf = conc01_fenced_writes.BufferedClient(inner)
    row1 = {"case_id": "c1", "email": "soporte@proveedor.test", "display_name": "Soporte", "message_count": 1}
    row2 = {"case_id": "c1", "email": "SOPORTE@proveedor.test", "display_name": None, "message_count": 1}
    buf.table("case_participants").insert(row1).execute()
    buf.table("case_participants").insert(row2).execute()
    participant_ops = [op for op in buf.ops if op["table"] == "case_participants"]
    assert len(participant_ops) == 1
    assert participant_ops[0]["row"]["message_count"] == 2
