"""IMAP sin bytes de adjuntos: BODYSTRUCTURE + solo las partes text/plain y text/html.

Sustituye a ``BODY.PEEK[]`` (mensaje completo, con adjuntos) en la importación.
Todo es de solo lectura: ``BODY.PEEK`` no marca leído y no hay STORE/EXPUNGE.
"""
from __future__ import annotations
import logging

import base64
import binascii
import email
import email.message
import quopri
import re
from dataclasses import dataclass, field
from email.header import decode_header, make_header
from typing import Any
from urllib.parse import unquote, unquote_to_bytes

from app.services.attachment_meta import DEFAULT_FILENAME, AttachmentMeta, is_attachment

logger = logging.getLogger(__name__)

STRUCTURE_SPEC = "(UID FLAGS BODYSTRUCTURE BODY.PEEK[HEADER])"
ATTACHMENT_STRUCTURE_SPEC = "(UID BODYSTRUCTURE)"
# Una parte «de texto» enorme no se descarga: podría ser un adjunto disfrazado.
TEXT_PART_MAX_BYTES = 2 * 1024 * 1024


class ImapStructureError(RuntimeError):
    """Respuesta IMAP que no se puede interpretar con certeza."""


class _Literal(bytes):
    pass


@dataclass
class Leaf:
    section: str
    mime_type: str
    params: dict[str, str]
    encoding: str
    size: int | None
    disposition: str = ""
    disposition_params: dict[str, str] = field(default_factory=dict)

    @property
    def filename(self) -> str:
        for source in (self.disposition_params, self.params):
            for key in ("filename", "name"):
                if source.get(key):
                    return source[key]
        return ""


@dataclass
class ImapMessage:
    headers: email.message.Message
    flags: str
    body_text: str
    body_html: str
    attachments: list[AttachmentMeta]


# ------------------------------------------------------------------- tokenizador
_LITERAL_TAIL = re.compile(rb"\{(\d+)\}\s*$")


def _tokens(fetched: list[Any]) -> list[Any]:
    out: list[Any] = []
    for part in fetched or []:
        if isinstance(part, tuple) and len(part) >= 2:
            meta = part[0] if isinstance(part[0], bytes) else str(part[0]).encode()
            out.extend(_lex(_LITERAL_TAIL.sub(b"", meta)))
            out.append(_Literal(part[1] if isinstance(part[1], bytes) else b""))
        elif isinstance(part, (bytes, bytearray)):
            out.extend(_lex(bytes(part)))
    return out


def _lex(data: bytes) -> list[Any]:
    tokens: list[Any] = []
    i, n = 0, len(data)
    while i < n:
        ch = data[i:i + 1]
        if ch in b" \t\r\n":
            i += 1
        elif ch in b"()":
            tokens.append(ch.decode())
            i += 1
        elif ch == b'"':
            i += 1
            buf = bytearray()
            while i < n and data[i:i + 1] != b'"':
                if data[i:i + 1] == b"\\" and i + 1 < n:
                    i += 1
                buf += data[i:i + 1]
                i += 1
            i += 1
            tokens.append(bytes(buf).decode("utf-8", errors="replace"))
        else:
            start, depth = i, 0
            while i < n:
                c = data[i:i + 1]
                if c == b"[":
                    depth += 1
                elif c == b"]":
                    depth -= 1
                elif depth == 0 and c in b' ()"\t\r\n':
                    break
                i += 1
            atom = data[start:i].decode("utf-8", errors="replace")
            tokens.append(None if atom.upper() == "NIL" else ("ATOM", atom))
    return tokens


def _parse(tokens: list[Any], pos: int) -> tuple[Any, int]:
    token = tokens[pos]
    if token == "(":
        items, pos = [], pos + 1
        while pos < len(tokens) and tokens[pos] != ")":
            item, pos = _parse(tokens, pos)
            items.append(item)
        if pos >= len(tokens):
            raise ImapStructureError("lista sin cerrar")
        return items, pos + 1
    if token == ")":
        raise ImapStructureError("cierre inesperado")
    if isinstance(token, tuple):
        return token[1], pos + 1
    return token, pos + 1


def parse_fetch_responses(fetched: list[Any]) -> list[dict[str, Any]]:
    """Cada respuesta ``* n FETCH (...)`` como dict CLAVE -> valor."""
    tokens = _tokens(fetched)
    responses, pos = [], 0
    while pos < len(tokens):
        if isinstance(tokens[pos], tuple) and pos + 1 < len(tokens) and tokens[pos + 1] == "(":
            items, pos = _parse(tokens, pos + 1)
            data: dict[str, Any] = {}
            for index in range(0, len(items) - 1, 2):
                key = items[index]
                if isinstance(key, str):
                    data[key.upper().replace("BODY.PEEK[", "BODY[")] = items[index + 1]
            responses.append(data)
        else:
            pos += 1
    return responses


# --------------------------------------------------------------- BODYSTRUCTURE
def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def _decode_param(key: str, value: str) -> tuple[str, str]:
    key = key.lower()
    if key.endswith("*"):  # RFC 2231: charset'idioma'valor-con-%XX
        key = key.rstrip("*").split("*", 1)[0]
        charset, _, rest = value.partition("'")
        _lang, _, encoded = rest.partition("'")
        try:
            return key, unquote(encoded or value, encoding=charset or "utf-8", errors="replace")
        except LookupError:
            return key, unquote(encoded or value)
    try:
        return key, str(make_header(decode_header(value)))
    except Exception:
        return key, value


_CONTINUATION = re.compile(r"^([^*]+)\*(\d+)(\*?)$")


def _params(value: Any) -> dict[str, str]:
    """Parámetros MIME, con continuaciones RFC 2231 (``filename*0*``, ``filename*1``…) unidas."""
    out: dict[str, str] = {}
    pieces: dict[str, list[tuple[int, str, bool]]] = {}
    if isinstance(value, list):
        for index in range(0, len(value) - 1, 2):
            raw_key, raw_val = _text(value[index]), _text(value[index + 1])
            match = _CONTINUATION.match(raw_key)
            if match:
                pieces.setdefault(match.group(1).lower(), []).append(
                    (int(match.group(2)), raw_val, bool(match.group(3))))
                continue
            key, val = _decode_param(raw_key, raw_val)
            out.setdefault(key, val)
    for key, parts in pieces.items():
        parts.sort()
        charset = "utf-8"
        encoded = bytearray()
        for number, val, starred in parts:
            if starred and number == 0 and val.count("'") >= 2:
                charset, _lang, val = val.split("'", 2)
                charset = charset or "utf-8"
            encoded += unquote_to_bytes(val) if starred else val.encode("utf-8", errors="replace")
        try:
            joined = bytes(encoded).decode(charset, errors="replace")
        except LookupError:
            joined = bytes(encoded).decode("utf-8", errors="replace")
        out[key] = joined  # la forma continuada manda sobre una simple repetida
    return out


def _disposition(value: Any) -> tuple[str, dict[str, str]]:
    if isinstance(value, list) and value:
        return _text(value[0]).lower(), _params(value[1] if len(value) > 1 else None)
    return "", {}


def leaves(structure: Any, section: str = "") -> list[Leaf]:
    if not isinstance(structure, list) or not structure:
        raise ImapStructureError("BODYSTRUCTURE vacío")
    if isinstance(structure[0], list):
        out: list[Leaf] = []
        index = 0
        for child in structure:
            if not isinstance(child, list):
                break
            index += 1
            out.extend(leaves(child, f"{section}.{index}" if section else str(index)))
        return out
    if len(structure) < 7:
        raise ImapStructureError("parte incompleta")
    mime = f"{_text(structure[0])}/{_text(structure[1])}".lower()
    size = _text(structure[6])
    if mime == "message/rfc822":
        ext = 11
    elif mime.startswith("text/"):
        ext = 9
    else:
        ext = 8
    disposition, dparams = _disposition(structure[ext] if len(structure) > ext else None)
    return [Leaf(
        section=section or "1",
        mime_type=mime,
        params=_params(structure[2]),
        encoding=_text(structure[5]).upper(),
        size=int(size) if size.isdigit() else None,
        disposition=disposition,
        disposition_params=dparams,
    )]


def plan(structure: Any) -> tuple[Leaf | None, Leaf | None, list[AttachmentMeta]]:
    """(parte text/plain, parte text/html, metadatos de adjuntos) sin pedir bytes."""
    plain = html = None
    metas: list[AttachmentMeta] = []
    parts = leaves(structure)
    single = len(parts) == 1 and not (isinstance(structure, list) and structure and isinstance(structure[0], list))
    for leaf in parts:
        slot_free = (
            (leaf.mime_type == "text/plain" and plain is None) or (leaf.mime_type == "text/html" and html is None)
        ) and (leaf.size is None or leaf.size <= TEXT_PART_MAX_BYTES)  # un texto que no se leerá queda como adjunto
        attachment, inline = is_attachment(
            disposition=leaf.disposition, filename=leaf.filename, mime_type=leaf.mime_type,
            body_slot_free=slot_free,
        )
        if attachment or (inline and leaf.filename):
            size = leaf.size
            if size is not None and leaf.encoding == "BASE64":
                size = size * 57 // 78  # aproximado: base64 en líneas de 76 + CRLF
            metas.append(AttachmentMeta(
                filename=leaf.filename or ("mensaje.eml" if leaf.mime_type == "message/rfc822" else DEFAULT_FILENAME),
                mime_type=leaf.mime_type, size=size, inline=inline, part_ref=leaf.section,
            ))
            if attachment:
                continue
        if single and leaf.mime_type.startswith("text/") and leaf.mime_type != "text/html":
            plain = leaf  # mensaje de una sola parte de texto: igual que antes
        elif leaf.mime_type == "text/plain" and plain is None:
            plain = leaf
        elif leaf.mime_type == "text/html" and html is None:
            html = leaf
    return plain, html, metas


def decode_part(data: bytes, encoding: str) -> bytes:
    encoding = (encoding or "").upper()
    if encoding == "BASE64":
        try:
            return base64.b64decode(re.sub(rb"[^A-Za-z0-9+/=]", b"", data) + b"===")
        except (binascii.Error, ValueError):
            return b""
    if encoding == "QUOTED-PRINTABLE":
        return quopri.decodestring(data)
    return data


def _decode_text(leaf: Leaf | None, data: bytes | None) -> str:
    if leaf is None or data is None:
        return ""
    raw = decode_part(data, leaf.encoding)
    charset = leaf.params.get("charset") or "utf-8"
    try:
        return raw.decode(charset, errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


# --------------------------------------------------------------------- lecturas
def _uid_of(response: dict[str, Any]) -> str:
    return _text(response.get("UID"))


class ImapFetchRefused(ImapStructureError):
    """El servidor respondió distinto de OK al UID FETCH (p. ej. NO [LIMIT])."""

    def __init__(self, status: str, detail: str) -> None:
        super().__init__(f"fetch {status} {detail}".strip())
        self.status = status
        self.detail = detail


def _fetch_status_detail(fetched: Any) -> str:
    parts: list[str] = []
    for item in fetched or []:
        if isinstance(item, tuple):
            item = item[0]
        if isinstance(item, (bytes, bytearray)):
            parts.append(bytes(item).decode("utf-8", errors="replace"))
        elif item is not None:
            parts.append(str(item))
    return " ".join(parts)[:160]


def fetch_structures(client: Any, uids: list[str], spec: str = STRUCTURE_SPEC) -> dict[str, dict[str, Any]]:
    status, fetched = client.uid("FETCH", ",".join(uids), spec)
    if status != "OK":
        # Antes se devolvía {} y el mensaje parecía "no devuelto": se perdía el
        # motivo real (freno [LIMIT], carpeta no seleccionada, etc.).
        raise ImapFetchRefused(str(status), _fetch_status_detail(fetched))
    if not fetched:
        return {}
    wanted, out, seen = set(uids), {}, set()
    for response in parse_fetch_responses(fetched):
        uid = _uid_of(response)
        if uid not in wanted:
            continue
        if uid in seen:
            out.pop(uid, None)  # UID repetido: no se puede atribuir con certeza
            continue
        seen.add(uid)
        out[uid] = response
    return out


def fetch_sections(client: Any, uid: str, sections: list[str]) -> dict[str, bytes]:
    if not sections:
        return {}
    spec = "(UID " + " ".join(f"BODY.PEEK[{section}]" for section in sections) + ")"
    status, fetched = client.uid("FETCH", uid, spec)
    if status != "OK" or not fetched:
        raise ImapStructureError("partes no devueltas")
    out: dict[str, bytes] = {}
    for response in parse_fetch_responses(fetched):
        if _uid_of(response) != uid:
            continue
        for section in sections:
            value = response.get(f"BODY[{section}]")
            if isinstance(value, bytes):
                out[section] = bytes(value)
    if set(out) != set(sections):
        missing = [section for section in sections if section not in out]
        keys = sorted({key for response in parse_fetch_responses(fetched) for key in response})
        logger.warning(
            "imap sections missing uid=%s requested=%s got_keys=%s status=%s",
            uid, ",".join(sections), ",".join(keys)[:120], status,
        )
        recovered = _sections_from_full_body(client, uid, missing)
        out.update(recovered)
    if set(out) != set(sections):
        raise ImapStructureError("faltan partes de texto")
    return out


FULL_BODY_FALLBACK_BYTES = 2 * 1024 * 1024


def _sections_from_full_body(client: Any, uid: str, sections: list[str]) -> dict[str, bytes]:
    """Respaldo de solo lectura cuando BODY.PEEK[parte] no trae la parte pedida.

    Pide BODY.PEEK[]<0.N> (parcial, acotado, sin marcar leído) y separa las
    partes MIME con el parser de correo. Los adjuntos no se guardan.
    """
    try:
        status, fetched = client.uid("FETCH", uid, f"(UID BODY.PEEK[]<0.{FULL_BODY_FALLBACK_BYTES}>)")
    except Exception as error:
        from app.services.yahoo_imap import is_imap_connection_error

        if is_imap_connection_error(error):
            raise
        return {}
    if status != "OK" or not fetched:
        logger.warning("imap full body fallback refused uid=%s status=%s", uid, status)
        return {}
    raw: bytes | None = None
    for part in fetched:
        if isinstance(part, tuple) and len(part) >= 2 and isinstance(part[1], (bytes, bytearray)):
            raw = bytes(part[1])
            break
    if raw is None:
        logger.warning("imap full body fallback empty uid=%s", uid)
        return {}
    message = email.message_from_bytes(raw)
    leaves_raw: list[tuple[str, Any]] = []

    def walk(node: Any, section: str) -> None:
        if node.is_multipart():
            for index, child in enumerate(node.get_payload(), start=1):
                if hasattr(child, "get_content_type"):
                    walk(child, f"{section}.{index}" if section else str(index))
            return
        leaves_raw.append((section or "1", node))

    walk(message, "")
    out: dict[str, bytes] = {}
    for section, node in leaves_raw:
        if section not in sections:
            continue
        payload = node.get_payload(decode=False)
        if isinstance(payload, str):
            out[section] = payload.encode("utf-8", errors="replace")
        elif isinstance(payload, bytes):
            out[section] = payload
    if not out and len(sections) == 1 and not message.is_multipart():
        payload = message.get_payload(decode=False)
        if isinstance(payload, str):
            out[sections[0]] = payload.encode("utf-8", errors="replace")
    logger.warning(
        "imap full body fallback uid=%s bytes=%d requested=%s recovered=%s",
        uid, len(raw), ",".join(sections), ",".join(sorted(out)),
    )
    return out


def header_only_message(response: dict[str, Any]) -> ImapMessage:
    """Mensaje solo con encabezados: no pide las partes de texto (ruido filtrado por encabezados)."""
    header = response.get("BODY[HEADER]")
    if not isinstance(header, bytes):
        raise ImapStructureError("sin cabeceras")
    try:
        _plain, _html, metas = plan(response.get("BODYSTRUCTURE"))
    except ImapStructureError:
        metas = []
    flags = response.get("FLAGS")
    flags_text = " ".join(_text(flag) for flag in flags) if isinstance(flags, list) else ""
    return ImapMessage(
        headers=email.message_from_bytes(bytes(header)),
        flags=flags_text,
        body_text="",
        body_html="",
        attachments=metas,
    )


def build_message(
    client: Any, uid: str, response: dict[str, Any], skip_body: Any = None
) -> ImapMessage:
    header = response.get("BODY[HEADER]")
    if not isinstance(header, bytes):
        raise ImapStructureError("sin cabeceras")
    if skip_body is not None and skip_body(email.message_from_bytes(bytes(header))):
        return header_only_message(response)
    plain, html, metas = plan(response.get("BODYSTRUCTURE"))
    plain, html = (
        leaf if leaf is not None and (leaf.size is None or leaf.size <= TEXT_PART_MAX_BYTES) else None
        for leaf in (plain, html)
    )
    sections = [leaf.section for leaf in (plain, html) if leaf is not None]
    data = fetch_sections(client, uid, sections)
    flags = response.get("FLAGS")
    flags_text = " ".join(_text(flag) for flag in flags) if isinstance(flags, list) else ""
    return ImapMessage(
        headers=email.message_from_bytes(bytes(header)),
        flags=flags_text,
        body_text=_decode_text(plain, data.get(plain.section) if plain else None),
        body_html=_decode_text(html, data.get(html.section) if html else None),
        attachments=metas,
    )


def fetch_sections_batch(
    client: Any,
    uid_sections: dict[str, list[str]],
) -> dict[str, dict[str, bytes]]:
    """F2: descarga partes de texto por lote agrupando UIDs con las mismas secciones.

    Usa únicamente BODY.PEEK (solo lectura, sin descargar adjuntos) y reduce N
    roundtrips IMAP (uno por correo) a 1 roundtrip por firma de secciones.
    Los UIDs ausentes o ambiguos se omiten para que quien llama recupere uno a uno.
    """
    out: dict[str, dict[str, bytes]] = {}
    groups: dict[tuple[str, ...], list[str]] = {}
    for uid, sections in uid_sections.items():
        if not sections:
            out[uid] = {}
            continue
        groups.setdefault(tuple(sections), []).append(uid)

    for section_tuple, group_uids in groups.items():
        spec = "(UID " + " ".join(f"BODY.PEEK[{section}]" for section in section_tuple) + ")"
        try:
            status, fetched = client.uid("FETCH", ",".join(group_uids), spec)
        except Exception as error:
            from app.services.yahoo_imap import is_imap_connection_error

            if is_imap_connection_error(error):
                raise
            continue
        if status != "OK" or not fetched:
            continue
        wanted = set(group_uids)
        seen: set[str] = set()
        batch_out: dict[str, dict[str, bytes]] = {}
        for response in parse_fetch_responses(fetched):
            uid = _uid_of(response)
            if uid not in wanted:
                continue
            if uid in seen:
                batch_out.pop(uid, None)
                continue
            seen.add(uid)
            parts: dict[str, bytes] = {}
            for section in section_tuple:
                value = response.get(f"BODY[{section}]")
                if isinstance(value, bytes):
                    parts[section] = bytes(value)
            if len(parts) == len(section_tuple):
                batch_out[uid] = parts
        out.update(batch_out)
    return out


def build_messages_batch(
    client: Any,
    responses: dict[str, dict[str, Any]],
    skip_body: Any = None,
) -> dict[str, ImapMessage]:
    """F2: construye un lote de ImapMessage con fetch agrupado de secciones de texto."""
    planned: dict[str, tuple[bytes, str, Leaf | None, Leaf | None, list[AttachmentMeta]]] = {}
    uid_sections: dict[str, list[str]] = {}
    header_only: dict[str, ImapMessage] = {}
    for uid, response in responses.items():
        header = response.get("BODY[HEADER]")
        if not isinstance(header, bytes):
            continue
        if skip_body is not None and skip_body(email.message_from_bytes(bytes(header))):
            header_only[uid] = header_only_message(response)
            continue
        try:
            plain, html, metas = plan(response.get("BODYSTRUCTURE"))
        except ImapStructureError:
            continue
        plain, html = (
            leaf if leaf is not None and (leaf.size is None or leaf.size <= TEXT_PART_MAX_BYTES) else None
            for leaf in (plain, html)
        )
        sections = [leaf.section for leaf in (plain, html) if leaf is not None]
        flags = response.get("FLAGS")
        flags_text = " ".join(_text(flag) for flag in flags) if isinstance(flags, list) else ""
        planned[uid] = (bytes(header), flags_text, plain, html, metas)
        uid_sections[uid] = sections

    if not planned:
        return dict(header_only)

    fetched_parts = fetch_sections_batch(client, uid_sections)
    out: dict[str, ImapMessage] = dict(header_only)
    for uid, (header, flags_text, plain, html, metas) in planned.items():
        data = fetched_parts.get(uid)
        if data is None:
            continue
        out[uid] = ImapMessage(
            headers=email.message_from_bytes(header),
            flags=flags_text,
            body_text=_decode_text(plain, data.get(plain.section) if plain else None),
            body_html=_decode_text(html, data.get(html.section) if html else None),
            attachments=metas,
        )
    return out
