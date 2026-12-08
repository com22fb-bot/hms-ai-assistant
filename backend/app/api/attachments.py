"""Adjuntos: listado de metadatos y descarga bajo demanda (Pendiente 1)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from fastapi.responses import Response

from app.security.identity import require_request_context
from app.services.attachment_download import download_attachment, list_message_attachments
from app.services.attachment_meta import content_disposition, served_mime
from app.services.oauth_storage import OAuthStorage

# Bajo /messages: el middleware exige sesión Donexto validada (AuthenticationContextMiddleware).
router = APIRouter(prefix="/messages/attachments", tags=["Attachments"])


@router.get("/message/{message_id}")
def message_attachments(message_id: str) -> dict[str, Any]:
    context = require_request_context()
    rows = list_message_attachments(OAuthStorage().client, context.workspace_id, message_id)
    return {"status": "ok", "total": len(rows), "attachments": rows}


@router.get("/{attachment_id}/download")
def download(attachment_id: str) -> Response:
    context = require_request_context()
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
