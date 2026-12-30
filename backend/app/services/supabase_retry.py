"""Reintentos acotados para errores transitorios de Supabase/PostgREST."""
from __future__ import annotations

import logging
import re
import ssl
import time
from typing import Callable, Iterable, TypeVar

import httpx

logger = logging.getLogger(__name__)
T = TypeVar("T")

IMPORT_RETRY_DELAYS = (1.0, 3.0)
COMMIT_RETRY_DELAYS = (0.5, 1.5)

_TRANSIENT_CODES = {
    "408", "429", "500", "502", "503", "504", "520", "521", "522", "523", "524",
    "PGRST000", "PGRST001", "PGRST002", "PGRST003",
    "08000", "08003", "08006", "40001", "40P01", "57P01", "57P03",
}
_TRANSIENT_TEXT = (
    "server disconnected",
    "remoteprotocolerror",
    "writeerror",
    "readerror",
    "connecterror",
    "connection reset",
    "connection aborted",
    "connection terminated",
    "broken pipe",
    "eof occurred in violation of protocol",
    "ssleoferror",
)


def error_code(error: BaseException) -> str:
    code = getattr(error, "code", None)
    if code is None and error.args and isinstance(error.args[0], dict):
        code = error.args[0].get("code")
    return str(code) if code is not None else ""


def is_transient_supabase_error(error: BaseException) -> bool:
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, (
            httpx.RemoteProtocolError,
            httpx.NetworkError,
            httpx.TimeoutException,
            ConnectionError,
            TimeoutError,
        )):
            return True
        if isinstance(current, (httpx.LocalProtocolError, httpx.UnsupportedProtocol)):
            return False
        # Corte TLS con Supabase ("EOF occurred in violation of protocol"): transitorio.
        if isinstance(current, ssl.SSLEOFError):
            return True
        code = error_code(current)
        if code:
            return code in _TRANSIENT_CODES
        text = str(current).lower()
        if any(marker in text for marker in _TRANSIENT_TEXT):
            return True
        current = current.__cause__
    return False


def is_transient_processing_error(error: BaseException) -> bool:
    """Supabase transitorio o falla temporal del SDK de OpenAI."""
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        module = type(current).__module__ or ""
        if module == "openai" or module.startswith("openai."):
            status = getattr(current, "status_code", None)
            if isinstance(status, int):
                return status in (408, 409, 429) or status >= 500
            names = {cls.__name__ for cls in type(current).__mro__}
            if names & {"APIConnectionError", "APITimeoutError"}:
                return True
            # Error genérico del SDK, p. ej. una respuesta interrumpida.
            return type(current).__name__ == "APIError"
        current = current.__cause__
    return is_transient_supabase_error(error)


def is_missing_batch_rpc(error: BaseException) -> bool:
    """Solo la ausencia de la función por lote activa el respaldo individual."""
    code = error_code(error)
    text = str(error)
    if not code:
        match = re.match(r"\s*(PGRST202|42883)\b", text)
        if match:
            code = match.group(1)
    if code == "PGRST202":
        return True
    if code == "42883":
        # Un 42883 interno de otra función no significa que falte el RPC por lote.
        return "conc01_commit_messages_batch" in text or "function" not in text.lower()
    return False


def retry_supabase(
    operation: Callable[[], T],
    *,
    delays: Iterable[float] = IMPORT_RETRY_DELAYS,
    label: str = "supabase",
) -> T:
    """Ejecuta una operación idempotente; reconstruye la consulta en cada intento."""
    waits = tuple(delays)
    for attempt in range(len(waits) + 1):
        try:
            return operation()
        except Exception as error:
            if attempt >= len(waits) or not is_transient_supabase_error(error):
                raise
            logger.warning(
                "supabase transient error op=%s attempt=%d err=%s",
                label, attempt + 1, type(error).__name__,
            )
            time.sleep(waits[attempt])
    raise AssertionError("unreachable")
