"""Huella o cara (passkey) para entrar, y los interruptores del login.

Rutas públicas (sin sesión; la firma de la passkey es la prueba):
- GET  /auth/login/features
- POST /auth/login/passkey/options
- POST /auth/login/passkey/verify

Rutas con sesión Donexto (prefijo /identity, protegido por el middleware):
- GET  /identity/passkey/status
- POST /identity/passkey/register/options
- POST /identity/passkey/register/verify
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.security.identity import require_request_context
from app.security.proxy_gate import client_ip
from app.security.rate_limit import allow_request
from app.services import login_passkey

logger = logging.getLogger(__name__)

public_router = APIRouter(prefix="/auth/login", tags=["Login"])
identity_router = APIRouter(prefix="/identity/passkey", tags=["Login"])

_UNAVAILABLE = {
    "status": "login_passkey_unavailable",
    "code": "login_passkey_unavailable",
    "message": "Entrar con huella o cara no está disponible ahora. Entra con un código por correo.",
}


class PasskeyVerifyRequest(BaseModel):
    challenge_id: str = Field(min_length=10, max_length=64)
    credential: dict[str, Any]


class PasskeyRegisterRequest(BaseModel):
    challenge_id: str = Field(min_length=10, max_length=64)
    credential: dict[str, Any]
    label: str | None = Field(default=None, max_length=60)


def _error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status_code, detail={"status": code, "code": code, "message": message})


def _limit(key: str, max_requests: int = 20) -> None:
    if not allow_request(key, max_requests=max_requests, window_seconds=900):
        raise _error(429, "rate_limited", "Demasiados intentos seguidos. Espera unos minutos.")


@public_router.get("/features")
def login_features() -> dict[str, object]:
    """Qué ofrece el login ahora (interruptores). Nunca revela cuentas."""
    return {"status": "ok", **login_passkey.features()}


@public_router.post("/passkey/options")
def passkey_login_options(request: Request) -> dict[str, object]:
    _limit(f"login-passkey-options:{client_ip(request)}", 30)
    try:
        return {"status": "ok", **login_passkey.login_options()}
    except login_passkey.PasskeyUnavailable:
        raise HTTPException(status_code=503, detail=_UNAVAILABLE) from None
    except Exception:
        logger.error("login_passkey_options_failed", exc_info=True)
        raise HTTPException(status_code=503, detail=_UNAVAILABLE) from None


@public_router.post("/passkey/verify")
def passkey_login_verify(payload: PasskeyVerifyRequest, request: Request) -> dict[str, object]:
    """Valida la firma de la passkey y abre la misma sesión que el código por correo.

    No lee ni reconecta el buzón, y no toca su llave guardada.
    """
    from app.database.supabase import get_supabase_client
    from app.services.yahoo_session import _mint_session_from_link

    _limit(f"login-passkey-verify:{client_ip(request)}", 20)
    try:
        account = login_passkey.authenticate(payload.challenge_id, payload.credential)
    except login_passkey.PasskeyError as error:
        raise _error(400, error.code, error.message) from None
    except login_passkey.PasskeyUnavailable:
        raise HTTPException(status_code=503, detail=_UNAVAILABLE) from None

    try:
        client = get_supabase_client()
        email = login_passkey.email_for_user(account.user_id, client)
        if not email:
            raise _error(400, "unknown_passkey", login_passkey.LOGIN_FAILED_MESSAGE)
        session = _mint_session_from_link(client, email)
    except HTTPException:
        raise
    except Exception:
        logger.error("login_passkey_session_failed", exc_info=True)
        raise _error(
            503,
            "login_passkey_session_failed",
            "Tu huella o cara es correcta, pero no se pudo abrir Donexto. Entra con un código por correo.",
        ) from None

    expires_in = session.get("expires_in")
    return {
        "status": "ok",
        "email": email,
        "access_token": session["access_token"],
        "refresh_token": session["refresh_token"],
        "token_type": "bearer",
        "expires_in": int(expires_in) if expires_in else None,
    }


@identity_router.get("/status")
def passkey_status() -> dict[str, object]:
    context = require_request_context()
    try:
        return {"status": "ok", **login_passkey.status_for(context.user.id)}
    except Exception:
        logger.warning("login_passkey_status_failed", exc_info=True)
        return {"status": "ok", "enabled": False, "has_passkey": False, "count": 0}


@identity_router.post("/register/options")
def passkey_register_options() -> dict[str, object]:
    context = require_request_context()
    _limit(f"login-passkey-register:{context.user.id}", 10)
    try:
        return {"status": "ok", **login_passkey.registration_options(context.user.id, context.user.email)}
    except login_passkey.PasskeyError as error:
        raise _error(400, error.code, error.message) from None
    except login_passkey.PasskeyUnavailable:
        raise HTTPException(status_code=503, detail=_UNAVAILABLE) from None


@identity_router.post("/register/verify")
def passkey_register_verify(payload: PasskeyRegisterRequest) -> dict[str, object]:
    context = require_request_context()
    _limit(f"login-passkey-register:{context.user.id}", 10)
    try:
        return login_passkey.register(
            context.user.id, payload.challenge_id, payload.credential, label=payload.label
        )
    except login_passkey.PasskeyError as error:
        raise _error(400, error.code, error.message) from None
    except login_passkey.PasskeyUnavailable:
        raise HTTPException(status_code=503, detail=_UNAVAILABLE) from None
