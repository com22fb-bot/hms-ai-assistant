"""Rutas API para 9.15 — Plan B de reenvío inbound sin contraseñas de app."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.database.supabase import get_supabase_client
from app.security.identity import require_request_context
from app.security.mutation_guard import require_data_mutations_enabled
from app.services.inbound_forwarding import (
    ForwardedMailInput,
    ensure_persisted_forwarding_address,
    forwarding_instructions_payload,
    inbound_forward_enabled,
    ingest_forwarded_email,
    verify_inbound_request,
)

router = APIRouter(prefix="/mail/inbound-forwarding", tags=["Inbound Forwarding"])


class InboundForwardPayload(BaseModel):
    to: str = Field(..., min_length=5, max_length=320)
    from_email: str = Field(..., min_length=3, max_length=320)
    from_name: str | None = Field(default=None, max_length=200)
    subject: str = Field(default="", max_length=500)
    body_text: str = Field(default="", max_length=50000)
    body_html: str | None = Field(default=None, max_length=100000)
    message_id: str | None = Field(default=None, max_length=320)
    received_at: str | None = Field(default=None, max_length=64)


@router.get("")
def get_inbound_forwarding_config() -> dict[str, Any]:
    context = require_request_context()
    client = get_supabase_client()
    record = ensure_persisted_forwarding_address(
        client,
        user_id=context.user.id,
        workspace_id=context.workspace_id,
    )
    return {
        "status": "ok",
        "enabled": inbound_forward_enabled(),
        "only_new_mail": True,
        "requires_app_password": False,
        "address": record["address"],
        "is_active": record["is_active"],
        "instructions": forwarding_instructions_payload(),
    }


@router.post("/receive")
async def receive_inbound_forwarded_email(request: Request) -> dict[str, Any]:
    if not inbound_forward_enabled():
        raise HTTPException(
            status_code=503,
            detail={
                "status": "inbound_forward_disabled",
                "message": "El canal de reenvío inbound está desactivado (INBOUND_FORWARD_ENABLED=false).",
            },
        )
    require_data_mutations_enabled("inbound_forward_receive")

    raw_body = await request.body()
    verify_inbound_request(
        raw_body=raw_body,
        signature_header=request.headers.get("x-donexto-inbound-signature"),
        secret_header=request.headers.get("x-donexto-inbound-secret"),
    )

    try:
        parsed_json = json.loads(raw_body.decode("utf-8") or "{}")
        payload = InboundForwardPayload.model_validate(parsed_json)
    except Exception as error:
        raise HTTPException(
            status_code=422,
            detail={
                "status": "invalid_inbound_payload",
                "message": "El formato del correo reenviado no es válido.",
            },
        ) from error

    client = get_supabase_client()
    return ingest_forwarded_email(
        client,
        ForwardedMailInput(
            to_address=payload.to,
            from_email=payload.from_email,
            from_name=payload.from_name,
            subject=payload.subject,
            body_text=payload.body_text,
            body_html=payload.body_html,
            message_id=payload.message_id,
            received_at=payload.received_at,
        ),
    )
