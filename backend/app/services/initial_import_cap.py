"""Tope de la descarga histórica inicial por buzón.

`INITIAL_IMPORT_MAX_EMAILS` (default 12000) limita solo la importación
inicial. `0` desactiva el tope. Los buzones listados en
`IMAP_UNLIMITED_HISTORY_EMAILS` siguen sin tope. La sincronización
incremental de correo nuevo no usa este límite.
"""
from __future__ import annotations

import os
from typing import Any

DEFAULT_INITIAL_IMPORT_MAX_EMAILS = 12000
INITIAL_IMPORT_MAX_EMAILS_ENV = "INITIAL_IMPORT_MAX_EMAILS"


def configured_initial_import_max_emails() -> int:
    """Tope configurado. Vacío o inválido = 12000. Cero o negativo = sin tope."""
    raw = os.getenv(INITIAL_IMPORT_MAX_EMAILS_ENV, "").strip()
    if not raw:
        return DEFAULT_INITIAL_IMPORT_MAX_EMAILS
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_INITIAL_IMPORT_MAX_EMAILS
    if value <= 0:
        return 0
    return value


def mailbox_is_unlimited_history(account: dict[str, Any] | None) -> bool:
    from app.services.account_lifecycle import unlimited_history_mailbox_emails

    mailbox = str((account or {}).get("email") or "").strip().lower()
    return bool(mailbox) and mailbox in unlimited_history_mailbox_emails()


def initial_import_cap_for_account(account: dict[str, Any] | None) -> int:
    """0 significa sin tope (desactivado o buzón autorizado sin límite)."""
    if mailbox_is_unlimited_history(account):
        return 0
    return configured_initial_import_max_emails()


def is_initial_guided_job(job: dict[str, Any] | None) -> bool:
    if not job:
        return False
    meta = job.get("metadata") or {}
    if not isinstance(meta, dict):
        meta = {}
    guided_mode = str(meta.get("guided_mode") or "")
    mode = str(job.get("mode") or "")
    if guided_mode == "incremental" or mode == "incremental":
        return False
    return guided_mode == "initial" or mode == "historical"


def apply_initial_ref_cap(
    refs: list[Any],
    account: dict[str, Any] | None,
) -> tuple[list[Any], dict[str, Any]]:
    """Conserva las primeras referencias (más recientes dentro de cada carpeta)."""
    cap = initial_import_cap_for_account(account)
    cleaned = list(refs or [])
    info = {
        "max_emails_cap": cap or None,
        "cap_reached": False,
        "initial_available": len(cleaned),
    }
    if cap <= 0 or len(cleaned) <= cap:
        return cleaned, info
    info["cap_reached"] = True
    return cleaned[:cap], info


def gmail_initial_cap_fields(eligible: int, account: dict[str, Any] | None) -> dict[str, Any]:
    cap = initial_import_cap_for_account(account)
    reached = bool(cap > 0 and int(eligible or 0) > cap)
    return {
        "max_emails_cap": cap or None,
        "cap_reached": reached,
        "initial_available": int(eligible or 0),
    }


def gmail_page_budget(job: dict[str, Any], account: dict[str, Any] | None) -> int | None:
    """Cuántas referencias de Gmail puede tomar esta página. None = sin tope."""
    if not is_initial_guided_job(job):
        return None
    cap = initial_import_cap_for_account(account)
    if cap <= 0:
        return None
    already = int(job.get("messages_found") or 0)
    return max(cap - already, 0)
