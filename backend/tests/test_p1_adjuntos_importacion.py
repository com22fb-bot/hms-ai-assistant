"""Pendiente 1 (2026-12-07), alcance añadido: la importación nunca pide bytes de adjuntos.

Espías sobre los 5 caminos: IMAP (Gmail IMAP, Yahoo, iCloud) no usa BODY.PEEK[]
sino BODYSTRUCTURE + partes de texto; Gmail API nunca llama attachments.get;
Graph solo lista metadatos ($select sin contentBytes). Se guardan nombre
saneado, tipo y tamaño en la tabla ``attachments`` (sin bytes, sin
storage_path). Regla única de adjunto: attachment, o con nombre y no inline.
Correos sintéticos, dominios *.test; sin red ni base real.
"""
from __future__ import annotations

import base64
import os
import re
from email.message import EmailMessage
from types import SimpleNamespace
from unittest import mock

import pytest

os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_SECRET_KEY", "test-secret-key-not-real")
os.environ.setdefault("OAUTH_ENCRYPTION_KEY", "test-oauth-encryption-key-32chars!!")

from app.services import gmail_full_sync, gmail_sync, microsoft_import, yahoo_import
from tests.fake_supabase import FakeSupabase
from tests.imap_fake import FakeImapServer

pytestmark = pytest.mark.unit

PDF = b"%PDF-1.4 contenido sintetico " * 40
PNG = b"\x89PNG sintetico " * 10
SENDER = "Ferreteria Ejemplo <ventas@ferreteria-ejemplo.test>"


@pytest.fixture(params=[True, False], ids=["brain_on", "brain_off"])
def brain(request, monkeypatch):
    monkeypatch.setenv("BRAIN_V1_ENABLED", "true" if request.param else "false")
    return request.param


def _crlf(raw: bytes) -> bytes:
    return re.sub(rb"\r?\n", b"\r\n", raw)


def mail_with_attachments(subject="Cotizacion con anexos", pdf_name="factura.pdf", inline=True, extra=None) -> bytes:
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = SENDER, "persona@correo.test", subject
    msg["Message-ID"] = "<adj-1@ferreteria-ejemplo.test>"
    msg.set_content("Hola, va la cotizacion.")
    msg.add_alternative("<p>Hola, va la <b>cotizacion</b>.</p>", subtype="html")
    if inline:
        html = msg.get_payload()[1]
        html.add_related(PNG, maintype="image", subtype="png", cid="<logo@x.test>", filename="logo.png",
                         disposition="inline")
    if pdf_name:
        msg.add_attachment(PDF, maintype="application", subtype="pdf", filename=pdf_name)
    for name, data, maintype, subtype, disposition in extra or []:
        msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=name)
        if disposition is None:
            part = msg.get_payload()[-1]
            del part["Content-Disposition"]
            part.set_param("name", name)  # nombre solo en Content-Type, sin disposición
    return _crlf(msg.as_bytes())


def inline_only_mail() -> bytes:
    return mail_with_attachments(subject="Solo logo", pdf_name=None, inline=True)


def plain_mail() -> bytes:
    return _crlf(b"From: " + SENDER.encode() + b"\r\nSubject: Sin anexos\r\nContent-Type: text/plain; charset=utf-8\r\n\r\nHola\r\n")


# ------------------------------------------------------------------------------ IMAP
IMAP_PROVIDERS = ["gmail_imap", "yahoo", "icloud"]


def _run_imap(server, db, provider, uids, exclude=None):
    refs = [yahoo_import.encode_yahoo_ref("INBOX", u) for u in uids]
    with mock.patch.object(yahoo_import, "OAuthStorage", lambda: SimpleNamespace(client=db)), \
            mock.patch.object(yahoo_import, "_prepare_imap_secret", lambda a, p, **_: (a, p)), \
            mock.patch.object(yahoo_import, "_open_mailbox_client", lambda *a, **k: server), \
            mock.patch.object(yahoo_import, "_get_or_create_thread", lambda **_: {"id": "t1"}):
        return yahoo_import.sync_yahoo_page(
            account={"id": "acc-i", "email": "persona@correo.test"}, app_password="x", refs=refs,
            offset=0, mailbox_provider=provider, exclude=exclude,
        )


def _attachment_sections(server) -> list[tuple[str, str]]:
    """Secciones pedidas cuyo contenido no es text/plain ni text/html sin disposición attachment."""
    import email as _email

    from tests.imap_fake import _leaf_sections

    out = []
    for uid, section in server.requested_sections():
        if section.startswith("HEADER"):
            continue
        leaf = _leaf_sections(_email.message_from_bytes(server.messages[uid])).get(section)
        is_text = leaf is not None and leaf.get_content_type() in {"text/plain", "text/html"} \
            and "attachment" not in str(leaf.get("Content-Disposition") or "").lower()
        if not is_text:
            out.append((uid, section))
    return out


@pytest.mark.parametrize("provider", IMAP_PROVIDERS)
@pytest.mark.parametrize("exclude", [None, ["social"]], ids=["sin_exclusiones", "con_exclusiones"])
def test_imap_permitido_no_pide_bytes_de_adjuntos(brain, provider, exclude):
    server = FakeImapServer({"5": mail_with_attachments(), "6": inline_only_mail(), "7": plain_mail()})
    db = FakeSupabase({})
    result = _run_imap(server, db, provider, ["5", "6", "7"], exclude)
    specs = [spec for _ids, spec in server.fetched_items()]
    assert not [s for s in specs if "BODY.PEEK[]" in s]          # nunca el mensaje completo
    assert _attachment_sections(server) == []                    # nunca la parte del PDF ni del logo
    assert all("PEEK" in s for s in specs)
    assert {op[0] for op in server.ops} <= {"SELECT", "UID", "LOGOUT"}
    assert result["inserted"] == 3 and result["errors"] == 0
    rows = {r["external_message_id"]: r for r in db.tables["communication_messages"]}
    with_pdf = rows[f"{provider}:INBOX:5"]
    assert with_pdf["has_attachments"] is True
    assert "cotizacion" in with_pdf["body_text"].lower()
    assert "<b>cotizacion</b>" in with_pdf["body_html"]
    assert rows[f"{provider}:INBOX:6"]["has_attachments"] is False   # inline no es adjunto
    assert rows[f"{provider}:INBOX:7"]["has_attachments"] is False
    attachments = db.tables.get("attachments") or []
    assert [(a["message_id"], a["filename"], a["mime_type"]) for a in attachments] == [
        (with_pdf["id"], "factura.pdf", "application/pdf")]
    assert abs(attachments[0]["size"] - len(PDF)) <= 8                # tamaño decodificado aproximado
    assert attachments[0]["storage_path"] is None


@pytest.mark.parametrize("provider", IMAP_PROVIDERS)
def test_imap_regla_unica_y_nombres_saneados(brain, provider):
    raw = mail_with_attachments(pdf_name="../../etc/passwd", inline=False,
                                extra=[("notas.txt", b"texto adjunto", "text", "plain", None)])
    server, db = FakeImapServer({"5": raw}), FakeSupabase({})
    _run_imap(server, db, provider, ["5"])
    names = [a["filename"] for a in db.tables.get("attachments") or []]
    assert names == ["passwd", "notas.txt"]                       # sin ruta; con nombre y sin inline = adjunto
    assert _attachment_sections(server) == []


@pytest.mark.parametrize("provider", IMAP_PROVIDERS)
def test_imap_excluido_no_pide_estructura_ni_guarda_adjuntos(brain, provider):
    raw = mail_with_attachments().replace(b"ventas@ferreteria-ejemplo.test", b"noreply@youtube.com")
    server, db = FakeImapServer({"5": raw}), FakeSupabase({})
    result = _run_imap(server, db, provider, ["5"], ["social"])
    assert result["skipped_excluded"] == 1
    assert [spec for _ids, spec in server.fetched_items() if "HEADER.FIELDS" not in spec] == []
    assert not db.tables.get("attachments")


# --------------------------------------------------------------------------- Gmail API
def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode()


def gmail_payload(inline_only=False):
    text = {"partId": "0.0", "mimeType": "text/plain", "filename": "", "headers": [],
            "body": {"size": 5, "data": _b64(b"Hola!")}}
    logo = {"partId": "0.1", "mimeType": "image/png", "filename": "logo.png",
            "headers": [{"name": "Content-Disposition", "value": "inline; filename=logo.png"},
                        {"name": "Content-ID", "value": "<logo@x.test>"}],
            "body": {"size": 140, "attachmentId": "ATT-LOGO"}}
    parts = [{"partId": "0", "mimeType": "multipart/related", "filename": "", "headers": [], "body": {"size": 0},
              "parts": [text, logo]}]
    if not inline_only:
        parts.append({"partId": "1", "mimeType": "application/pdf", "filename": "factura.pdf",
                      "headers": [{"name": "Content-Disposition", "value": 'attachment; filename="factura.pdf"'}],
                      "body": {"size": 1234, "attachmentId": "ATT-PDF"}})
    return {"mimeType": "multipart/mixed", "filename": "", "body": {"size": 0},
            "headers": [{"name": "From", "value": SENDER}, {"name": "Subject", "value": "Cotizacion"}],
            "parts": parts}


class _Exec:
    def __init__(self, value):
        self.value = value

    def execute(self):
        return self.value


class FakeGmail:
    def __init__(self, payloads):
        self.payloads, self.ops = payloads, []

    def users(self):
        return self

    def messages(self):
        return self

    def list(self, **kwargs):
        self.ops.append(("list", kwargs))
        return _Exec({"messages": [{"id": i} for i in self.payloads]})

    def get(self, **kwargs):
        self.ops.append(("get", kwargs))
        payload = self.payloads[kwargs["id"]]
        if kwargs.get("format") == "metadata":
            return _Exec({"id": kwargs["id"], "labelIds": ["INBOX"], "payload": {"headers": payload["headers"]}})
        return _Exec({"id": kwargs["id"], "threadId": "t", "labelIds": ["INBOX"], "snippet": "Hola", "payload": payload})

    def __getattr__(self, name):  # attachments, modify, trash...
        def record(*_a, **kwargs):
            self.ops.append((name, kwargs))
            return self
        return record


def _storage(db):
    return SimpleNamespace(client=db, get_account=lambda aid: {"id": aid, "email": "p@gmail.test", "workspace_id": "w1"})


@pytest.mark.parametrize("path", ["guided_page", "legacy_sync"])
@pytest.mark.parametrize("exclude", [[], ["social"]], ids=["sin_exclusiones", "con_exclusiones"])
def test_gmail_nunca_llama_attachments_get_y_guarda_metadatos(brain, path, exclude):
    fake = FakeGmail({"g1": gmail_payload(), "g2": gmail_payload(inline_only=True)})
    db = FakeSupabase({})
    module = gmail_full_sync if path == "guided_page" else gmail_sync
    with mock.patch.object(module, "build", lambda *a, **k: fake), \
            mock.patch.object(module, "OAuthStorage", lambda: _storage(db)), \
            mock.patch.object(module, "_get_or_create_thread", lambda **_: {"id": "t1"}):
        if path == "guided_page":
            module.sync_gmail_page(credentials=None, account_id="acc-g", exclude=exclude)
        else:
            module.sync_gmail_messages(credentials=None, account_id="acc-g", exclude=exclude)
    assert [op for op, _ in fake.ops if op not in {"list", "get"}] == []   # sin attachments().get
    rows = {r["external_message_id"]: r for r in db.tables["communication_messages"]}
    assert rows["g1"]["has_attachments"] is True
    assert rows["g2"]["has_attachments"] is False                         # inline no es adjunto
    attachments = db.tables.get("attachments") or []
    assert [(a["message_id"], a["filename"], a["mime_type"], a["size"]) for a in attachments] == [
        (rows["g1"]["id"], "factura.pdf", "application/pdf", 1234)]


# --------------------------------------------------------------------- Microsoft Graph
class FakeGraph:
    def __init__(self):
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, _account, url, params=None):
        self.calls.append((url, dict(params or {})))
        mid = url.split("/me/messages/", 1)[1].split("/", 1)[0]
        if url.endswith("/attachments"):
            return {"value": [
                {"id": "A1", "name": "factura.pdf", "contentType": "application/pdf", "size": 2048, "isInline": False},
                {"id": "A2", "name": "logo.png", "contentType": "image/png", "size": 99, "isInline": True},
            ]}
        base = {"id": mid, "subject": "Cotizacion", "from": {"emailAddress": {"address": "ventas@ferreteria-ejemplo.test"}}}
        if params and params.get("$select") == microsoft_import.MICROSOFT_HEADER_SELECT:
            return base
        return {**base, "body": {"contentType": "text", "content": "Hola"}, "bodyPreview": "Hola",
                "hasAttachments": mid == "m1", "isRead": True, "conversationId": f"c-{mid}"}


@pytest.mark.parametrize("exclude", [[], ["social"]], ids=["sin_exclusiones", "con_exclusiones"])
def test_graph_solo_lista_metadatos_de_adjuntos(brain, exclude):
    fake, db = FakeGraph(), FakeSupabase({})
    refs = [microsoft_import.encode_microsoft_ref("inbox", m) for m in ("m1", "m2")]
    with mock.patch.object(microsoft_import, "OAuthStorage", lambda: SimpleNamespace(client=db)), \
            mock.patch.object(microsoft_import, "_graph_get_with_refresh", fake), \
            mock.patch.object(microsoft_import, "_get_or_create_thread", lambda **_: {"id": "t1"}):
        microsoft_import.sync_microsoft_page(account={"id": "acc-m", "email": "p@outlook.test"}, refs=refs,
                                             offset=0, exclude=exclude)
    listing = [(u, p) for u, p in fake.calls if "/attachments" in u]
    assert [u.rsplit("/me/messages/", 1)[1] for u, _ in listing] == ["m1/attachments"]  # solo si hasAttachments
    assert listing[0][1] == {"$select": "id,name,contentType,size,isInline"}           # sin contentBytes
    assert not [u for u, _ in fake.calls if "/attachments/" in u or u.endswith("/$value")]
    rows = {r["external_message_id"]: r for r in db.tables["communication_messages"]}
    attachments = db.tables.get("attachments") or []
    assert [(a["message_id"], a["filename"], a["size"]) for a in attachments] == [
        (rows["microsoft:inbox:m1"]["id"], "factura.pdf", 2048)]
    assert rows["microsoft:inbox:m1"]["has_attachments"] is True
    assert rows["microsoft:inbox:m2"]["has_attachments"] is False


@pytest.mark.parametrize("provider", IMAP_PROVIDERS)
def test_imap_parte_de_texto_enorme_no_se_descarga(brain, provider):
    """Autorrevisión: un text/plain sin disposición de 3 MB podría ser un adjunto disfrazado."""
    big = b"From: " + SENDER.encode() + b"\r\nSubject: Enorme\r\nContent-Type: text/plain\r\n\r\n" + b"a" * (3 * 1024 * 1024)
    server, db = FakeImapServer({"5": big}), FakeSupabase({})
    result = _run_imap(server, db, provider, ["5"])
    assert [s for _u, s in server.requested_sections() if not s.startswith("HEADER")] == []
    assert result["inserted"] == 1
    assert db.tables["communication_messages"][0]["body_text"] in ("", "Enorme")
