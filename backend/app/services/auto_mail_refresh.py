"""Correo automático (al abrir la app y cada N minutos mientras está abierta).

Camino nuevo y acotado, separado del programador automático antiguo
(automatic_mail_scheduler), que NO se usa ni se enciende aquí:

* Interruptor propio AUTO_MAIL_REFRESH_ENABLED (apagado por defecto).
* Solo inicia la importación guiada incremental existente (lectura IMAP/API,
  no modifica buzones) y reutiliza su regla de "ya hay un trabajo activo".
* Límite: como máximo 1 incremental por cuenta por minuto.
* Si la cuenta necesita reconectarse, no se reintenta: se avisa una vez.

Este módulo nunca importa ni llama la recuperación de no procesados del
programador antiguo.
"""

from __future__ import annotations

import os
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable

ENV_FLAG = "AUTO_MAIL_REFRESH_ENABLED"
MIN_INTERVAL_SECONDS = 60
ALLOWED_INTERVAL_MINUTES = (1, 5, 15, 30)
DEFAULT_INTERVAL_MINUTES = 5
REAUTH_ACCOUNT_STATUSES = frozenset({"needs_reauth"})

_last_start: dict[str, float] = {}
_lock = threading.Lock()


def enabled() -> bool:
    return os.getenv(ENV_FLAG, "false").strip().lower() in {"1", "true", "yes", "on"}


def normalize_interval(value: Any) -> int:
    try:
        minutes = int(value)
    except (TypeError, ValueError):
        return DEFAULT_INTERVAL_MINUTES
    return minutes if minutes in ALLOWED_INTERVAL_MINUTES else DEFAULT_INTERVAL_MINUTES


def _parse_ts(value: Any) -> float | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


def reset_rate_limit() -> None:
    """Solo para pruebas."""
    with _lock:
        _last_start.clear()


def auto_refresh(
    account: dict[str, Any],
    *,
    start_incremental: Callable[[], dict[str, Any]],
    active_job: Callable[[str], dict[str, Any] | None],
    latest_job: Callable[[str], dict[str, Any] | None],
    clock: Callable[[], float] = time.time,
) -> dict[str, Any]:
    """Decide e inicia (o no) una importación incremental para la cuenta.

    start_incremental debe ser el inicio guiado existente en modo
    "incremental"; lanza PermissionError con el motivo (needs_reauth o
    yahoo_required) cuando la cuenta pide reconectar.
    """
    if not enabled():
        return {"status": "disabled"}

    account_id = str(account.get("id") or "")
    if not account_id:
        return {"status": "no_mailbox"}

    if str(account.get("status") or "") in REAUTH_ACCOUNT_STATUSES:
        return {"status": "reconnect_required", "reason": "needs_reauth"}

    active = active_job(account_id)
    if active:
        return {"status": "already_active", "job": active}

    now = clock()
    with _lock:
        latest = latest_job(account_id) or {}
        stamps = [t for t in (_last_start.get(account_id), _parse_ts(latest.get("created_at"))) if t is not None]
        newest = max(stamps) if stamps else None
        if newest is not None and now - newest < MIN_INTERVAL_SECONDS:
            return {
                "status": "rate_limited",
                "retry_after_seconds": int(MIN_INTERVAL_SECONDS - (now - newest)) + 1,
            }
        _last_start[account_id] = now

    try:
        job = start_incremental()
    except PermissionError as error:
        return {"status": "reconnect_required", "reason": str(error) or "needs_reauth"}
    except ValueError as error:
        return {"status": "skipped", "message": str(error)}
    if isinstance(job, dict) and job.get("reused"):
        return {"status": "already_active", "job": job}
    return {"status": "started", "job": job}
