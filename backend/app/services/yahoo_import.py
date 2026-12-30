"""Importación guiada de Yahoo IMAP (mismos 6 meses + clasificación que Gmail)."""

from __future__ import annotations

from app.services import exclusion_gate as gate
from app.services.body_storage import headers_indicate_noise, noise_trim_enabled, trim_noise_row
from app.services.ingest_order import imap_internal_dates, newest_first_enabled, reorder_imap_refs
from app.services.yahoo_imap import decode_yahoo_ref
from app.services.rfc_headers import apply_standardized_rfc_fields, record_imported_contacts
from app.services.import_categories import skip_message
import email
import imaplib
import logging
from app.services.resilience import log_ignored_error
import os
import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

from app.services.gmail_full_sync import _existing_message_ids
from app.services.gmail_import_inventory import (
    INITIAL_HISTORY_DAYS,
    LOCAL_TIMEZONE,
    HISTORY_EPOCH,
    history_start,
    is_unlimited_history,
)
from app.services.gmail_sync import (
    _format_sender,
    _get_or_create_thread,
    _parse_addresses,
    _to_iso,
    _utc_now,
)
from app.services.oauth_storage import OAuthStorage
from app.services.supabase_retry import IMPORT_RETRY_DELAYS, is_transient_supabase_error, retry_supabase
from app.services.resilience import (
    describe_error,
    is_transient_imap_error,
    is_unique_violation,
    sanitize_error_text as sanitize_imap_detail,
)
from app.utils.mail_clean import import_body
from app.services.attachment_meta import has_attachments as _has_attachments
from app.services.attachment_meta import (
    persist_attachment_metadata,
    persist_attachment_metadata_batch,
)
from app.services.imap_structure import (
    ImapFetchRefused,
    ImapMessage,
    ImapStructureError,
    build_message,
    build_messages_batch,
    fetch_structures,
)
from app.services.yahoo_imap import (
    ImapConnectionLost,
    YahooImapError,
    discard_imap_client,
    imap_reconnect_delays,
    is_imap_connection_error,
    _decode_header_value,
    _open_yahoo_client,
    classify_yahoo_folder,
    decode_yahoo_ref,
    encode_yahoo_ref,
    imap_search_date,
    is_all_mail_imap_folder,
    is_nonselectable_imap_folder,
    is_virtual_duplicate_imap_folder,
    normalize_yahoo_address,
    normalize_yahoo_app_password,
    parse_list_mailbox_flags,
    parse_list_mailbox_name,
)


def is_yahoo_provider(account: dict[str, Any] | None) -> bool:
    provider = str((account or {}).get("provider") or "").strip().lower()
    return provider in {"yahoo", "imap"}


def _prepare_imap_secret(
    address: str,
    secret: str,
    *,
    oauth: bool,
    mailbox_provider: str,
) -> tuple[str, str]:
    clean = normalize_yahoo_address(address)
    if mailbox_provider == "icloud":
        from app.services.icloud_imap import normalize_icloud_app_password

        return clean, normalize_icloud_app_password(secret)
    if mailbox_provider == "gmail_imap":
        from app.services.gmail_imap import normalize_gmail_app_password

        return clean, normalize_gmail_app_password(secret)
    if mailbox_provider == "aol":
        from app.services.aol_imap import normalize_aol_app_password

        return clean, normalize_aol_app_password(secret)
    if not oauth:
        return clean, normalize_yahoo_app_password(secret)
    return clean, secret


def _open_mailbox_client(
    address: str,
    secret: str,
    *,
    timeout: int,
    oauth: bool,
    mailbox_provider: str,
) -> Any:
    if mailbox_provider == "icloud":
        from app.services.icloud_imap import open_icloud_client

        return open_icloud_client(address, secret, timeout=timeout)
    if mailbox_provider == "gmail_imap":
        from app.services.gmail_imap import open_gmail_imap_client

        return open_gmail_imap_client(address, secret, timeout=timeout)
    if mailbox_provider == "aol":
        from app.services.aol_imap import open_aol_client

        return open_aol_client(address, secret, timeout=timeout)
    return _open_yahoo_client(address, secret, timeout=timeout, oauth=oauth)


YAHOO_IMPORT_TIMEOUT = 120
logger = logging.getLogger(__name__)
from app.services.import_upsert import MESSAGE_CONFLICT, THREAD_CONFLICT, insert_ignore_conflicts


def _note_download_error(
    summary: dict[str, int],
    stage: str,
    error: BaseException | None = None,
    *,
    code: str | None = None,
) -> None:
    """Registra etapa y tipo de excepción de un error de descarga, sin datos del correo."""
    kind = code or (type(error).__name__ if error is not None else "unknown")
    key = f"{stage}:{kind}"
    summary[key] = int(summary.get(key) or 0) + 1
    logger.warning("yahoo_import download error stage=%s err=%s", stage, kind)
YAHOO_PAGE_SIZE = 80
YAHOO_FETCH_CHUNK = 40
IMAP_MAX_PAGE_SIZE = 100
IMAP_MAX_FETCH_CHUNK = 50
# DON-102: intentos por mensaje y espera entre ellos (segundos).
MESSAGE_FETCH_ATTEMPTS = 3


# --- Ritmo adaptable ante frenado de Yahoo ([LIMIT]) y cortes de conexión ---
PROVIDER_RECONNECT_DELAYS = (2.0, 5.0, 15.0, 30.0, 60.0)
MESSAGE_RETRY_LIMIT = 3  # intentos por mensaje antes de diferirlo (antes 5 esperas hasta 60 s)
PROVIDER_REFUSAL_LIMIT = 3  # episodios seguidos sin éxito antes de pausar por proveedor
_THROTTLE_MARKERS = ("[limit]", "throttl", "too many", "rate limit", "limit exceeded")


def is_throttle_error(error: BaseException | None) -> bool:
    """Yahoo pide ir más despacio ([LIMIT], throttling). No es un error del mensaje."""
    from app.services.resilience import _imap_chain

    for current in _imap_chain(error):
        text = str(current).lower()
        if any(marker in text for marker in _THROTTLE_MARKERS):
            return True
        if str(getattr(current, "code", "") or "").lower() == "throttled":
            return True
    return False


def throttle_hint_seconds(error: BaseException | None) -> float | None:
    """Segundos sugeridos por el servidor (Retry-After o 'try again in N seconds')."""
    import re as _re
    from app.services.resilience import _imap_chain

    for current in _imap_chain(error):
        hint = getattr(current, "retry_after", None)
        if hint is None:
            headers = getattr(current, "headers", None)
            if headers is not None:
                try:
                    hint = headers.get("Retry-After")
                except Exception as _silent_error:
                    log_ignored_error(_silent_error, location="yahoo_import:187")
                    hint = None
        if hint is not None:
            try:
                return max(0.0, min(float(hint), 300.0))
            except (TypeError, ValueError):
                pass
        match = _re.search(r"(?:retry[- ]after|try again in|wait)\D{0,10}(\d+)", str(current).lower())
        if match:
            return float(min(int(match.group(1)), 300))
    return None


class ProviderThrottled(Exception):
    """El proveedor frenó el acceso (p. ej. "[LIMIT]" al iniciar sesión IMAP).

    No es un error del correo ni de credenciales: el trabajo se pausa con
    motivo provider_throttled y se reanuda solo tras el enfriamiento.
    """

    def __init__(self, error: BaseException | None = None) -> None:
        super().__init__(str(error) if error is not None else "provider_throttled")
        self.original = error


_AUTH_FAILURE_CODES = frozenset(
    {"wrong_password", "app_password_required", "oauth_rejected", "yahoo_credentials_missing"}
)


def _is_auth_failure(error: BaseException | None) -> bool:
    """Credenciales rechazadas o revocadas: requiere reconectar el buzón."""
    from app.services.resilience import _imap_chain

    for current in _imap_chain(error):
        if str(getattr(current, "code", "") or "").lower() in _AUTH_FAILURE_CODES:
            return True
        text = str(current).lower()
        if any(t in text for t in ("authenticationfailed", "invalid credentials", "invalid_grant")):
            return True
    return False


def is_login_throttle_error(error: BaseException | None) -> bool:
    """Freno o corte temporal al abrir/iniciar sesión IMAP (no credenciales)."""
    from app.services.resilience import _imap_chain

    if error is None:
        return False
    for current in _imap_chain(error):
        code = str(getattr(current, "code", "") or "").lower()
        if code in {"wrong_password", "app_password_required", "oauth_rejected", "yahoo_credentials_missing"}:
            return False
    if is_throttle_error(error):
        return True
    for current in _imap_chain(error):
        code = str(getattr(current, "code", "") or "").lower()
        if code in {"network", "throttled", "imap_connection_lost"}:
            return True
        if isinstance(current, (OSError, EOFError, TimeoutError)):
            return True
        text = str(current).lower()
        if any(m in text for m in ("unavailable", "connection reset", "server disconnected", "eof")):
            return True
    return False


class ProviderPace:
    """Ritmo de lectura IMAP: baja ante frenado y vuelve poco a poco al ritmo normal."""

    def __init__(self, base_chunk: int) -> None:
        self.base_chunk = max(1, base_chunk)
        self.chunk = self.base_chunk
        self.throttle_hits = 0
        self.success_streak = 0
        self.refusal_episodes = 0
        self.deferred = 0
        self.drop_ceiling: int | None = None

    def throttle_delay(self, error: BaseException | None) -> float:
        import random

        self.throttle_hits += 1
        self.success_streak = 0
        self.chunk = max(1, self.chunk // 2)
        base = min(60.0, 2.0 * (2 ** min(self.throttle_hits - 1, 5)))
        hint = throttle_hint_seconds(error)
        delay = max(base, hint or 0.0)
        return delay + random.uniform(0, delay * 0.25)

    def connection_drop(self) -> None:
        """Caída de conexión durante un lote: 40→20→5→1. No vuelve a crecer por
        encima del tamaño que provocó la caída dentro de esta sesión."""
        self.success_streak = 0
        smaller = self.chunk // 2 if self.chunk > 5 else (5 if self.chunk > 5 else 1)
        if self.chunk > 20:
            smaller = 20
        elif self.chunk > 5:
            smaller = 5
        else:
            smaller = 1
        self.drop_ceiling = max(1, self.chunk - 1) if self.drop_ceiling is None else min(self.drop_ceiling, max(1, self.chunk - 1))
        self.chunk = max(1, min(smaller, self.chunk - 1) if self.chunk > 1 else 1)

    def success(self) -> None:
        self.refusal_episodes = 0
        limit = self.base_chunk if self.drop_ceiling is None else min(self.base_chunk, self.drop_ceiling)
        if self.chunk < limit:
            self.success_streak += 1
            if self.success_streak >= 5:
                self.chunk = min(limit, self.chunk + max(1, self.base_chunk // 8))
                self.success_streak = 0
        if self.throttle_hits and self.chunk >= self.base_chunk:
            self.throttle_hits = 0

    def refused(self) -> bool:
        """Un episodio de negativa (corte o frenado agotado). True si ya es sostenido."""
        self.refusal_episodes += 1
        return self.refusal_episodes >= PROVIDER_REFUSAL_LIMIT

MESSAGE_FETCH_RETRY_DELAYS = (1.0, 3.0)
NO_ENGINE_FOLDER_ROLES = frozenset({"spam", "trash"})


def _env_flag(name: str, default: str = "true") -> bool:
    return os.getenv(name, default).strip().lower() in {"1", "true", "yes", "on"}


def import_all_folders_enabled() -> bool:
    """F1: descargar todas las carpetas excepto borradores (reversible por env)."""
    return _env_flag("IMPORT_ALL_FOLDERS_ENABLED", "true")


def import_spam_trash_no_engine_enabled() -> bool:
    """F1: guardar spam y papelera sin disparar el motor de clasificación."""
    return _env_flag("IMPORT_SPAM_TRASH_NO_ENGINE_ENABLED", "true")


def imap_reuse_connection_enabled() -> bool:
    """F2: reutilizar una misma conexión IMAP entre páginas de la importación."""
    return _env_flag("IMAP_REUSE_CONNECTION_ENABLED", "true")


def imap_batch_sections_enabled() -> bool:
    """F2: agrupar UID FETCH de secciones de texto por lote en IMAP."""
    return _env_flag("IMAP_BATCH_SECTIONS_ENABLED", "true")


def imap_skip_virtual_folders_enabled() -> bool:
    """Paquete G: omitir carpetas virtuales duplicadas de Gmail (reversible por env)."""
    return _env_flag("IMAP_SKIP_VIRTUAL_FOLDERS_ENABLED", "true")


def imap_dedupe_message_id_enabled() -> bool:
    """Paquete G: deduplicar por internet_message_id antes de insertar (reversible por env)."""
    return _env_flag("IMAP_DEDUPE_MESSAGE_ID_ENABLED", "true")


def imap_bulk_threads_enabled() -> bool:
    """Paquete G: crear hilos faltantes en bloque por página (reversible por env)."""
    return _env_flag("IMAP_BULK_THREADS_ENABLED", "true")


def imap_page_size() -> int:
    """Paquete G: tamaño de página IMAP configurable (default 80, rango 1..100)."""
    raw = os.getenv("IMAP_PAGE_SIZE", "").strip()
    if raw:
        try:
            return min(max(int(raw), 1), IMAP_MAX_PAGE_SIZE)
        except ValueError:
            pass
    return YAHOO_PAGE_SIZE


def _fetch_chunk_size() -> int:
    raw = os.getenv("IMAP_FETCH_CHUNK", "").strip()
    if raw:
        try:
            return min(max(int(raw), 1), IMAP_MAX_FETCH_CHUNK)
        except ValueError:
            pass
    return YAHOO_FETCH_CHUNK


def _existing_internet_message_ids(
    client_db: Any,
    account_id: str,
    internet_message_ids: list[str],
) -> set[str]:
    """Paquete G: consulta en bloque qué Message-ID RFC ya existen en esta cuenta."""
    unique = list(dict.fromkeys(m.strip() for m in internet_message_ids if m and m.strip()))
    if not unique:
        return set()
    try:
        response = retry_supabase(
            lambda: client_db.table("communication_messages")
            .select("internet_message_id")
            .eq("account_id", account_id)
            .in_("internet_message_id", unique)
            .execute(),
            label="yahoo_dedupe_read",
        )
        rows = getattr(response, "data", None) or []
        if not isinstance(rows, list):
            return set()
        return {
            str(row["internet_message_id"]).strip()
            for row in rows
            if isinstance(row, dict) and row.get("internet_message_id")
        }
    except Exception as error:
        from app.services.resilience import error_location
        logger.warning("yahoo_dedupe_read failed err=%s at=%s", type(error).__name__, error_location(error))
        return set()


def _batch_create_missing_threads(
    client_db: Any,
    account_id: str,
    provider: str,
    staged_items: list[tuple[str, str, str, str, str, str, dict[str, Any]]],
    thread_cache: dict[str, dict[str, Any]],
) -> None:
    """Paquete G: inserta todos los hilos nuevos de la página en 1 solo roundtrip."""
    missing_payloads: dict[str, dict[str, Any]] = {}
    for _ext_id, _role, thread_key, subject, participants, last_at, _row in staged_items:
        if not thread_key or thread_key in thread_cache:
            continue
        existing_payload = missing_payloads.get(thread_key)
        if existing_payload is None:
            missing_payloads[thread_key] = {
                "account_id": account_id,
                "provider": provider or "yahoo",
                "external_thread_id": thread_key,
                "subject": subject,
                "participants": participants,
                "last_message_at": last_at,
            }
        elif last_at and str(last_at) > str(existing_payload.get("last_message_at") or ""):
            existing_payload["last_message_at"] = last_at
    if not missing_payloads:
        return
    try:
        response = (
            _InsertResponse(insert_ignore_conflicts(
                client_db, "communication_threads", list(missing_payloads.values()), THREAD_CONFLICT
            ).data)
        )
        created = getattr(response, "data", None) or []
        if isinstance(created, list):
            for row in created:
                if isinstance(row, dict) and row.get("external_thread_id") and row.get("id"):
                    thread_cache[str(row["external_thread_id"])] = row
    except Exception as _silent_error:
        # Si algún hilo chocó por concurrencia o el cliente de pruebas no soporta
        # inserción múltiple, el bucle siguiente crea cada hilo faltante uno a uno.
        log_ignored_error(_silent_error, location="yahoo_import:370")
        pass


def _batch_existing_threads(
    client_db: Any,
    account_id: str,
    external_thread_ids: list[str],
) -> dict[str, dict[str, Any]]:
    """F2: precarga hilos existentes en una sola consulta por página."""
    unique = list(dict.fromkeys(k for k in external_thread_ids if k))
    if not unique:
        return {}
    try:
        response = retry_supabase(
            lambda: client_db.table("communication_threads")
            .select("*")
            .eq("account_id", account_id)
            .in_("external_thread_id", unique)
            .execute(),
            label="yahoo_threads_read",
        )
        rows = getattr(response, "data", None) or []
        if not isinstance(rows, list):
            return {}
        return {
            str(row["external_thread_id"]): row
            for row in rows
            if isinstance(row, dict) and row.get("external_thread_id") and row.get("id")
        }
    except Exception as error:
        from app.services.resilience import error_location
        logger.warning("yahoo_threads_read failed err=%s at=%s", type(error).__name__, error_location(error))
        return {}


def _quoted_mailbox(name: str) -> str:
    escaped = name.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _history_window(
    cutoff_at: datetime | None = None,
    history_days: int | None = None,
) -> tuple[datetime, datetime]:
    current = cutoff_at or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    current = current.astimezone(timezone.utc)
    start = history_start(current, history_days)
    return start, current


def _provider_read_error(mailbox_provider: str, message: str) -> Exception:
    if mailbox_provider == "icloud":
        from app.services.icloud_imap import IcloudImapError

        return IcloudImapError(message, code="imap_failed")
    if mailbox_provider == "gmail_imap":
        from app.services.gmail_imap import GmailImapError

        return GmailImapError(message, code="imap_failed")
    if mailbox_provider == "aol":
        from app.services.aol_imap import AolImapError

        return AolImapError(message, code="imap_failed")
    return YahooImapError(message, code="imap_failed")


def _provider_label(mailbox_provider: str) -> str:
    if mailbox_provider == "icloud":
        return "iCloud"
    if mailbox_provider == "gmail_imap":
        return "Gmail"
    if mailbox_provider == "aol":
        return "AOL Mail"
    return "Yahoo"


def _list_folders(client: Any) -> list[tuple[str, str]]:
    status, data = client.list()
    if status != "OK" or not data:
        return [("INBOX", "\\Inbox")]

    folders: list[tuple[str, str]] = []
    for row in data:
        name = parse_list_mailbox_name(row)
        if name:
            folders.append((name, parse_list_mailbox_flags(row)))
    return folders or [("INBOX", "\\Inbox")]


def _uid_search(client: Any, *criteria: str) -> list[str]:
    status, data = client.uid("SEARCH", None, *criteria)
    if status != "OK" or not data or not data[0]:
        return []
    raw = data[0]
    text = raw.decode("ascii", errors="ignore") if isinstance(raw, bytes) else str(raw)
    return [item for item in text.split() if item]


def _select_folder(
    client: Any,
    folder: str,
    mailbox_provider: str = "yahoo",
) -> None:
    status, _ = client.select(_quoted_mailbox(folder), readonly=True)
    if status != "OK":
        status, _ = client.select(folder, readonly=True)
    if status != "OK":
        label = _provider_label(mailbox_provider)
        raise _provider_read_error(
            mailbox_provider,
            f"No fue posible abrir la carpeta {folder} de {label}.",
        )


def _folder_uids_since(
    client: Any,
    folder: str,
    since: datetime,
    mailbox_provider: str = "yahoo",
) -> list[str]:
    _select_folder(client, folder, mailbox_provider)
    if since <= HISTORY_EPOCH:
        return _uid_search(client, "ALL")  # cuenta protegida: sin filtro de fecha
    return _uid_search(client, "SINCE", imap_search_date(since))


import contextvars

_imap_heartbeat: "contextvars.ContextVar[Any]" = contextvars.ContextVar("imap_heartbeat", default=None)


def _imap_sleep(seconds: float) -> None:
    """Espera IMAP. Si el trabajo dio un latido, lo renueva cada <=20 s de espera
    para que el vigilante no confunda reintentos largos con una descarga detenida."""
    callback = _imap_heartbeat.get()
    if callback is None:
        time.sleep(seconds)
        return
    remaining = max(0.0, float(seconds))
    while True:
        step = min(20.0, remaining)
        time.sleep(step)
        remaining -= step
        try:
            callback()
        except Exception as _silent_error:
            log_ignored_error(_silent_error, location="yahoo_import:heartbeat")
        if remaining <= 0:
            break


def _collect_refs(
    client: Any,
    *,
    since: datetime,
    roles: set[str],
    mailbox_provider: str = "yahoo",
    reconnect: Any = None,
) -> dict[str, list[str]]:
    grouped: dict[str, list[str]] = {role: [] for role in roles}
    grouped.setdefault("other", [])

    skip_virtual = imap_skip_virtual_folders_enabled()
    for folder, flags in _list_folders(client):
        if is_nonselectable_imap_folder(flags) or is_all_mail_imap_folder(flags):
            continue
        if skip_virtual and is_virtual_duplicate_imap_folder(
            folder, flags, mailbox_provider=mailbox_provider
        ):
            continue
        role = classify_yahoo_folder(folder, flags)
        if role not in roles:
            continue
        try:
            uids = _folder_uids_since(client, folder, since, mailbox_provider)
        except (YahooImapError, Exception) as error:
            if reconnect is not None and is_imap_connection_error(error):
                client, uids = reconnect(folder, error)
            else:
                continue

        def _uid_order(value: str) -> tuple[int, int, str]:
            return (1, int(value), "") if str(value).isdigit() else (0, 0, str(value))

        for uid in sorted(uids, key=_uid_order, reverse=True):
            grouped.setdefault(role, []).append(encode_yahoo_ref(folder, uid))
    return grouped


def _newest_first_refs(client: Any, refs: list[str], mailbox_provider: str = "yahoo") -> list[str]:
    """INGEST_NEWEST_FIRST: mezcla carpetas por INTERNALDATE (más recientes primero)."""
    if not newest_first_enabled():
        return refs

    def fetch_dates(folder: str, uids: list[str]) -> dict[str, float | None]:
        _select_folder(client, folder, mailbox_provider)
        return imap_internal_dates(client, uids)

    return reorder_imap_refs(refs, fetch_dates, decode_yahoo_ref)


def yahoo_initial_snapshot(
    address: str,
    app_password: str,
    *,
    cutoff_at: datetime | None = None,
    oauth: bool = False,
    mailbox_provider: str = "yahoo",
    history_days: int | None = None,
) -> dict[str, Any]:
    address, app_password = _prepare_imap_secret(
        address,
        app_password,
        oauth=oauth,
        mailbox_provider=mailbox_provider,
    )
    start, current = _history_window(cutoff_at, history_days)

    client = _open_mailbox_client(
        address,
        app_password,
        timeout=YAHOO_IMPORT_TIMEOUT,
        oauth=oauth,
        mailbox_provider=mailbox_provider,
    )
    def _inventory_reconnect(folder: str, error: Exception) -> tuple[Any, list[str]]:
        nonlocal client
        discard_imap_client(client)
        client = None
        for delay in imap_reconnect_delays():
            _imap_sleep(delay)
            try:
                client = _open_mailbox_client(
                    address, app_password, timeout=YAHOO_IMPORT_TIMEOUT,
                    oauth=oauth, mailbox_provider=mailbox_provider,
                )
                return client, _folder_uids_since(client, folder, start, mailbox_provider)
            except Exception as retry_error:
                discard_imap_client(client)
                client = None
                if not is_imap_connection_error(retry_error):
                    raise
        raise ImapConnectionLost() from error

    try:
        grouped = _collect_refs(
            client,
            since=start,
            roles={"inbox", "sent", "other", "draft", "spam", "trash"},
            mailbox_provider=mailbox_provider,
            reconnect=_inventory_reconnect,
        )
        normal_refs = grouped.get("inbox", []) + grouped.get("sent", [])
        if import_all_folders_enabled():
            normal_refs = normal_refs + grouped.get("other", [])
        spam_trash_refs = (
            grouped.get("spam", []) + grouped.get("trash", [])
            if import_spam_trash_no_engine_enabled()
            else []
        )
        eligible = normal_refs + spam_trash_refs
        unread = 0
        inbox_folders = {
            decode_yahoo_ref(ref)[0] for ref in grouped.get("inbox", [])
        } or {"INBOX"}
        for folder in inbox_folders:
            try:
                _select_folder(client, folder, mailbox_provider)
                criteria = (
                    ("UNSEEN",)
                    if start <= HISTORY_EPOCH
                    else ("SINCE", imap_search_date(start), "UNSEEN")
                )
                unread += len(_uid_search(client, *criteria))
            except Exception as _silent_error:
                log_ignored_error(_silent_error, location="yahoo_import:627")
                continue
    finally:
        try:
            client.logout()
        except Exception as _silent_error:
            log_ignored_error(_silent_error, location="yahoo_import:632")
            pass

    unique_eligible = list(dict.fromkeys(eligible))
    if newest_first_enabled() and unique_eligible:
        try:
            date_client = _open_mailbox_client(
                address, app_password, timeout=YAHOO_IMPORT_TIMEOUT, oauth=oauth, mailbox_provider=mailbox_provider,
            )
            try:
                unique_eligible = _newest_first_refs(date_client, unique_eligible, mailbox_provider)
            finally:
                try:
                    date_client.logout()
                except Exception as _silent_error:
                    log_ignored_error(_silent_error, location="yahoo_import:646")
                    pass
        except Exception as _silent_error:
            log_ignored_error(_silent_error, location="yahoo_import:648")
            pass  # fallback: orden previo por carpeta
    return {
        "query": (
            f"{mailbox_provider}:since:{imap_search_date(start)} "
            f"until:{imap_search_date(current)}"
        ),
        "eligible_messages": len(unique_eligible),
        "yahoo_refs": unique_eligible,
        "snapshot_at_utc": current.isoformat(),
        "period_start_utc": start.isoformat(),
        "period_end_utc": current.isoformat(),
        "period_start_local": start.astimezone(LOCAL_TIMEZONE).isoformat(),
        "period_end_local": current.astimezone(LOCAL_TIMEZONE).isoformat(),
        "timezone": "America/Chihuahua",
        "history_days": -1 if is_unlimited_history(history_days) else int(history_days or INITIAL_HISTORY_DAYS),
        "breakdown": {
            "received": len(grouped.get("inbox", [])),
            "sent": len(grouped.get("sent", [])),
            "other_folders": len(grouped.get("other", [])),
            "spam_trash_no_engine": len(spam_trash_refs),
            "unread": unread,
        },
        "excluded": {
            "drafts": len(grouped.get("draft", [])),
            "spam": len(grouped.get("spam", [])),
            "trash": len(grouped.get("trash", [])),
        },
    }


def yahoo_inventory(
    address: str,
    app_password: str,
    *,
    oauth: bool = False,
    mailbox_provider: str = "yahoo",
    history_days: int | None = None,
) -> dict[str, Any]:
    snapshot = yahoo_initial_snapshot(
        address,
        app_password,
        oauth=oauth,
        mailbox_provider=mailbox_provider,
        history_days=history_days,
    )
    snapshot.pop("yahoo_refs", None)
    breakdown = snapshot.pop("breakdown")
    excluded = snapshot.pop("excluded")
    return {
        "status": "ok",
        "mode": "initial_six_month_inventory",
        "email": normalize_yahoo_address(address),
        "provider": mailbox_provider,
        "provider_label": _provider_label(mailbox_provider),
        "profile_messages_total": (
            snapshot["eligible_messages"]
            + excluded["drafts"]
            + excluded["spam"]
            + excluded["trash"]
        ),
        "profile_threads_total": snapshot["eligible_messages"],
        **snapshot,
        "breakdown": [
            {"key": "received", "count": breakdown["received"]},
            {"key": "sent", "count": breakdown["sent"]},
            {"key": "unread", "count": breakdown["unread"]},
        ],
        "excluded": excluded,
        "notice": (
            "Donexto importará todas las carpetas excepto Borradores en solo "
            "lectura; No deseados y Papelera se guardan sin activar el motor. "
            "El buzón original no se modifica."
        ),
    }


def yahoo_incremental_refs(
    address: str,
    app_password: str,
    *,
    since: datetime,
    oauth: bool = False,
    mailbox_provider: str = "yahoo",
) -> list[str]:
    address, app_password = _prepare_imap_secret(
        address,
        app_password,
        oauth=oauth,
        mailbox_provider=mailbox_provider,
    )
    client = _open_mailbox_client(
        address,
        app_password,
        timeout=YAHOO_IMPORT_TIMEOUT,
        oauth=oauth,
        mailbox_provider=mailbox_provider,
    )
    try:
        inc_roles = {"inbox", "sent"}
        if import_all_folders_enabled():
            inc_roles.add("other")
        if import_spam_trash_no_engine_enabled():
            inc_roles.update({"spam", "trash"})
        grouped = _collect_refs(
            client,
            since=since,
            roles=inc_roles,
            mailbox_provider=mailbox_provider,
        )
        ordered = (
            grouped.get("inbox", [])
            + grouped.get("sent", [])
            + grouped.get("other", [])
            + grouped.get("spam", [])
            + grouped.get("trash", [])
        )
        return _newest_first_refs(client, list(dict.fromkeys(ordered)), mailbox_provider)
    finally:
        try:
            client.logout()
        except Exception as _silent_error:
            log_ignored_error(_silent_error, location="yahoo_import:769")
            pass


def _flags_from_fetch(meta: bytes | str) -> str:
    if isinstance(meta, bytes):
        return meta.decode("utf-8", errors="ignore")
    return str(meta)


def _fetch_uid_message(
    client: Any,
    uid: str,
    mailbox_provider: str = "yahoo",
    skip_body: Any = None,
) -> ImapMessage:
    """Un mensaje sin bytes de adjuntos: BODYSTRUCTURE, cabeceras y solo sus partes de texto."""
    label = _provider_label(mailbox_provider)
    try:
        response = fetch_structures(client, [uid]).get(uid)
        if response is None:
            raise ImapStructureError("sin respuesta")
        return build_message(client, uid, response, skip_body=skip_body)
    except ImapStructureError as error:
        logger.warning(
            "yahoo_import fetch failed uid=%s batch=1 cause=%s detail=%s",
            uid, type(error).__name__, sanitize_imap_detail(str(error)),
        )
        if isinstance(error, ImapFetchRefused):
            # Conserva la respuesta del servidor ([LIMIT]...) para clasificar el freno.
            raise _provider_read_error(
                mailbox_provider,
                f"{label} rechazó la lectura del mensaje {uid}: {error.detail or error.status}",
            ) from error
        raise _provider_read_error(
            mailbox_provider,
            f"{label} no devolvió el mensaje {uid}.",
        ) from error


def _fetch_uid_batch(
    client: Any,
    uids: list[str],
    skip_body: Any = None,
) -> dict[str, ImapMessage]:
    """Un UID FETCH de BODYSTRUCTURE + cabeceras para varios UIDs y luego, por
    mensaje, solo las partes text/plain y text/html (BODY.PEEK: no marca leído,
    sin STORE). Nunca pide BODY.PEEK[] ni las partes de adjuntos.

    Los UIDs ausentes o dudosos se recuperan uno a uno por quien llama.
    """
    out: dict[str, ImapMessage] = {}
    if not uids:
        return out
    try:
        structures = fetch_structures(client, uids)
    except ImapFetchRefused as refused:
        logger.warning(
            "yahoo_import batch fetch refused batch=%d status=%s detail=%s first_uid=%s last_uid=%s",
            len(uids), refused.status, sanitize_imap_detail(refused.detail), uids[0], uids[-1],
        )
        raise
    if not structures:
        logger.warning(
            "yahoo_import batch fetch empty batch=%d first_uid=%s last_uid=%s",
            len(uids), uids[0], uids[-1],
        )
        return out
    if imap_batch_sections_enabled():
        out = build_messages_batch(client, structures, skip_body=skip_body)
        for uid, response in structures.items():
            if uid in out:
                continue
            try:
                out[uid] = build_message(client, uid, response, skip_body=skip_body)
            except ImapStructureError:
                continue
        return out
    for uid, response in structures.items():
        try:
            out[uid] = build_message(client, uid, response, skip_body=skip_body)
        except ImapStructureError:
            continue
    return out


HEADER_ONLY_SPEC = "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE LIST-ID LIST-UNSUBSCRIBE)])"


class _ConnectionWatch:
    """La compuerta convierte errores en decisiones; aquí se repropaga solo la caída
    de conexión para que quien llama reconecte y repita el mismo lote."""

    def __init__(self, client: Any) -> None:
        self._client = client
        self.connection_error: Exception | None = None

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client, name)

    def uid(self, *args: Any, **kwargs: Any) -> Any:
        try:
            return self._client.uid(*args, **kwargs)
        except Exception as error:
            if is_imap_connection_error(error):
                self.connection_error = error
            raise


def _imap_gate_decisions(
    client: Any,
    uids: list[str],
    exclude: list[str] | None,
    labels: list[str] | None = None,
) -> dict[str, gate.GateDecision]:
    """Compuerta P1 (IMAP): cabeceras por lote (PEEK) y decisión por UID.

    Usa los mismos extractores de cabeceras que la verificación posterior a la
    descarga. Cualquier UID sin cabeceras atribuibles queda en ERROR_METADATOS.
    """
    decisions: dict[str, gate.GateDecision] = {}
    for start in range(0, len(uids), YAHOO_FETCH_CHUNK):
        chunk = uids[start : start + YAHOO_FETCH_CHUNK]
        header_items = gate.imap_header_batch(client, chunk, HEADER_ONLY_SPEC)
        if isinstance(client, _ConnectionWatch) and getattr(client, "connection_error", None) is not None:
            raise client.connection_error
        for uid, item in header_items.items():
            if isinstance(item, gate.GateDecision):
                decisions[uid] = item
                continue
            parsed = email.message_from_bytes(item)
            sender_raw = _raw_from_header(parsed)
            decisions[uid] = gate.decide(
                exclude,
                sender_raw=sender_raw,
                sender=_format_sender(sender_raw),
                subject=_decode_header_value(parsed.get("Subject")) or "(Sin asunto)",
                labels=labels or (),
            )
    return decisions


def _raw_from_header(parsed: email.message.Message) -> str:
    """Cabecera From SIN decodificar las encoded-words (H01).

    Decodificar antes de analizar convertía ``=?utf-8?q?aviso@banco=2C_Soporte?= <x@a>``
    en ``aviso@banco, Soporte <x@a>``: dos direcciones, y se guardaba la del
    nombre visible. ``_format_sender`` analiza la cabecera cruda (nombre y
    dirección por separado) y decodifica solo el nombre. Si la cabecera trae
    bytes de 8 bits sin codificar, compat32 devuelve un ``Header``; entonces se
    usa el texto decodificado, que ``_format_sender`` también interpreta sin
    tomar la dirección del nombre.
    """
    value = parsed.get("From")
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return _decode_header_value(value)


def _external_thread_id(parsed: email.message.Message, fallback: str) -> str:
    """RFC 5322: la raíz del hilo es el primer Message-ID en References; luego In-Reply-To y Message-ID."""
    references = _decode_header_value(parsed.get("References")).strip()
    root_ref = references.split()[0] if references else ""
    in_reply = _decode_header_value(parsed.get("In-Reply-To")).strip()
    message_id = _decode_header_value(parsed.get("Message-ID")).strip()
    for candidate in (root_ref, in_reply, message_id):
        cleaned = candidate.strip("<> \t")
        if cleaned:
            return cleaned[:500]
    return fallback


class _InsertResponse:
    def __init__(self, data: list[dict[str, Any]]) -> None:
        self.data = data


def _insert_yahoo_message_rows(
    client_db: Any, account_id: str, rows: list[dict[str, Any]]
) -> Any:
    """Inserta la página y recupera cortes transitorios sin duplicar correos."""
    try:
        return insert_ignore_conflicts(client_db, "communication_messages", rows, MESSAGE_CONFLICT)
    except Exception as error:
        if not is_transient_supabase_error(error):
            raise

    external_ids = [str(row["external_message_id"]) for row in rows]
    recovered: dict[str, dict[str, Any]] = {}
    for attempt, delay in enumerate(IMPORT_RETRY_DELAYS):
        time.sleep(delay)
        try:
            existing = (
                client_db.table("communication_messages")
                .select("id,external_message_id")
                .eq("account_id", account_id)
                .in_("external_message_id", external_ids)
                .execute()
            )
            for found in getattr(existing, "data", None) or []:
                recovered[str(found["external_message_id"])] = found
            missing = [row for row in rows if str(row["external_message_id"]) not in recovered]
            if missing:
                response = insert_ignore_conflicts(client_db, "communication_messages", missing, MESSAGE_CONFLICT)
                created = getattr(response, "data", None) or []
                if not isinstance(created, list) or len(created) != len(missing):
                    raise RuntimeError("Supabase no confirmó el lote de mensajes Yahoo.")
                for row, item in zip(missing, created):
                    recovered[str(item.get("external_message_id") or row["external_message_id"])] = item
            return _InsertResponse([recovered[ext] for ext in external_ids])
        except Exception as error:
            if not is_transient_supabase_error(error) or attempt + 1 >= len(IMPORT_RETRY_DELAYS):
                raise
    raise AssertionError("unreachable")


def _with_imap_heartbeat(fn: Any) -> Any:
    import functools

    @functools.wraps(fn)
    def wrapper(*args: Any, heartbeat: Any = None, **kwargs: Any) -> Any:
        token = _imap_heartbeat.set(heartbeat if callable(heartbeat) else None)
        try:
            return fn(*args, **kwargs)
        finally:
            _imap_heartbeat.reset(token)

    return wrapper


@_with_imap_heartbeat
def sync_yahoo_page(
    *,
    account: dict[str, Any],
    app_password: str,
    refs: list[str],
    offset: int,
    batch_size: int = YAHOO_PAGE_SIZE,
    oauth: bool = False,
    mailbox_provider: str = "yahoo",
    exclude: list[str] | None = None,
    imap_session: dict[str, Any] | None = None,
) -> dict[str, Any]:
    account_id = str(account["id"])
    address, app_password = _prepare_imap_secret(
        str(account.get("email") or ""),
        app_password,
        oauth=oauth,
        mailbox_provider=mailbox_provider,
    )
    safe_batch = min(max(int(batch_size), 1), IMAP_MAX_PAGE_SIZE)
    started_at = _utc_now()

    page_refs = refs[offset : offset + safe_batch]
    next_offset = offset + len(page_refs)
    has_more = next_offset < len(refs)

    storage = OAuthStorage()
    client_db = storage.client
    inserted = 0
    no_engine_inserted = 0
    skipped_excluded = 0
    duplicates = 0
    errors = 0
    inserted_message_ids: list[str] = []
    no_engine_message_ids: list[str] = []
    error_details: list[dict[str, str]] = []
    error_summary: dict[str, int] = {}

    if not page_refs:
        completed_at = _utc_now()
        return {
            "status": "ok",
            "connected": True,
            "account_id": account_id,
            "email": address,
            "batch_size": safe_batch,
            "page_found": 0,
            "inserted": 0,
            "inserted_message_ids": [],
            "no_engine_inserted": 0,
            "no_engine_message_ids": [],
            "duplicates": 0,
            "errors": 0,
            "error_details": [],
            "next_page_token": None,
            "has_more": False,
            "started_at": _to_iso(started_at),
            "completed_at": _to_iso(completed_at),
        }

    external_ids = [
        f"{mailbox_provider}:{folder}:{uid}"
        for folder, uid in (decode_yahoo_ref(ref) for ref in page_refs)
    ]
    existing_ids = _existing_message_ids(
        client=client_db,
        account_id=account_id,
        external_ids=external_ids,
    )
    duplicates = len(existing_ids)

    reuse_session = imap_session is not None and imap_reuse_connection_enabled()
    owns_client = not reuse_session
    imap_client = imap_session.get("client") if reuse_session else None

    def _open() -> Any:
        return _open_mailbox_client(
            address,
            app_password,
            timeout=YAHOO_IMPORT_TIMEOUT,
            oauth=oauth,
            mailbox_provider=mailbox_provider,
        )

    def _remember_client() -> None:
        if reuse_session and imap_session is not None:
            if imap_client is None:
                imap_session.pop("client", None)
            else:
                imap_session["client"] = imap_client

    connection_lost = False
    reconnects = 0
    selected_folder: str | None = (
        imap_session.get("selected_folder") if reuse_session and imap_session is not None else None
    )

    def _discard() -> None:
        nonlocal imap_client, selected_folder
        discard_imap_client(imap_client)
        imap_client = None
        selected_folder = None
        _remember_client()

    def _exhausted(error: BaseException | None = None) -> ImapConnectionLost:
        nonlocal connection_lost
        connection_lost = True
        _discard()
        if reuse_session and imap_session is not None:
            imap_session["selected_folder"] = None
        return ImapConnectionLost()

    delays = imap_reconnect_delays()

    if imap_client is None:
        selected_folder = None
        attempt = 0
        while True:
            try:
                imap_client = _open()
                break
            except Exception as error:
                if is_login_throttle_error(error) and not _is_auth_failure(error):
                    # [LIMIT] / UNAVAILABLE / corte al iniciar sesión: esperar y
                    # reintentar; si persiste, pausa por proveedor (no interrumpir).
                    # Un solo LOGIN por ventana de enfriamiento: repetir LOGIN
                    # cuando Yahoo responde [LIMIT] prolonga el freno.
                    logger.warning(
                        "yahoo_import login throttled; pausing for provider cooldown err=%s",
                        type(error).__name__,
                    )
                    raise ProviderThrottled(error) from error
                if not is_imap_connection_error(error):
                    raise
                if attempt >= len(delays):
                    raise ImapConnectionLost() from error
                _imap_sleep(delays[attempt])
                attempt += 1
        _remember_client()
        if reuse_session and imap_session is not None:
            imap_session["selected_folder"] = None

    folder_flags: dict[str, str] | None = (
        imap_session.get("folder_flags") if reuse_session and imap_session is not None else None
    )
    role_cache: dict[str, str] = (
        imap_session.setdefault("role_cache", {}) if reuse_session and imap_session is not None else {}
    )
    fetch_chunk = _fetch_chunk_size()
    if reuse_session and imap_session is not None:
        pace = imap_session.get("provider_pace")
        if not isinstance(pace, ProviderPace):
            pace = ProviderPace(fetch_chunk)
            imap_session["provider_pace"] = pace
    else:
        pace = ProviderPace(fetch_chunk)
    provider_blocked = False
    deferred_refs: list[str] = []

    def _imap_call(folder: str, operation: Any) -> Any:
        """Ejecuta una lectura IMAP; si cae la conexión, reconecta, reabre la carpeta
        y repite exactamente la misma operación."""
        nonlocal imap_client, selected_folder, reconnects
        if connection_lost:
            raise ImapConnectionLost()
        attempt = 0
        while True:
            try:
                if imap_client is None:
                    raise ImapConnectionLost()
                if selected_folder != folder:
                    _select_folder(imap_client, folder, mailbox_provider)
                    selected_folder = folder
                return operation(imap_client)
            except Exception as error:
                if not is_imap_connection_error(error):
                    raise
                if attempt >= len(delays):
                    raise _exhausted(error) from error
                _discard()
                delay = delays[attempt]
                attempt += 1
                logger.warning(
                    "imap connection lost; reconnect attempt=%d delay=%.1f error=%s",
                    attempt, delay, type(error).__name__,
                )
                _imap_sleep(delay)
                while True:
                    try:
                        imap_client = _open()
                        _remember_client()
                        reconnects += 1
                        break
                    except Exception as open_error:
                        imap_client = None
                        login_throttled = is_login_throttle_error(open_error) and not _is_auth_failure(open_error)
                        if not login_throttled and not is_imap_connection_error(open_error):
                            _exhausted(open_error)
                            raise
                        if attempt >= len(delays):
                            if login_throttled:
                                # [LIMIT]/UNAVAILABLE/corte al volver a iniciar sesión,
                                # agotados los reintentos: pausa por proveedor.
                                raise ProviderThrottled(open_error) from open_error
                            raise _exhausted(open_error) from open_error
                        delay = delays[attempt]
                        attempt += 1
                        _imap_sleep(delay)

    def _reconnect_for_message_retry(error: BaseException, folder: str, uid: str, attempt: int) -> None:
        """Descarta la conexión, espera un poco y abre otra antes de repetir el mensaje."""
        nonlocal imap_client, reconnects
        delay = PROVIDER_RECONNECT_DELAYS[min(attempt - 1, len(PROVIDER_RECONNECT_DELAYS) - 1)]
        logger.warning(
            "yahoo_import message retry folder_role=%s uid=%s attempt=%d err=%s cause=%s detail=%s",
            _role_for_safe(folder), uid, attempt, type(error).__name__,
            type(error.__cause__).__name__ if error.__cause__ is not None else "",
            sanitize_imap_detail(str(error.__cause__ or error)),
        )
        if imap_client is not None and not is_imap_connection_error(error):
            # La conexión sigue abierta: esperar y repetir en la misma sesión.
            # Volver a iniciar sesión por cada mensaje multiplica los LOGIN y
            # provoca el freno "[LIMIT] LOGIN Rate limit hit" de Yahoo.
            _imap_sleep(delay)
            return
        _discard()
        _imap_sleep(delay)
        try:
            imap_client = _open()
            reconnects += 1
        except Exception as open_error:
            imap_client = None
            if not is_imap_connection_error(open_error) and not (
                is_login_throttle_error(open_error) and not _is_auth_failure(open_error)
            ):
                raise
            # No se pudo volver a abrir: el siguiente intento IMAP reconecta con
            # sus propias esperas y, si el proveedor sigue frenando, pausa.
        _remember_client()

    def _role_for_safe(folder: str) -> str:
        try:
            return classify_yahoo_folder(folder)
        except Exception as _silent_error:
            log_ignored_error(_silent_error, location="yahoo_import:1182")
            return "other"

    def _ensure_folder(folder: str) -> None:
        if connection_lost:
            raise ImapConnectionLost()
        if selected_folder == folder and imap_client is not None:
            return
        _imap_call(folder, lambda _client: None)

    def _role_for(folder: str) -> str:
        nonlocal folder_flags
        if folder in role_cache:
            return role_cache[folder]
        role = classify_yahoo_folder(folder)
        if role == "other":
            if folder_flags is None:
                try:
                    folder_flags = dict(_imap_call(folder, _list_folders))
                except Exception as _silent_error:
                    # LIST solo aporta el rol especial; si falla se conserva el rol por nombre.
                    # Si la conexión quedó perdida, las lecturas siguientes no la reutilizan.
                    log_ignored_error(_silent_error, location="yahoo_import:1201")
                    folder_flags = {}
            role = classify_yahoo_folder(folder, folder_flags.get(folder, ""))
        role_cache[folder] = role
        return role

    timing = {"imap_s": 0.0, "db_s": 0.0}
    prefetched: dict[tuple[str, str], ImapMessage] = {}
    staged_items: list[tuple[str, str, str, str, str, str, dict[str, Any]]] = []
    pending_rows: list[tuple[str, bool, dict[str, Any]]] = []
    pending_attachments: dict[str, list[Any]] = {}
    thread_cache: dict[str, dict[str, Any]] = {}
    use_gate = gate.gate_active(exclude)
    gate_errors = 0
    individual_fetch_retries = 0
    fetch_retries_recovered = 0
    later_pass_refs: list[str] = []
    pending_retry_refs: list[str] = []
    download_failures: list[dict[str, Any]] = []
    decisions: dict[tuple[str, str], gate.GateDecision] = {}
    try:
        by_folder: dict[str, list[str]] = {}
        for ref in page_refs:
            folder, uid = decode_yahoo_ref(ref)
            if f"{mailbox_provider}:{folder}:{uid}" not in existing_ids:
                by_folder.setdefault(folder, []).append(uid)
        if use_gate:
            # Compuerta P1 (igual con BRAIN_V1 encendido o apagado): cabeceras
            # primero; solo los UIDs permitidos entran al lote de descarga completa.
            t0 = time.monotonic()
            for folder, uids in by_folder.items():
                try:
                    _ensure_folder(folder)
                    # P5: la etiqueta de rol (SENT) llega a la compuerta; un enviado
                    # nunca se descarta por exclusiones pensadas para recibidos.
                    gate_labels = [mailbox_provider.upper(), _role_for(folder).upper()]
                    folder_decisions = _imap_call(
                        folder,
                        lambda c, uids=uids, gate_labels=gate_labels: _imap_gate_decisions(
                            _ConnectionWatch(c), uids, exclude, labels=gate_labels,
                        ),
                    )
                except Exception as _silent_error:
                    log_ignored_error(_silent_error, location="yahoo_import:1245")
                    selected_folder = None
                    folder_decisions = {}
                # Unos pocos metadatos ausentes: un único reintento de solo cabeceras.
                # Se conserva la compuerta: sin metadatos válidos no se descarga el cuerpo.
                missing_meta = [
                    uid for uid in uids
                    if folder_decisions.get(uid) is None
                    or (
                        folder_decisions[uid].error
                        and folder_decisions[uid].reason in {
                            gate.REASON_UNAVAILABLE, gate.REASON_REQUEST_FAILED
                        }
                    )
                ]
                if missing_meta and len(missing_meta) <= 10 and not connection_lost:
                    try:
                        _ensure_folder(folder)
                        retry_labels = [mailbox_provider.upper(), _role_for(folder).upper()]
                        retried = _imap_call(
                            folder,
                            lambda c, missing_meta=missing_meta, retry_labels=retry_labels: _imap_gate_decisions(
                                _ConnectionWatch(c), missing_meta, exclude, labels=retry_labels,
                            ),
                        )
                        folder_decisions = {**folder_decisions, **retried}
                    except Exception as _silent_error:
                        log_ignored_error(_silent_error, location="yahoo_import:1271")
                        selected_folder = None
                for uid in uids:
                    decisions[(folder, uid)] = folder_decisions.get(uid) or gate.metadata_error(
                        gate.REASON_REQUEST_FAILED
                    )
            timing["imap_s"] += time.monotonic() - t0
            by_folder = {
                folder: [uid for uid in uids if decisions[(folder, uid)].allowed]
                for folder, uids in by_folder.items()
            }
        # DON-102: un mensaje que falla por causa transitoria tras sus
        # reintentos se vuelve a intentar en una pasada posterior (al final de
        # la página). Mientras espera no cuenta como error; solo cuenta si
        # también falla en esa pasada (falla definitiva).
        work_refs: list[tuple[str, bool]] = [(ref, False) for ref in page_refs]
        work_index = 0
        while work_index < len(work_refs):
            ref, later_pass = work_refs[work_index]
            work_index += 1
            folder, uid = decode_yahoo_ref(ref)
            external_message_id = f"{mailbox_provider}:{folder}:{uid}"
            if external_message_id in existing_ids:
                continue
            if use_gate:
                decision = decisions.get((folder, uid)) or gate.metadata_error(gate.REASON_UNAVAILABLE)
                if decision.excluded:
                    skipped_excluded += 1
                    continue
                if not decision.allowed:
                    errors += 1
                    gate_errors += 1
                    _note_download_error(
                        error_summary, "gate", code=str(getattr(decision, "reason", None) or "metadata_unavailable"),
                    )
                    if len(error_details) < 20:
                        error_details.append(gate.error_detail(external_message_id, decision))
                    continue
            skip_body = None
            if noise_trim_enabled():
                # Filtrado previo por encabezados: BODYSTRUCTURE + HEADER ya llegaron;
                # si son de ruido claro no se piden las partes de texto.
                noise_labels = [mailbox_provider.upper(), _role_for(folder).upper()]
                noise_direction = "outbound" if _role_for(folder) == "sent" else "inbound"
                skip_body = (
                    lambda hdr, noise_labels=noise_labels, noise_direction=noise_direction: headers_indicate_noise(
                        hdr, noise_labels, noise_direction
                    )
                )
            try:
                _ensure_folder(folder)
                if (folder, uid) not in prefetched:
                    # Lote perezoso de hasta fetch_chunk UIDs (acota memoria con adjuntos grandes).
                    pending = by_folder.get(folder, [])
                    position = pending.index(uid) if uid in pending else -1
                    chunk = pending[position : position + pace.chunk] if position >= 0 else []
                    if chunk:
                        t0 = time.monotonic()
                        try:
                            fetched_batch = _imap_call(
                                folder,
                                lambda c, chunk=chunk, sb=skip_body: _fetch_uid_batch(c, chunk, **({"skip_body": sb} if sb else {})),
                            )
                            for got_uid, value in fetched_batch.items():
                                prefetched[(folder, got_uid)] = value
                        except Exception as batch_error:
                            if isinstance(batch_error, ProviderThrottled):
                                raise
                            if isinstance(batch_error, ImapFetchRefused) and not is_throttle_error(batch_error):
                                # El lote fue rechazado sin freno: probar mensaje por mensaje.
                                logger.warning(
                                    "yahoo_import batch refused; per-message fallback batch=%d status=%s",
                                    len(chunk), batch_error.status,
                                )
                            elif is_throttle_error(batch_error):
                                # Yahoo pide ir más despacio: lote más chico, espera creciente
                                # con jitter y se sigue mensaje por mensaje (no es error).
                                delay = pace.throttle_delay(batch_error)
                                logger.warning(
                                    "yahoo_import throttled ([LIMIT]); chunk=%d delay=%.1f; deferring instead of per-message retries",
                                    pace.chunk, delay,
                                )
                                _imap_sleep(delay)
                                # No repetir el lote mensaje por mensaje: eso multiplica
                                # las peticiones justo cuando el proveedor pide frenar.
                                raise batch_error
                            elif is_imap_connection_error(batch_error):
                                pace.connection_drop()
                                logger.warning(
                                    "yahoo_import batch connection lost batch=%d next_chunk=%d first_uid=%s err=%s",
                                    len(chunk), pace.chunk, chunk[0], type(batch_error).__name__,
                                )
                                raise
                            logger.warning("batch fetch failed; per-message fallback", exc_info=True)
                        finally:
                            timing["imap_s"] += time.monotonic() - t0
                cached = prefetched.pop((folder, uid), None)
                if cached is None:
                    t0 = time.monotonic()
                    try:
                        # DON-102: hasta 3 intentos por mensaje ante fallas
                        # transitorias (corte, tiempo agotado, BYE, frenado de
                        # Yahoo, respuesta vacía), reconectando entre intentos.
                        fetch_attempt = 0
                        while True:
                            try:
                                cached = _imap_call(
                                    folder,
                                    lambda c, uid=uid, sb=skip_body: _fetch_uid_message(c, uid, mailbox_provider, **({"skip_body": sb} if sb else {})),
                                )
                                if fetch_attempt:
                                    fetch_retries_recovered += 1
                                break
                            except Exception as single_error:
                                fetch_attempt += 1
                                throttled = is_throttle_error(single_error)
                                if throttled and fetch_attempt < MESSAGE_RETRY_LIMIT and not connection_lost:
                                    delay = pace.throttle_delay(single_error)
                                    individual_fetch_retries += 1
                                    _imap_sleep(delay)
                                    continue
                                if (
                                    connection_lost
                                    or isinstance(single_error, ImapConnectionLost)
                                    or throttled
                                    or fetch_attempt >= MESSAGE_RETRY_LIMIT
                                    or individual_fetch_retries >= 60
                                    or not (
                                        isinstance(single_error.__cause__, ImapStructureError)
                                        or is_transient_imap_error(single_error)
                                    )
                                ):
                                    raise
                                individual_fetch_retries += 1
                                _reconnect_for_message_retry(single_error, folder, uid, fetch_attempt)
                    finally:
                        timing["imap_s"] += time.monotonic() - t0
                pace.success()
                parsed, flags_text = cached.headers, cached.flags
                body_text, body_html = cached.body_text, cached.body_html
                attachment_metas = cached.attachments
                has_attachments = _has_attachments(attachment_metas)
                subject = _decode_header_value(parsed.get("Subject")) or "(Sin asunto)"
                to_raw = _decode_header_value(parsed.get("To"))
                cc_raw = _decode_header_value(parsed.get("Cc"))
                bcc_raw = _decode_header_value(parsed.get("Bcc"))
                date_raw = parsed.get("Date")
                received_at = None
                if date_raw:
                    try:
                        parsed_date = parsedate_to_datetime(date_raw)
                        if parsed_date.tzinfo is None:
                            parsed_date = parsed_date.replace(tzinfo=timezone.utc)
                        received_at = parsed_date.astimezone(timezone.utc)
                    except Exception as _silent_error:
                        log_ignored_error(_silent_error, location="yahoo_import:1408")
                        received_at = None
                received_at_iso = _to_iso(received_at or _utc_now())
                sender = _format_sender(_raw_from_header(parsed))
                if skip_message(exclude, sender, subject, [mailbox_provider.upper(), _role_for(folder).upper()]):
                    skipped_excluded += 1
                    continue
                recipients = _parse_addresses(to_raw)
                cc = _parse_addresses(cc_raw)
                bcc = _parse_addresses(bcc_raw)
                participant_values: list[str] = []
                if sender:
                    participant_values.append(sender)
                for item in recipients + cc + bcc:
                    formatted = item.get("email") or item.get("name")
                    if formatted:
                        participant_values.append(formatted)
                participants = ", ".join(dict.fromkeys(participant_values))
                # P3 · H05/C02: al guardar también se usan las banderas SPECIAL-USE
                # (\\Sent) de la carpeta, como al listar. Solo se pide LIST si el
                # nombre no basta; si LIST falla se conserva el rol por nombre.
                folder_role = _role_for(folder)
                labels = [mailbox_provider.upper(), folder_role.upper()]
                is_unread = "\\Seen" not in flags_text
                direction = "outbound" if folder_role == "sent" else "inbound"
                # HTML-only mail: store readable text, not the subject.
                body_text, snippet = import_body(body_text, body_html, subject)
                no_engine = folder_role in NO_ENGINE_FOLDER_ROLES
                thread_key = _external_thread_id(parsed, external_message_id)
                pending_attachments[external_message_id] = attachment_metas
                row_to_store: dict[str, Any] = {
                        "account_id": account_id,
                        "provider": mailbox_provider,
                        "external_message_id": external_message_id,
                        "sender": sender,
                        "recipients": recipients,
                        "cc": cc,
                        "bcc": bcc,
                        "subject": subject,
                        "body_text": body_text,
                        "body_html": body_html,
                        "received_at": received_at_iso,
                        "has_attachments": has_attachments,
                        "labels": labels,
                        "is_unread": is_unread,
                        "snippet": snippet,
                        "direction": direction,
                        "internet_message_id": (
                            _decode_header_value(parsed.get("Message-ID")).strip()
                            or None
                        ),
                        "in_reply_to": (
                            _decode_header_value(parsed.get("In-Reply-To")).strip()
                            or None
                        ),
                        "references_header": [
                            item.strip()
                            for item in _decode_header_value(
                                parsed.get("References")
                            ).split()
                            if item.strip()
                        ],
                        "case_processed": no_engine,
                        "ai_processed": False,
                    }
                trim_noise_row(row_to_store, parsed)
                staged_items.append((
                    external_message_id,
                    folder_role,
                    thread_key,
                    subject,
                    participants,
                    received_at_iso or _to_iso(_utc_now()) or "",
                    row_to_store,
                ))
            except Exception as error:
                error_text = str(error).lower()
                if (
                    "duplicate key" in error_text
                    or "unique constraint" in error_text
                    or "23505" in error_text
                ):
                    duplicates += 1
                    continue
                if is_unique_violation(error):
                    duplicates += 1
                    continue
                provider_refusal = (
                    connection_lost
                    or isinstance(error, ImapConnectionLost)
                    or isinstance(error, ProviderThrottled)
                    or is_throttle_error(error)
                )
                if provider_refusal:
                    # Corte o frenado del proveedor: se difiere, nunca cuenta como error
                    # del mensaje. Si la negativa es sostenida, el trabajo se pausa con
                    # motivo propio (provider_throttled) y se reanuda solo después.
                    deferred_refs.append(ref)
                    pace.deferred += 1
                    pending_retry_refs.append(ref)
                    if pace.refused() or connection_lost:
                        provider_blocked = True
                        for rest_ref, _later in work_refs[work_index:]:
                            deferred_refs.append(rest_ref)
                            pending_retry_refs.append(rest_ref)
                        logger.warning(
                            "yahoo_import provider refusal; deferring rest of page deferred=%d episodes=%d",
                            len(deferred_refs), pace.refusal_episodes,
                        )
                        break
                    continue
                pace.success()
                transient_failure = is_transient_imap_error(error)
                if transient_failure and not later_pass:
                    later_pass_refs.append(ref)
                    work_refs.append((ref, True))
                    logger.warning(
                        "yahoo_import message deferred to later pass uid=%s err=%s",
                        uid, type(error).__name__,
                    )
                    continue
                errors += 1
                _note_download_error(error_summary, "fetch_or_parse", error)
                reason = describe_error(error, stage="fetch_or_parse", uid=uid, attempts=MESSAGE_FETCH_ATTEMPTS)
                reason["later_pass"] = bool(later_pass)
                reason["definitive"] = True
                if len(download_failures) < 200:
                    download_failures.append(reason)
                if transient_failure:
                    # Sigue siendo reintentable: queda pendiente para una
                    # reanudación o la siguiente sincronización (no se pierde).
                    pending_retry_refs.append(ref)
                if len(error_details) < 20:
                    error_details.append(
                        {
                            "message_id": external_message_id,
                            "error": reason["detail"] or reason["error_type"],
                            "stage": "fetch_or_parse",
                            "error_type": reason["error_type"],
                        }
                    )
    finally:
        if reuse_session and imap_session is not None:
            imap_session["selected_folder"] = selected_folder
            if folder_flags is not None:
                imap_session["folder_flags"] = folder_flags
        elif owns_client and imap_client is not None:
            try:
                imap_client.logout()
            except Exception as _silent_error:
                log_ignored_error(_silent_error, location="yahoo_import:1556")
                pass
    gate.log_gate_errors(mailbox_provider, gate_errors)

    # Paquete G: deduplicar por internet_message_id dentro de la página y contra BD.
    if staged_items and imap_dedupe_message_id_enabled():
        t_db = time.monotonic()
        mids_in_page = [
            str(item[6].get("internet_message_id") or "").strip()
            for item in staged_items
            if item[6].get("internet_message_id")
        ]
        existing_mids = _existing_internet_message_ids(client_db, account_id, mids_in_page)
        seen_mid_folder: dict[str, str] = {}
        deduped_items = []
        for item in staged_items:
            ext_id = item[0]
            parts = ext_id.split(":", 2)
            item_folder = parts[1] if len(parts) == 3 else ""
            mid = str(item[6].get("internet_message_id") or "").strip()
            if mid and (
                mid in existing_mids
                or (mid in seen_mid_folder and seen_mid_folder[mid] != item_folder)
            ):
                duplicates += 1
                continue
            if mid and mid not in seen_mid_folder:
                seen_mid_folder[mid] = item_folder
            deduped_items.append(item)
        staged_items = deduped_items
        timing["db_s"] += time.monotonic() - t_db

    # F2 + Paquete G: precarga de hilos existentes y creación masiva de hilos nuevos en bloque.
    if staged_items:
        t_db = time.monotonic()
        thread_cache.update(
            _batch_existing_threads(
                client_db,
                account_id,
                [item[2] for item in staged_items],
            )
        )
        if imap_bulk_threads_enabled():
            _batch_create_missing_threads(
                client_db,
                account_id,
                mailbox_provider,
                staged_items,
                thread_cache,
            )
        for external_message_id, folder_role, thread_key, subject, participants, last_at, row in staged_items:
            try:
                thread = thread_cache.get(thread_key)
                if thread is None:
                    thread = _get_or_create_thread(
                        client=client_db,
                        account_id=account_id,
                        external_thread_id=thread_key,
                        subject=subject,
                        participants=participants,
                        last_message_at=last_at,
                        provider=mailbox_provider,
                    )
                    thread_cache[thread_key] = thread
                row["thread_id"] = str(thread["id"])
                pending_rows.append((external_message_id, folder_role in NO_ENGINE_FOLDER_ROLES, row))
            except Exception as error:
                errors += 1
                _note_download_error(error_summary, "thread", error)
                if len(error_details) < 20:
                    error_details.append({
                        "message_id": external_message_id,
                        "error": str(error),
                        "stage": "thread",
                        "error_type": type(error).__name__,
                    })
        timing["db_s"] += time.monotonic() - t_db

    # Escritura por lote: un INSERT para la página; si falla, fila por fila.
    # 22. 9.5 (Paquete D): campos RFC estandarizados, solo con RFC_STANDARDIZED_COLUMNS_ENABLED.
    for _pd_item in pending_rows:
        apply_standardized_rfc_fields(_pd_item[2])
    if pending_rows:
        t_db = time.monotonic()
        try:
            response = _insert_yahoo_message_rows(client_db, account_id, [row for _, _, row in pending_rows])
            created = getattr(response, "data", None) or []
            if not isinstance(created, list) or len(created) != len(pending_rows):
                raise RuntimeError("Supabase no confirmó el lote de mensajes Yahoo.")
            inserted += len(created)
            batch_att_pairs: list[tuple[str, list[Any]]] = []
            for (external_message_id, no_engine, _row), item in zip(pending_rows, created):
                msg_id = str(item["id"])
                if no_engine:
                    no_engine_inserted += 1
                    no_engine_message_ids.append(msg_id)
                else:
                    inserted_message_ids.append(msg_id)
                # Solo metadatos de adjuntos (nombre, tipo, tamaño); nunca bytes.
                created_external = str(item.get("external_message_id") or external_message_id)
                metas = pending_attachments.get(created_external) or []
                if metas:
                    batch_att_pairs.append((msg_id, metas))
            batch_inserted = True
        except Exception as batch_error:
            batch_inserted = False
            _note_download_error(error_summary, "insert_batch_fallback", batch_error)
        if batch_inserted:
            # Los mensajes ya están guardados: un fallo de metadatos de adjuntos no
            # debe repetir la inserción (antes caía al respaldo fila por fila).
            if batch_att_pairs:
                try:
                    persist_attachment_metadata_batch(client_db, batch_att_pairs)
                except Exception as attachment_error:
                    _note_download_error(error_summary, "attachment_metadata", attachment_error)
        else:
            for external_message_id, no_engine, row in pending_rows:
                try:
                    response = insert_ignore_conflicts(client_db, "communication_messages", row, MESSAGE_CONFLICT)
                    if getattr(response, "data", None) == []:
                        duplicates += 1
                        continue
                    created = getattr(response, "data", None)
                    created_row = created[0] if isinstance(created, list) and created else (
                        created if isinstance(created, dict) else None
                    )
                    if not created_row:
                        raise RuntimeError("Supabase no confirmó la creación del mensaje Yahoo.")
                    inserted += 1
                    msg_id = str(created_row["id"])
                    if no_engine:
                        no_engine_inserted += 1
                        no_engine_message_ids.append(msg_id)
                    else:
                        inserted_message_ids.append(msg_id)
                except Exception as error:
                    error_text = str(error).lower()
                    if "duplicate key" in error_text or "unique constraint" in error_text or "23505" in error_text:
                        duplicates += 1
                        continue
                    errors += 1
                    _note_download_error(error_summary, "insert_row", error)
                    if len(error_details) < 20:
                        error_details.append({
                            "message_id": external_message_id,
                            "error": str(error),
                            "stage": "insert_row",
                            "error_type": type(error).__name__,
                        })
                    continue
                try:
                    persist_attachment_metadata(
                        client_db, msg_id, pending_attachments.get(external_message_id) or []
                    )
                except Exception as attachment_error:
                    _note_download_error(error_summary, "attachment_metadata", attachment_error)
        timing["db_s"] += time.monotonic() - t_db


    # 22. P2 F2 / P5 (Paquete D): registro de contactos conectado a la importacion,
    # detras de CONTACTS_V1_ENABLED + CONTACTS_IMPORT_HOOK_ENABLED (apagadas). Best-effort.
    _pd_new_ids = list(inserted_message_ids) + list(no_engine_message_ids)
    if _pd_new_ids:
        try:
            from app.services.rfc_headers import contacts_import_hook_enabled
            if contacts_import_hook_enabled():
                _pd_rows = getattr(
                    client_db.table("communication_messages").select("*").in_("id", _pd_new_ids).execute(), "data", None
                ) or []
                record_imported_contacts(
                    client_db,
                    workspace_id=account.get("workspace_id"),
                    account=account,
                    rows=_pd_rows if isinstance(_pd_rows, list) else [],
                )
        except Exception as _silent_error:
            log_ignored_error(_silent_error, location="yahoo_import:1731")
            pass
    completed_at = _utc_now()
    return {
        "status": "ok" if errors == 0 else "partial",
        "connected": True,
        "account_id": account_id,
        "email": address,
        "batch_size": safe_batch,
        "page_found": len(page_refs),
        "inserted": inserted,
        "inserted_message_ids": inserted_message_ids,
        "no_engine_inserted": no_engine_inserted,
        "no_engine_message_ids": no_engine_message_ids,
        "duplicates": duplicates,
        "skipped_excluded": skipped_excluded,
        "errors": errors,
        "error_details": error_details,
        "error_summary": error_summary,
        "download_failures": download_failures,
        "pending_retry_refs": list(dict.fromkeys(pending_retry_refs)),
        "later_pass_refs": len(later_pass_refs),
        "deferred_refs": list(dict.fromkeys(deferred_refs)),
        "deferred_count": len(set(deferred_refs)),
        "provider_blocked": provider_blocked,
        "fetch_chunk": pace.chunk,
        "throttle_hits": pace.throttle_hits,
        "fetch_retries_recovered": fetch_retries_recovered,
        **({"connection_lost": True} if connection_lost else {}),
        **({"imap_reconnects": reconnects} if reconnects else {}),
        "next_page_token": str(next_offset) if has_more else None,
        "has_more": has_more,
        "started_at": _to_iso(started_at),
        "completed_at": _to_iso(completed_at),
        "timing": {k: round(v, 3) for k, v in timing.items()},
    }
