"""Conteo rapido y acotado del historial IMAP para GET /gmail/import/inventory.

El asistente de descarga solo necesita numeros. yahoo_initial_snapshot lista
todos los UID de cada carpeta (UID SEARCH ALL en cuentas con historial
ilimitado), reintenta reconexiones con esperas de hasta ~47 s y, con
INGEST_NEWEST_FIRST, abre otra conexion para leer la fecha de cada mensaje
solo para ordenar referencias que el inventario descarta. En un buzon grande
eso puede tardar mas que el tiempo de espera del navegador.

Aqui se cuenta con STATUS (MESSAGES UNSEEN) por carpeta cuando el historial es
ilimitado, sin traer UIDs ni fechas, con un tiempo de espera corto por
operacion y un limite total. Si el conteo remoto tarda o falla, la ruta
responde 200 con el ultimo estimado conocido y inventory_deferred.
"""
from __future__ import annotations

import logging
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import datetime, timezone
from typing import Any, Callable

from app.services.gmail_import_inventory import (
    INITIAL_HISTORY_DAYS,
    LOCAL_TIMEZONE,
    is_unlimited_history,
)
from app.services.yahoo_import import (
    _history_window,
    _list_folders,
    _open_mailbox_client,
    _prepare_imap_secret,
    _provider_label,
    _quoted_mailbox,
    _select_folder,
    _uid_search,
    imap_skip_virtual_folders_enabled,
    import_all_folders_enabled,
    import_spam_trash_no_engine_enabled,
)
from app.services.yahoo_imap import (
    classify_yahoo_folder,
    discard_imap_client,
    imap_search_date,
    is_all_mail_imap_folder,
    is_nonselectable_imap_folder,
    is_virtual_duplicate_imap_folder,
    normalize_yahoo_address,
)

logger = logging.getLogger(__name__)

DEFAULT_INVENTORY_DEADLINE_SECONDS = 9.0
DEFAULT_INVENTORY_SOCKET_TIMEOUT_SECONDS = 6
_HISTORY_EPOCH_NEAR = datetime(1970, 1, 2, tzinfo=timezone.utc)

_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="import-inventory")
_STATUS_RE = re.compile(rb"(MESSAGES|UNSEEN)\s+(\d+)", re.IGNORECASE)


class InventoryDeadlineExceeded(TimeoutError):
    """El conteo remoto supero el limite de tiempo del inventario."""


def inventory_deadline_seconds() -> float:
    raw = os.getenv("IMPORT_INVENTORY_DEADLINE_SECONDS", "").strip()
    try:
        value = float(raw) if raw else DEFAULT_INVENTORY_DEADLINE_SECONDS
    except ValueError:
        value = DEFAULT_INVENTORY_DEADLINE_SECONDS
    return min(max(value, 2.0), 30.0)


def _socket_timeout_seconds() -> int:
    return max(2, min(DEFAULT_INVENTORY_SOCKET_TIMEOUT_SECONDS, int(inventory_deadline_seconds())))


def _check_deadline(deadline: float | None) -> None:
    if deadline is not None and time.monotonic() > deadline:
        raise InventoryDeadlineExceeded("inventory deadline")


def _parse_status(data: Any) -> dict[str, int]:
    out: dict[str, int] = {}
    rows = data if isinstance(data, (list, tuple)) else [data]
    for row in rows:
        if row is None:
            continue
        raw = row if isinstance(row, bytes) else str(row).encode("utf-8", errors="ignore")
        for key, value in _STATUS_RE.findall(raw):
            out[key.decode("ascii").upper()] = int(value)
    return out


def _folder_counts(
    client: Any,
    folder: str,
    *,
    unlimited: bool,
    start: datetime,
    mailbox_provider: str,
) -> tuple[int, int | None]:
    """(mensajes, no leidos o None) de una carpeta."""
    if unlimited:
        try:
            status, data = client.status(_quoted_mailbox(folder), "(MESSAGES UNSEEN)")
            if status == "OK":
                parsed = _parse_status(data)
                if "MESSAGES" in parsed:
                    return parsed["MESSAGES"], parsed.get("UNSEEN")
        except Exception:
            pass  # servidor sin STATUS utilizable: contar con SEARCH
    _select_folder(client, folder, mailbox_provider)
    if unlimited or start <= _HISTORY_EPOCH_NEAR:
        total = len(_uid_search(client, "ALL"))
        unseen: int | None = len(_uid_search(client, "UNSEEN"))
    else:
        since = imap_search_date(start)
        total = len(_uid_search(client, "SINCE", since))
        unseen = len(_uid_search(client, "SINCE", since, "UNSEEN"))
    return total, unseen


def _is_connection_loss(error: BaseException) -> bool:
    import imaplib

    return isinstance(error, (OSError, EOFError, imaplib.IMAP4.abort))


def yahoo_inventory_fast(
    address: str,
    app_password: str,
    *,
    oauth: bool = False,
    mailbox_provider: str = "yahoo",
    history_days: int | None = None,
    deadline: float | None = None,
) -> dict[str, Any]:
    address, app_password = _prepare_imap_secret(
        address, app_password, oauth=oauth, mailbox_provider=mailbox_provider,
    )
    start, current = _history_window(None, history_days)
    unlimited = is_unlimited_history(history_days) or start <= _HISTORY_EPOCH_NEAR

    client = _open_mailbox_client(
        address,
        app_password,
        timeout=_socket_timeout_seconds(),
        oauth=oauth,
        mailbox_provider=mailbox_provider,
    )
    counts = {"inbox": 0, "sent": 0, "other": 0, "draft": 0, "spam": 0, "trash": 0}
    unread = 0
    try:
        skip_virtual = imap_skip_virtual_folders_enabled()
        for folder, flags in _list_folders(client):
            _check_deadline(deadline)
            if is_nonselectable_imap_folder(flags) or is_all_mail_imap_folder(flags):
                continue
            if skip_virtual and is_virtual_duplicate_imap_folder(
                folder, flags, mailbox_provider=mailbox_provider
            ):
                continue
            role = classify_yahoo_folder(folder, flags)
            if role not in counts:
                role = "other"
            try:
                total, unseen = _folder_counts(
                    client, folder, unlimited=unlimited, start=start,
                    mailbox_provider=mailbox_provider,
                )
            except Exception as error:
                if _is_connection_loss(error):
                    raise
                continue
            counts[role] += total
            if role == "inbox" and unseen is not None:
                unread += unseen
    finally:
        try:
            discard_imap_client(client)
        except Exception:
            pass

    spam_trash = (
        counts["spam"] + counts["trash"] if import_spam_trash_no_engine_enabled() else 0
    )
    eligible = counts["inbox"] + counts["sent"] + spam_trash
    if import_all_folders_enabled():
        eligible += counts["other"]
    excluded = {"drafts": counts["draft"], "spam": counts["spam"], "trash": counts["trash"]}
    days_value = -1 if is_unlimited_history(history_days) else int(history_days or INITIAL_HISTORY_DAYS)
    return {
        "status": "ok",
        "mode": "initial_six_month_inventory",
        "email": normalize_yahoo_address(address),
        "provider": mailbox_provider,
        "provider_label": _provider_label(mailbox_provider),
        "profile_messages_total": eligible + excluded["drafts"] + excluded["spam"] + excluded["trash"],
        "profile_threads_total": eligible,
        "query": (
            f"{mailbox_provider}:since:{imap_search_date(start)} "
            f"until:{imap_search_date(current)}"
        ),
        "eligible_messages": eligible,
        "snapshot_at_utc": current.isoformat(),
        "period_start_utc": start.isoformat(),
        "period_end_utc": current.isoformat(),
        "period_start_local": start.astimezone(LOCAL_TIMEZONE).isoformat(),
        "period_end_local": current.astimezone(LOCAL_TIMEZONE).isoformat(),
        "timezone": "America/Chihuahua",
        "history_days": days_value,
        "breakdown": [
            {"key": "received", "count": counts["inbox"]},
            {"key": "sent", "count": counts["sent"]},
            {"key": "unread", "count": unread},
        ],
        "excluded": excluded,
        "inventory_deferred": False,
        "estimated_from_cache": False,
        "notice": (
            "Donexto importara todas las carpetas excepto Borradores en solo "
            "lectura; No deseados y Papelera se guardan sin activar el motor. "
            "El buzon original no se modifica."
        ),
    }


def run_with_deadline(
    fn: Callable[[float], dict[str, Any]],
    seconds: float | None = None,
) -> dict[str, Any]:
    """Ejecuta el conteo sin bloquear la respuesta mas alla del limite.

    fn recibe el instante monotonic limite para cortar entre carpetas.
    """
    limit = inventory_deadline_seconds() if seconds is None else seconds
    deadline = time.monotonic() + limit
    future = _EXECUTOR.submit(fn, deadline)
    try:
        return future.result(timeout=limit)
    except FutureTimeout as error:
        future.cancel()
        raise InventoryDeadlineExceeded("inventory deadline") from error


def last_known_estimate(account_id: str) -> int:
    """Ultimo unique_estimate (> 0) guardado en gmail_sync_jobs para la cuenta."""
    if not account_id:
        return 0
    from app.services.guided_import_job_service import _storage
    from app.services.supabase_retry import retry_supabase

    try:
        response = retry_supabase(
            lambda: _storage().client.table("gmail_sync_jobs")
            .select("unique_estimate,created_at")
            .eq("account_id", account_id)
            .order("created_at", desc=True)
            .limit(10)
            .execute(),
            delays=(0.3,),
            label="import_inventory_estimate",
        )
    except Exception:
        return 0
    for row in getattr(response, "data", None) or []:
        if not isinstance(row, dict):
            continue
        try:
            value = int(row.get("unique_estimate") or 0)
        except (TypeError, ValueError):
            value = 0
        if value > 0:
            return value
    return 0


_IMAP_LABELS = {"yahoo", "imap", "icloud", "gmail_imap", "aol"}


def deferred_inventory(
    account: dict[str, Any],
    *,
    history_days: int | None,
    reason: str,
) -> dict[str, Any]:
    estimate = last_known_estimate(str(account.get("id") or ""))
    start, current = _history_window(None, history_days)
    provider = str(account.get("provider") or "google").strip().lower() or "google"
    label = _provider_label(provider) if provider in _IMAP_LABELS else (
        "Outlook" if provider in {"microsoft", "outlook"} else "Google"
    )
    return {
        "status": "ok",
        "mode": "initial_six_month_inventory",
        "email": str(account.get("email") or ""),
        "provider": provider,
        "provider_label": label,
        "profile_messages_total": estimate,
        "profile_threads_total": estimate,
        "query": "",
        "eligible_messages": estimate,
        "snapshot_at_utc": current.isoformat(),
        "period_start_utc": start.isoformat(),
        "period_end_utc": current.isoformat(),
        "period_start_local": start.astimezone(LOCAL_TIMEZONE).isoformat(),
        "period_end_local": current.astimezone(LOCAL_TIMEZONE).isoformat(),
        "timezone": "America/Chihuahua",
        "history_days": -1 if is_unlimited_history(history_days) else int(history_days or INITIAL_HISTORY_DAYS),
        "breakdown": [],
        "excluded": {"drafts": 0, "spam": 0, "trash": 0},
        "inventory_deferred": True,
        "estimated_from_cache": estimate > 0,
        "deferred_reason": reason,
        "notice": (
            "El total del historial se calculara al iniciar la descarga. "
            "Puedes iniciar la descarga ahora."
        ),
    }
