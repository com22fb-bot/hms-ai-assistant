"""Adjuntos: solo metadatos en la importación, bytes únicamente bajo demanda.

Regla única de adjunto para los 5 caminos (Gmail API, Gmail IMAP, Yahoo IMAP,
iCloud IMAP y Microsoft Graph):

* Es adjunto la parte hoja con ``Content-Disposition: attachment`` o con nombre
  de archivo y sin ``inline``; también un mensaje encapsulado (message/rfc822).
* Las partes ``inline`` (imágenes del cuerpo) no son adjuntos: la tabla
  ``attachments`` no tiene columna para marcarlas, así que no se guardan.
* ``has_attachments`` = existe al menos un adjunto según esta regla
  (Graph: ``isInline`` falso, igual que su ``hasAttachments``).

La tabla ``attachments`` (migración 20260728_001_sprint1_core) solo tiene
``message_id, filename, mime_type, size, storage_path``. Se guardan nombre
saneado, tipo y tamaño; ``storage_path`` queda vacío (nunca se guardan bytes).
Faltan columnas para la marca inline y la referencia de la parte en el
proveedor; la descarga bajo demanda vuelve a localizar la parte por nombre,
tipo y orden.
"""
from __future__ import annotations

import logging
import os
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Iterable
from urllib.parse import quote

logger = logging.getLogger(__name__)

MAX_DOWNLOAD_BYTES = 25 * 1024 * 1024
PLUS_MAX_DOWNLOAD_BYTES = 50 * 1024 * 1024
_PLUS_PLANS = frozenset({"plus", "pro", "premium", "team", "enterprise"})


def plus_tier_attachments_enabled() -> bool:
    """Bandera reversible para habilitar mayor límite de adjuntos en plan Plus (26. 9.8/9.9)."""
    raw = os.getenv("ATTACHMENTS_PLUS_TIER_ENABLED", "true").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def normalize_plan_tier(plan_tier: Any) -> str:
    value = str(plan_tier or "").strip().lower()
    return "plus" if value in _PLUS_PLANS else "standard"


def resolve_attachment_limit(
    plan_tier: Any = None,
    *,
    plus_enabled: bool | None = None,
) -> tuple[int, str]:
    """Devuelve (max_bytes, tier_efectivo) respetando la bandera reversible de capa Plus."""
    enabled = plus_tier_attachments_enabled() if plus_enabled is None else bool(plus_enabled)
    tier = normalize_plan_tier(plan_tier)
    if enabled and tier == "plus":
        return PLUS_MAX_DOWNLOAD_BYTES, "plus"
    return MAX_DOWNLOAD_BYTES, "standard"


def attachment_availability(
    filename: Any,
    mime_type: Any,
    size: Any,
    *,
    plan_tier: Any = None,
    plus_enabled: bool | None = None,
) -> dict[str, Any]:
    """Calcula disponibilidad y metadatos de un adjunto sin descargar bytes."""
    enabled = plus_tier_attachments_enabled() if plus_enabled is None else bool(plus_enabled)
    max_bytes, effective_tier = resolve_attachment_limit(plan_tier, plus_enabled=enabled)
    blocked = is_blocked(filename, mime_type)
    size_int = size if isinstance(size, int) and size >= 0 else None
    too_large = size_int is not None and size_int > max_bytes
    requires_plus = (
        enabled
        and effective_tier == "standard"
        and not blocked
        and size_int is not None
        and MAX_DOWNLOAD_BYTES < size_int <= PLUS_MAX_DOWNLOAD_BYTES
    )
    return {
        "blocked": blocked,
        "too_large": too_large,
        "requires_plus": requires_plus,
        "downloadable": not blocked and not too_large,
        "max_download_bytes": max_bytes,
        "plan_tier": effective_tier,
    }


def summarize_attachments(
    items: list[dict[str, Any]],
    *,
    plan_tier: str = "standard",
    max_download_bytes: int = MAX_DOWNLOAD_BYTES,
) -> dict[str, Any]:
    """Resumen compacto de metadatos de adjuntos sin descargar contenido."""
    total_size = sum(
        int(item["size"])
        for item in items
        if isinstance(item.get("size"), int) and item["size"] >= 0
    )
    return {
        "count": len(items),
        "total_size_bytes": total_size,
        "downloadable_count": sum(1 for item in items if item.get("downloadable")),
        "blocked_count": sum(1 for item in items if item.get("blocked")),
        "requires_plus_count": sum(1 for item in items if item.get("requires_plus")),
        "plan_tier": plan_tier,
        "max_download_bytes": max_download_bytes,
    }
MAX_FILENAME_LENGTH = 150
DEFAULT_FILENAME = "adjunto"

BLOCKED_EXTENSIONS = frozenset({
    "exe", "msi", "msp", "msix", "appx", "appxbundle", "bat", "cmd", "com", "scr", "pif", "cpl",
    "vbs", "vbe", "js", "jse", "wsf", "wsh", "ws", "ps1", "psm1", "psd1", "hta", "lnk", "reg",
    "inf", "scf", "url", "jar", "apk", "app", "dmg", "pkg", "deb", "rpm", "sh", "bash", "bin",
    "dll", "sys", "drv", "gadget", "iso", "img", "vhd", "vhdx", "msc", "application", "xll",
})
BLOCKED_MIME_TYPES = frozenset({
    "application/x-msdownload", "application/x-msdos-program", "application/x-dosexec",
    "application/x-executable", "application/vnd.microsoft.portable-executable",
    "application/x-ms-installer", "application/x-msi", "application/x-sh", "application/x-shellscript",
    "application/x-bat", "application/hta", "application/java-archive", "application/x-java-archive",
    "application/vnd.android.package-archive", "application/x-apple-diskimage",
    "application/javascript", "text/javascript", "application/x-javascript", "application/x-iso9660-image",
})
# Tipos que un navegador podría interpretar: se sirven como binario genérico.
_RENDERABLE = ("text/", "image/svg", "application/xhtml", "application/xml", "multipart/")
_MIME_RE = re.compile(r"^[a-z0-9][a-z0-9.+-]*/[a-z0-9][a-z0-9.+-]*$")


@dataclass(frozen=True)
class AttachmentMeta:
    filename: str
    mime_type: str
    size: int | None
    inline: bool = False
    part_ref: str = ""  # sección IMAP, attachmentId de Gmail o id de Graph (no se guarda)
    data: str = field(default="", repr=False, compare=False)  # Gmail: bytes en línea (base64url), solo en memoria


BODY_TYPES = ("text/plain", "text/html")


def is_attachment(
    *, disposition: str, filename: str, mime_type: str, body_slot_free: bool = False
) -> tuple[bool, bool]:
    """(es_adjunto, es_inline) con la regla única.

    Un text/plain o text/html con nombre pero sin disposición es cuerpo si aún no
    hay cuerpo de ese tipo (``body_slot_free``); si ya lo hay, es adjunto.
    """
    disposition = (disposition or "").strip().lower()
    mime_type = (mime_type or "").lower()
    if mime_type == "message/rfc822":
        return True, False
    if disposition.startswith("attachment"):
        return True, False
    if disposition.startswith("inline"):
        return False, True
    if mime_type in BODY_TYPES and body_slot_free:
        return False, False
    return bool((filename or "").strip()), False


def unique_names(metas: list["AttachmentMeta"]) -> list[str]:
    """Nombre saneado y único por mensaje (orden del proveedor): «a.pdf», «a (2).pdf».

    Se usa al guardar y al descargar, así el nombre identifica la parte sin
    depender del orden de inserción ni de columnas que la tabla no tiene.
    """
    bases = [sanitize_filename(meta.filename) for meta in metas]
    used = {base.lower() for base in bases}  # nunca reutilizar un nombre de otra parte
    seen: set[str] = set()
    out: list[str] = []
    for base in bases:
        if base.lower() not in seen:
            seen.add(base.lower())
            out.append(base)
            continue
        stem, dot, ext = base.rpartition(".")
        number = 2
        while True:
            candidate = f"{stem} ({number}).{ext}" if dot and stem else f"{base} ({number})"
            if candidate.lower() not in used:
                break
            number += 1
        used.add(candidate.lower())
        seen.add(candidate.lower())
        out.append(candidate)
    return out


def has_attachments(metas: Iterable[AttachmentMeta]) -> bool:
    return any(not meta.inline for meta in metas)


def sanitize_filename(name: Any) -> str:
    """Nombre seguro para mostrar y para Content-Disposition (sin rutas ni control)."""
    text = unicodedata.normalize("NFC", str(name or ""))
    text = re.split(r"[\\/]", text)[-1]
    text = "".join(ch for ch in text if unicodedata.category(ch)[0] != "C")
    text = re.sub(r'["<>:|?*;]', "_", text)
    text = re.sub(r"\s+", " ", text).strip().lstrip(".").strip()
    if len(text) > MAX_FILENAME_LENGTH:
        stem, dot, ext = text.rpartition(".")
        if dot and 0 < len(ext) <= 10:
            text = stem[: MAX_FILENAME_LENGTH - len(ext) - 1].rstrip() + "." + ext
        else:
            text = text[:MAX_FILENAME_LENGTH].rstrip()
    return text or DEFAULT_FILENAME


def normalize_mime(value: Any) -> str:
    text = str(value or "").split(";", 1)[0].strip().lower()
    return text if _MIME_RE.match(text) else "application/octet-stream"


def is_blocked(filename: Any, mime_type: Any) -> bool:
    """Ejecutables y scripts: por extensión (también la doble, «factura.pdf.exe») o por tipo."""
    name = str(filename or "").strip().lower().rstrip(". ")
    extension = name.rsplit(".", 1)[-1] if "." in name else ""
    return extension in BLOCKED_EXTENSIONS or normalize_mime(mime_type) in BLOCKED_MIME_TYPES


def served_mime(mime_type: Any) -> str:
    mime = normalize_mime(mime_type)
    return "application/octet-stream" if mime.startswith(_RENDERABLE) else mime


def content_disposition(filename: Any) -> str:
    safe = sanitize_filename(filename)
    ascii_name = safe.encode("ascii", "ignore").decode() or DEFAULT_FILENAME
    ascii_name = ascii_name.replace("\\", "_").replace('"', "_")
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(safe, safe='')}"


def attachment_rows(message_id: str, metas: Iterable[AttachmentMeta]) -> list[dict[str, Any]]:
    real = [meta for meta in metas if not meta.inline]
    return [
        {
            "message_id": message_id,
            "filename": name,
            "mime_type": normalize_mime(meta.mime_type),
            "size": int(meta.size) if isinstance(meta.size, int) and meta.size >= 0 else None,
            "storage_path": None,
        }
        for meta, name in zip(real, unique_names(real))
    ]


def persist_attachment_metadata(client: Any, message_id: str, metas: Iterable[AttachmentMeta]) -> int:
    """Inserta solo metadatos. Un fallo no revierte el mensaje: se registra sin datos personales."""
    rows = attachment_rows(message_id, metas)
    if not rows:
        return 0
    try:
        client.table("attachments").insert(rows).execute()
        return len(rows)
    except Exception:
        pass  # lote rechazado: se intenta fila por fila
    saved = 0
    for row in rows:
        try:
            client.table("attachments").insert(row).execute()
            saved += 1
        except Exception as error:
            logger.warning("attachment_meta insert_failed error=%s", type(error).__name__)
    return saved


def persist_attachment_metadata_batch(
    client: Any,
    message_metas: Iterable[tuple[str, Iterable[AttachmentMeta]]],
) -> int:
    """Paquete G: inserta metadatos de adjuntos de toda una página en 1 solo roundtrip."""
    all_rows: list[dict[str, Any]] = []
    for message_id, metas in message_metas:
        if not metas:
            continue
        all_rows.extend(attachment_rows(message_id, metas))
    if not all_rows:
        return 0
    try:
        client.table("attachments").insert(all_rows).execute()
        return len(all_rows)
    except Exception:
        pass  # lote rechazado: respaldo fila por fila
    saved = 0
    for row in all_rows:
        try:
            client.table("attachments").insert(row).execute()
            saved += 1
        except Exception as error:
            logger.warning("attachment_meta batch_row_failed error=%s", type(error).__name__)
    return saved


# ------------------------------------------------------------------------ Gmail API
def gmail_attachment_metas(payload: Any) -> list[AttachmentMeta]:
    """Metadatos de adjuntos desde el payload de format=full (sin attachments.get)."""
    metas: list[AttachmentMeta] = []
    filled: set[str] = set()

    def header(part: dict[str, Any], name: str) -> str:
        for item in part.get("headers") or []:
            if isinstance(item, dict) and str(item.get("name") or "").lower() == name:
                return str(item.get("value") or "")
        return ""

    def walk(part: Any) -> None:
        if not isinstance(part, dict):
            return
        children = [child for child in (part.get("parts") or []) if isinstance(child, dict)]
        mime = str(part.get("mimeType") or "").lower()
        if children and mime.startswith("multipart/"):
            for child in children:
                walk(child)
            return
        filename = str(part.get("filename") or "").strip()
        attachment, inline = is_attachment(
            disposition=header(part, "content-disposition"), filename=filename, mime_type=mime,
            # Solo es cuerpo si sus bytes vienen en la respuesta; con attachmentId es adjunto.
            body_slot_free=mime not in filled and not (part.get("body") or {}).get("attachmentId"),
        )
        if not attachment and not inline and mime in BODY_TYPES:
            filled.add(mime)
        if attachment or (inline and filename):
            body = part.get("body") or {}
            size = body.get("size")
            metas.append(AttachmentMeta(
                filename=filename or ("mensaje.eml" if mime == "message/rfc822" else DEFAULT_FILENAME),
                mime_type=mime,
                size=int(size) if isinstance(size, int) else None,
                inline=inline,
                part_ref=str(body.get("attachmentId") or ""),
                data="" if body.get("attachmentId") else str(body.get("data") or ""),
            ))
            if attachment:
                return  # un mensaje adjunto es un solo adjunto: no se recorre por dentro
        for child in children:
            walk(child)

    walk(payload)
    return metas


# --------------------------------------------------------------------- Microsoft Graph
GRAPH_ATTACHMENT_SELECT = "id,name,contentType,size,isInline"


def graph_attachment_metas(response: Any) -> list[AttachmentMeta]:
    items = response.get("value") if isinstance(response, dict) else None
    metas: list[AttachmentMeta] = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        size = item.get("size")
        metas.append(AttachmentMeta(
            filename=str(item.get("name") or DEFAULT_FILENAME),
            mime_type=str(item.get("contentType") or ""),
            size=int(size) if isinstance(size, int) else None,
            inline=bool(item.get("isInline")),
            part_ref=str(item.get("id") or ""),
        ))
    return metas


def pick_attachment(candidates: list[AttachmentMeta], row: dict[str, Any], _siblings: Any = None) -> AttachmentMeta | None:
    """Localiza la parte del proveedor que corresponde a la fila guardada.

    Se recalculan los nombres únicos con el mismo orden del proveedor que se
    usó al importar; coincide nombre único y tipo. Sin coincidencia exacta: None.
    """
    real = [c for c in candidates if not c.inline]
    matches = [
        meta for meta, name in zip(real, unique_names(real))
        if name == row.get("filename") and normalize_mime(meta.mime_type) == row.get("mime_type")
    ]
    return matches[0] if len(matches) == 1 else None
