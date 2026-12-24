"""9.15 — Plan B sin contraseñas de aplicación: reenvío a dirección propia de Donexto.

Permite al usuario reenviar correos nuevos desde Gmail, Yahoo, Outlook o iCloud
hacia una dirección determinista y única de su cuenta (in+<token>@inbound.donexto.com)
sin compartir contraseñas ni contraseñas de aplicación.

Seguridad y reversibilidad:
- La recepción inbound está apagada por defecto (INBOUND_FORWARD_ENABLED=false).
- El endpoint de recepción exige firma HMAC-SHA256 (X-Donexto-Inbound-Signature)
  o secreto compartido en tiempo constante (X-Donexto-Inbound-Secret).
- El token determinista se deriva con HKDF + HMAC-SHA256 (nunca usa la llave cruda).
- Solo ingesta correos nuevos reenviados; jamás toca el buzón original del usuario.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastapi import HTTPException

logger = logging.getLogger(__name__)

INBOUND_TABLE = "inbound_forwarding_addresses"
DEFAULT_INBOUND_DOMAIN = "inbound.donexto.com"
_TOKEN_HEX_LEN = 16
ADDRESS_RE = re.compile(r"^in\+([a-f0-9]{16})@([a-z0-9.-]+)$", re.IGNORECASE)
FWD_PREFIX_RE = re.compile(r"^(?:(?:fwd|fw|rv|tr|wg)\s*:\s*)+", re.IGNORECASE)


def inbound_forward_enabled() -> bool:
    return os.getenv("INBOUND_FORWARD_ENABLED", "false").strip().lower() in {
        "1", "true", "yes", "on",
    }


def inbound_forward_domain() -> str:
    raw = os.getenv("INBOUND_FORWARD_DOMAIN", DEFAULT_INBOUND_DOMAIN).strip().lower()
    return raw or DEFAULT_INBOUND_DOMAIN


def _webhook_secret() -> str:
    return os.getenv("INBOUND_FORWARD_WEBHOOK_SECRET", "").strip()


def _derive_token_key() -> bytes:
    """Deriva llave HMAC con HKDF (nunca usa OAUTH_ENCRYPTION_KEY cruda)."""
    explicit = os.getenv("INBOUND_FORWARD_TOKEN_SECRET", "").strip()
    if explicit:
        material = explicit.encode("utf-8")
    else:
        base = os.getenv("OAUTH_ENCRYPTION_KEY", "").strip()
        if not base:
            raise HTTPException(
                status_code=503,
                detail={
                    "status": "inbound_not_configured",
                    "message": "Falta configurar INBOUND_FORWARD_TOKEN_SECRET o OAUTH_ENCRYPTION_KEY.",
                },
            )
        material = base.encode("utf-8")
    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=b"donexto-inbound-forward-v1",
        info=b"inbound-address-token",
    ).derive(material)


def build_forwarding_token(*, user_id: str, workspace_id: str) -> str:
    """Genera token determinista de 16 caracteres hex por usuario + workspace."""
    uid = (user_id or "").strip()
    ws = (workspace_id or "").strip()
    if not uid or not ws:
        raise ValueError("user_id y workspace_id son obligatorios")
    key = _derive_token_key()
    digest = hmac.new(key, f"{uid}:{ws}".encode("utf-8"), hashlib.sha256).hexdigest()
    return digest[:_TOKEN_HEX_LEN]


def build_forwarding_address(*, user_id: str, workspace_id: str) -> tuple[str, str]:
    token = build_forwarding_token(user_id=user_id, workspace_id=workspace_id)
    address = f"in+{token}@{inbound_forward_domain()}"
    return token, address


def extract_token_from_address(address: str) -> str | None:
    cleaned = (address or "").strip().lower()
    if "<" in cleaned and ">" in cleaned:
        start = cleaned.rfind("<") + 1
        end = cleaned.rfind(">")
        if end > start:
            cleaned = cleaned[start:end].strip()
    match = ADDRESS_RE.match(cleaned)
    if not match:
        return None
    token, domain = match.group(1).lower(), match.group(2).lower()
    if domain != inbound_forward_domain():
        return None
    return token


def strip_forward_prefix(subject: str) -> str:
    cleaned = (subject or "").strip()
    if not cleaned:
        return "(Sin asunto)"
    stripped = FWD_PREFIX_RE.sub("", cleaned).strip()
    return stripped or cleaned


def verify_inbound_request(
    *,
    raw_body: bytes,
    signature_header: str | None,
    secret_header: str | None,
) -> None:
    """Valida firma HMAC-SHA256 o secreto compartido del proveedor inbound."""
    secret = _webhook_secret()
    if not secret:
        raise HTTPException(
            status_code=503,
            detail={
                "status": "inbound_secret_missing",
                "message": "Falta INBOUND_FORWARD_WEBHOOK_SECRET en el entorno.",
            },
        )

    sig = (signature_header or "").strip()
    if sig:
        if sig.lower().startswith("sha256="):
            sig = sig[7:].strip()
        expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        if hmac.compare_digest(sig.lower(), expected.lower()):
            return
        raise HTTPException(
            status_code=401,
            detail={
                "status": "invalid_inbound_signature",
                "message": "Firma de reenvío inbound inválida.",
            },
        )

    supplied_secret = (secret_header or "").strip()
    if supplied_secret and hmac.compare_digest(supplied_secret, secret):
        return

    raise HTTPException(
        status_code=401,
        detail={
            "status": "unauthorized_inbound",
            "message": "Falta autenticación válida para el webhook inbound.",
        },
    )


def ensure_persisted_forwarding_address(
    client: Any,
    *,
    user_id: str,
    workspace_id: str,
) -> dict[str, Any]:
    """Devuelve y persiste (best-effort) la dirección de reenvío del usuario."""
    token, address = build_forwarding_address(user_id=user_id, workspace_id=workspace_id)
    persisted = False
    try:
        existing = (
            client.table(INBOUND_TABLE)
            .select("id,token,address,is_active")
            .eq("user_id", user_id)
            .eq("workspace_id", workspace_id)
            .limit(1)
            .execute()
        )
        rows = getattr(existing, "data", None) or []
        if rows and isinstance(rows[0], dict):
            row = rows[0]
            return {
                "token": row.get("token") or token,
                "address": row.get("address") or address,
                "is_active": bool(row.get("is_active", True)),
                "persisted": True,
            }
        client.table(INBOUND_TABLE).insert(
            {
                "user_id": user_id,
                "workspace_id": workspace_id,
                "token": token,
                "address": address,
                "is_active": True,
            }
        ).execute()
        persisted = True
    except Exception:
        logger.info("inbound_forwarding_addresses_unavailable_fallback")
    return {
        "token": token,
        "address": address,
        "is_active": True,
        "persisted": persisted,
    }


def resolve_forwarding_recipient(client: Any, recipient_address: str) -> dict[str, str] | None:
    """Resuelve una dirección in+<token>@... a {user_id, workspace_id, address}."""
    token = extract_token_from_address(recipient_address)
    if not token:
        return None
    try:
        resp = (
            client.table(INBOUND_TABLE)
            .select("user_id,workspace_id,address,is_active")
            .eq("token", token)
            .limit(1)
            .execute()
        )
        rows = getattr(resp, "data", None) or []
        if rows and isinstance(rows[0], dict) and rows[0].get("is_active", True):
            return {
                "user_id": str(rows[0]["user_id"]),
                "workspace_id": str(rows[0]["workspace_id"]),
                "address": str(rows[0].get("address") or recipient_address.strip().lower()),
            }
    except Exception:
        logger.warning("inbound_recipient_lookup_failed", exc_info=True)
    return None


@dataclass(frozen=True)
class ForwardedMailInput:
    to_address: str
    from_email: str
    from_name: str | None
    subject: str
    body_text: str
    body_html: str | None = None
    message_id: str | None = None
    received_at: str | None = None


def _ensure_inbound_account(
    client: Any,
    *,
    workspace_id: str,
    forwarding_address: str,
) -> str:
    """Obtiene o crea la cuenta virtual inbound_forward del workspace."""
    existing = (
        client.table("communication_accounts")
        .select("id")
        .eq("workspace_id", workspace_id)
        .eq("provider", "inbound_forward")
        .limit(1)
        .execute()
    )
    rows = getattr(existing, "data", None) or []
    if rows and isinstance(rows[0], dict) and rows[0].get("id"):
        return str(rows[0]["id"])

    created = (
        client.table("communication_accounts")
        .insert(
            {
                "workspace_id": workspace_id,
                "provider": "inbound_forward",
                "email": forwarding_address,
                "display_name": "Reenvío Donexto (9.15)",
                "status": "connected",
            }
        )
        .execute()
    )
    created_rows = getattr(created, "data", None) or []
    if not created_rows or not isinstance(created_rows[0], dict):
        raise HTTPException(
            status_code=500,
            detail={
                "status": "inbound_account_error",
                "message": "No se pudo preparar el canal de reenvío.",
            },
        )
    return str(created_rows[0]["id"])


def ingest_forwarded_email(
    client: Any,
    payload: ForwardedMailInput,
) -> dict[str, Any]:
    """Ingesta un correo reenviado como mensaje nuevo (idempotente por message_id)."""
    recipient = resolve_forwarding_recipient(client, payload.to_address)
    if not recipient:
        raise HTTPException(
            status_code=404,
            detail={
                "status": "unknown_forwarding_address",
                "message": "Dirección de reenvío no registrada o inactiva.",
            },
        )

    workspace_id = recipient["workspace_id"]
    account_id = _ensure_inbound_account(
        client,
        workspace_id=workspace_id,
        forwarding_address=recipient["address"],
    )

    clean_subject = strip_forward_prefix(payload.subject)
    now_iso = payload.received_at or datetime.now(timezone.utc).isoformat()
    raw_mid = (payload.message_id or "").strip()
    if not raw_mid:
        fingerprint = hashlib.sha256(
            f"{workspace_id}|{payload.from_email}|{clean_subject}|{now_iso}|{payload.body_text[:200]}".encode("utf-8")
        ).hexdigest()[:24]
        raw_mid = f"inbound-{fingerprint}"

    dup = (
        client.table("communication_messages")
        .select("id,thread_id")
        .eq("workspace_id", workspace_id)
        .eq("external_message_id", raw_mid)
        .limit(1)
        .execute()
    )
    dup_rows = getattr(dup, "data", None) or []
    if dup_rows and isinstance(dup_rows[0], dict):
        return {
            "status": "duplicate",
            "message_id": str(dup_rows[0]["id"]),
            "thread_id": str(dup_rows[0].get("thread_id") or ""),
            "external_message_id": raw_mid,
        }

    thread_hash = hashlib.sha256(f"{workspace_id}|{clean_subject.lower()}".encode("utf-8")).hexdigest()[:20]
    thread_ext_id = f"inbound-thread-{thread_hash}"
    thread_resp = (
        client.table("communication_threads")
        .insert(
            {
                "workspace_id": workspace_id,
                "account_id": account_id,
                "external_thread_id": thread_ext_id,
                "subject": clean_subject,
                "last_message_at": now_iso,
            }
        )
        .execute()
    )
    thread_rows = getattr(thread_resp, "data", None) or []
    thread_id = str(thread_rows[0]["id"]) if thread_rows and isinstance(thread_rows[0], dict) else ""

    snippet = " ".join((payload.body_text or "").split())[:280]
    msg_resp = (
        client.table("communication_messages")
        .insert(
            {
                "workspace_id": workspace_id,
                "account_id": account_id,
                "thread_id": thread_id or None,
                "external_message_id": raw_mid,
                "from_email": (payload.from_email or "").strip().lower(),
                "from_name": (payload.from_name or "").strip() or None,
                "to_email": recipient["address"],
                "subject": clean_subject,
                "snippet": snippet,
                "body_text": (payload.body_text or "")[:50000],
                "body_html": (payload.body_html or "")[:100000] if payload.body_html else None,
                "received_at": now_iso,
                "direction": "inbound",
                "source": "inbound_forward",
            }
        )
        .execute()
    )
    msg_rows = getattr(msg_resp, "data", None) or []
    stored_id = str(msg_rows[0]["id"]) if msg_rows and isinstance(msg_rows[0], dict) else ""

    return {
        "status": "ingested",
        "message_id": stored_id,
        "thread_id": thread_id,
        "external_message_id": raw_mid,
        "subject": clean_subject,
        "only_new_mail": True,
    }


def forwarding_instructions_payload() -> list[dict[str, str]]:
    return [
        {
            "provider": "yahoo",
            "title": "Yahoo Mail",
            "steps": "Configuración › Más configuraciones › Buzones › tu cuenta › Reenvío › pega tu dirección Donexto y confirma.",
        },
        {
            "provider": "gmail",
            "title": "Gmail",
            "steps": "Configuración › Reenvío y correo POP/IMAP › Agregar dirección de reenvío › pega tu dirección Donexto.",
        },
        {
            "provider": "outlook",
            "title": "Outlook / Hotmail",
            "steps": "Configuración › Correo › Reenvío › Habilitar reenvío › pega tu dirección Donexto y conserva una copia.",
        },
        {
            "provider": "icloud",
            "title": "iCloud Mail",
            "steps": "Configuración de iCloud Mail › Reglas o Reenvío › reenvía correos nuevos a tu dirección Donexto.",
        },
    ]
