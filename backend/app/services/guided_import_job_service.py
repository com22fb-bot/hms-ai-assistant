from __future__ import annotations

from collections import deque
from contextlib import contextmanager
import logging
from app.services.resilience import log_ignored_error
import os
import queue
import random
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from google.oauth2.credentials import Credentials

from app.services.supabase_retry import is_transient_supabase_error, retry_supabase
from app.services.resilience import is_unique_violation
from app.services.import_categories import clean_exclude, gmail_query_exclusions
from app.services.import_exclusion_policy import completed_initial_job, exclusions_from_job
from app.services.import_failure import (
    failure_message,
    failure_reason,
    failure_superseded,
)
from app.services.gmail_full_sync import sync_gmail_page
from app.services.gmail_import_inventory import initial_import_snapshot
from app.services.oauth_storage import OAuthStorage
from app.database.supabase import get_supabase_client
from app.services.account_lifecycle import history_days_for_mailbox
from app.services.initial_import_cap import (
    apply_initial_ref_cap,
    gmail_initial_cap_fields,
    gmail_page_budget,
    initial_import_cap_for_account,
    is_initial_guided_job,
)
from app.services.imap_provider import APP_PASSWORD_IMAP_PROVIDERS
from app.services.icloud_imap import (
    IcloudImapError,
    stored_icloud_uses_app_password,
)
from app.services.yahoo_imap import YahooImapError, yahoo_imap_access
from app.services.yahoo_import import (
    YAHOO_PAGE_SIZE,
    imap_page_size,
    import_spam_trash_no_engine_enabled,
    is_yahoo_provider,
    ProviderThrottled,
    is_login_throttle_error,
    sync_yahoo_page,
    yahoo_incremental_refs,
    yahoo_initial_snapshot,
)
from app.services.microsoft_import import (
    MICROSOFT_PAGE_SIZE,
    MicrosoftImportError,
    is_microsoft_provider,
    microsoft_incremental_refs,
    microsoft_initial_snapshot,
    sync_microsoft_page,
)
from app.services.safe_case_classifier import classify_pending_messages
from app.services.message_rules_service import apply_active_rules_to_unprocessed_messages
from app.services.message_watch_service import match_watch_rules_for_account
from app.services.push_service import notify_actionable_messages
from app.core.config import settings


ACTIVE_STATUSES = {"queued", "running", "interrupted"}
_registry_lock = threading.Lock()
_job_locks_guard = threading.Lock()
_job_locks: dict[str, list[Any]] = {}


@contextmanager
def _job_lock(job_id: str):
    """Serializa escrituras del mismo trabajo; trabajos distintos no se bloquean entre sí."""
    key = str(job_id)
    with _job_locks_guard:
        entry = _job_locks.get(key)
        if entry is None:
            entry = [threading.RLock(), 0]
            _job_locks[key] = entry
        entry[1] += 1
    try:
        with entry[0]:
            yield
    finally:
        with _job_locks_guard:
            entry[1] -= 1
            if entry[1] <= 0:
                _job_locks.pop(key, None)


def max_concurrent_import_jobs() -> int:
    raw = os.getenv("MAX_CONCURRENT_IMPORT_JOBS", "").strip()
    if raw:
        try:
            return min(max(int(raw), 1), 256)
        except ValueError:
            pass
    return 8


_REF_KEYS = ("refs", "yahoo_refs", "icloud_refs", "microsoft_refs", "imap_refs", "gmail_refs")


def _is_ref_key(key: Any) -> bool:
    name = str(key).lower()
    return name in _REF_KEYS or name.endswith("_refs") or name.endswith("_message_refs")


def _clean_public(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _clean_public(v) for k, v in value.items() if not _is_ref_key(k)}
    if isinstance(value, (list, tuple)):
        return [_clean_public(v) for v in value]
    return value


def public_import_job(job: dict[str, Any] | None) -> dict[str, Any] | None:
    """Copia del trabajo para el cliente, sin las listas internas de referencias."""
    if job is None:
        return None
    return _clean_public(job)


def _is_legacy_incomplete(job: dict[str, Any] | None) -> bool:
    """Trabajos anteriores a Paquete H que se marcaron completed pese a faltar correos."""
    if not job or str(job.get("status")) != "completed":
        return False
    meta = job.get("metadata") or {}
    if not isinstance(meta, dict) or not meta.get("guided_import"):
        return False
    if "download_errors" in meta:
        return False
    if not any(key in meta for key in ("yahoo_refs", "icloud_refs", "microsoft_refs")):
        return False
    if int(job.get("errors") or 0) <= 0:
        return False
    found = int(job.get("messages_found") or 0)
    accounted = (
        int(job.get("messages_inserted") or 0)
        + int(job.get("duplicates") or 0)
        + int(meta.get("skipped_excluded") or 0)
    )
    return found > accounted


def _is_resumable_incomplete(job: dict[str, Any] | None) -> bool:
    if not job:
        return False
    meta = job.get("metadata") or {}
    if not isinstance(meta, dict):
        return False
    if str(job.get("status")) in {"failed", "paused"} and meta.get("partial") and meta.get("resumable"):
        return True
    return _is_legacy_incomplete(job)


def _historical_classifier_kwargs(job: dict[str, Any]) -> dict[str, Any]:
    meta = job.get("metadata") or {}
    mode = str(meta.get("guided_mode") or "")
    if mode == "incremental" or str(job.get("mode") or "") == "incremental":
        return {}
    if mode != "initial" and str(job.get("mode") or "") != "historical":
        return {}
    try:
        days = int(meta.get("history_days"))
    except (TypeError, ValueError):
        return {}
    # Solo importaciones históricas sin límite: el plan anual normal (183 días)
    # conserva su comportamiento anterior.
    if days == -1:
        return {"historical_backfill": True}
    return {}


class _Cancelled(Exception):
    """El dueño pidió detener la importación."""


def _is_cancelled(job: dict[str, Any] | None) -> bool:
    return bool(job) and (
        str(job.get("status")) == "cancelled" or bool(job.get("cancel_requested"))
    )


class _Paused(Exception):
    """El vigilante de la descarga la pausó (reanudable, no cancelada)."""


# Vigilante de la descarga guiada. Umbrales configurables por entorno.
WATCHDOG_DEFAULT_ERROR_RATE = 0.02
WATCHDOG_DEFAULT_MIN_SAMPLE = 50
WATCHDOG_DEFAULT_STALL_SECONDS = 300.0
WATCHDOG_DEFAULT_INTERVAL_SECONDS = 15.0


def _env_float(name: str, default: float, *, minimum: float, maximum: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return min(max(value, minimum), maximum)


def watchdog_enabled() -> bool:
    return os.getenv("IMPORT_WATCHDOG_ENABLED", "true").strip().lower() not in {"0", "false", "no", "off"}


def watchdog_error_rate_threshold() -> float:
    return _env_float("IMPORT_WATCHDOG_ERROR_RATE", WATCHDOG_DEFAULT_ERROR_RATE, minimum=0.001, maximum=1.0)


def watchdog_min_sample() -> int:
    return int(_env_float("IMPORT_WATCHDOG_MIN_SAMPLE", WATCHDOG_DEFAULT_MIN_SAMPLE, minimum=1, maximum=100000))


def watchdog_stall_seconds() -> float:
    return _env_float("IMPORT_WATCHDOG_STALL_SECONDS", WATCHDOG_DEFAULT_STALL_SECONDS, minimum=30.0, maximum=86400.0)


def _watchdog_counts(job: dict[str, Any]) -> dict[str, Any]:
    """Fórmula del vigilante (DON-99 + DON-102).

    tasa = (errores_clasificacion + errores_descarga_definitivos) / muestra

    - errores_descarga_definitivos = metadata.download_errors. Un correo que
      falló por causa transitoria se reintenta hasta 3 veces reconectando y,
      si sigue fallando, otra vez en una pasada posterior de la misma página.
      Si cualquiera de esos reintentos funciona, no suma. Solo suma cuando
      falla también en la pasada posterior (o el error no es transitorio).
      Esos correos quedan en metadata.download_retry_refs para reintentarse
      al reanudar; no se consideran perdidos.
    - errores_clasificacion = metadata.classification_errors (los mensajes que
      brain_v1 deja pendientes por microcorte no se cuentan).
    - muestra = max(mensajes revisados, mensajes insertados).
    - Pausa si muestra >= IMPORT_WATCHDOG_MIN_SAMPLE (50) y tasa > 2 %, o si
      no hay avance durante 5 minutos.
    """
    meta = job.get("metadata") or {}
    if not isinstance(meta, dict):
        meta = {}
    classification_errors = int(meta.get("classification_errors") or 0)
    download_errors = int(meta.get("download_errors") or 0)
    # DON-101: los contadores se conservan entre reanudaciones; el vigilante
    # solo mide el avance de este intento (desde su línea base).
    processed = max(0, int(job.get("cases_processed") or 0) - int(meta.get("watchdog_baseline_processed") or 0))
    inserted = max(0, int(job.get("messages_inserted") or 0) - int(meta.get("watchdog_baseline_inserted") or 0))
    errors = classification_errors + download_errors
    # Denominador: mensajes revisados; si aún no hay revisados, los insertados.
    sample = max(processed, inserted)
    return {
        "found": int(job.get("messages_found") or 0),
        "inserted": inserted,
        "processed": processed,
        "classification_errors": classification_errors,
        "download_errors": download_errors,
        "errors": errors,
        "sample": sample,
        "error_rate": round(errors / sample, 4) if sample > 0 else 0.0,
    }


def watchdog_error_rate_exceeded(job: dict[str, Any]) -> bool:
    counts = _watchdog_counts(job)
    if counts["sample"] < watchdog_min_sample():
        return False
    return counts["errors"] / counts["sample"] > watchdog_error_rate_threshold()


def _progress_signature(job: dict[str, Any]) -> tuple[int, ...]:
    return (
        int(job.get("messages_found") or 0),
        int(job.get("messages_inserted") or 0),
        int(job.get("cases_processed") or 0),
        int(job.get("pages_completed") or 0),
    )


_FRIENDLY_PAUSE_MESSAGES = {
    "error_rate_exceeded": (
        "Pausamos la descarga para revisar unas fallas de conexión con tu correo. "
        "Lo ya descargado está a salvo."
    ),
    "stalled": (
        "Pausamos la descarga porque dejó de avanzar durante unos minutos. "
        "Lo ya descargado está a salvo."
    ),
    "provider_throttled": (
        "Yahoo nos pidió ir más despacio; seguimos solos en unos minutos. "
        "Lo ya descargado está a salvo."
    ),
}


def friendly_pause_message(reason: Any) -> str:
    """Texto para el usuario, sin códigos técnicos."""
    key = str(reason or "").strip().lower()
    if key.startswith("watchdog_"):
        key = key[len("watchdog_"):]
    return _FRIENDLY_PAUSE_MESSAGES.get(
        key,
        "La descarga está en pausa. Lo ya descargado está a salvo; puedes reanudarla cuando quieras.",
    )


def _is_paused(job: dict[str, Any] | None) -> bool:
    return bool(job) and str(job.get("status")) == "paused"


def _write_watchdog_admin_event(job: dict[str, Any], reason: str, counts: dict[str, Any]) -> None:
    """Bitácora de /admin (public.admin_events). Sin correo ni datos del buzón: solo ids."""
    reason_text = {
        "error_rate_exceeded": "la tasa de incidencias superó el umbral",
        "stalled": "sin avance durante la ventana de vigilancia",
    }.get(reason, reason)
    detail = (
        f"job={job.get('id')} cuenta={job.get('account_id')} motivo={reason} ({reason_text}); "
        f"encontrados={counts['found']} insertados={counts['inserted']} revisados={counts['processed']} "
        f"errores_clasificacion={counts['classification_errors']} errores_descarga={counts['download_errors']} "
        f"tasa={counts['error_rate'] * 100:.2f}% umbral={watchdog_error_rate_threshold() * 100:.2f}%. "
        "La descarga quedó en pausa reanudable; lo descargado se conserva y lo pendiente sigue sin revisar."
    )
    try:
        response = retry_supabase(
            lambda: _storage().client.table("admin_events").insert({
                "source": "monitor",
                "severity": "aviso",
                "title": f"Descarga pausada automáticamente ({reason})"[:200],
                "detail": detail,
                "status": "abierto",
                "created_by": "guided_import_watchdog",
                "meta": {
                    "kind": "import_watchdog",
                    "reason": reason,
                    "job_id": str(job.get("id") or ""),
                    "account_id": str(job.get("account_id") or ""),
                    **counts,
                    "threshold": watchdog_error_rate_threshold(),
                },
            }).execute(),
            label="import_watchdog_admin_event",
        )
        row = _first(response)
        return str(row.get("id")) if row and row.get("id") else None
    except Exception:
        _import_logger.warning("guided_import watchdog admin event failed job=%s", str(job.get("id") or "")[:8], exc_info=True)
    return None


PROVIDER_COOLDOWN_SECONDS = (120.0, 300.0, 600.0, 1200.0, 1800.0)
PROVIDER_COOLDOWN_JITTER = 0.2
_provider_resume_timers: dict[str, Any] = {}


def _provider_cooldown_seconds(attempt: int) -> float:
    raw = os.getenv("IMPORT_PROVIDER_COOLDOWN_SECONDS", "").strip()
    schedule = PROVIDER_COOLDOWN_SECONDS
    if raw:
        try:
            schedule = tuple(float(x) for x in raw.split(",") if x.strip()) or schedule
        except ValueError:
            pass
    base = schedule[min(max(attempt, 0), len(schedule) - 1)]
    # Jitter: evita que varias descargas vuelvan a entrar a Yahoo al mismo tiempo.
    return base * (1.0 + random.uniform(0.0, PROVIDER_COOLDOWN_JITTER))


def _is_provider_throttle_exception(error: BaseException | None) -> bool:
    """Freno temporal del proveedor (LOGIN [LIMIT], UNAVAILABLE, corte al iniciar sesión)."""
    if error is None:
        return False
    if isinstance(error, ProviderThrottled):
        return True
    try:
        from app.services.yahoo_import import _is_auth_failure

        if _is_auth_failure(error):
            return False
        return bool(is_login_throttle_error(error)) and _looks_like_provider_limit(error)
    except Exception as _silent_error:
        log_ignored_error(_silent_error, location="guided_import_job_service:throttle_check")
        return False


def _looks_like_provider_limit(error: BaseException | None) -> bool:
    """Solo frenos explícitos del proveedor cuentan aquí; un corte de red sigue su ruta normal."""
    from app.services.resilience import _imap_chain
    from app.services.yahoo_import import is_throttle_error

    if is_throttle_error(error):
        return True
    for current in _imap_chain(error):
        if str(getattr(current, "code", "") or "").lower() == "throttled":
            return True
        text = str(current).lower()
        if any(m in text for m in ("unavailable", "limitó temporalmente", "limito temporalmente")):
            return True
    return False


def _job_account_or_none(job: dict[str, Any] | None) -> dict[str, Any] | None:
    try:
        account_id = str((job or {}).get("account_id") or "")
        if not account_id:
            return None
        return _storage().get_account(account_id)
    except Exception as _silent_error:
        log_ignored_error(_silent_error, location="guided_import_job_service:job_account")
        return None


def _pause_for_provider_throttle(
    job_id: str,
    *,
    account_for_resume: dict[str, Any] | None,
) -> None:
    """Pausa provider_throttled con auto_resume_at y programa la reanudación sola.

    No incrementa retry_count: los frenos del proveedor no agotan reintentos.
    """
    current = _job(job_id)
    meta = dict(current.get("metadata") or {})
    deferred = int(meta.get("provider_deferred") or 0)
    pauses = int(meta.get("provider_pause_count") or 0)
    cooldown = _provider_cooldown_seconds(pauses)
    if str(current.get("status")) == "interrupted":
        # Un trabajo interrumpido por un freno previo se convierte en pausa reanudable.
        _update_job(job_id, {"status": "running"})
    if not pause_job_provider_throttled(job_id, deferred, cooldown):
        return
    with _job_lock(job_id):
        latest = _job(job_id)
        m = dict(latest.get("metadata") or {})
        m["provider_pause_count"] = pauses + 1
        m["provider_throttle_resumes"] = int(m.get("provider_throttle_resumes") or 0)
        _update_job(job_id, {"metadata": m, "retry_count": int(current.get("retry_count") or 0)})
    if account_for_resume:
        _schedule_provider_resume(job_id, account_for_resume, cooldown)


_IMAP_STORED_PROVIDERS = ("yahoo", "icloud", "aol", "gmail_imap")


def _stored_imap_count(account: dict[str, Any] | None) -> int:
    """Correos IMAP ya guardados de este buzón (todas las carpetas importadas)."""
    try:
        account_id = str((account or {}).get("id") or "")
        if not account_id:
            return 0
        response = (
            _storage().client.table("communication_messages")
            .select("id", count="exact")
            .eq("account_id", account_id)
            .limit(1)
            .execute()
        )
        count = getattr(response, "count", None)
        if count is not None:
            return int(count or 0)
        rows = (
            _storage().client.table("communication_messages")
            .select("id")
            .eq("account_id", account_id)
            .execute()
        )
        return len(getattr(rows, "data", None) or [])
    except Exception as _silent_error:
        log_ignored_error(_silent_error, location="guided_import_job_service:stored_count")
        return 0


def _inventory_total_for(job: dict[str, Any], account: dict[str, Any] | None) -> int:
    """Total estable del inventario: lo que falta + lo ya guardado si se recortó al reanudar."""
    meta = job.get("metadata") or {}
    stored_total = int(meta.get("inventory_total") or 0)
    estimate = int(job.get("unique_estimate") or meta.get("initial_available") or 0)
    if stored_total > 0:
        return max(stored_total, estimate)
    resumed = bool(meta.get("resume_history")) or int(meta.get("resume_count") or 0) > 0
    provider = str((account or {}).get("provider") or "").lower()
    if resumed and provider in _IMAP_STORED_PROVIDERS and is_initial_guided_job(job):
        # Al reanudar, unique_estimate quedó en "lo que falta"; sumar lo ya guardado.
        return estimate + _stored_imap_count(account)
    return estimate


def _parse_iso(value: Any) -> datetime | None:
    try:
        when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return when if when.tzinfo is not None else when.replace(tzinfo=timezone.utc)


INTERRUPTED_RECOVERY_GRACE_SECONDS = 60.0
# Una página lenta puede tardar ~5 min sin latido; 8 min sin latido y sin hilo = huérfano.
STALE_RUNNING_SECONDS = 480.0
_guided_recovery_started = False
_guided_recovery_lock = threading.Lock()


def _recover_guided_jobs_once() -> dict[str, int]:
    """Recuperación del lado del servidor, sin depender de que la app consulte el estado.

    - pausas provider_throttled vencidas -> se reanudan solas (ilimitado);
    - trabajos guiados interrumpidos por un freno del proveedor -> pausa
      provider_throttled con reanudación automática;
    - otros trabajos guiados interrumpidos sin hilo activo -> se reinician.
    """
    result = {"throttled_resumed": 0, "throttle_paused": 0, "interrupted_restarted": 0, "stale_restarted": 0, "stalled_resumed": 0}
    if not _enabled():
        return result
    rows = _rows(
        _storage().client.table("gmail_sync_jobs")
        .select("*")
        .in_("status", ["paused", "interrupted", "running", "queued"])
        .order("created_at")
        .limit(200)
        .execute()
    )
    now = _now()
    for job in rows:
        meta = job.get("metadata") or {}
        if not isinstance(meta, dict) or not meta.get("guided_import") or job.get("cancel_requested"):
            continue
        job_id = str(job["id"])
        with _registry_lock:
            busy = job_id in _running_jobs
        if busy:
            continue
        status = str(job.get("status"))
        try:
            if status == "paused" and meta.get("pause_reason") == "provider_throttled":
                due = _parse_iso(meta.get("auto_resume_at"))
                if due is None or now < due:
                    continue
                account = _job_account_or_none(job)
                if not account:
                    continue
                _resume_incomplete_job(account, job, None)
                with _job_lock(job_id):
                    latest = _job(job_id)
                    m = dict(latest.get("metadata") or {})
                    m["provider_throttle_resumes"] = int(m.get("provider_throttle_resumes") or 0) + 1
                    m["last_auto_resume_at"] = _iso()
                    _update_job(job_id, {"metadata": m})
                result["throttled_resumed"] += 1
                _import_logger.warning("guided_import server auto-resumed provider pause job=%s", job_id[:8])
            elif status == "paused" and meta.get("pause_reason") == "stalled":
                # Pausa del vigilante por falta de avance: se reanuda sola tras una
                # espera corta, con espera creciente si se repite. No es un fallo.
                paused_at = _parse_iso((meta.get("watchdog") or {}).get("paused_at")) or _parse_iso(job.get("heartbeat_at"))
                stalls = int(meta.get("stall_auto_resumes") or 0)
                wait = min(1800.0, 120.0 * (2 ** min(stalls, 4)))
                if paused_at is None or (now - paused_at).total_seconds() < wait:
                    continue
                account = _job_account_or_none(job)
                if not account:
                    continue
                _resume_incomplete_job(account, job, None)
                with _job_lock(job_id):
                    latest = _job(job_id)
                    m = dict(latest.get("metadata") or {})
                    m["stall_auto_resumes"] = stalls + 1
                    m["last_auto_resume_at"] = _iso()
                    _update_job(job_id, {"metadata": m})
                result["stalled_resumed"] = result.get("stalled_resumed", 0) + 1
                _import_logger.warning("guided_import server auto-resumed stalled pause job=%s", job_id[:8])
            elif status in {"running", "queued"}:
                # Reinicio del backend (p. ej. un despliegue) mientras descargaba:
                # el hilo ya no existe y nadie actualiza el latido. Se reinicia solo.
                beat = _parse_iso(job.get("heartbeat_at") or job.get("updated_at"))
                if beat is None or (now - beat).total_seconds() < STALE_RUNNING_SECONDS:
                    continue
                if _start_thread(job_id):
                    result["stale_restarted"] = result.get("stale_restarted", 0) + 1
                    _import_logger.warning(
                        "guided_import server restarted stale %s job=%s", status, job_id[:8]
                    )
            elif status == "interrupted":
                beat = _parse_iso(job.get("heartbeat_at") or job.get("updated_at"))
                if beat is not None and (now - beat).total_seconds() < INTERRUPTED_RECOVERY_GRACE_SECONDS:
                    continue
                last_error = str(job.get("last_error") or "")
                if _looks_like_provider_limit(Exception(last_error)) and failure_reason(last_error) != "auth":
                    _pause_for_provider_throttle(job_id, account_for_resume=_job_account_or_none(job))
                    result["throttle_paused"] += 1
                    _import_logger.warning("guided_import interrupted by provider limit -> paused job=%s", job_id[:8])
                    continue
                if int(job.get("retry_count") or 0) > int(job.get("max_retries") or 3):
                    continue
                if failure_reason(last_error) == "auth":
                    # Credenciales rechazadas o revocadas: no se reintenta solo.
                    continue
                if _start_thread(job_id):
                    result["interrupted_restarted"] += 1
                    _import_logger.warning("guided_import server restarted interrupted job=%s", job_id[:8])
        except Exception as error:
            _import_logger.warning(
                "guided_import server recovery failed job=%s err=%s", job_id[:8], type(error).__name__
            )
    return result


def _guided_recovery_interval() -> float:
    return _env_float("GUIDED_IMPORT_RECOVERY_INTERVAL_SECONDS", 30.0, minimum=5.0, maximum=600.0)


def _guided_recovery_worker() -> None:
    time.sleep(20)
    while True:
        try:
            _recover_guided_jobs_once()
        except Exception as error:
            _import_logger.warning("guided_import recovery cycle failed err=%s", type(error).__name__)
        time.sleep(_guided_recovery_interval())


def start_guided_import_recovery() -> bool:
    """Hilo de fondo que reanuda pausas por proveedor y reinicia interrumpidos."""
    global _guided_recovery_started
    if not _enabled() or not settings.data_mutations_enabled:
        return False
    with _guided_recovery_lock:
        if _guided_recovery_started:
            return False
        _guided_recovery_started = True
    threading.Thread(target=_guided_recovery_worker, name="donexto-guided-import-recovery", daemon=True).start()
    return True


def _recover_provider_pause_if_due(account: dict[str, Any], jobs: list[dict[str, Any]]) -> None:
    """Tras un reinicio, la pausa por proveedor se reanuda sola al vencer el enfriamiento."""
    try:
        for job in jobs or []:
            meta = job.get("metadata") or {}
            if str(job.get("status")) != "paused" or meta.get("pause_reason") != "provider_throttled":
                continue
            due = meta.get("auto_resume_at")
            if not due or job.get("cancel_requested"):
                return
            when = datetime.fromisoformat(str(due).replace("Z", "+00:00"))
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            job_id = str(job["id"])
            if _now() >= when and job_id not in _provider_resume_timers:
                _schedule_provider_resume(job_id, account, 0.0)
            return
    except Exception as error:
        _import_logger.warning("guided_import provider pause recovery check failed err=%s", type(error).__name__)


def pause_job_provider_throttled(job_id: str, deferred: int, cooldown: float) -> bool:
    """Pausa reanudable con motivo propio: el proveedor corta o frena de forma sostenida."""
    with _job_lock(job_id):
        current = _job(job_id)
        if _is_cancelled(current) or str(current.get("status")) not in {"running", "queued"}:
            return False
        meta = dict(current.get("metadata") or {})
        meta.update({
            "partial": True,
            "resumable": True,
            "completion_state": "paused",
            "pause_reason": "provider_throttled",
            "provider_deferred": int(deferred),
            "auto_resume_at": _iso(_now() + timedelta(seconds=cooldown)),
        })
        _update_job(job_id, {
            "status": "paused",
            "last_error": "provider_throttled: el proveedor de correo pidió ir más despacio o cortó la conexión.",
            "heartbeat_at": _iso(),
            "metadata": meta,
        })
    _import_logger.warning("guided_import paused provider_throttled job=%s deferred=%d", job_id[:8], deferred)
    try:
        _write_watchdog_admin_event({**current, "metadata": meta}, "provider_throttled", _watchdog_counts(current))
    except Exception as _silent_error:
        log_ignored_error(_silent_error, location="guided_import_job_service:411")
        pass
    return True


def _schedule_provider_resume(job_id: str, account: dict[str, Any], cooldown: float) -> None:
    """Reanuda sola la pausa por proveedor tras el enfriamiento, si nadie la cambió."""
    def _go() -> None:
        _provider_resume_timers.pop(job_id, None)
        try:
            current = _job(job_id)
            meta = current.get("metadata") or {}
            if str(current.get("status")) != "paused" or meta.get("pause_reason") != "provider_throttled":
                return
            if current.get("cancel_requested"):
                return
            _resume_incomplete_job(account, current, None)
            _import_logger.warning("guided_import auto-resumed after provider cooldown job=%s", job_id[:8])
        except Exception as error:
            _import_logger.warning("guided_import provider auto-resume failed job=%s err=%s", job_id[:8], type(error).__name__)

    old = _provider_resume_timers.pop(job_id, None)
    if old is not None:
        old.cancel()
    timer = threading.Timer(cooldown, _go)
    timer.daemon = True
    _provider_resume_timers[job_id] = timer
    timer.start()


def _refs_key_for(meta: dict[str, Any]) -> str | None:
    for key in ("yahoo_refs", "icloud_refs"):
        if key in meta:
            return key
    return None


def _move_refs_to_end(refs: list[str], deferred: list[str]) -> tuple[list[str], int]:
    """Manda las referencias diferidas al final para que el cursor avance."""
    wanted = set(deferred)
    keep = [ref for ref in refs if ref not in wanted]
    moved = [ref for ref in refs if ref in wanted]
    return keep + moved, len(moved)


def _handle_provider_deferral(job_id: str, account: dict[str, Any], sync_page: dict[str, Any], offset: int) -> bool:
    """Devuelve True si el trabajo quedó pausado (provider_throttled).

    DON-101: los mensajes diferidos no bloquean el cursor. Tras una ronda se
    marcan como diferidos, se mandan al final de la lista y la descarga sigue
    con la página siguiente. Al terminar la lista principal se hace un barrido
    final de los diferidos; si vuelven a fallar, el cursor avanza igual.
    """
    deferred = int(sync_page.get("deferred_count") or 0)
    deferred_refs = [str(item) for item in (sync_page.get("deferred_refs") or []) if item]
    with _job_lock(job_id):
        current = _job(job_id)
        meta = dict(current.get("metadata") or {})
        rounds = int(meta.get("provider_deferral_rounds") or 0) + 1
        meta["provider_deferral_rounds"] = rounds
        meta["provider_deferred"] = deferred
        key = _refs_key_for(meta)
        refs = [str(item) for item in (meta.get(key) or []) if item] if key else []
        hold = [str(item) for item in (meta.get("deferred_hold") or []) if item]
        in_sweep = bool(meta.get("deferred_sweep"))
        page_size = max(1, int(current.get("batch_size") or 80))
        values: dict[str, Any] = {"heartbeat_at": _iso()}
        if key and refs and deferred_refs and in_sweep:
            # Barrido final: no repetir; avanzar aunque vuelvan a fallar.
            meta["deferred_sweep_failed"] = len(set(hold) | set(deferred_refs))
            values["next_page_token"] = str(offset + page_size)
            _import_logger.warning(
                "guided_import deferred sweep advances job=%s offset=%d deferred=%d",
                job_id[:8], offset, deferred,
            )
        elif key and refs and deferred_refs:
            new_refs, moved = _move_refs_to_end(refs, deferred_refs)
            meta[key] = new_refs
            hold = list(dict.fromkeys([*hold, *deferred_refs]))
            meta["deferred_hold"] = hold[-5000:]
            # Lo que sigue en 'offset' ahora es la página siguiente.
            tail_start = len(new_refs) - len([ref for ref in new_refs if ref in set(hold)])
            if offset >= tail_start:
                # Ya no queda lista principal: empieza el barrido final.
                meta["deferred_sweep"] = True
                values["next_page_token"] = str(tail_start)
            else:
                values["next_page_token"] = str(offset)
            _import_logger.warning(
                "guided_import deferred moved to end job=%s offset=%d moved=%d tail_start=%d sweep=%s",
                job_id[:8], offset, moved, tail_start, bool(meta.get("deferred_sweep")),
            )
        else:
            values["next_page_token"] = str(offset)
        values["metadata"] = meta
        _update_job(job_id, values)
    sustained = bool(sync_page.get("provider_blocked")) and rounds >= 2
    if not sustained and rounds < 4:
        time.sleep(min(60.0, 5.0 * rounds))
        return False
    cooldown = _provider_cooldown_seconds(int(meta.get("provider_pause_count") or 0))
    if pause_job_provider_throttled(job_id, deferred, cooldown):
        with _job_lock(job_id):
            latest = _job(job_id)
            m = dict(latest.get("metadata") or {})
            m["provider_pause_count"] = int(m.get("provider_pause_count") or 0) + 1
            _update_job(job_id, {"metadata": m})
        _schedule_provider_resume(job_id, account, cooldown)
    return True


def pause_job_by_watchdog(job_id: str, reason: str) -> bool:
    """Pausa reanudable: status=paused, partial+resumable, motivo en metadata y last_error."""
    with _job_lock(job_id):
        current = _job(job_id)
        if str(current.get("status")) != "running" or _is_cancelled(current):
            return False
        counts = _watchdog_counts(current)
        meta = dict(current.get("metadata") or {})
        message = (
            f"watchdog_{reason}: la descarga se pausó automáticamente "
            + (
                f"(incidencias {counts['errors']} de {counts['sample']} mensajes, {counts['error_rate'] * 100:.1f}%). "
                if reason == "error_rate_exceeded"
                else f"(sin avance durante {int(watchdog_stall_seconds() // 60)} min). "
            )
            + "Lo ya descargado se conserva; puedes reanudarla para continuar."
        )
        meta.update({
            "partial": True,
            "resumable": True,
            "completion_state": "paused",
            "pause_reason": reason,
            "watchdog": {**counts, "reason": reason, "paused_at": _iso()},
        })
        _update_job(job_id, {
            "status": "paused",
            "last_error": message,
            "heartbeat_at": _iso(),
            "metadata": meta,
        })
    _import_logger.warning("guided_import watchdog paused job=%s reason=%s", job_id[:8], reason)
    admin_event_id = _write_watchdog_admin_event({**current, "metadata": meta}, reason, counts)
    _notify_job_alert(
        {**current, "metadata": meta},
        alert_type="import_watchdog_paused",
        reason=f"watchdog_{reason}",
        admin_event_id=admin_event_id,
    )
    return True


def _notify_job_alert(
    job: dict[str, Any],
    *,
    alert_type: str,
    reason: str,
    admin_event_id: str | None = None,
) -> None:
    """DON-102 E/F: alerta en segundo plano (webhook firmado + diagnóstico IA). Nunca lanza."""
    try:
        from app.services.alert_notifications import notify_alert

        meta = job.get("metadata") or {}
        if not isinstance(meta, dict):
            meta = {}
        counts = _watchdog_counts(job)
        last_error = str(job.get("last_error") or "")
        code = last_error.split(":", 1)[0] if ":" in last_error[:60] else ""
        notify_alert({
            "type": alert_type,
            "job_id": str(job.get("id") or ""),
            "mailbox_id": str(job.get("account_id") or ""),
            "workspace_id": str(job.get("workspace_id") or ""),
            "reason": reason,
            "counts": counts,
            "error_rate": counts.get("error_rate"),
            "admin_event_id": admin_event_id,
            "technical": {
                "stage": "guided_import",
                "code": code[:60],
                "summary": f"status={job.get('status')} motivo={reason}",
                "download_failures": meta.get("download_failures") or [],
                "download_error_summary": meta.get("download_error_summary") or {},
            },
            "technical_summary": (
                f"Descarga {str(job.get('id') or '')[:8]} estado={job.get('status')} motivo={reason}; "
                f"insertados={counts['inserted']} revisados={counts['processed']} "
                f"errores_descarga={counts['download_errors']} errores_clasificacion={counts['classification_errors']} "
                f"tasa={counts['error_rate'] * 100:.2f}%."
            ),
            "title": f"Descarga: {alert_type} ({reason})",
        })
    except Exception:
        _import_logger.warning("guided_import alert enqueue failed", exc_info=False)


class _JobWatchdog:
    """Revisa cada pocos segundos la tasa de incidencias y el avance del trabajo."""

    def __init__(self, job_id: str) -> None:
        self.job_id = job_id
        self.stopped = threading.Event()
        self.thread: threading.Thread | None = None
        self.signature: tuple[int, ...] | None = None
        self.last_progress = time.monotonic()

    def check_once(self, now: float | None = None) -> str | None:
        now = time.monotonic() if now is None else now
        job = _job(self.job_id)
        if str(job.get("status")) != "running" or _is_cancelled(job):
            return None
        signature = _progress_signature(job) + (str(job.get("heartbeat_at") or ""),)
        if signature != self.signature:
            self.signature = signature
            self.last_progress = now
        if watchdog_error_rate_exceeded(job):
            return "error_rate_exceeded" if pause_job_by_watchdog(self.job_id, "error_rate_exceeded") else None
        if now - self.last_progress >= watchdog_stall_seconds():
            return "stalled" if pause_job_by_watchdog(self.job_id, "stalled") else None
        return None

    def _run(self) -> None:
        interval = _env_float(
            "IMPORT_WATCHDOG_INTERVAL_SECONDS", WATCHDOG_DEFAULT_INTERVAL_SECONDS, minimum=1.0, maximum=300.0,
        )
        while not self.stopped.wait(interval):
            try:
                if self.check_once():
                    return
            except Exception:
                _import_logger.warning("guided_import watchdog check failed job=%s", self.job_id[:8], exc_info=True)

    def start(self) -> None:
        if not watchdog_enabled():
            return
        self.thread = threading.Thread(
            target=self._run, name=f"hms-guided-watchdog-{self.job_id[:8]}", daemon=True,
        )
        self.thread.start()

    def stop(self) -> None:
        self.stopped.set()


def _is_active(job: dict[str, Any] | None) -> bool:
    return bool(job) and str(job.get("status")) in ACTIVE_STATUSES and not _is_cancelled(job)
_running_jobs: set[str] = set()
_import_queue: "deque[str]" = deque()
_active_import_slots = [0]


_import_logger = logging.getLogger(__name__)


def _notify_or_suppress(*, account_id: str, workspace_id: str, candidates: int) -> None:
    """Avisos push de la importación guiada, apagados salvo IMPORT_PUSH_NOTIFICATIONS_ENABLED=true."""
    if not settings.import_push_notifications_enabled:
        _import_logger.info(
            "guided_import push suppressed: candidates=%d account=%s",
            candidates,
            account_id,
        )
        return
    notify_actionable_messages(
        account_id=account_id,
        workspace_id=workspace_id,
        limit=max(candidates, 1),
    )


def _enabled() -> bool:
    return os.getenv(
        "HMS_GUIDED_IMPORT_ENABLED",
        "true",
    ).strip().lower() in {"1", "true", "yes", "on"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime | None = None) -> str:
    current = value or _now()
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current.astimezone(timezone.utc).isoformat()


def _rows(response: Any) -> list[dict[str, Any]]:
    data = getattr(response, "data", None)

    if isinstance(data, list):
        return [row for row in data if isinstance(row, dict)]

    if isinstance(data, dict):
        return [data]

    return []


def _first(response: Any) -> dict[str, Any] | None:
    rows = _rows(response)
    return rows[0] if rows else None


def _storage() -> OAuthStorage:
    return OAuthStorage()


def is_icloud_provider(account: dict[str, Any] | None) -> bool:
    provider = str((account or {}).get("provider") or "").strip().lower()
    return provider in APP_PASSWORD_IMAP_PROVIDERS


def _app_password_provider(account: dict[str, Any]) -> str:
    provider = str((account or {}).get("provider") or "").strip().lower()
    return provider if provider in APP_PASSWORD_IMAP_PROVIDERS else "icloud"


def _icloud_secret(account: dict[str, Any]) -> tuple[str, str]:
    email = str(account.get("email") or "").strip()
    stored = retry_supabase(
        lambda: _storage().get_credentials(str(account["id"])),
        label="import_credentials_read",
    ) or {}
    secret = str(stored.get("access_token") or "")
    if not email or not secret or not stored_icloud_uses_app_password(stored):
        label = {"gmail_imap": "Gmail", "aol": "AOL Mail"}.get(_app_password_provider(account), "iCloud")
        raise IcloudImapError(
            f"Vuelve a conectar {label}. Donexto ya no tiene la contraseña de app.",
            code="icloud_credentials_missing",
        )
    return email, secret


def _yahoo_secret(account: dict[str, Any]) -> tuple[str, str, bool]:
    stored = retry_supabase(
        lambda: _storage().get_credentials(str(account["id"])),
        label="import_credentials_read",
    ) or {}
    return yahoo_imap_access(stored, str(account.get("email") or ""))


def _job(job_id: str) -> dict[str, Any]:
    row = _first(
        retry_supabase(
            lambda: _storage().client.table("gmail_sync_jobs")
            .select("*")
            .eq("id", job_id)
            .limit(1)
            .execute(),
            label="import_job_read",
        )
    )
    if not row:
        raise RuntimeError("Trabajo de importación no encontrado.")
    return row


_STATUS_LIGHT_RPC = "guided_import_status_light"


def _light_status_snapshot(account_id: str) -> dict[str, Any] | None:
    """Lee trabajos sin las listas de referencias, si la función SQL existe.

    Si la función todavía no está aplicada, devuelve None y el estado usa la
    lectura anterior. Así el contrato no depende de aplicar la migración antes
    de publicar el código.
    """
    try:
        response = retry_supabase(
            lambda: _storage().client.rpc(
                _STATUS_LIGHT_RPC, {"p_account_id": account_id}
            ).execute(),
            label="import_status_light",
        )
    except Exception as _silent_error:
        log_ignored_error(_silent_error, location="guided_import_job_service:733")
        return None
    data = getattr(response, "data", None)
    if isinstance(data, list) and data and isinstance(data[0], dict):
        data = data[0]
    if not isinstance(data, dict) or "jobs" not in data:
        return None
    return data


def _guided_jobs_from_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        row
        for row in rows
        if bool((row.get("metadata") or {}).get("guided_import"))
    ]


def _guided_jobs(account_id: str) -> list[dict[str, Any]]:
    rows = _rows(
        retry_supabase(
            lambda: _storage().client.table("gmail_sync_jobs")
            .select("*")
            .eq("account_id", account_id)
            .order("created_at", desc=True)
            .limit(30)
            .execute(),
            label="import_jobs_read",
        )
    )
    return [
        row
        for row in rows
        if bool((row.get("metadata") or {}).get("guided_import"))
    ]


def _active_guided_job(account_id: str) -> dict[str, Any] | None:
    return next(
        (
            row
            for row in _guided_jobs(account_id)
            if _is_active(row)
        ),
        None,
    )


def _completed_initial_from_rows(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    guided = [
        row for row in rows
        if isinstance(row.get("metadata") or {}, dict)
        and bool((row.get("metadata") or {}).get("guided_import"))
        and row.get("mode") == "historical"
        and row.get("status") == "completed"
    ]
    initial = [
        row for row in guided
        if str((row.get("metadata") or {}).get("guided_mode") or "") == "initial"
    ]
    chosen = initial or guided
    chosen.sort(key=lambda row: str(row.get("created_at") or ""), reverse=True)
    return chosen[0] if chosen else None


def _completed_initial_job(
    account_id: str,
) -> dict[str, Any] | None:
    # P1: consulta filtrada (no la ventana de los últimos 30 trabajos), para que
    # la inicial no se pierda entre los incrementales de la sincronización automática.
    return completed_initial_job(_storage().client, account_id)


def _incremental_query(account: dict[str, Any]) -> str:
    last_sync_at = account.get("last_sync_at")
    before_epoch = int(_now().timestamp())

    if last_sync_at:
        parsed = datetime.fromisoformat(
            str(last_sync_at).replace("Z", "+00:00")
        )
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        after_epoch = max(int(parsed.timestamp()) - 300, 0)
        return (
            f"after:{after_epoch} before:{before_epoch} "
            "-in:spam -in:trash -in:drafts"
        )

    return (
        f"newer_than:7d before:{before_epoch} "
        "-in:spam -in:trash -in:drafts"
    )


def _update_job(
    job_id: str,
    values: dict[str, Any],
) -> dict[str, Any] | None:
    # Valores absolutos: repetir la misma escritura no duplica contadores.
    return _first(
        retry_supabase(
            lambda: _storage().client.table("gmail_sync_jobs")
            .update(values)
            .eq("id", job_id)
            .execute(),
            label="import_job_update",
        )
    )


def _merge_classification(
    job: dict[str, Any],
    result: dict[str, Any],
) -> dict[str, Any]:
    metadata = dict(job.get("metadata") or {})
    totals = dict(metadata.get("classification_totals") or {})

    for key, value in (result.get("categories") or {}).items():
        totals[key] = int(totals.get(key) or 0) + int(value or 0)

    metadata["classification_totals"] = totals
    metadata.setdefault("download_errors", 0)
    metadata["classification_errors"] = int(metadata.get("classification_errors") or 0) + int(
        result.get("errors") or 0
    )
    metadata["without_case"] = int(
        metadata.get("without_case") or 0
    ) + int(result.get("without_case") or 0)
    return metadata


def _launch_scheduled(job_id: str) -> None:
    """Arranca un trabajo que ya reservó un lugar. Se llama con _registry_lock."""
    thread = threading.Thread(
        target=_run_scheduled,
        args=(job_id,),
        name=f"hms-guided-import-{job_id[:8]}",
        daemon=True,
    )
    thread.start()


def _dispatch_queued_locked() -> None:
    while _import_queue and _active_import_slots[0] < max_concurrent_import_jobs():
        next_id = _import_queue.popleft()
        _active_import_slots[0] += 1
        try:
            _launch_scheduled(next_id)
        except Exception:
            _active_import_slots[0] -= 1
            _running_jobs.discard(next_id)
            _import_logger.warning("guided_import could not start queued job=%s", next_id[:8], exc_info=True)


_scheduled_context = threading.local()


def _run_scheduled(job_id: str) -> None:
    _scheduled_context.job_id = job_id
    try:
        _run_job(job_id)
    finally:
        _scheduled_context.job_id = None
        with _registry_lock:
            _active_import_slots[0] = max(0, _active_import_slots[0] - 1)
            _running_jobs.discard(job_id)
            _dispatch_queued_locked()


def _start_thread(job_id: str) -> bool:
    """Ejecuta hasta MAX_CONCURRENT_IMPORT_JOBS; el resto espera en cola FIFO sin crear hilos."""
    if not _enabled():
        return False

    with _registry_lock:
        if job_id in _running_jobs:
            return False
        _running_jobs.add(job_id)
        if _active_import_slots[0] >= max_concurrent_import_jobs() or _import_queue:
            _import_queue.append(job_id)
            _dispatch_queued_locked()
            return True
        _active_import_slots[0] += 1
        try:
            _launch_scheduled(job_id)
        except Exception:
            _active_import_slots[0] -= 1
            _running_jobs.discard(job_id)
            raise
    return True


def _bump(job_id: str, increments: dict[str, int], extra: Any = None) -> None:
    """Suma contadores del job sin pisar los del otro hilo (descarga / identificación).

    DON-102: ante un microcorte de Supabase se reintenta. Los valores se
    calculan como absolutos a partir de una lectura base; si el intento
    anterior alcanzó a escribir, se detecta por heartbeat_at y no se suma dos
    veces. Si otro hilo (clasificación) escribió en medio, se recalcula.
    """
    with _job_lock(job_id):
        base = _job(job_id)
        for attempt in range(3):
            current = base
            values: dict[str, Any] = {
                key: int(current.get(key) or 0) + int(value or 0) for key, value in increments.items()
            }
            if callable(extra):
                values.update(extra(current))
            values["heartbeat_at"] = _iso()
            try:
                _update_job(job_id, values)
                return
            except Exception as error:
                if attempt >= 2 or not is_transient_supabase_error(error):
                    raise
                _import_logger.warning(
                    "guided_import bump transient err=%s attempt=%d job=%s",
                    type(error).__name__, attempt + 1, job_id[:8],
                )
                time.sleep((0.5, 1.5)[attempt])
                try:
                    latest = _job(job_id)
                except Exception as _silent_error:
                    log_ignored_error(_silent_error, location="guided_import_job_service:957")
                    continue
                if latest.get("heartbeat_at") == values["heartbeat_at"]:
                    return  # el intento anterior sí se guardó
                if latest.get("heartbeat_at") == base.get("heartbeat_at"):
                    continue  # no se guardó y nadie más escribió
                base = latest
        raise RuntimeError("No fue posible actualizar el avance de la descarga.")


def decouple_classification_enabled() -> bool:
    """INGEST_DECOUPLE_CLASSIFICATION (apagado por defecto): la descarga nunca espera a la clasificación."""
    return os.getenv("INGEST_DECOUPLE_CLASSIFICATION", "").strip().lower() in {"1", "true", "yes", "on", "si", "sí"}


def _classify_queue_pages() -> int:
    try:
        return max(1, min(int(os.getenv("INGEST_CLASSIFY_QUEUE_PAGES", "8")), 100))
    except ValueError:
        return 8


def _classify_with_transient_retry(
    job_id: str,
    *,
    account_id: str,
    workspace_id: str,
    limit: int,
    message_ids: list[str] | None = None,
    historical_kwargs: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Clasifica un lote y reintenta ante microcortes de Supabase (hasta 3 intentos, 1 s y 3 s).

    Solo se repite classify_pending_messages: vuelve a leer únicamente los
    mensajes con case_processed=false, así que lo ya clasificado no se
    duplica. Antes de cada reintento se revisa si el dueño pidió detener la
    descarga. Los contadores se suman una sola vez, con el resultado final.
    """
    from app.services.supabase_retry import IMPORT_RETRY_DELAYS

    delays = tuple(IMPORT_RETRY_DELAYS)
    kwargs = dict(historical_kwargs or {})
    for attempt in range(len(delays) + 1):
        try:
            if message_ids is None:
                return classify_pending_messages(
                    account_id=account_id, workspace_id=workspace_id, limit=limit, **kwargs,
                )
            return classify_pending_messages(
                account_id=account_id, workspace_id=workspace_id, limit=limit,
                message_ids=message_ids, **kwargs,
            )
        except Exception as error:
            if attempt >= len(delays) or not is_transient_supabase_error(error):
                raise
            if _is_cancelled(_job(job_id)) or _is_paused(_job(job_id)):
                raise
            _import_logger.warning(
                "guided_import classify retry job=%s attempt=%d err=%s",
                job_id[:8], attempt + 1, type(error).__name__,
            )
            time.sleep(delays[attempt])
            if _is_cancelled(_job(job_id)) or _is_paused(_job(job_id)):
                raise
    raise AssertionError("unreachable")


def _classifier_worker(job_id: str, work: "queue.Queue[list[str] | None]", account_id: str, workspace_id: str) -> None:
    """Identificación de casos en paralelo a la descarga (pipeline)."""
    while True:
        ids = work.get()
        try:
            if ids is None:
                return
            current_job = _job(job_id)
            if _is_cancelled(current_job) or _is_paused(current_job):
                continue
            t0 = time.monotonic()
            apply_active_rules_to_unprocessed_messages(
                account_id=account_id, workspace_id=workspace_id, limit=len(ids), message_ids=ids,
            )
            result = _classify_with_transient_retry(
                job_id,
                account_id=account_id, workspace_id=workspace_id, limit=len(ids), message_ids=ids,
                historical_kwargs=_historical_classifier_kwargs(current_job),
            )
            match_watch_rules_for_account(account_id=account_id, workspace_id=workspace_id)
            _notify_or_suppress(account_id=account_id, workspace_id=workspace_id, candidates=len(ids))
            _bump(
                job_id,
                {
                    "cases_processed": int(result.get("processed") or 0),
                    "created_cases": int(result.get("created_cases") or 0),
                    "linked_cases": int(result.get("linked_cases") or 0),
                    "errors": int(result.get("errors") or 0),
                },
                extra=lambda current: {"metadata": _merge_classification(current, result)},
            )
            _import_logger.warning(
                "guided_import timing phase=identify job=%s n=%d seconds=%.2f",
                job_id[:8], len(ids), time.monotonic() - t0,
            )
        except Exception:
            _import_logger.warning("guided_import identify batch failed job=%s", job_id[:8], exc_info=True)
            try:
                failed_n = len(ids or [])
                _bump(
                    job_id,
                    {"errors": failed_n},
                    extra=lambda current, failed_n=failed_n: {
                        "metadata": _merge_classification(current, {"errors": failed_n})
                    },
                )
            except Exception as _silent_error:
                log_ignored_error(_silent_error, location="guided_import_job_service:1070")
                pass
        finally:
            work.task_done()


def _close_imap_session(session: dict[str, Any]) -> None:
    client = session.pop("client", None)
    if client is not None:
        try:
            client.logout()
        except Exception as _silent_error:
            log_ignored_error(_silent_error, location="guided_import_job_service:1081")
            pass


def _touch_heartbeat(job_id: str) -> None:
    """Latido durante una página larga (reintentos/esperas IMAP) sin cambiar contadores."""
    try:
        current = _job(job_id)
        if str(current.get("status")) == "running":
            _update_job(job_id, {"heartbeat_at": _iso()})
    except Exception as _silent_error:
        log_ignored_error(_silent_error, location="guided_import_job_service:touch_heartbeat")


def _run_job(job_id: str) -> None:
    decoupled = decouple_classification_enabled()
    # Desacoplado: cola acotada; si la clasificación va atrasada, la descarga NO espera
    # y el barrido final identifica lo que quedó pendiente.
    work: "queue.Queue[list[str] | None]" = queue.Queue(maxsize=_classify_queue_pages() if decoupled else 0)
    deferred_to_sweep = 0
    classifier: threading.Thread | None = None
    imap_session: dict[str, Any] = {}
    watchdog = _JobWatchdog(job_id)

    def _finish_classifier(timeout: float | None = None) -> None:
        if classifier is not None and classifier.is_alive():
            work.put(None)
            classifier.join(timeout)

    try:
        if _is_cancelled(_job(job_id)):
            raise _Cancelled()
        watchdog.start()
        _update_job(
            job_id,
            {
                "status": "running",
                "started_at": _iso(),
                "heartbeat_at": _iso(),
                "last_error": None,
            },
        )

        while True:
            job = _job(job_id)
            if _is_cancelled(job):
                raise _Cancelled()
            if _is_paused(job):
                raise _Paused()

            from app.api.auth import (
                get_google_credentials_for_account,
            )

            account_id = str(job["account_id"])
            workspace_id = str(job["workspace_id"])
            account = retry_supabase(
                lambda: _storage().get_account(account_id),
                label="import_account_read",
            )
            if not account:
                raise RuntimeError("La cuenta de importación ya no existe.")
            if classifier is None:
                classifier = threading.Thread(
                    target=_classifier_worker,
                    args=(job_id, work, account_id, workspace_id),
                    name=f"hms-guided-identify-{job_id[:8]}",
                    daemon=True,
                )
                classifier.start()
            page_t0 = time.monotonic()

            for _page_attempt in range(3):
                try:
                    if is_icloud_provider(account):
                        metadata = dict(job.get("metadata") or {})
                        refs = [
                            str(item)
                            for item in (metadata.get("icloud_refs") or [])
                            if item
                        ]
                        offset = int(job.get("next_page_token") or 0)
                        _email, app_password = _icloud_secret(account)
                        sync_page = sync_yahoo_page(
                            account=account,
                            app_password=app_password,
                            refs=refs,
                            offset=offset,
                            batch_size=int(job.get("batch_size") or imap_page_size()),
                            oauth=False,
                            mailbox_provider=_app_password_provider(account),
                            exclude=exclusions_from_job(job),
                            imap_session=imap_session,
                            heartbeat=lambda: _touch_heartbeat(job_id),
                        )
                    elif is_yahoo_provider(account):
                        metadata = dict(job.get("metadata") or {})
                        refs = [
                            str(item)
                            for item in (metadata.get("yahoo_refs") or [])
                            if item
                        ]
                        offset = int(job.get("next_page_token") or 0)
                        _email, app_password, oauth = _yahoo_secret(account)
                        sync_page = sync_yahoo_page(
                            account=account,
                            app_password=app_password,
                            refs=refs,
                            offset=offset,
                            batch_size=int(job.get("batch_size") or imap_page_size()),
                            oauth=oauth,
                            exclude=exclusions_from_job(job),
                            imap_session=imap_session,
                            heartbeat=lambda: _touch_heartbeat(job_id),
                        )
                    elif is_microsoft_provider(account):
                        metadata = dict(job.get("metadata") or {})
                        refs = [
                            str(item)
                            for item in (metadata.get("microsoft_refs") or [])
                            if item
                        ]
                        offset = int(job.get("next_page_token") or 0)
                        sync_page = sync_microsoft_page(
                            account=account,
                            refs=refs,
                            offset=offset,
                            batch_size=int(job.get("batch_size") or MICROSOFT_PAGE_SIZE),
                            exclude=exclusions_from_job(job),
                        )
                    else:
                        credentials = get_google_credentials_for_account(
                            account_id,
                            expected_workspace_id=workspace_id,
                        )
                        metadata = dict(job.get("metadata") or {})
                        page_budget = gmail_page_budget(job, account)
                        if page_budget == 0:
                            sync_page = {
                                "page_found": 0,
                                "inserted": 0,
                                "duplicates": 0,
                                "errors": 0,
                                "inserted_message_ids": [],
                                "has_more": False,
                                "next_page_token": None,
                                "cap_cut": True,
                            }
                        else:
                            sync_page = sync_gmail_page(
                                credentials=credentials,
                                batch_size=int(job.get("batch_size") or 100),
                                page_token=job.get("next_page_token"),
                                query=job.get("query"),
                                account_id=account_id,
                                exclude=exclusions_from_job(job),
                                include_spam_trash=bool(metadata.get("spam_trash_phase")),
                                max_references=page_budget,
                            )

                    break
                except Exception as page_error:
                    if _page_attempt >= 2 or not is_transient_supabase_error(page_error):
                        raise
                    _import_logger.warning(
                        "guided_import page retry job=%s attempt=%d err=%s",
                        job_id[:8], _page_attempt + 1, type(page_error).__name__,
                    )
                    time.sleep((1.0, 3.0)[_page_attempt])

            def _page_values(current: dict[str, Any]) -> dict[str, Any]:
                values: dict[str, Any] = {
                    "next_page_token": sync_page.get("next_page_token"),
                }
                # Una pausa del vigilante conserva su motivo visible (last_error).
                if not _is_paused(current):
                    values["last_error"] = None
                if not _is_cancelled(current) and not _is_paused(current):
                    values["status"] = "running"
                # P5: registro de lo excluido (solo el conteo, sin datos personales),
                # acumulado en metadata sin pisar los totales de clasificación.
                skipped = int(sync_page.get("skipped_excluded") or 0)
                no_engine_n = int(sync_page.get("no_engine_inserted") or 0)
                page_meta = dict(current.get("metadata") or {})
                page_meta["download_errors"] = int(page_meta.get("download_errors") or 0) + int(
                    sync_page.get("errors") or 0
                )
                page_meta.setdefault("classification_errors", 0)
                # Resumen técnico de errores de descarga por etapa y tipo de
                # excepción (sin datos del correo), acumulado entre páginas.
                page_summary = sync_page.get("error_summary") or {}
                if isinstance(page_summary, dict) and page_summary:
                    merged = dict(page_meta.get("download_error_summary") or {})
                    for key, value in page_summary.items():
                        merged[str(key)] = int(merged.get(str(key)) or 0) + int(value or 0)
                    page_meta["download_error_summary"] = merged
                # DON-102: motivo saneado de cada falla definitiva de descarga
                # (clase, código IMAP, etapa, UID; sin contenido ni direcciones)
                # y referencias que siguen pendientes de reintento.
                page_failures = sync_page.get("download_failures") or []
                if isinstance(page_failures, list) and page_failures:
                    stored = list(page_meta.get("download_failures") or [])
                    stored.extend(item for item in page_failures if isinstance(item, dict))
                    page_meta["download_failures"] = stored[-200:]
                pending_refs = sync_page.get("pending_retry_refs") or []
                if isinstance(pending_refs, list) and pending_refs:
                    known = list(page_meta.get("download_retry_refs") or [])
                    for ref in pending_refs:
                        if ref not in known:
                            known.append(ref)
                    page_meta["download_retry_refs"] = known[-5000:]
                if sync_page.get("fetch_retries_recovered"):
                    page_meta["fetch_retries_recovered"] = int(page_meta.get("fetch_retries_recovered") or 0) + int(
                        sync_page.get("fetch_retries_recovered") or 0
                    )
                if sync_page.get("later_pass_refs"):
                    page_meta["later_pass_refs"] = int(page_meta.get("later_pass_refs") or 0) + int(
                        sync_page.get("later_pass_refs") or 0
                    )
                if sync_page.get("imap_reconnects"):
                    page_meta["imap_reconnects"] = int(page_meta.get("imap_reconnects") or 0) + int(
                        sync_page.get("imap_reconnects") or 0
                    )
                if sync_page.get("connection_lost"):
                    page_meta["connection_lost"] = True
                if skipped:
                    page_meta["skipped_excluded"] = int(page_meta.get("skipped_excluded") or 0) + skipped
                if sync_page.get("cap_cut"):
                    page_meta["cap_reached"] = True
                    cap_now = initial_import_cap_for_account(account)
                    if cap_now:
                        page_meta["max_emails_cap"] = cap_now
                if no_engine_n:
                    page_meta["no_engine_inserted"] = int(page_meta.get("no_engine_inserted") or 0) + no_engine_n
                values["metadata"] = page_meta
                return values

            _bump(
                job_id,
                {
                    "pages_completed": 1,
                    "messages_found": int(sync_page.get("page_found") or 0),
                    "messages_inserted": int(sync_page.get("inserted") or 0),
                    "duplicates": int(sync_page.get("duplicates") or 0),
                    "errors": int(sync_page.get("errors") or 0),
                },
                extra=_page_values,
            )
            timing = sync_page.get("timing") or {}
            _import_logger.warning(
                "guided_import timing phase=download job=%s found=%s inserted=%s seconds=%.2f imap_s=%s db_s=%s",
                job_id[:8], sync_page.get("page_found"), sync_page.get("inserted"),
                time.monotonic() - page_t0, timing.get("imap_s"), timing.get("db_s"),
            )

            inserted_message_ids = [
                str(value)
                for value in (sync_page.get("inserted_message_ids") or [])
                if value
            ]
            if inserted_message_ids:
                if decoupled:
                    try:
                        work.put_nowait(inserted_message_ids)
                    except queue.Full:
                        deferred_to_sweep += len(inserted_message_ids)
                        _import_logger.warning(
                            "guided_import classify queue full job=%s deferred=%d",
                            job_id[:8], len(inserted_message_ids),
                        )
                else:
                    work.put(inserted_message_ids)

            deferred_n = int(sync_page.get("deferred_count") or 0)
            if deferred_n and not _is_cancelled(_job(job_id)) and not _is_paused(_job(job_id)):
                # Corte o frenado del proveedor: la página se repite (lo ya guardado se
                # omite) y nada de esto cuenta como error. Pausa propia si es sostenido.
                if _handle_provider_deferral(job_id, account, sync_page, int(job.get("next_page_token") or 0)):
                    _finish_classifier(timeout=120)
                    return
                continue
            connection_lost = bool(sync_page.get("connection_lost"))
            if connection_lost or not bool(sync_page.get("has_more")):
                # F1 (Gmail API): pasada de spam/papelera sin disparar el motor.
                current_meta = dict((_job(job_id) or {}).get("metadata") or {})
                spam_trash_q = str(current_meta.get("spam_trash_query") or "").strip()
                if (
                    not connection_lost
                    and spam_trash_q
                    and not current_meta.get("spam_trash_phase")
                    and not sync_page.get("cap_cut")
                    and not current_meta.get("cap_reached")
                    and not is_icloud_provider(account)
                    and not is_yahoo_provider(account)
                    and not is_microsoft_provider(account)
                ):
                    with _job_lock(job_id):
                        latest_for_phase = _job(job_id)
                        current_meta = dict(latest_for_phase.get("metadata") or {})
                        current_meta["spam_trash_phase"] = True
                        current_meta.setdefault("original_query", latest_for_phase.get("query"))
                        _update_job(
                            job_id,
                            {
                                "query": spam_trash_q,
                                "next_page_token": None,
                                "metadata": current_meta,
                                "heartbeat_at": _iso(),
                            },
                        )
                    time.sleep(0.08)
                    continue

                _finish_classifier()
                if _is_cancelled(_job(job_id)):
                    raise _Cancelled()
                if _is_paused(_job(job_id)):
                    raise _Paused()
                # Barrido final: vacía lo descargado que quedó sin identificar
                # (p. ej. tras un reinicio), con un tope contra bucles infinitos.
                sweep_job = _job(job_id)
                historical_kwargs = _historical_classifier_kwargs(sweep_job)
                try:
                    for _sweep_round in range(_final_sweep_max_rounds()):
                        if _is_cancelled(_job(job_id)):
                            raise _Cancelled()
                        if _is_paused(_job(job_id)):
                            raise _Paused()
                        sweep = _classify_with_transient_retry(
                            job_id,
                            account_id=account_id, workspace_id=workspace_id, limit=500,
                            historical_kwargs=historical_kwargs,
                        )
                        processed_n = int(sweep.get("processed") or 0)
                        sweep_errors = int(sweep.get("errors") or 0)
                        if processed_n or sweep_errors:
                            _bump(
                                job_id,
                                {
                                    "cases_processed": processed_n,
                                    "created_cases": int(sweep.get("created_cases") or 0),
                                    "linked_cases": int(sweep.get("linked_cases") or 0),
                                    **({"errors": sweep_errors} if sweep_errors else {}),
                                },
                                extra=lambda current, sweep=sweep: {
                                    "metadata": _merge_classification(current, sweep)
                                },
                            )
                        if processed_n <= 0:
                            break
                        if "found" in sweep and int(sweep.get("found") or 0) < 500:
                            break
                except (_Cancelled, _Paused):
                    raise
                except Exception:
                    _import_logger.warning("guided_import final sweep failed job=%s", job_id[:8], exc_info=True)
                completed_at = _now()
                with _job_lock(job_id):
                    final_job = _job(job_id)
                    if _is_paused(final_job):
                        # El vigilante la pausó durante el barrido: no se marca
                        # completada ni fallida; queda pausada y reanudable.
                        return
                    if _is_cancelled(final_job):
                        cancelled_at_end = True
                    else:
                        cancelled_at_end = False
                        final_meta = dict(final_job.get("metadata") or {})
                        download_errors = int(final_meta.get("download_errors") or 0)
                        lost = bool(final_meta.get("connection_lost"))
                        if download_errors > 0 or lost:
                            # La BD no admite "partial"; failed es visible en el frontend
                            # actual y no bloquea el índice único de trabajos activos.
                            final_meta.update({
                                "partial": True,
                                "resumable": True,
                                "completion_state": "partial",
                            })
                            code = "imap_connection_lost" if lost else "download_incomplete"
                            _update_job(
                                job_id,
                                {
                                    "status": "failed",
                                    "completed_at": _iso(completed_at),
                                    "heartbeat_at": _iso(completed_at),
                                    "last_error": (
                                        f"{code}: la descarga quedó incompleta "
                                        f"({download_errors} errores de descarga). "
                                        "Puedes reanudarla para bajar solo los correos faltantes."
                                    ),
                                    "metadata": final_meta,
                                },
                            )
                            _notify_job_alert(_job(job_id), alert_type="import_failed", reason=code)
                            return
                        final_values: dict[str, Any] = {
                            "status": "completed",
                            "completed_at": _iso(completed_at),
                            "heartbeat_at": _iso(completed_at),
                            "next_page_token": None,
                        }
                        if final_meta.get("partial") or final_meta.get("resumable"):
                            final_meta.update({
                                "partial": False,
                                "resumable": False,
                                "completion_state": "completed",
                            })
                            final_values["metadata"] = final_meta
                        _update_job(job_id, final_values)
                if cancelled_at_end:
                    raise _Cancelled()
                retry_supabase(
                    lambda: _storage().client.table(
                        "communication_accounts"
                    )
                    .update(
                        {
                            "last_sync_at": _iso(completed_at),
                            "updated_at": _iso(completed_at),
                        }
                    )
                    .eq("id", account_id)
                    .execute(),
                    label="import_account_update",
                )
                return

            time.sleep(0.08)

    except _Paused:
        # Ya quedó status=paused (reanudable). No se marca cancelada ni se pierde nada.
        _finish_classifier(timeout=120)
        _close_imap_session(imap_session)
        _import_logger.warning("guided_import paused by watchdog job=%s", job_id[:8])
    except _Cancelled:
        _finish_classifier(timeout=120)
        _update_job(
            job_id,
            {"status": "cancelled", "completed_at": _iso(), "heartbeat_at": _iso()},
        )
        _import_logger.warning("guided_import cancelled job=%s", job_id[:8])
    except Exception as error:
        _finish_classifier(timeout=120)
        try:
            current = _job(job_id)
            if _is_paused(current):
                # Ya pausada por el vigilante: el error posterior no la cambia.
                _finish_classifier(timeout=120)
                _import_logger.warning("guided_import paused by watchdog job=%s", job_id[:8])
                return
            from app.services.yahoo_imap import ImapConnectionLost

            if isinstance(error, ImapConnectionLost) and not _is_cancelled(current):
                with _job_lock(job_id):
                    current = _job(job_id)
                    lost_meta = dict(current.get("metadata") or {})
                    lost_meta.update({
                        "partial": True,
                        "resumable": True,
                        "completion_state": "partial",
                        "connection_lost": True,
                    })
                    lost_meta.setdefault("download_errors", 0)
                    lost_meta.setdefault("classification_errors", 0)
                    _update_job(job_id, {
                        "status": "failed",
                        "last_error": (
                            "imap_connection_lost: se agotaron los reintentos de conexión. "
                            "Puedes reanudar la descarga desde los correos faltantes."
                        ),
                        "completed_at": _iso(),
                        "heartbeat_at": _iso(),
                        "metadata": lost_meta,
                    })
                _notify_job_alert(_job(job_id), alert_type="import_failed", reason="imap_connection_lost")
                return
            if _is_provider_throttle_exception(error) and not _is_cancelled(current):
                # Freno del proveedor (p. ej. "[LIMIT] LOGIN Rate limit hit."):
                # pausa reanudable con reanudación automática. No consume
                # retry_count ni se muestra como fallo.
                _pause_for_provider_throttle(job_id, account_for_resume=_job_account_or_none(current))
                return
            retries = int(current.get("retry_count") or 0) + 1
            max_retries = int(current.get("max_retries") or 3)
            # A revoked/expired permission never heals by retrying.
            permanent = failure_reason(error) == "auth"

            if retries <= max_retries and not permanent:
                _update_job(
                    job_id,
                    {
                        "status": "interrupted",
                        "retry_count": retries,
                        "last_error": str(error)[:4000],
                        "heartbeat_at": _iso(),
                    },
                )
            else:
                _update_job(
                    job_id,
                    {
                        "status": "failed",
                        "retry_count": retries,
                        "last_error": str(error)[:4000],
                        "completed_at": _iso(),
                        "heartbeat_at": _iso(),
                    },
                )
                _notify_job_alert(
                    _job(job_id), alert_type="import_failed",
                    reason="auth" if permanent else "retries_exhausted",
                )
        except Exception as _silent_error:
            log_ignored_error(_silent_error, location="guided_import_job_service:1575")
            pass
    finally:
        watchdog.stop()
        _close_imap_session(imap_session)
        if getattr(_scheduled_context, "job_id", None) != job_id:
            with _registry_lock:
                _running_jobs.discard(job_id)


def _stable_progress(
    job: dict[str, Any],
    account: dict[str, Any],
    metadata: dict[str, Any],
) -> dict[str, Any]:
    """Total del inventario y avance acumulado, estables entre reanudaciones.

    - total: inventario elegible original (todas las carpetas que se descargan).
    - stored: correos de este buzón ya guardados (avance real, aunque un intento
      anterior haya puesto en cero los contadores).
    - processed: max(revisados acumulados, guardados).
    """
    total = _inventory_total_for(job, account)
    provider = str(account.get("provider") or "").lower()
    stored = _stored_imap_count(account) if provider in _IMAP_STORED_PROVIDERS else 0
    found = int(job.get("messages_found") or 0)
    inserted = int(job.get("messages_inserted") or 0)
    processed = max(found, inserted, stored)
    if total > 0:
        processed = min(processed, total)
    remaining = max(total - stored, 0) if total > 0 else 0
    return {
        "stored": stored,
        "progress": {
            "total": total,
            "inventory_total": total,
            "stored": stored,
            "processed_total": processed,
            "remaining": remaining,
            "deferred": int(metadata.get("provider_deferred") or 0),
            "prior_progress": stored,
            "resume_count": int(metadata.get("resume_count") or 0),
            "total_percent": min(round(processed * 100 / total), 100) if total > 0 else 0,
        },
    }


def _download_phase(
    job: dict[str, Any] | None,
    active: dict[str, Any] | None,
    phase: str,
    stable: dict[str, Any] | None,
) -> str:
    """listing | running | throttled | paused | interrupted | done | idle."""
    if not job:
        return "idle"
    status = str(job.get("status") or "")
    meta = job.get("metadata") or {}
    if status == "paused":
        return "throttled" if meta.get("pause_reason") == "provider_throttled" else "paused"
    if status == "interrupted":
        if _looks_like_provider_limit(Exception(str(job.get("last_error") or ""))):
            return "throttled"
        return "interrupted"
    if active:
        if int(job.get("unique_estimate") or 0) <= 0:
            return "listing"
        return "running"
    if status == "completed" or phase == "ready":
        return "done"
    return "idle"


def _final_sweep_max_rounds() -> int:
    raw = os.getenv("IMPORT_FINAL_SWEEP_MAX_ROUNDS", "").strip()
    if raw:
        try:
            return min(max(int(raw), 1), 10000)
        except ValueError:
            pass
    return 200


def _resume_if_needed(job: dict[str, Any] | None) -> None:
    if not job:
        return

    job_id = str(job["id"])
    if _is_active(job):
        _start_thread(job_id)


def get_guided_import_status(
    account: dict[str, Any],
) -> dict[str, Any]:
    account_id = str(account["id"])
    snapshot = _light_status_snapshot(account_id)
    if snapshot is not None:
        jobs = _guided_jobs_from_rows(
            [row for row in (snapshot.get("jobs") or []) if isinstance(row, dict)]
        )
        completed_rows = [
            row for row in (snapshot.get("completed_historical") or []) if isinstance(row, dict)
        ]
        completed_initial = _completed_initial_from_rows(completed_rows)
    else:
        jobs = _guided_jobs(account_id)
        completed_rows = None
        completed_initial = _completed_initial_job(account_id)
    active = next(
        (
            row
            for row in jobs
            if _is_active(row)
        ),
        None,
    )
    latest = jobs[0] if jobs else None
    legacy_incomplete = _is_legacy_incomplete(completed_initial)
    if legacy_incomplete:
        completed_initial = None

    _resume_if_needed(active)
    if not active:
        _recover_provider_pause_if_due(account, jobs)

    initial_complete = completed_initial is not None
    needs_initial = not initial_complete

    phase = "initial_review" if needs_initial else "ready"
    if active:
        phase = "classifying" if (
            int(active.get("messages_inserted") or 0) > 0
            and int(active.get("cases_processed") or 0)
            < int(active.get("messages_inserted") or 0)
        ) else "downloading"
    elif (
        latest
        and latest.get("status") == "failed"
        and not failure_superseded(latest, account)
    ):
        phase = "failed"
    elif latest and _is_paused(latest) and _is_resumable_incomplete(latest):
        # Pausa del vigilante: se muestra como descarga incompleta reanudable,
        # con el motivo, sin cambiar el frontend.
        phase = "failed"

    failure: dict[str, Any] | None = None
    if phase == "failed" and latest and _is_paused(latest):
        # El motivo técnico (watchdog_*, last_error) queda solo en /admin y en la BD.
        pause_reason = str((latest.get("metadata") or {}).get("pause_reason") or "paused")
        failure = {
            "reason": pause_reason,
            "reconnect_required": False,
            "resumable": True,
            "message": friendly_pause_message(pause_reason),
        }
    elif phase == "failed" and latest and _is_resumable_incomplete(latest):
        failure = {
            "reason": "download_incomplete",
            "reconnect_required": False,
            "message": (
                "La descarga quedó incompleta. Lo ya descargado se conserva; "
                "puedes reanudarla para bajar los correos faltantes."
            ),
        }
    elif phase == "failed" and latest:
        reason = failure_reason(latest.get("last_error"))
        failure = {
            "reason": reason,
            "reconnect_required": reason == "auth",
            "message": failure_message(reason),
        }

    job = active or latest
    if legacy_incomplete and not active:
        # Muestra la inicial incompleta aunque después haya habido incrementales.
        if completed_rows is not None:
            legacy_job = _completed_initial_from_rows(completed_rows)
        else:
            legacy_job = _completed_initial_job(account_id)
        if legacy_job:
            job = legacy_job
            phase = "failed"
            failure = {
                "reason": "download_incomplete",
                "reconnect_required": False,
                "message": (
                    "La descarga anterior quedó incompleta. "
                    "Inicia la descarga para bajar los correos faltantes."
                ),
            }
    metadata = dict((job or {}).get("metadata") or {})
    expected = int((job or {}).get("unique_estimate") or 0)
    downloaded = int((job or {}).get("messages_inserted") or 0)
    stable = _stable_progress(job, account, metadata) if job else None
    classified = int((job or {}).get("cases_processed") or 0)

    download_percent = (
        min(round(downloaded * 100 / expected), 100)
        if expected > 0
        else (100 if job and job.get("status") == "completed" else 0)
    )
    classification_percent = (
        min(round(classified * 100 / max(downloaded, 1)), 100)
        if downloaded > 0
        else 0
    )

    found = int((job or {}).get("messages_found") or 0)
    rate_per_min = 0.0
    eta_seconds: int | None = None
    started_raw = (job or {}).get("started_at")
    if active and started_raw:
        try:
            started = datetime.fromisoformat(str(started_raw).replace("Z", "+00:00"))
            elapsed = max((_now() - started).total_seconds(), 1.0)
            rate_per_min = round(found * 60 / elapsed, 1)
            if found > 0 and expected > found:
                eta_seconds = int((expected - found) * elapsed / found)
            elif expected and found >= expected:
                eta_seconds = 0
        except Exception as error:
            from app.services.resilience import error_location
            _import_logger.warning("guided_import eta failed err=%s at=%s", type(error).__name__, error_location(error))

    recent_cases: list[dict[str, Any]] = []
    if job and (active or str(job.get("status")) in {"completed", "cancelled", "failed", "interrupted"}):
        try:
            recent_cases = _rows(
                _storage().client.table("intelligent_cases")
                .select("id,title,priority,created_at")
                .eq("workspace_id", str(account["workspace_id"]))
                .gte("created_at", str(job.get("created_at") or _iso()))
                .order("created_at", desc=True)
                .limit(8)
                .execute()
            )
        except Exception as error:
            from app.services.resilience import error_location
            _import_logger.warning("guided_import recent cases failed err=%s at=%s", type(error).__name__, error_location(error))
            recent_cases = []

    cap_source = completed_initial or job
    cap_meta = dict((cap_source or {}).get("metadata") or {})
    if not isinstance(cap_meta, dict):
        cap_meta = {}
    cap_reached = bool(cap_meta.get("cap_reached"))
    max_emails_cap = cap_meta.get("max_emails_cap")
    try:
        max_emails_cap = int(max_emails_cap) if max_emails_cap is not None else None
    except (TypeError, ValueError):
        max_emails_cap = None

    return {
        "status": "ok",
        "guided_import_enabled": _enabled(),
        "cap_reached": cap_reached,
        "max_emails_cap": max_emails_cap,
        "job_status": (job or {}).get("status"),
        "last_error": (
            friendly_pause_message((job.get("metadata") or {}).get("pause_reason"))
            if job and _is_paused(job)
            else (job or {}).get("last_error")
        ),
        "heartbeat_at": (job or {}).get("heartbeat_at"),
        "server_time": _iso(),
        "recent_cases": recent_cases,
        "provider": str(account.get("provider") or "google"),
        "email": account.get("email"),
        "needs_initial_import": needs_initial,
        "initial_import_complete": initial_complete,
        "phase": phase,
        "failure": failure,
        "active": public_import_job(active),
        "latest": public_import_job(latest),
        "resumable": bool(not active and (_is_resumable_incomplete(job) or legacy_incomplete)),
        "progress": {
            "download_errors": int(metadata.get("download_errors") or 0),
            "classification_errors": int(metadata.get("classification_errors") or 0),
            "expected": expected,
            "found": int((job or {}).get("messages_found") or 0),
            "downloaded": downloaded,
            "duplicates": int((job or {}).get("duplicates") or 0),
            "classified": classified,
            "created_cases": int(
                (job or {}).get("created_cases") or 0
            ),
            "linked_cases": int(
                (job or {}).get("linked_cases") or 0
            ),
            "without_case": int(
                metadata.get("without_case") or 0
            ),
            "errors": int((job or {}).get("errors") or 0),
            "download_percent": download_percent,
            "processed": found,
            "rate_per_min": rate_per_min,
            "eta_seconds": eta_seconds,
            "classification_percent": classification_percent,
            "categories": dict(
                metadata.get("classification_totals") or {}
            ),
            # DON-101: avance estable entre reanudaciones.
            **(stable["progress"] if stable else {}),
        },
        "download_phase": _download_phase(job, active, phase, stable),
        "pause_reason": (metadata.get("pause_reason") if job and _is_paused(job) else None),
        "auto_resume_at": (metadata.get("auto_resume_at") if job and _is_paused(job) else None),
        "message": (
            "La descarga quedó incompleta. Puedes reanudarla para bajar los correos faltantes."
            if not active and (_is_resumable_incomplete(job) or legacy_incomplete)
            else "La importación inicial está pendiente."
            if needs_initial
            else "La cuenta está lista para descargar correo nuevo."
        ),
    }


def cancel_guided_import(account: dict[str, Any]) -> dict[str, Any]:
    """Detiene la importación guiada activa de esta cuenta (solo la del dueño)."""
    account_id = str(account["id"])
    stopped: list[str] = []
    for row in _guided_jobs(account_id):
        if str(row.get("status")) in ACTIVE_STATUSES and not _is_cancelled(row):
            values: dict[str, Any] = {"cancel_requested": True, "heartbeat_at": _iso()}
            row_id = str(row["id"])
            with _registry_lock:
                if row_id in _import_queue:
                    _import_queue.remove(row_id)
                    _running_jobs.discard(row_id)
                running_here = row_id in _running_jobs
            if not running_here:
                # Sin worker vivo en este proceso: se cierra de inmediato.
                values.update({"status": "cancelled", "completed_at": _iso()})
            _update_job(str(row["id"]), values)
            stopped.append(str(row["id"]))
    return {"status": "ok", "cancelled_jobs": stopped}


def _find_resumable_job(account_id: str, mode: str) -> dict[str, Any] | None:
    """Busca el último trabajo incompleto del mismo modo, sin depender de la ventana de 30."""
    job_mode = "historical" if mode == "initial" else "incremental"
    try:
        rows = _rows(
            _storage().client.table("gmail_sync_jobs")
            .select("*")
            .eq("account_id", account_id)
            .eq("mode", job_mode)
            .order("created_at", desc=True)
            .limit(30)
            .execute()
        )
    except Exception:
        raise
    for row in rows:
        meta = row.get("metadata") or {}
        if not isinstance(meta, dict) or not meta.get("guided_import"):
            continue
        if _is_resumable_incomplete(row):
            return row
        # Solo el trabajo guiado más reciente de este modo puede reanudarse.
        return None
    return None


def _remaining_imap_refs(
    account: dict[str, Any],
    refs: list[str],
) -> list[str]:
    """Conserva solo referencias IMAP que aún no están guardadas, de más reciente a más antigua."""
    from app.services.gmail_full_sync import _existing_message_ids
    from app.services.yahoo_imap import decode_yahoo_ref

    provider = _app_password_provider(account) if is_icloud_provider(account) else "yahoo"
    grouped: dict[str, list[str]] = {}
    for ref in refs:
        folder, _uid = decode_yahoo_ref(str(ref))
        grouped.setdefault(folder, []).append(str(ref))

    ordered: list[str] = []
    from app.services.ingest_order import newest_first_enabled

    if newest_first_enabled():
        # Conserva el orden guardado (más recientes primero entre carpetas).
        grouped = {"__original__": list(dict.fromkeys(str(ref) for ref in refs))}
    for folder_refs in grouped.values():
        if newest_first_enabled():
            ordered.extend(folder_refs)
            continue
        def key(ref: str) -> tuple[int, int, str]:
            uid = decode_yahoo_ref(ref)[1]
            return (1, int(uid), "") if uid.isdigit() else (0, 0, uid)
        ordered.extend(sorted(folder_refs, key=key, reverse=True))

    client = _storage().client
    remaining: list[str] = []
    for start in range(0, len(ordered), 100):
        chunk = ordered[start : start + 100]
        external = {}
        for ref in chunk:
            folder, uid = decode_yahoo_ref(ref)
            external[ref] = f"{provider}:{folder}:{uid}"
        try:
            existing = _existing_message_ids(
                client=client,
                account_id=str(account["id"]),
                external_ids=list(external.values()),
            )
        except Exception:
            # Cada página vuelve a comprobar duplicados; no se pierde ningún correo.
            remaining.extend(chunk)
            continue
        remaining.extend(ref for ref in chunk if external[ref] not in existing)
    return remaining


def _resume_incomplete_job(
    account: dict[str, Any],
    job: dict[str, Any],
    exclude: list[str] | None,
) -> dict[str, Any]:
    job_id = str(job["id"])
    # El hilo anterior puede estar cerrando justo después de guardar su estado final.
    for _ in range(50):
        with _registry_lock:
            busy = job_id in _running_jobs
        if not busy:
            break
        time.sleep(0.02)
    else:
        raise ValueError("La descarga anterior todavía está terminando. Inténtalo de nuevo.")

    with _job_lock(job_id):
        current = _job(job_id)
        if not _is_resumable_incomplete(current) and not _is_paused(current):
            if _is_active(current):
                return {**current, "reused": True}
            raise ValueError("La descarga ya no se puede reanudar.")
        if _is_active(current):
            # Doble toque: otra petición ya reanudó este trabajo.
            return {**current, "reused": True}
        meta = dict(current.get("metadata") or {})
        values: dict[str, Any] = {}
        if not meta.get("inventory_total"):
            # Antes de recortar las referencias a lo que falta: el total del
            # inventario original (lo que se va a descargar en total).
            meta["inventory_total"] = _inventory_total_for(current, account)

        ref_key = next(
            (key for key in ("yahoo_refs", "icloud_refs", "microsoft_refs") if key in meta),
            None,
        )
        if ref_key in ("yahoo_refs", "icloud_refs"):
            original = [str(item) for item in (meta.get(ref_key) or []) if item]
            remaining = _remaining_imap_refs(account, original)
            # DON-101: lo diferido antes va al final, para que la reanudación
            # (que vuelve al inicio de la lista) siga con lo que no ha fallado.
            held = [str(item) for item in (meta.get("download_retry_refs") or []) if item]
            if held:
                remaining, _moved_held = _move_refs_to_end(remaining, held)
                meta["deferred_hold"] = held[-5000:]
            meta.pop("deferred_sweep", None)
            if is_initial_guided_job(current):
                remaining, cap_info = apply_initial_ref_cap(remaining, account)
                meta.update({
                    "max_emails_cap": cap_info.get("max_emails_cap"),
                    "cap_reached": bool(meta.get("cap_reached") or cap_info.get("cap_reached")),
                    "initial_available": int(cap_info.get("initial_available") or 0),
                })
            meta[ref_key] = remaining
            values["unique_estimate"] = len(remaining)
        elif ref_key == "microsoft_refs":
            original = [str(item) for item in (meta.get(ref_key) or []) if item]
            if is_initial_guided_job(current):
                original, cap_info = apply_initial_ref_cap(original, account)
                meta[ref_key] = original
                meta.update({
                    "max_emails_cap": cap_info.get("max_emails_cap"),
                    "cap_reached": bool(meta.get("cap_reached") or cap_info.get("cap_reached")),
                    "initial_available": int(cap_info.get("initial_available") or 0),
                })
            values["unique_estimate"] = len(meta.get(ref_key) or [])

        if meta.get("spam_trash_phase"):
            if meta.get("original_query"):
                values["query"] = meta["original_query"]
                meta.pop("spam_trash_phase", None)

        if exclude is not None and str(current.get("mode") or "") == "historical":
            chosen = clean_exclude(exclude)
            if chosen:
                # Al reanudar se conservan las exclusiones originales y se agregan las nuevas.
                merged = list(dict.fromkeys([*exclusions_from_job(current), *chosen]))
                meta["exclude"] = merged
                if ref_key is None:
                    extra_query = gmail_query_exclusions(chosen)
                    if extra_query:
                        base_query = str(values.get("query", current.get("query")) or "")
                        if extra_query not in base_query:
                            values["query"] = f"{base_query} {extra_query}".strip()

        attempt_snapshot = {
            "messages_found": int(current.get("messages_found") or 0),
            "messages_inserted": int(current.get("messages_inserted") or 0),
            "errors": int(current.get("errors") or 0),
            "download_errors": int(meta.get("download_errors") or 0),
            "classification_errors": int(meta.get("classification_errors") or 0),
            "pause_reason": meta.get("pause_reason"),
            "resumed_at": _iso(),
        }
        # Historial: se conservan los conteos de cada intento anterior.
        history = meta.get("resume_history")
        history = list(history) if isinstance(history, list) else []
        history.append(attempt_snapshot)
        meta["resume_history"] = history[-20:]
        meta["previous_attempt"] = {
            key: value for key, value in attempt_snapshot.items() if key not in {"pause_reason", "resumed_at"}
        }
        # Nueva línea base del vigilante: solo cuentan incidencias posteriores a esta reanudación
        # y vuelve a aplicar la muestra mínima.
        meta["watchdog_baseline_at"] = attempt_snapshot["resumed_at"]
        meta["watchdog_baseline_processed"] = int(current.get("cases_processed") or 0)
        meta["watchdog_baseline_inserted"] = int(current.get("messages_inserted") or 0)
        if not meta.get("inventory_total"):
            meta["inventory_total"] = _inventory_total_for(current, account)
        meta.update({
            "download_errors": 0,
            "classification_errors": 0,
            "connection_lost": False,
            "partial": False,
            "resumable": False,
            "resume_count": int(meta.get("resume_count") or 0) + 1,
            "skipped_excluded": 0,
            "no_engine_inserted": 0,
        })
        meta.pop("completion_state", None)
        meta.pop("pause_reason", None)
        meta.pop("watchdog", None)
        values.update({
            "status": "queued",
            "next_page_token": None,
            "cancel_requested": False,
            "retry_count": 0,
            "last_error": None,
            "completed_at": None,
            "heartbeat_at": _iso(),
            # DON-101: los contadores de avance se conservan entre reanudaciones
            # para que la pantalla nunca vuelva a 0 después de un avance previo.
            # El vigilante usa su propia línea base (watchdog_baseline_*).
            "errors": 0,
            "metadata": meta,
        })
        updated = _first(
            _storage().client.table("gmail_sync_jobs")
            .update(values)
            .eq("id", job_id)
            .eq("status", str(current.get("status")))
            .execute()
        )
        if not updated:
            latest = _job(job_id)
            if _is_active(latest):
                return {**latest, "reused": True}
            raise RuntimeError("No fue posible reanudar la descarga.")

    _start_thread(job_id)
    return {**updated, "reused": False, "resumed": True}



def _with_initial_ref_cap(
    snapshot: dict[str, Any],
    ref_key: str,
    account: dict[str, Any],
) -> dict[str, Any]:
    capped, info = apply_initial_ref_cap(list(snapshot.get(ref_key) or []), account)
    updated = dict(snapshot)
    updated[ref_key] = capped
    updated["_cap"] = info
    if info.get("cap_reached"):
        updated["eligible_messages"] = len(capped)
    return updated


def _cap_metadata(snapshot: dict[str, Any]) -> dict[str, Any]:
    info = snapshot.get("_cap") or {}
    return {
        "max_emails_cap": info.get("max_emails_cap"),
        "cap_reached": bool(info.get("cap_reached")),
        "initial_available": int(info.get("initial_available") or 0),
    }


def start_guided_import(
    *,
    account: dict[str, Any],
    mode: str,
    credentials: Credentials | None = None,
    exclude: list[str] | None = None,
) -> dict[str, Any]:
    if not _enabled():
        raise ValueError(
            "La importación guiada está deshabilitada en este entorno."
        )

    account_id = str(account["id"])
    workspace_id = str(account["workspace_id"])
    active = _active_guided_job(account_id)

    if active:
        _resume_if_needed(active)
        return {**active, "reused": True}

    completed_initial = _completed_initial_job(account_id)
    now = _now()

    if mode == "initial":
        if _is_legacy_incomplete(completed_initial):
            return _resume_incomplete_job(account, completed_initial, exclude)
        if not completed_initial:
            resumable = _find_resumable_job(account_id, "initial")
            if resumable:
                return _resume_incomplete_job(account, resumable, exclude)
    elif mode == "incremental":
        resumable = _find_resumable_job(account_id, "incremental")
        if resumable and completed_initial and not _is_legacy_incomplete(completed_initial):
            return _resume_incomplete_job(account, resumable, None)
        if _is_legacy_incomplete(completed_initial):
            completed_initial = None

    if mode == "initial":
        if completed_initial:
            raise ValueError(
                "La importación inicial ya fue completada."
            )

        # Ventana por plan: mensual/prueba 90 días, anual 6 meses.
        # Bandera por buzón IMAP_UNLIMITED_HISTORY_EMAILS (-1); si no, ventana del plan.
        plan_history_days = history_days_for_mailbox(
            get_supabase_client(), account
        )

        if is_icloud_provider(account):
            email, app_password = _icloud_secret(account)
            snapshot = yahoo_initial_snapshot(
                email,
                app_password,
                cutoff_at=now,
                oauth=False,
                mailbox_provider=_app_password_provider(account),
                history_days=plan_history_days,
            )
            snapshot = _with_initial_ref_cap(snapshot, "yahoo_refs", account)
            query = str(snapshot["query"])
            expected = int(snapshot["eligible_messages"])
            job_mode = "historical"
            metadata = {
                "guided_import": True,
                "guided_mode": "initial",
                "history_days": snapshot["history_days"],
                "period_start_local": snapshot["period_start_local"],
                "period_end_local": snapshot["period_end_local"],
                "timezone": snapshot["timezone"],
                "icloud_refs": snapshot.get("yahoo_refs") or [],
                "classification_totals": {},
                "without_case": 0,
                **_cap_metadata(snapshot),
            }
            selection_categories = ["six_month_history"]
            batch_size = imap_page_size()
        elif is_yahoo_provider(account):
            email, app_password, oauth = _yahoo_secret(account)
            snapshot = yahoo_initial_snapshot(
                email,
                app_password,
                cutoff_at=now,
                oauth=oauth,
                history_days=plan_history_days,
            )
            snapshot = _with_initial_ref_cap(snapshot, "yahoo_refs", account)
            query = str(snapshot["query"])
            expected = int(snapshot["eligible_messages"])
            job_mode = "historical"
            metadata = {
                "guided_import": True,
                "guided_mode": "initial",
                "history_days": snapshot["history_days"],
                "period_start_local": snapshot["period_start_local"],
                "period_end_local": snapshot["period_end_local"],
                "timezone": snapshot["timezone"],
                "yahoo_refs": snapshot.get("yahoo_refs") or [],
                "classification_totals": {},
                "without_case": 0,
                **_cap_metadata(snapshot),
            }
            selection_categories = ["six_month_history"]
            batch_size = imap_page_size()
        elif is_microsoft_provider(account):
            snapshot = microsoft_initial_snapshot(
                account, cutoff_at=now, history_days=plan_history_days
            )
            snapshot = _with_initial_ref_cap(snapshot, "microsoft_refs", account)
            query = str(snapshot["query"])
            expected = int(snapshot["eligible_messages"])
            job_mode = "historical"
            metadata = {
                "guided_import": True,
                "guided_mode": "initial",
                "history_days": snapshot["history_days"],
                "period_start_local": snapshot["period_start_local"],
                "period_end_local": snapshot["period_end_local"],
                "timezone": snapshot["timezone"],
                "microsoft_refs": snapshot.get("microsoft_refs") or [],
                "classification_totals": {},
                "without_case": 0,
                **_cap_metadata(snapshot),
            }
            selection_categories = ["six_month_history"]
            batch_size = MICROSOFT_PAGE_SIZE
        else:
            if credentials is None:
                raise ValueError(
                    "Faltan credenciales de Gmail para la importación."
                )
            snapshot = initial_import_snapshot(
                credentials,
                cutoff_at=now,
                history_days=plan_history_days,
            )
            query = str(snapshot["query"])
            expected = int(snapshot["eligible_messages"])
            gmail_cap = gmail_initial_cap_fields(expected, account)
            if gmail_cap.get("cap_reached"):
                expected = int(gmail_cap["max_emails_cap"] or expected)
            job_mode = "historical"
            metadata = {
                "guided_import": True,
                "guided_mode": "initial",
                "history_days": snapshot["history_days"],
                "period_start_local": snapshot[
                    "period_start_local"
                ],
                "period_end_local": snapshot["period_end_local"],
                "timezone": snapshot["timezone"],
                "classification_totals": {},
                "without_case": 0,
                **gmail_cap,
            }
            selection_categories = ["six_month_history"]
            batch_size = 100
    elif mode == "incremental":
        if not completed_initial:
            raise ValueError(
                "Primero debe completarse la importación inicial."
            )

        if is_icloud_provider(account):
            email, app_password = _icloud_secret(account)
            since = now - timedelta(days=7)
            last_sync_at = account.get("last_sync_at")
            if last_sync_at:
                parsed = datetime.fromisoformat(
                    str(last_sync_at).replace("Z", "+00:00")
                )
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                since = parsed - timedelta(minutes=5)
            refs = yahoo_incremental_refs(
                email,
                app_password,
                since=since,
                oauth=False,
                mailbox_provider=_app_password_provider(account),
            )
            query = f"{_app_password_provider(account)}:since:{since.date().isoformat()}"
            expected = len(refs)
            job_mode = "incremental"
            metadata = {
                "guided_import": True,
                "guided_mode": "incremental",
                "timezone": "America/Chihuahua",
                "icloud_refs": refs,
                "classification_totals": {},
                "without_case": 0,
            }
            selection_categories = ["new_messages"]
            batch_size = imap_page_size()
        elif is_yahoo_provider(account):
            email, app_password, oauth = _yahoo_secret(account)
            since = now - timedelta(days=7)
            last_sync_at = account.get("last_sync_at")
            if last_sync_at:
                parsed = datetime.fromisoformat(
                    str(last_sync_at).replace("Z", "+00:00")
                )
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                since = parsed - timedelta(minutes=5)
            refs = yahoo_incremental_refs(
                email,
                app_password,
                since=since,
                oauth=oauth,
            )
            query = f"yahoo:since:{since.date().isoformat()}"
            expected = len(refs)
            job_mode = "incremental"
            metadata = {
                "guided_import": True,
                "guided_mode": "incremental",
                "timezone": "America/Chihuahua",
                "yahoo_refs": refs,
                "classification_totals": {},
                "without_case": 0,
            }
            selection_categories = ["new_messages"]
            batch_size = imap_page_size()
        elif is_microsoft_provider(account):
            since = now - timedelta(days=7)
            last_sync_at = account.get("last_sync_at")
            if last_sync_at:
                parsed = datetime.fromisoformat(
                    str(last_sync_at).replace("Z", "+00:00")
                )
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                since = parsed - timedelta(minutes=5)
            refs = microsoft_incremental_refs(account, since=since)
            query = f"microsoft:since:{since.date().isoformat()}"
            expected = len(refs)
            job_mode = "incremental"
            metadata = {
                "guided_import": True,
                "guided_mode": "incremental",
                "timezone": "America/Chihuahua",
                "microsoft_refs": refs,
                "classification_totals": {},
                "without_case": 0,
            }
            selection_categories = ["new_messages"]
            batch_size = MICROSOFT_PAGE_SIZE
        else:
            query = _incremental_query(account)
            expected = 0
            job_mode = "incremental"
            metadata = {
                "guided_import": True,
                "guided_mode": "incremental",
                "timezone": "America/Chihuahua",
                "classification_totals": {},
                "without_case": 0,
            }
            selection_categories = ["new_messages"]
            batch_size = 100
    else:
        raise ValueError("Modo de importación no válido.")

    # Importación personalizada: lo excluido no se descarga ni se guarda.
    # Las sincronizaciones posteriores heredan la elección de la inicial.
    if mode == "initial":
        chosen = clean_exclude(exclude)
    else:
        chosen = exclusions_from_job(completed_initial)
    if chosen:
        metadata["exclude"] = chosen
        if (
            not is_icloud_provider(account)
            and not is_yahoo_provider(account)
            and not is_microsoft_provider(account)
        ):
            extra = gmail_query_exclusions(chosen)
            if extra:
                query = f"{query} {extra}".strip()

    payload = {
        "workspace_id": workspace_id,
        "account_id": account_id,
        "status": "queued",
        "mode": job_mode,
        "query": query,
        "next_page_token": None,
        "batch_size": batch_size,
        "process_cases": True,
        "max_retries": 3,
        "selection_categories": selection_categories,
        "unique_estimate": expected,
        "import_cutoff_at": _iso(now),
        "metadata": metadata,
    }

    created = _insert_guided_job_idempotent(payload, account_id)

    if isinstance(created, dict) and created.pop("_reused_existing", False):
        # Otra petición simultánea ya creó (o reanudó) la descarga de este buzón:
        # se devuelve esa misma, sin error y sin arrancar un segundo hilo.
        if _is_active(created):
            _resume_if_needed(created)
            return {**created, "reused": True}
        if _is_paused(created):
            # El usuario pidió iniciar/reanudar: un trabajo pausado se reanuda,
            # no se devuelve tal cual. Si otra petición ya lo reanudó, se reutiliza.
            meta = dict(created.get("metadata") or {})
            if not (meta.get("partial") and meta.get("resumable")):
                meta.update({"partial": True, "resumable": True})
                created = {**created, "metadata": meta}
            try:
                return _resume_incomplete_job(account, created, exclude)
            except ValueError:
                latest = _job(str(created["id"]))
                if _is_active(latest):
                    return {**latest, "reused": True}
                raise
        return {**created, "reused": True}

    if not created:
        raise RuntimeError(
            "Supabase no confirmó el trabajo de importación."
        )

    _start_thread(str(created["id"]))
    return {**created, "reused": False}


# Estados que ocupan el índice único uq_gmail_sync_jobs_active_account.
_BLOCKING_STATUSES = ("queued", "running", "paused", "interrupted")


def _blocking_job_for_account(account_id: str) -> dict[str, Any] | None:
    """Trabajo que impide crear otro para el mismo buzón (incluye pausados)."""
    rows = _rows(
        retry_supabase(
            lambda: _storage().client.table("gmail_sync_jobs")
            .select("*")
            .eq("account_id", account_id)
            .in_("status", list(_BLOCKING_STATUSES))
            .order("created_at", desc=True)
            .limit(5)
            .execute(),
            label="import_blocking_job_read",
        )
    )
    for row in rows:
        if str(row.get("status")) in _BLOCKING_STATUSES and not row.get("cancel_requested"):
            return row
    return rows[0] if rows else None


def _same_start(existing: dict[str, Any], payload: dict[str, Any]) -> bool:
    return (
        str(existing.get("import_cutoff_at") or "") == str(payload.get("import_cutoff_at") or "")
        and str(existing.get("mode") or "") == str(payload.get("mode") or "")
    )


def _insert_guided_job_idempotent(payload: dict[str, Any], account_id: str) -> dict[str, Any] | None:
    """Inserta el trabajo; si otro inicio simultáneo ganó la carrera (23505/409),
    devuelve el trabajo existente marcado con _reused_existing.

    Si un microcorte ocurrió después de que la inserción se confirmara, el
    reintento choca con la misma fila: también se devuelve esa fila.
    """
    for attempt in range(3):
        try:
            return _first(
                _storage().client.table("gmail_sync_jobs")
                .insert(payload)
                .execute()
            )
        except Exception as error:
            if is_unique_violation(error):
                existing = _blocking_job_for_account(account_id)
                if existing is not None:
                    _import_logger.info(
                        "guided_import start dedupe account=%s job=%s status=%s",
                        account_id[:8], str(existing.get("id") or "")[:8], existing.get("status"),
                    )
                    return {**existing, "_reused_existing": True}
                # El trabajo que chocó terminó entre el choque y la lectura: reintentar.
                if attempt < 2:
                    continue
                raise
            if attempt < 2 and is_transient_supabase_error(error):
                _import_logger.warning(
                    "guided_import start insert transient err=%s attempt=%d",
                    type(error).__name__, attempt + 1,
                )
                time.sleep((0.5, 1.5)[attempt])
                # ¿La inserción alcanzó a confirmarse antes del corte?
                existing = _blocking_job_for_account(account_id)
                if (
                    existing is not None
                    and _same_start(existing, payload)
                    and str(existing.get("status")) in {"queued", "running"}
                ):
                    return {**existing, "_reused_existing": True}
                continue
            raise
    return None
