"""Adjuntos: listado de metadatos y descarga bajo demanda (Pendiente 1)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

from app.security.identity import require_request_context
from app.security.rate_limit import allow_request
from app.services.attachment_download import download_attachment, list_message_attachments
from app.services.attachment_meta import content_disposition, served_mime
from app.services.oauth_storage import OAuthStorage

# Bajo /messages: el middleware exige sesión Donexto validada (AuthenticationContextMiddleware).
router = APIRouter(prefix="/messages/attachments", tags=["Attachments"])

# S7 (Paquete 2): límite de frecuencia por usuario (y espacio) antes de tocar la
# base o al proveedor. Una persona descargando a mano no llega a estos topes.
DOWNLOAD_MAX_PER_MINUTE = 20
DOWNLOAD_MAX_PER_HOUR = 200
LIST_MAX_PER_MINUTE = 120


def _rate_key(context: Any) -> str:
    user = getattr(context, "user", None)
    user_id = str(getattr(user, "id", "") or "")
    return f"{user_id}:{getattr(context, 'workspace_id', '')}"


def _too_many(retry_after: int) -> HTTPException:
    return HTTPException(
        status_code=429,
        detail={
            "status": "rate_limited",
            "message": "Demasiadas descargas seguidas. Espera un momento y vuelve a intentar.",
            "retry_after_seconds": retry_after,
        },
        headers={"Retry-After": str(retry_after)},
    )


def check_download_rate(context: Any) -> None:
    key = _rate_key(context)
    if not allow_request(f"attach-dl-min:{key}", max_requests=DOWNLOAD_MAX_PER_MINUTE, window_seconds=60):
        raise _too_many(60)
    if not allow_request(f"attach-dl-hour:{key}", max_requests=DOWNLOAD_MAX_PER_HOUR, window_seconds=3600):
        raise _too_many(3600)


def check_list_rate(context: Any) -> None:
    if not allow_request(f"attach-list:{_rate_key(context)}", max_requests=LIST_MAX_PER_MINUTE, window_seconds=60):
        raise _too_many(60)


@router.get("/message/{message_id}")
def message_attachments(message_id: str) -> dict[str, Any]:
    context = require_request_context()
    check_list_rate(context)
    rows = list_message_attachments(OAuthStorage().client, context.workspace_id, message_id)
    return {"status": "ok", "total": len(rows), "attachments": rows}


@router.get("/{attachment_id}/download")
def download(attachment_id: str) -> Response:
    context = require_request_context()
    check_download_rate(context)
    item = download_attachment(OAuthStorage().client, context.workspace_id, attachment_id)
    return Response(
        content=item.content,
        media_type=served_mime(item.mime_type),
        headers={
            "Content-Disposition": content_disposition(item.filename),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store, private",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )
