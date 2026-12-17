"""9.16 Regreso de usuarios y borrado de cuenta (siempre con sesión Donexto).

Rutas (prefijo /account, protegido por AuthenticationContextMiddleware):
- GET  /account/return/status   ¿Hay una conexión guardada para MI correo?
- POST /account/return/check    Envía el código de 6 dígitos a MI correo.
- POST /account/return/verify   Valida el código y reactiva el buzón.
- POST /account/delete/confirm  «Eliminar definitivamente»: purga la bóveda.

Todas usan SOLO el correo de la sesión (nunca uno del cuerpo), así que no
sirven para averiguar si otra persona tiene cuenta. Ninguna respuesta lleva
la credencial, textos cifrados ni detalles del proveedor.
"""

from __future__ import annotations

import logging
import os
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.security.identity import require_request_context
from app.security.proxy_gate import client_ip
from app.security.rate_limit import allow_request
from app.services import login_email_code, mailbox_vault

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/account", tags=["Account"])

DELETE_CONFIRMATION_WORD = "ELIMINAR"

COPY = {
    "title": "Bienvenido de nuevo",
    "body": (
        "Encontramos una conexión guardada para tu buzón. Confirma tu identidad con el "
        "código que enviamos a tu correo para intentar reactivarla."
    ),
    "reactivated": "Tu conexión fue reactivada. No necesitas crear una nueva contraseña de aplicación.",
    "reconnection_required": (
        "La conexión guardada ya no es válida. Puedes reconectar tu buzón o usar el plan "
        "alternativo disponible."
    ),
    "code_sent": "Te enviamos un código de 6 dígitos. Revisa tu bandeja de entrada y la de spam.",
    "no_history": "No encontramos una conexión guardada para tu correo.",
}

_UNAVAILABLE = {
    "status": "vault_unavailable",
    "code": "vault_unavailable",
    "message": "Recuperar tu conexión guardada no está disponible ahora. Conecta tu buzón de nuevo.",
}


class ReturnVerifyRequest(BaseModel):
    code: str = Field(min_length=6, max_length=12)


class DeleteConfirmRequest(BaseModel):
    confirmation: str = Field(min_length=1, max_length=32)


def _error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status_code, detail={"status": code, "code": code, "message": message})


def _limit(key: str, max_requests: int) -> None:
    if not allow_request(key, max_requests=max_requests, window_seconds=900):
        raise _error(429, "rate_limited", login_email_code.RATE_LIMITED_MESSAGE)


def _session_email(context: Any) -> str:
    email = mailbox_vault.normalize_email(getattr(context.user, "email", ""))
    if "@" not in email:
        raise _error(400, "invalid_session_email", "Tu sesión no tiene un correo válido.")
    return email


def _vault_eligibility(user_id: str):
    """Elegible = la bóveda tiene historial para ese correo (solo el de la sesión)."""

    def check(email: str) -> login_email_code.EligibleAccount | None:
        record = mailbox_vault.find_vault_record(email)
        if record is None:
            return None
        return login_email_code.EligibleAccount(user_id=user_id, email=mailbox_vault.normalize_email(email))

    return check


@router.get("/return/status")
def return_status() -> dict[str, object]:
    context = require_request_context()
    email = _session_email(context)
    if not mailbox_vault.keys_ready():
        return {"status": "ok", "has_history": False, "mailbox_active": bool(context.google_account), "offer_reactivation": False}
    try:
        record = mailbox_vault.find_vault_record(email)
    except Exception as error:
        logger.warning("vault_status_failed kind=%s", type(error).__name__)
        record = None
    has_history = record is not None
    mailbox_active = bool(context.google_account)
    return {
        "status": "ok",
        "has_history": has_history,
        "mailbox_active": mailbox_active,
        "offer_reactivation": has_history and not mailbox_active,
        "first_registered_at": record.first_registered_at if record else None,
        "copy": {"title": COPY["title"], "body": COPY["body"]} if has_history else None,
    }


@router.post("/return/check")
def return_check(request: Request) -> dict[str, object]:
    """Envía el código de 6 dígitos (flujo 9.13) solo si hay historial."""
    context = require_request_context()
    email = _session_email(context)
    ip = client_ip(request)
    _limit(f"account-return-check:{context.user.id}", 6)
    if not mailbox_vault.keys_ready():
        raise HTTPException(status_code=503, detail=_UNAVAILABLE)
    try:
        login_email_code.request_code(
            email,
            ip,
            eligibility=_vault_eligibility(str(context.user.id)),
            sender=login_email_code.deliver_code,
        )
    except login_email_code.LoginCodeError as error:
        raise _error(429 if error.code == "rate_limited" else 400, error.code, error.message) from None
    except login_email_code.LoginCodeUnavailable:
        raise HTTPException(status_code=503, detail=_UNAVAILABLE) from None
    except Exception as error:
        logger.error("account_return_check_failed kind=%s", type(error).__name__)
        raise HTTPException(status_code=503, detail=_UNAVAILABLE) from None
    return {"status": "sent", "message": COPY["code_sent"]}


@router.post("/return/verify")
def return_verify(payload: ReturnVerifyRequest, request: Request) -> dict[str, object]:
    """Sesión activa + código válido y vigente -> intenta reactivar desde la bóveda."""
    context = require_request_context()
    email = _session_email(context)
    _limit(f"account-return-verify:{context.user.id}", 15)
    if not mailbox_vault.keys_ready():
        raise HTTPException(status_code=503, detail=_UNAVAILABLE)
    try:
        login_email_code.verify_code(email, payload.code, eligibility=_vault_eligibility(str(context.user.id)))
    except login_email_code.LoginCodeError as error:
        status = 429 if error.code == "too_many_attempts" else 400
        raise _error(status, error.code, error.message) from None
    except login_email_code.LoginCodeUnavailable:
        raise HTTPException(status_code=503, detail=_UNAVAILABLE) from None

    try:
        result = mailbox_vault.reactivate_mailbox(
            email, user_id=str(context.user.id), workspace_id=str(context.workspace_id)
        )
    except Exception as error:
        logger.warning("account_return_reactivate_failed kind=%s", type(error).__name__)
        result = {"status": mailbox_vault.RESULT_RECONNECTION_REQUIRED}
    outcome = result.get("status") or mailbox_vault.RESULT_RECONNECTION_REQUIRED
    if outcome not in COPY:
        outcome = mailbox_vault.RESULT_RECONNECTION_REQUIRED
    return {"status": outcome, "message": COPY[outcome]}


def _self_delete_enabled() -> bool:
    raw = os.getenv("ACCOUNT_SELF_DELETE_ENABLED", "false").strip().lower()
    return raw in {"1", "true", "yes", "on"}


@router.post("/delete/confirm")
def delete_confirm(payload: DeleteConfirmRequest) -> dict[str, object]:
    """«Eliminar definitivamente»: borra la credencial guardada (Apple 5.1.1(v)).

    Idempotente. Deja solo un registro anónimo ``vault_purged``. El borrado del resto
    de la cuenta corre aquí solo con ACCOUNT_SELF_DELETE_ENABLED=true y nunca
    para correos protegidos; si no, lo termina soporte con el borrado de /admin.
    """
    context = require_request_context()
    email = _session_email(context)
    _limit(f"account-delete-confirm:{context.user.id}", 5)
    if payload.confirmation.strip().upper() != DELETE_CONFIRMATION_WORD:
        raise _error(400, "confirmation_required", "Para eliminar tu cuenta escribe ELIMINAR.")
    try:
        purge = mailbox_vault.purge_vault_record(email)
    except mailbox_vault.VaultUnavailable:
        purge = {"status": "already_absent", "purged": False}
    except Exception as error:
        logger.error("account_delete_vault_failed kind=%s", type(error).__name__)
        raise _error(500, "delete_failed", "No se pudo borrar tu conexión guardada. No se borró nada.") from None

    account_deleted = False
    if _self_delete_enabled():
        from app.services.account_lifecycle import protected_emails

        if email not in protected_emails():
            from app.api.admin_ops import purge_user_everything
            from app.database.supabase import get_supabase_client

            purge_user_everything(get_supabase_client(), str(context.user.id))
            account_deleted = True
    return {
        "status": "vault_purged",
        "vault": purge.get("status"),
        "account_deleted": account_deleted,
        "message": "Borramos de forma permanente la credencial guardada de tu buzón.",
    }
