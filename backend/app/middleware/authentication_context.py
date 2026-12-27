from __future__ import annotations

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp

from app.security.identity import (
    authenticate_request,
    reset_request_context,
    resolve_workspace_context,
    set_request_context,
    WorkspaceContext,
)

_DONEXTO_EXEMPT_SUFFIXES = (
    "/identity/confirm-donexto",
    "/identity/send-donexto-verify",
)


_PROTECTED_PREFIXES = (
    "/identity",
    "/cases",
    "/messages",
    "/push",
    "/gmail",
    "/ai",
    "/dashboard",
    "/billing",
    "/preferences",
    "/agenda",
    "/admin",
    # 9.16: regreso de usuarios y borrado de cuenta (siempre con sesión).
    "/account",
    # Diagnóstico: solo con sesión de admin.
    "/env-status",
    "/database-health",
    "/auth/google/start",
    "/auth/google/status",
    "/auth/google/disconnect",
    "/auth/yahoo",
    "/auth/microsoft",
    "/auth/icloud",
    "/auth/gmail-imap",
    "/auth/aol",
)

_PUBLIC_PATHS = {
    "/auth/google/callback",
    "/auth/google/login",
    "/auth/yahoo/enter",
    "/auth/yahoo/login",
    "/auth/yahoo/callback",
    "/auth/yahoo/imap/connect",
    "/auth/google/ready",
    "/auth/microsoft/login",
    "/auth/microsoft/callback",
    "/auth/login/resolve",
    "/auth/login/waitlist",
    # Código por correo: el código de 6 dígitos es la prueba, no una sesión.
    "/auth/login/code/request",
    "/auth/login/code/verify",
    # Primer acceso iCloud: el IMAP de la contraseña de app es la prueba.
    # Con sesión, el handler exige que el correo coincida.
    "/auth/icloud/connect",
    # Gmail por IMAP: el LOGIN con contraseña de aplicación es la prueba.
    "/auth/gmail-imap/connect",
    # AOL Mail por IMAP: el LOGIN con contraseña de aplicación es la prueba.
    "/auth/aol/connect",
    # Email click may open a browser with no OAuth session. The token_hash
    # is the proof; the handler rejects calls that do not carry it.
    "/identity/confirm-donexto",
    # Marketing landing form. No session; validated and rate-limited itself.
    "/public/contact",
    # Asistencia: the signed link or 6-digit code is the proof, not a session.
    "/public/assist/start",
    "/public/assist/verify",
    "/public/assist/redeem",
    "/public/assist/chat",
    # Owner login for /admin: always answers "sent", mails ADMIN_EMAILS only.
    "/admin/login-link",
    # Paquete F2 (P4 Stripe Test): Stripe llama al webhook sin sesion de usuario.
    # La prueba es la firma Stripe-Signature (HMAC-SHA256) que valida el handler;
    # /billing/plan y /billing/checkout siguen exigiendo sesion.
    "/billing/webhook",
}


class AuthenticationContextMiddleware(BaseHTTPMiddleware):
    """Validate Supabase Auth and establish the current HMS workspace."""

    def __init__(self, app: ASGIApp) -> None:
        super().__init__(app)

    @staticmethod
    def _requires_identity(request: Request) -> bool:
        if request.method.upper() == "OPTIONS":
            return False

        path = request.url.path.rstrip("/") or "/"

        if path in _PUBLIC_PATHS:
            return False

        return any(
            path == prefix or path.startswith(prefix + "/")
            for prefix in _PROTECTED_PREFIXES
        )

    async def dispatch(self, request: Request, call_next):  # type: ignore[no-untyped-def]
        if not self._requires_identity(request):
            return await call_next(request)

        context_token = None

        try:
            user = await run_in_threadpool(authenticate_request, request)
            path = request.url.path.rstrip("/") or "/"
            is_verification_route = any(
                path == item or path.startswith(item + "/")
                for item in _DONEXTO_EXEMPT_SUFFIXES
            )
            if not is_verification_route and not user.donexto_verified:
                return JSONResponse(
                    status_code=403,
                    content={
                        "detail": {
                            "status": "donexto_unverified",
                            "message": "Confirma tu correo Donexto antes de continuar.",
                        }
                    },
                )
            if is_verification_route:
                context = WorkspaceContext(
                    user=user,
                    workspace_id="",
                    workspace_name="",
                    membership_role="",
                    google_account=None,
                )
            else:
                context = await run_in_threadpool(
                    resolve_workspace_context,
                    request,
                    user,
                )
            request.state.hms_context = context
            context_token = set_request_context(context)
            return await call_next(request)
        except HTTPException as error:
            return JSONResponse(
                status_code=error.status_code,
                content={"detail": error.detail},
                headers=error.headers,
            )
        except Exception:
            return JSONResponse(
                status_code=500,
                content={
                    "detail": {
                        "status": "identity_error",
                        "message": (
                            "No fue posible establecer el contexto seguro "
                            "de la cuenta Donexto."
                        ),
                    }
                },
            )
        finally:
            if context_token is not None:
                reset_request_context(context_token)
