"""Adjuntos: listado de metadatos y descarga bajo demanda (Pendiente 1)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

from app.security.identity import require_request_context
from app.security.rate_limit import allow_request
from app.services.attachment_download import download_attachment, list_message_attachments
from app.services.attachment_meta import (
    content_disposition,
    normalize_plan_tier,
    plus_tier_attachments_enabled,
    resolve_attachment_limit,
    served_mime,
    summarize_attachments,
)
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


def _user_plan_tier(context: Any) -> str:
    user = getattr(context, "user", None)
    for attr in ("plan_tier", "plan"):
        value = getattr(user, attr, None)
        if value:
            return normalize_plan_tier(value)
    for meta_attr in ("app_metadata", "user_metadata", "metadata"):
        meta = getattr(user, meta_attr, None)
        if isinstance(meta, dict):
            tier = meta.get("plan_tier") or meta.get("plan") or meta.get("tier")
            if tier:
                return normalize_plan_tier(tier)
    return "standard"


@router.get("/message/{message_id}")
def message_attachments(message_id: str) -> dict[str, Any]:
    context = require_request_context()
    check_list_rate(context)
    plan_tier = _user_plan_tier(context)
    max_bytes, effective_tier = resolve_attachment_limit(plan_tier)
    rows = (
        list_message_attachments(
            OAuthStorage().client,
            context.workspace_id,
            message_id,
            plan_tier=effective_tier,
        )
        if effective_tier != "standard"
        else list_message_attachments(OAuthStorage().client, context.workspace_id, message_id)
    )
    return {
        "status": "ok",
        "total": len(rows),
        "attachments": rows,
        "plan_tier": effective_tier,
        "max_download_bytes": max_bytes,
        "plus_tier_enabled": plus_tier_attachments_enabled(),
        "summary": summarize_attachments(
            rows,
            plan_tier=effective_tier,
            max_download_bytes=max_bytes,
        ),
    }


@router.get("/{attachment_id}/download")
def download(attachment_id: str) -> Response:
    context = require_request_context()
    check_download_rate(context)
    plan_tier = _user_plan_tier(context)
    item = (
        download_attachment(
            OAuthStorage().client,
            context.workspace_id,
            attachment_id,
            plan_tier=plan_tier,
        )
        if plan_tier != "standard"
        else download_attachment(OAuthStorage().client, context.workspace_id, attachment_id)
    )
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
