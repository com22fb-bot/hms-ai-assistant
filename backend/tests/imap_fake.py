"""Servidor IMAP falso (solo lectura) para pruebas: responde UID FETCH con
BODYSTRUCTURE, BODY.PEEK[HEADER], BODY.PEEK[HEADER.FIELDS (...)], BODY.PEEK[n.m]
y BODY.PEEK[] a partir de mensajes RFC 822 sintéticos, y registra cada ítem
pedido para que las pruebas comprueben qué bytes se solicitaron."""
from __future__ import annotations

import email
import email.message
import re
from typing import Any


def _q(value: Any) -> str:
    if value is None:
        return "NIL"
    return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _params(pairs: list[tuple[str, str]]) -> str:
    if not pairs:
        return "NIL"
    return "(" + " ".join(f"{_q(k.upper())} {_q(v)}" for k, v in pairs) + ")"


def _raw_payload(part: email.message.Message) -> bytes:
    payload = part.get_payload(decode=False)
    if isinstance(payload, list):
        return b""
    return str(payload).encode("utf-8", errors="surrogateescape")


def bodystructure(part: email.message.Message) -> str:
    if part.is_multipart() and part.get_content_type() != "message/rfc822":
        children = "".join(bodystructure(child) for child in part.get_payload())
        return f"({children} {_q(part.get_content_subtype().upper())} {_params([('boundary', part.get_boundary() or 'x')])} NIL NIL NIL)"
    maintype, subtype = part.get_content_maintype().upper(), part.get_content_subtype().upper()
    params = [(k, v) for k, v in part.get_params(header="content-type")[1:]] if part.get_params() else []
    enc = (part.get("Content-Transfer-Encoding") or "7BIT").upper()
    if maintype == "MESSAGE" and subtype == "RFC822":
        inner = part.get_payload()[0] if isinstance(part.get_payload(), list) else email.message_from_string("")
        raw = inner.as_bytes()
        size, body = len(raw), bodystructure(inner)
        core = f"{_q(maintype)} {_q(subtype)} {_params(params)} NIL NIL {_q(enc)} {size} NIL {body} {raw.count(b'\n')}"
    else:
        raw = _raw_payload(part)
        core = f"{_q(maintype)} {_q(subtype)} {_params(params)} NIL NIL {_q(enc)} {len(raw)}"
        if maintype == "TEXT":
            core += f" {raw.count(b'\n')}"
    disposition = part.get("Content-Disposition")
    if disposition:
        dtype = disposition.split(";", 1)[0].strip().upper()
        dparams = [(k, v) for k, v in part.get_params(header="content-disposition")[1:]]
        disp = f"({_q(dtype)} {_params(dparams)})"
    else:
        disp = "NIL"
    return f"({core} NIL {disp} NIL NIL)"


def _leaf_sections(part: email.message.Message, prefix: str = "") -> dict[str, email.message.Message]:
    if part.is_multipart() and part.get_content_type() != "message/rfc822":
        out: dict[str, email.message.Message] = {}
        for index, child in enumerate(part.get_payload(), start=1):
            section = f"{prefix}.{index}" if prefix else str(index)
            if child.is_multipart() and child.get_content_type() != "message/rfc822":
                out.update(_leaf_sections(child, section))
            else:
                out[section] = child
        return out
    return {prefix or "1": part}


def _header_block(raw: bytes) -> bytes:
    index = raw.find(b"\r\n\r\n")
    return raw[: index + 4] if index >= 0 else raw


_ITEM_RE = re.compile(r"BODY\.PEEK\[([^\]]*)\]|BODYSTRUCTURE|FLAGS|UID")


class FakeImapServer:
    def __init__(self, messages: dict[str, bytes], flags: dict[str, str] | None = None):
        self.messages = messages
        self.flags = flags or {}
        self.ops: list[tuple] = []

    # --- comandos permitidos -------------------------------------------------
    def select(self, mailbox, readonly=False):
        self.ops.append(("SELECT", mailbox, readonly))
        return "OK", [str(len(self.messages)).encode()]

    def logout(self):
        self.ops.append(("LOGOUT",))
        return "BYE", []

    def uid(self, command, uid_set, *items):
        spec = str(items[-1]) if items else ""
        self.ops.append(("UID", command, str(uid_set), spec))
        if command != "FETCH":
            return "OK", [b""]
        out: list[Any] = []
        for uid in str(uid_set).split(","):
            if uid not in self.messages:
                continue
            out.extend(self._fetch_one(uid, spec))
        return "OK", out

    def __getattr__(self, name):  # store, expunge, copy, move, append...
        def record(*args, **kwargs):
            self.ops.append((name.upper(), args, kwargs))
            return "OK", []
        return record

    # --- respuestas ----------------------------------------------------------
    def _fetch_one(self, uid: str, spec: str) -> list[Any]:
        raw = self.messages[uid]
        parsed = email.message_from_bytes(raw)
        pieces: list[Any] = []
        text = f"{uid} (UID {uid}"
        for match in _ITEM_RE.finditer(spec):
            item = match.group(0)
            if item == "UID":
                continue
            if item == "FLAGS":
                text += f" FLAGS ({self.flags.get(uid, '')})"
            elif item == "BODYSTRUCTURE":
                text += " BODYSTRUCTURE " + bodystructure(parsed)
            else:
                section = match.group(1)
                if section == "":
                    data = raw
                elif section == "HEADER":
                    data = _header_block(raw)
                elif section.startswith("HEADER.FIELDS"):
                    wanted = {f.lower() for f in re.findall(r"[A-Za-z-]+", section[len("HEADER.FIELDS"):])}
                    lines = [f"{k}: {v}\r\n" for k, v in parsed.items() if k.lower() in wanted]
                    data = ("".join(lines) + "\r\n").encode()
                else:
                    leaf = _leaf_sections(parsed).get(section)
                    if leaf is None:
                        continue
                    data = _raw_payload(leaf) if leaf.get_content_type() != "message/rfc822" else leaf.as_bytes()
                pieces.append(((text + f" BODY[{section}] {{{len(data)}}}").encode(), data))
                text = ""
        if pieces:
            pieces.append((text + ")").encode())
        else:
            pieces.append((text + ")").encode())
        return pieces

    # --- espías ----------------------------------------------------------------
    def fetched_items(self) -> list[tuple[str, str]]:
        """(uid_set, spec) de cada UID FETCH."""
        return [(op[2], op[3]) for op in self.ops if op[0] == "UID" and op[1] == "FETCH"]

    def requested_sections(self) -> list[tuple[str, str]]:
        out = []
        for uid_set, spec in self.fetched_items():
            for section in re.findall(r"BODY\.PEEK\[([^\]]*)\]", spec):
                for uid in uid_set.split(","):
                    out.append((uid, section))
        return out
