"""Pendiente 1: pruebas de los 7 hallazgos de Cursor Bugbot en el PR #227 (7-dic-2026)."""
from __future__ import annotations

import base64
import os
import re
import uuid
from email.message import EmailMessage
from types import SimpleNamespace
from unittest import mock

import pytest

os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_SECRET_KEY", "test-secret-key-not-real")
os.environ.setdefault("OAUTH_ENCRYPTION_KEY", "test-oauth-encryption-key-32chars!!")

from app.services import attachment_download as svc
from app.services import guided_import_job_service as guided
from app.services import microsoft_import, yahoo_import
from app.services.attachment_meta import gmail_attachment_metas
from app.services.import_exclusion_policy import inherited_exclusions
from app.services.imap_structure import leaves
from tests.fake_supabase import FakeSupabase
from tests.imap_fake import FakeImapServer
from tests.test_p1_adjuntos_importacion import SENDER, _crlf, _run_imap

pytestmark = pytest.mark.unit


# 1. Partes de texto con nombre y sin disposición: son cuerpo, no adjunto.
def test_texto_con_nombre_sin_disposicion_es_cuerpo_imap():
    raw = _crlf(b"From: " + SENDER.encode() + b"\r\nSubject: Aviso\r\n"
                b"Content-Type: text/plain; charset=utf-8; name=\"aviso.txt\"\r\n\r\nTexto del aviso\r\n")
    server, db = FakeImapServer({"5": raw}), FakeSupabase({})
    _run_imap(server, db, "yahoo", ["5"])
    row = db.tables["communication_messages"][0]
    assert "Texto del aviso" in row["body_text"]
    assert row["has_attachments"] is False and not db.tables.get("attachments")


def test_texto_con_nombre_sin_disposicion_es_cuerpo_gmail():
    payload = {"mimeType": "multipart/mixed", "parts": [
        {"mimeType": "text/plain", "filename": "aviso.txt", "headers": [], "body": {"data": "SG9sYQ", "size": 4}},
        {"mimeType": "text/plain", "filename": "anexo.txt", "headers": [], "body": {"attachmentId": "A", "size": 9}},
    ]}
    assert [m.filename for m in gmail_attachment_metas(payload)] == ["anexo.txt"]


# 2. Adjuntos repetidos: nombre único por orden del proveedor y descarga del correcto.
def _two_invoices() -> bytes:
    msg = EmailMessage()
    msg["From"], msg["Subject"] = SENDER, "Dos facturas"
    msg.set_content("Van dos")
    msg.add_attachment(b"PRIMERA-" * 50, maintype="application", subtype="pdf", filename="factura.pdf")
    msg.add_attachment(b"SEGUNDA-" * 50, maintype="application", subtype="pdf", filename="factura.pdf")
    return _crlf(msg.as_bytes())


def test_adjuntos_repetidos_descargan_el_correcto():
    server, db = FakeImapServer({"5": _two_invoices()}), FakeSupabase({
        "communication_accounts": [{"id": "acc-i", "workspace_id": "w1", "provider": "yahoo", "status": "active"}]})
    _run_imap(server, db, "yahoo", ["5"])
    rows = db.tables["attachments"]
    assert [r["filename"] for r in rows] == ["factura.pdf", "factura (2).pdf"]
    # Mismo created_at para ambas filas e ids desordenados: no debe importar.
    for r in rows:
        r["id"], r["created_at"] = str(uuid.uuid4()), "2026-12-07T18:00:00+00:00"
    message = db.tables["communication_messages"][0]
    message["id"] = str(uuid.uuid4())
    for r in rows:
        r["message_id"] = message["id"]
    with mock.patch.object(guided, "_yahoo_secret", lambda account: ("p@yahoo.test", "x", False)), \
            mock.patch.object(yahoo_import, "_prepare_imap_secret", lambda a, p, **_: (a, p)), \
            mock.patch.object(yahoo_import, "_open_mailbox_client", lambda *a, **k: FakeImapServer({"5": _two_invoices()})):
        second = svc.download_attachment(db, "w1", rows[1]["id"])
        first = svc.download_attachment(db, "w1", rows[0]["id"])
    assert second.content == b"SEGUNDA-" * 50 and first.content == b"PRIMERA-" * 50


# 3. Gmail: parte pequeña entregada en línea (body.data sin attachmentId).
def test_gmail_descarga_parte_en_linea_sin_attachments_get():
    data = base64.urlsafe_b64encode(b"PDF-CHICO").decode().rstrip("=")
    ops = []

    class Service:
        def users(self):
            return self

        def messages(self):
            return self

        def attachments(self):
            ops.append("attachments")
            return self

        def get(self, **kwargs):
            ops.append(("get", tuple(sorted(kwargs))))
            return SimpleNamespace(execute=lambda: {"payload": {"mimeType": "multipart/mixed", "parts": [
                {"mimeType": "application/pdf", "filename": "chico.pdf",
                 "headers": [{"name": "Content-Disposition", "value": "attachment"}],
                 "body": {"size": 9, "data": data}}]}})

    ids = {k: str(uuid.uuid4()) for k in ("acc", "msg", "att")}
    db = FakeSupabase({
        "communication_accounts": [{"id": ids["acc"], "workspace_id": "w1", "provider": "google", "status": "active"}],
        "communication_messages": [{"id": ids["msg"], "account_id": ids["acc"], "external_message_id": "g1"}],
        "attachments": [{"id": ids["att"], "message_id": ids["msg"], "filename": "chico.pdf", "mime_type": "application/pdf", "size": 9}],
    })
    with mock.patch("googleapiclient.discovery.build", lambda *a, **k: Service()), \
            mock.patch("app.api.auth.get_google_credentials_for_account", lambda *a, **k: None):
        item = svc.download_attachment(db, "w1", ids["att"])
    assert item.content == b"PDF-CHICO" and "attachments" not in ops


# 4. Graph: fallo al listar adjuntos queda contado, no silencioso.
def test_graph_fallo_al_listar_adjuntos_se_cuenta():
    def graph(_account, url, params=None):
        if url.endswith("/attachments"):
            raise RuntimeError("Graph 503 simulado")
        mid = url.rsplit("/", 1)[-1]
        return {"id": mid, "subject": "s", "from": {"emailAddress": {"address": "v@x.test"}},
                "body": {"contentType": "text", "content": "c"}, "hasAttachments": True}

    db = FakeSupabase({})
    with mock.patch.object(microsoft_import, "OAuthStorage", lambda: SimpleNamespace(client=db)), \
            mock.patch.object(microsoft_import, "_graph_get_with_refresh", graph), \
            mock.patch.object(microsoft_import, "_get_or_create_thread", lambda **_: {"id": "t1"}):
        result = microsoft_import.sync_microsoft_page(
            account={"id": "acc-m", "email": "p@outlook.test"},
            refs=[microsoft_import.encode_microsoft_ref("inbox", "m1")], offset=0)
    assert result["attachment_metadata_errors"] == 1 and result["inserted"] == 1
    assert db.tables["communication_messages"][0]["has_attachments"] is True
    assert not db.tables.get("attachments")


# 5. Graph: ids con «/», «+» o «=» van codificados en un solo segmento.
def test_graph_ids_con_barra_se_codifican():
    calls = []

    def graph(_account, url, params=None):
        calls.append(url)
        if url.endswith("/attachments"):
            return {"value": [{"id": "AA/BB+C=", "name": "f.pdf", "contentType": "application/pdf", "size": 3, "isInline": False}]}
        return {"@odata.type": "#microsoft.graph.fileAttachment", "contentBytes": base64.b64encode(b"abc").decode()}

    ids = {k: str(uuid.uuid4()) for k in ("acc", "msg", "att")}
    db = FakeSupabase({
        "communication_accounts": [{"id": ids["acc"], "workspace_id": "w1", "provider": "microsoft", "status": "active"}],
        "communication_messages": [{"id": ids["msg"], "account_id": ids["acc"], "external_message_id": "microsoft:inbox:MM/1="}],
        "attachments": [{"id": ids["att"], "message_id": ids["msg"], "filename": "f.pdf", "mime_type": "application/pdf", "size": 3}],
    })
    with mock.patch.object(microsoft_import, "_graph_get_with_refresh", graph):
        item = svc.download_attachment(db, "w1", ids["att"])
    assert item.content == b"abc"
    assert calls[0].endswith("/me/messages/MM%2F1%3D/attachments")
    assert calls[1].endswith("/me/messages/MM%2F1%3D/attachments/AA%2FBB%2BC%3D")


# 6. RFC 2231: nombres partidos en continuaciones se unen.
def test_rfc2231_continuaciones_se_unen():
    structure = ["APPLICATION", "PDF", None, None, None, "BASE64", "40", None,
                 ["ATTACHMENT", ["FILENAME*0*", "utf-8''Factura%20de%20", "FILENAME*1*", "diciembre%20%C3%B1", "FILENAME*2", ".pdf"]],
                 None, None]
    assert leaves(structure)[0].filename == "Factura de diciembre ñ.pdf"


# 7. La inicial guiada no sale de la ventana por históricas no guiadas.
def test_inicial_guiada_visible_tras_muchas_historicas_no_guiadas():
    newer = [{"id": f"h{n}", "account_id": "a", "mode": "historical", "status": "completed",
              "created_at": f"2026-12-{1 + n // 24:02d}T{n % 24:02d}:00:00+00:00", "metadata": {}} for n in range(80)]
    initial = {"id": "ini", "account_id": "a", "mode": "historical", "status": "completed",
               "created_at": "2026-10-01T00:00:00+00:00",
               "metadata": {"guided_import": True, "guided_mode": "initial", "exclude": ["social"]}}
    assert inherited_exclusions(FakeSupabase({"gmail_sync_jobs": newer + [initial]}), "a") == ["social"]


# Segunda ronda de Bugbot sobre 13da0ea.
# 8. Un sufijo generado no puede chocar con el nombre real de otra parte.
def test_nombres_unicos_no_chocan_con_nombres_reales():
    from app.services.attachment_meta import AttachmentMeta, pick_attachment, unique_names
    metas = [AttachmentMeta(filename=n, mime_type="application/pdf", size=1, part_ref=str(i))
             for i, n in enumerate(["a.pdf", "a.pdf", "a (2).pdf"])]
    names = unique_names(metas)
    assert len({n.lower() for n in names}) == 3 and names[2] == "a (2).pdf"
    for meta, name in zip(metas, names):
        assert pick_attachment(metas, {"filename": name, "mime_type": "application/pdf"}) is meta


# 9. Un texto con nombre cuyos bytes no se leerán como cuerpo queda como adjunto.
def test_texto_con_nombre_que_no_se_lee_queda_como_adjunto():
    payload = {"mimeType": "multipart/mixed", "parts": [
        {"mimeType": "text/plain", "filename": "grande.txt", "headers": [], "body": {"attachmentId": "A", "size": 9}},
    ]}
    assert [m.part_ref for m in gmail_attachment_metas(payload)] == ["A"]
    from app.services.imap_structure import TEXT_PART_MAX_BYTES, plan
    big = ["TEXT", "PLAIN", ["CHARSET", "utf-8", "NAME", "grande.txt"], None, None, "7BIT",
           str(TEXT_PART_MAX_BYTES + 1), "10", None, None, None, None]
    plain, _html, metas = plan([big, ["TEXT", "PLAIN", ["CHARSET", "utf-8"], None, None, "7BIT", "4", "1", None, None, None, None], "MIXED"])
    assert [m.filename for m in metas] == ["grande.txt"] and plain is not None and plain.section == "2"
