"""Eliminación autogestionada de cuenta dentro de la app (Apple 5.1.1(v) y Google Play).

Reglas:
- Requiere sesión autenticada y confirmación explícita (confirmation == ELIMINAR o DELETE).
- Bandera reversible SELF_ACCOUNT_DELETE_ENABLED (default true; poner false la desactiva al instante).
- Respeta HMS_DATA_MUTATIONS_ENABLED.
- Purga la bóveda 9.16 (mailbox_account_vault), el canal inbound 9.15 y todos los datos del
  usuario en Donexto (correos, hilos, casos, adjuntos, tokens OAuth, agenda, preferencias, plan y Auth)
  mediante purge_user_everything en orden de llaves foráneas.
- JAMÁS toca los buzones originales externos (Gmail, Yahoo, Outlook, iCloud).
"""

from __future__ import annotations

import logging
import os
from typing import Any

from fastapi import APIRouter, Body, Header, HTTPException
from pydantic import BaseModel, Field

from app.api.admin_ops import purge_user_everything
from app.database.supabase import get_supabase_client
from app.security.identity import require_request_context
from app.security.mutation_guard import require_data_mutations_enabled
from app.services.inbound_forwarding import INBOUND_TABLE
from app.services.mailbox_vault import purge_vault_record

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Account"])

_VALID_CONFIRMATIONS = frozenset({"ELIMINAR", "DELETE"})


def self_account_delete_enabled() -> bool:
    return os.getenv("SELF_ACCOUNT_DELETE_ENABLED", "true").strip().lower() in {
        "1", "true", "yes", "on",
    }


class DeleteAccountRequest(BaseModel):
    confirmation: str = Field(..., min_length=1, max_length=32)
    reason: str | None = Field(default=None, max_length=300)


def _execute_self_delete(
    *,
    payload: DeleteAccountRequest | None,
    confirm_header: str | None,
) -> dict[str, Any]:
    if not self_account_delete_enabled():
        raise HTTPException(
            status_code=503,
            detail={
                "status": "self_delete_disabled",
                "message": "La eliminación autogestionada está temporalmente desactivada.",
            },
        )

    require_data_mutations_enabled("self_delete_account")
    context = require_request_context()

    raw_confirmation = (
        (payload.confirmation if payload else "") or (confirm_header or "")
    ).strip().upper()
    if raw_confirmation not in _VALID_CONFIRMATIONS:
        raise HTTPException(
            status_code=400,
            detail={
                "status": "confirmation_required",
                "message": "Para confirmar, escribe ELIMINAR o DELETE.",
            },
        )

    user_id = str(context.user.id)
    email = (context.user.email or "").strip().lower()
    client = get_supabase_client()

    vault_status = "skipped"
    if email:
        try:
            vault_result = purge_vault_record(email, client=client)
            vault_status = str(vault_result.get("status") or "purged")
        except Exception:
            logger.info("self_delete_vault_purge_best_effort_skip")
            vault_status = "unavailable"

    try:
        client.table(INBOUND_TABLE).delete().eq("user_id", user_id).execute()
    except Exception:
        logger.info("self_delete_inbound_cleanup_skip")

    purge = purge_user_everything(client, user_id)

    return {
        "status": "deleted",
        "account_deleted": True,
        "external_mailboxes_untouched": True,
        "vault_status": vault_status,
        "mode": purge.get("mode"),
        "rows_total": purge.get("rows_total"),
    }


@router.delete("/account")
def delete_own_account(
    payload: DeleteAccountRequest | None = Body(default=None),
    x_confirm_delete_account: str | None = Header(default=None),
) -> dict[str, Any]:
    return _execute_self_delete(
        payload=payload,
        confirm_header=x_confirm_delete_account,
    )


@router.post("/account/delete")
def delete_own_account_post(
    payload: DeleteAccountRequest,
    x_confirm_delete_account: str | None = Header(default=None),
) -> dict[str, Any]:
    return _execute_self_delete(
        payload=payload,
        confirm_header=x_confirm_delete_account,
    )
