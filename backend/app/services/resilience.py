"""Capa común de resiliencia del proceso principal de Donexto (DON-102).

Un solo lugar para:
- clasificar errores transitorios de Supabase/PostgREST, httpx, TLS/SSL e IMAP;
- detectar choques de unicidad (23505 / HTTP 409) en inserciones concurrentes;
- reintentar con espera creciente operaciones idempotentes;
- describir un error de forma estructurada y saneada (tipo, código, etapa,
  ubicación), sin contenido de correos, direcciones ni secretos.
"""
from __future__ import annotations

import imaplib
import logging
import re
import ssl
import time
import traceback
from typing import Any, Callable, Iterable, TypeVar

from app.services.supabase_retry import error_code, is_transient_supabase_error

logger = logging.getLogger(__name__)
T = TypeVar("T")

DEFAULT_DELAYS = (1.0, 3.0)

_sleep = time.sleep


# ---------------------------------------------------------------- unicidad
def is_unique_violation(error: BaseException | None) -> bool:
    """True si la excepción (o su causa) es un choque de índice único.

    PostgREST responde HTTP 409 con code 23505; supabase-py lo expone como
    APIError(code="23505"). También se acepta el texto de Postgres.
    """
    seen: set[int] = set()
    current = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        code = error_code(current)
        if code == "23505":
            return True
        text = str(current).lower()
        if "23505" in text or "duplicate key" in text or "unique constraint" in text:
            return True
        status = getattr(current, "status_code", None)
        if status == 409 and "conflict" in text:
            return True
        current = current.__cause__ or current.__context__
    return False


# ---------------------------------------------------------------- IMAP
_IMAP_TRANSIENT_TEXT = (
    "bye",
    "try again",
    "tryagain",
    "temporarily unavailable",
    "temporary failure",
    "server unavailable",
    "service unavailable",
    "too many",
    "throttl",
    "rate limit",
    "limit exceeded",
    "server busy",
    "[unavailable]",
    "[inuse]",
    "[limit]",
    "timed out",
    "timeout",
    "connection reset",
    "broken pipe",
    "connection closed",
    "eof",
    "illegal in state logout",
    "sin respuesta",
    "partes no devueltas",
    "faltan partes",
)


def _imap_chain(error: BaseException | None):
    seen: set[int] = set()
    current = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = current.__cause__ or current.__context__


def is_transient_imap_error(error: BaseException | None) -> bool:
    """Corte de conexión, tiempo agotado, BYE del servidor, frenado o respuesta
    vacía/incompleta: vale la pena reconectar y repetir el mismo mensaje."""
    from app.services.yahoo_imap import is_imap_connection_error

    if error is None:
        return False
    if is_imap_connection_error(error):
        return True
    for current in _imap_chain(error):
        if isinstance(current, (ssl.SSLError, OSError, EOFError, TimeoutError)):
            return True
        if isinstance(current, imaplib.IMAP4.error):
            text = str(current).lower()
            if any(marker in text for marker in _IMAP_TRANSIENT_TEXT):
                return True
        code = str(getattr(current, "code", "") or "").lower()
        if code in {"network", "imap_connection_lost", "timeout", "throttled"}:
            return True
        name = type(current).__name__
        if name in {"ImapStructureError"}:
            return True
        text = str(current).lower()
        if any(marker in text for marker in _IMAP_TRANSIENT_TEXT):
            return True
    return False


def is_transient_pipeline_error(error: BaseException | None) -> bool:
    """Clasificación única para todo el proceso: Supabase, httpx, TLS e IMAP."""
    if error is None:
        return False
    return is_transient_supabase_error(error) or is_transient_imap_error(error)


# ---------------------------------------------------------------- descripción saneada
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_QUOTED_RE = re.compile(r"\"[^\"]*\"|'[^']*'")
_LONG_TOKEN_RE = re.compile(r"[A-Za-z0-9_\-+/=]{24,}")
_IMAP_CODE_RE = re.compile(r"\[([A-Z][A-Z0-9-]{1,30})\]")
_SAFE_WORDS = re.compile(r"[^A-Za-z0-9 \[\]_.-]")


def imap_response_code(error: BaseException | None) -> str:
    """Código de respuesta IMAP entre corchetes ([UNAVAILABLE], [LIMIT]...) si existe."""
    for current in _imap_chain(error):
        match = _IMAP_CODE_RE.search(str(current))
        if match:
            return match.group(1)
    return ""


def sanitize_error_text(text: str, limit: int = 80) -> str:
    cleaned = _EMAIL_RE.sub("[correo]", str(text or ""))
    cleaned = _QUOTED_RE.sub("[texto]", cleaned)
    cleaned = _LONG_TOKEN_RE.sub("[dato]", cleaned)
    cleaned = _SAFE_WORDS.sub(" ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:limit]


def error_location(error: BaseException | None) -> str:
    """Último marco del traceback como archivo:línea:función (sin variables)."""
    tb = getattr(error, "__traceback__", None)
    if tb is None:
        return ""
    frames = traceback.extract_tb(tb)
    if not frames:
        return ""
    last = frames[-1]
    filename = last.filename.replace("\\", "/").split("/")
    short = "/".join(filename[-3:])
    return f"{short}:{last.lineno}:{last.name}"


def describe_error(
    error: BaseException | None,
    *,
    stage: str,
    uid: str | None = None,
    attempts: int | None = None,
) -> dict[str, Any]:
    """Motivo técnico saneado: clase, código, texto corto, etapa y UID."""
    root = error
    chain = list(_imap_chain(error))
    if chain:
        root = chain[-1]
    detail = {
        "stage": stage,
        "error_type": type(error).__name__ if error is not None else "unknown",
        "cause_type": type(root).__name__ if root is not None else "",
        "code": str(getattr(error, "code", "") or "") if error is not None else "",
        "imap_response": imap_response_code(error),
        "detail": sanitize_error_text(str(root) if root is not None else ""),
    }
    if uid is not None:
        detail["uid"] = str(uid)
    if attempts is not None:
        detail["attempts"] = int(attempts)
    return detail


# ---------------------------------------------------------------- reintentos
def retry_transient(
    operation: Callable[[], T],
    *,
    delays: Iterable[float] = DEFAULT_DELAYS,
    label: str = "pipeline",
    transient: Callable[[BaseException], bool] = is_transient_pipeline_error,
    before_retry: Callable[[BaseException], None] | None = None,
) -> T:
    """Repite una operación idempotente ante errores transitorios."""
    waits = tuple(delays)
    for attempt in range(len(waits) + 1):
        try:
            return operation()
        except Exception as error:
            if attempt >= len(waits) or not transient(error):
                raise
            logger.warning(
                "transient error op=%s attempt=%d err=%s at=%s",
                label, attempt + 1, type(error).__name__, error_location(error),
            )
            if before_retry is not None:
                before_retry(error)
            _sleep(waits[attempt])
    raise AssertionError("unreachable")


def log_ignored_error(error: BaseException, *, location: str) -> None:
    """Registra errores no fatales sin incluir el mensaje, que puede tener datos del correo."""
    import logging

    logging.getLogger("app." + location.split(":")[0]).warning(
        "ignored error location=%s err=%s at=%s",
        location, type(error).__name__, error_location(error),
    )
