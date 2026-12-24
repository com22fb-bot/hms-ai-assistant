"""Pruebas unitarias del Paquete E (9.12 desactivar caso, 9.8/9.9/S7 adjuntos Plus y traducción).

Todas las pruebas usan mocks locales; sin red externa ni correos reales.
"""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from app.api.attachments import DOWNLOAD_MAX_PER_MINUTE, check_download_rate
from app.services.attachment_download import (
    FETCHERS,
    download_attachment,
    list_message_attachments,
)
from app.services.attachment_meta import (
    MAX_DOWNLOAD_BYTES,
    PLUS_MAX_DOWNLOAD_BYTES,
    attachment_availability,
    resolve_attachment_limit,
    summarize_attachments,
)
from app.services.case_engine import _find_resolved_case_for_reopen, _has_deactivated_case_for_thread
from app.services.case_user_actions import build_user_action_patch
from app.services.email_translation import (
    detect_email_language,
    needs_translation,
    translate_stored_message,
)


# ---------------------------------------------------------------------------
# 25. 9.12 — Desactivar y reactivar un caso puntual (reversible, sin borrar)
# ---------------------------------------------------------------------------

def test_912_deactivate_and_reactivate_are_reversible():
    now = datetime(2026, 12, 21, 18, 0, tzinfo=timezone.utc)
    current = {
        "id": "case-1",
        "status": "waiting_external",
        "metadata": {"snoozed_until": "2026-12-22T15:00:00+00:00"},
    }
    deactivated = build_user_action_patch("deactivate", current, now=now)
    assert deactivated["status"] == "archived"
    assert deactivated["waiting_on"] == "none"
    assert deactivated["resolved_at"] == now.isoformat()
    assert deactivated["metadata"]["deactivated"] is True
    assert deactivated["metadata"]["deactivated_at"] == now.isoformat()
    assert deactivated["metadata"]["status_before_deactivate"] == "waiting_external"
    assert "snoozed_until" not in deactivated["metadata"]

    reactivated = build_user_action_patch(
        "reactivate",
        {"id": "case-1", **deactivated},
        now=now,
    )
    assert reactivated["status"] == "waiting_external"
    assert reactivated["resolved_at"] is None
    assert "deactivated" not in reactivated["metadata"]
    assert "deactivated_at" not in reactivated["metadata"]


def test_912_reopen_also_clears_deactivated_flag():
    now = datetime(2026, 12, 21, 18, 0, tzinfo=timezone.utc)
    archived = {
        "status": "archived",
        "metadata": {
            "deactivated": True,
            "deactivated_at": now.isoformat(),
            "status_before_deactivate": "in_progress",
        },
    }
    patch = build_user_action_patch("reopen", archived, now=now)
    assert patch["status"] == "in_progress"
    assert "deactivated" not in patch["metadata"]


def test_912_deactivated_case_blocks_reopen_and_thread_duplication():
    class FakeQuery:
        def __init__(self, rows):
            self._rows = rows

        def select(self, *_a, **_kw):
            return self

        def eq(self, *_a, **_kw):
            return self

        def order(self, *_a, **_kw):
            return self

        def limit(self, *_a, **_kw):
            return self

        def execute(self):
            return SimpleNamespace(data=self._rows)

    class FakeClient:
        def __init__(self, rows):
            self._rows = rows

        def table(self, _name):
            return FakeQuery(self._rows)

    deactivated_row = {
        "id": "case-muted",
        "workspace_id": "ws-1",
        "account_id": "acc-1",
        "primary_thread_id": "thr-1",
        "status": "archived",
        "metadata": {"deactivated": True},
        "last_activity_at": "2026-12-21T10:00:00+00:00",
    }
    client = FakeClient([deactivated_row])

    assert _has_deactivated_case_for_thread(
        client=client,
        account_id="acc-1",
        workspace_id="ws-1",
        thread_id="thr-1",
    ) is True

    # Even if a resolved row had metadata.deactivated=True, M3 must skip reopening it.
    resolved_deactivated = {**deactivated_row, "status": "resolved"}
    assert _find_resolved_case_for_reopen(
        client=FakeClient([resolved_deactivated]),
        account_id="acc-1",
        workspace_id="ws-1",
        thread_id="thr-1",
        sender_email="billing@example.com",
        evidence_text="Pago rechazado por $199.00",
        received_at="2026-12-21T12:00:00+00:00",
    ) is None


# ---------------------------------------------------------------------------
# 26. 9.8, 9.9 y S7 — Adjuntos (metadatos sin descarga, capa Plus y S7)
# ---------------------------------------------------------------------------

def _fake_attachment_client(*, message_id: str, attachment_rows: list[dict], workspace_id: str = "ws-1"):
    class FakeTable:
        def __init__(self, name):
            self.name = name
            self._filters = {}

        def select(self, *_a, **_kw):
            return self

        def eq(self, col, val):
            self._filters[col] = val
            return self

        def limit(self, _n):
            return self

        def execute(self):
            if self.name == "communication_messages":
                return SimpleNamespace(data=[{
                    "id": message_id,
                    "account_id": "acc-1",
                    "provider": "google",
                    "external_message_id": "ext-1",
                }])
            if self.name == "communication_accounts":
                return SimpleNamespace(data=[{
                    "id": "acc-1",
                    "workspace_id": workspace_id,
                    "provider": "google",
                    "status": "active",
                }])
            if self.name == "attachments":
                if "id" in self._filters:
                    matched = [r for r in attachment_rows if r["id"] == self._filters["id"]]
                    return SimpleNamespace(data=matched)
                return SimpleNamespace(data=attachment_rows)
            return SimpleNamespace(data=[])

    class FakeClient:
        def table(self, name):
            return FakeTable(name)

    return FakeClient()


def test_98_list_metadata_does_not_download_and_summarizes(monkeypatch):
    called = False

    def boom(*_a, **_kw):
        nonlocal called
        called = True
        return b""

    monkeypatch.setitem(FETCHERS, "gmail", boom)
    msg_id = "11111111-1111-1111-1111-111111111111"
    rows = [
        {"id": "22222222-2222-2222-2222-222222222221", "message_id": msg_id, "filename": "factura.pdf", "mime_type": "application/pdf", "size": 1024, "created_at": "2026-12-21T00:00:00Z"},
        {"id": "22222222-2222-2222-2222-222222222222", "message_id": msg_id, "filename": "video.mp4", "mime_type": "video/mp4", "size": 30 * 1024 * 1024, "created_at": "2026-12-21T00:00:00Z"},
        {"id": "22222222-2222-2222-2222-222222222223", "message_id": msg_id, "filename": "setup.exe", "mime_type": "application/x-msdownload", "size": 500, "created_at": "2026-12-21T00:00:00Z"},
    ]
    client = _fake_attachment_client(message_id=msg_id, attachment_rows=rows)

    listed_std = list_message_attachments(client, "ws-1", msg_id, plan_tier="standard")
    assert called is False
    assert len(listed_std) == 3
    assert listed_std[0]["downloadable"] is True
    assert listed_std[1]["downloadable"] is False
    assert listed_std[1]["requires_plus"] is True
    assert listed_std[2]["blocked"] is True
    assert listed_std[2]["downloadable"] is False

    summary = summarize_attachments(listed_std, plan_tier="standard", max_download_bytes=MAX_DOWNLOAD_BYTES)
    assert summary["count"] == 3
    assert summary["downloadable_count"] == 1
    assert summary["blocked_count"] == 1
    assert summary["requires_plus_count"] == 1

    listed_plus = list_message_attachments(client, "ws-1", msg_id, plan_tier="plus")
    assert listed_plus[1]["downloadable"] is True
    assert listed_plus[1]["requires_plus"] is False


def test_98_plus_tier_flag_is_reversible(monkeypatch):
    monkeypatch.setenv("ATTACHMENTS_PLUS_TIER_ENABLED", "false")
    limit, tier = resolve_attachment_limit("plus")
    assert limit == MAX_DOWNLOAD_BYTES
    assert tier == "standard"
    avail = attachment_availability("grande.pdf", "application/pdf", 30 * 1024 * 1024, plan_tier="standard")
    assert avail["too_large"] is True
    assert avail["requires_plus"] is False

    monkeypatch.setenv("ATTACHMENTS_PLUS_TIER_ENABLED", "true")
    limit_plus, tier_plus = resolve_attachment_limit("plus")
    assert limit_plus == PLUS_MAX_DOWNLOAD_BYTES
    assert tier_plus == "plus"


def test_98_download_enforces_plus_limit_and_allows_plus_user(monkeypatch):
    monkeypatch.setenv("ATTACHMENTS_PLUS_TIER_ENABLED", "true")
    msg_id = "11111111-1111-1111-1111-111111111111"
    att_id = "22222222-2222-2222-2222-222222222222"
    rows = [
        {"id": att_id, "message_id": msg_id, "filename": "reporte.pdf", "mime_type": "application/pdf", "size": 30 * 1024 * 1024, "created_at": "2026-12-21T00:00:00Z"},
    ]
    client = _fake_attachment_client(message_id=msg_id, attachment_rows=rows)
    monkeypatch.setitem(FETCHERS, "gmail", lambda *_a, **_kw: b"%PDF-1.4 ok")

    with pytest.raises(HTTPException) as exc:
        download_attachment(client, "ws-1", att_id, plan_tier="standard")
    assert exc.value.status_code == 413
    assert exc.value.detail["status"] == "plus_required"

    downloaded = download_attachment(client, "ws-1", att_id, plan_tier="plus")
    assert downloaded.content == b"%PDF-1.4 ok"
    assert downloaded.filename == "reporte.pdf"


def test_s7_download_rate_limit_blocks_burst():
    ctx = SimpleNamespace(
        user=SimpleNamespace(id="rate-test-user-paquete-e"),
        workspace_id="ws-rate-paquete-e",
    )
    for _ in range(DOWNLOAD_MAX_PER_MINUTE):
        check_download_rate(ctx)
    with pytest.raises(HTTPException) as exc:
        check_download_rate(ctx)
    assert exc.value.status_code == 429
    assert exc.value.headers.get("Retry-After") == "60"


# ---------------------------------------------------------------------------
# 26. 9.9 — Traducción real solo cuando idioma difiere del preferido
# ---------------------------------------------------------------------------

def test_99_detect_language_and_skip_same_language():
    lang_es, conf_es = detect_email_language(
        "Hola, gracias por tu pedido. Tu factura de pago fue recibida con éxito."
    )
    assert lang_es == "es"
    assert conf_es >= 0.6
    assert needs_translation(lang_es, "es-MX") is False

    lang_en, conf_en = detect_email_language(
        "Hello, thank you for your order. Your invoice and payment receipt have been confirmed."
    )
    assert lang_en == "en"
    assert conf_en >= 0.6
    assert needs_translation(lang_en, "es") is True


def test_99_translate_skips_llm_when_same_language():
    translator = MagicMock()
    result = translate_stored_message(
        message_id="msg-es",
        target_language="es",
        loader=lambda _mid: {
            "subject": "Tu factura de pago",
            "body_text": "Hola, hemos recibido tu pago para la factura del mes. Gracias por tu preferencia.",
        },
        translator=translator,
    )
    assert result["translated"] is False
    assert result["skipped_reason"] == "same_language"
    assert result["source_language"] == "es"
    translator.assert_not_called()


def test_99_translate_calls_translator_only_when_language_differs():
    translator = MagicMock(return_value=("Tu pedido fue enviado", "Hola, tu paquete ya va en camino."))
    result = translate_stored_message(
        message_id="msg-en",
        target_language="es",
        loader=lambda _mid: {
            "subject": "Your order has shipped",
            "body_text": "Hello, thank you for your order. Your delivery has been shipped and will arrive tomorrow.",
        },
        translator=translator,
    )
    assert result["translated"] is True
    assert result["source_language"] == "en"
    assert result["target_language"] == "es"
    assert result["subject"] == "Tu pedido fue enviado"
    translator.assert_called_once()


def test_99_translation_flag_is_reversible(monkeypatch):
    monkeypatch.setenv("EMAIL_TRANSLATION_ENABLED", "false")
    with pytest.raises(HTTPException) as exc:
        translate_stored_message(
            message_id="msg-en",
            target_language="es",
            loader=lambda _mid: {"subject": "Hello", "body_text": "Your order has shipped."},
        )
    assert exc.value.status_code == 503
    assert exc.value.detail["status"] == "translation_disabled"
