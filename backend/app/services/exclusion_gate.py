"""Compuerta única de exclusiones antes de descargar (Pendiente 1, 2026-12-07).

Regla para los 5 caminos (Gmail API, Gmail IMAP, Yahoo IMAP, iCloud IMAP y
Microsoft Graph), con BRAIN_V1 encendido o apagado:

1. Se piden primero solo metadatos (remitente, asunto, etiquetas).
2. Se evalúan las exclusiones del usuario con ``skip_message``.
3. EXCLUIDO  -> nunca se pide el cuerpo ni los adjuntos.
4. PERMITIDO -> descarga completa.
5. Metadatos vacíos, incompletos o no obtenibles -> ERROR_METADATOS: error
   controlado con código fijo, sin descarga y sin datos personales en logs.

Este módulo no importa a los importadores (evita ciclos): cada importador le
entrega los campos ya extraídos con sus propias funciones de cabeceras, las
mismas que usa la verificación posterior a la descarga.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any, Iterable

from app.services.import_categories import clean_exclude, skip_message

logger = logging.getLogger(__name__)

STATE_ALLOWED = "PERMITIDO"
STATE_EXCLUDED = "EXCLUIDO"
STATE_ERROR = "ERROR_METADATOS"

REASON_UNAVAILABLE = "metadata_unavailable"
REASON_INCOMPLETE = "metadata_incomplete"
REASON_REQUEST_FAILED = "metadata_request_failed"
REASONS = (REASON_UNAVAILABLE, REASON_INCOMPLETE, REASON_REQUEST_FAILED)

# Gmail API: solo cabeceras y etiquetas (no trae cuerpo ni adjuntos).
GMAIL_METADATA_HEADERS = ("From", "Subject", "List-Id", "List-Unsubscribe")
GMAIL_METADATA_FIELDS = "id,labelIds,payload/headers"

_UID_RE = re.compile(rb"\bUID (\d+)")


@dataclass(frozen=True)
class GateDecision:
    state: str
    reason: str | None = None

    @property
    def allowed(self) -> bool:
        return self.state == STATE_ALLOWED

    @property
    def excluded(self) -> bool:
        return self.state == STATE_EXCLUDED

    @property
    def error(self) -> bool:
        return self.state == STATE_ERROR


ALLOWED = GateDecision(STATE_ALLOWED)
EXCLUDED = GateDecision(STATE_EXCLUDED)


def metadata_error(reason: str) -> GateDecision:
    if reason not in REASONS:
        reason = REASON_UNAVAILABLE
    return GateDecision(STATE_ERROR, reason)


def gate_active(exclude: Iterable[str] | None) -> bool:
    """La etapa de metadatos solo corre si hay exclusiones efectivas."""
    return bool(clean_exclude(exclude))


def decide(
    exclude: Iterable[str] | None,
    *,
    sender_raw: str,
    sender: str,
    subject: str,
    labels: Iterable[str] = (),
) -> GateDecision:
    """Decide con los metadatos ya extraídos. Sin remitente no hay decisión segura."""
    if not str(sender_raw or "").strip() or not str(sender or "").strip():
        return metadata_error(REASON_INCOMPLETE)
    if skip_message(exclude, sender, subject or "(Sin asunto)", labels):
        return EXCLUDED
    return ALLOWED


def error_detail(external_message_id: str, decision: GateDecision, *, key: str = "message_id") -> dict[str, str]:
    """Detalle de error sin datos personales (solo identificador técnico y código)."""
    code = decision.reason or REASON_UNAVAILABLE
    return {key: external_message_id, "error": code, "code": code}


def log_gate_errors(provider: str, count: int) -> None:
    if count:
        logger.warning("exclusion_gate metadatos_insuficientes provider=%s count=%d", provider, count)


# ------------------------------------------------------------------------ Gmail API
def gmail_metadata(service: Any, message_id: str) -> Any:
    return (
        service.users()
        .messages()
        .get(
            userId="me",
            id=message_id,
            format="metadata",
            metadataHeaders=list(GMAIL_METADATA_HEADERS),
            fields=GMAIL_METADATA_FIELDS,
        )
        .execute()
    )


def gmail_fields(message_id: str, response: Any) -> tuple[str, str, list[str]] | GateDecision:
    """(From crudo, Subject, etiquetas) o el error de metadatos correspondiente."""
    if not isinstance(response, dict) or not response:
        return metadata_error(REASON_UNAVAILABLE)
    if str(response.get("id") or "") != str(message_id):
        return metadata_error(REASON_INCOMPLETE)
    payload = response.get("payload")
    headers = payload.get("headers") if isinstance(payload, dict) else None
    labels = response.get("labelIds", [])
    if not isinstance(headers, list) or not isinstance(labels, list):
        return metadata_error(REASON_INCOMPLETE)

    def header(name: str) -> str:
        for item in headers:
            if isinstance(item, dict) and str(item.get("name") or "").lower() == name.lower():
                return str(item.get("value") or "")
        return ""

    return header("From"), header("Subject"), [str(label) for label in labels if label]


# ------------------------------------------------------------------------------ IMAP
def _header_block_closed(block: bytes) -> bool:
    """Bloque HEADER.FIELDS completo: termina en línea vacía (RFC 3501 §6.4.5)."""
    return block in (b"\r\n", b"\n") or block.endswith(b"\r\n\r\n") or block.endswith(b"\n\n")


def imap_header_batch(client: Any, uids: list[str], spec: str) -> dict[str, bytes | GateDecision]:
    """Un UID FETCH de solo cabeceras (PEEK) para varios UIDs.

    Cada UID pedido recibe su bloque de cabeceras o un error de metadatos. Una
    respuesta que no se puede atribuir con certeza a su UID nunca autoriza:
    UID ausente, UID ajeno al lote, UID repetido o bloque sin cerrar.
    """
    requested = [str(uid) for uid in uids if str(uid)]
    if not requested:
        return {}
    try:
        status, fetched = client.uid("FETCH", ",".join(requested), spec)
    except Exception:
        return {uid: metadata_error(REASON_REQUEST_FAILED) for uid in requested}
    if status != "OK":
        return {uid: metadata_error(REASON_UNAVAILABLE) for uid in requested}

    wanted = set(requested)
    found: dict[str, bytes] = {}
    conflicts: set[str] = set()
    orphan: bytes | None = None

    def assign(uid: str, block: Any) -> None:
        if uid not in wanted:
            return  # UID ajeno al lote: se ignora, el pedido queda sin metadatos
        if uid in found or uid in conflicts:
            conflicts.add(uid)
            found.pop(uid, None)
            return
        found[uid] = block if isinstance(block, bytes) else b""

    for part in fetched or []:
        if isinstance(part, tuple) and len(part) >= 2:
            meta = part[0] if isinstance(part[0], bytes) else str(part[0]).encode()
            match = _UID_RE.search(meta)
            if match:
                assign(match.group(1).decode(), part[1])
                orphan = None
            else:
                orphan = part[1] if isinstance(part[1], bytes) else b""
        elif isinstance(part, bytes) and orphan is not None:
            # Algunos servidores mandan el UID después del literal.
            match = _UID_RE.search(part)
            if match:
                assign(match.group(1).decode(), orphan)
            orphan = None

    out: dict[str, bytes | GateDecision] = {}
    for uid in requested:
        if uid in conflicts:
            out[uid] = metadata_error(REASON_INCOMPLETE)
        elif uid not in found:
            out[uid] = metadata_error(REASON_UNAVAILABLE)
        elif not _header_block_closed(found[uid]):
            out[uid] = metadata_error(REASON_INCOMPLETE)
        else:
            out[uid] = found[uid]
    return out


# --------------------------------------------------------------------- Microsoft Graph
def graph_fields(message_id: str, response: Any) -> tuple[dict[str, Any], str] | GateDecision:
    """(objeto from, Subject) o el error de metadatos correspondiente."""
    if not isinstance(response, dict) or not response:
        return metadata_error(REASON_UNAVAILABLE)
    if str(response.get("id") or "") != str(message_id):
        return metadata_error(REASON_INCOMPLETE)
    sender = response.get("from")
    address = ((sender or {}).get("emailAddress") or {}).get("address") if isinstance(sender, dict) else None
    if not str(address or "").strip():
        return metadata_error(REASON_INCOMPLETE)
    return sender, str(response.get("subject") or "")


def gmail_decision(service: Any, message_id: str, exclude: Iterable[str] | None, format_sender: Any) -> GateDecision:
    """Metadatos de Gmail (format=metadata) y decisión; nunca pide el cuerpo."""
    try:
        response = gmail_metadata(service, message_id)
    except Exception:
        return metadata_error(REASON_REQUEST_FAILED)
    fields = gmail_fields(message_id, response)
    if isinstance(fields, GateDecision):
        return fields
    sender_raw, subject, labels = fields
    return decide(
        exclude,
        sender_raw=sender_raw,
        sender=format_sender(sender_raw),
        subject=subject or "(Sin asunto)",
        labels=labels,
    )


def policy_unavailable_detail() -> dict[str, str]:
    return {
        "status": "error",
        "code": "exclusion_policy_unavailable",
        "message": "No fue posible leer tus exclusiones; no se descargó ningún correo.",
    }
