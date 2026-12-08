"""Pendiente 1 (2026-12-07), alcance añadido: descarga de adjuntos bajo demanda.

Controles: propiedad de la cuenta (espacio de trabajo de la sesión), adjunto
de un mensaje de esa cuenta, tope de 25 MB, bloqueo de ejecutables,
Content-Disposition seguro, sin guardar bytes y lectura de solo lectura en el
proveedor. Casos adversos: cuenta ajena, id forjado, archivo enorme, nombre
con recorrido de ruta o inyección de cabeceras. Todo con fakes, sin red.
"""
from __future__ import annotations

import base64
import importlib
import os
import uuid
from types import SimpleNamespace
from unittest import mock

import pytest

os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_SECRET_KEY", "test-secret-key-not-real")
os.environ.setdefault("OAUTH_ENCRYPTION_KEY", "test-oauth-encryption-key-32chars!!")

from fastapi import HTTPException

from tests.fake_supabase import FakeSupabase
from tests.imap_fake import FakeImapServer
from tests.test_p1_adjuntos_importacion import PDF, mail_with_attachments

pytestmark = pytest.mark.unit

MB = 1024 * 1024


def _id() -> str:
    return str(uuid.uuid4())


@pytest.fixture()
def svc():
    return importlib.import_module("app.services.attachment_download")


@pytest.fixture()
def api():
    return importlib.import_module("app.api.attachments")


@pytest.fixture()
def world():
    ids = {k: _id() for k in ("acc_own", "acc_foreign", "msg_own", "msg_foreign", "att_ok", "att_foreign",
                              "att_exe", "att_double", "att_mime", "att_big", "att_trav", "acc_gmail",
                              "msg_gmail", "att_gmail", "acc_ms", "msg_ms", "att_ms", "att_item")}
    db = FakeSupabase({
        "communication_accounts": [
            {"id": ids["acc_own"], "workspace_id": "w1", "provider": "yahoo", "status": "active", "email": "p@yahoo.test"},
            {"id": ids["acc_foreign"], "workspace_id": "w2", "provider": "yahoo", "status": "active", "email": "o@yahoo.test"},
            {"id": ids["acc_gmail"], "workspace_id": "w1", "provider": "google", "status": "active", "email": "p@gmail.test"},
            {"id": ids["acc_ms"], "workspace_id": "w1", "provider": "microsoft", "status": "active", "email": "p@outlook.test"},
        ],
        "communication_messages": [
            {"id": ids["msg_own"], "account_id": ids["acc_own"], "provider": "yahoo", "external_message_id": "yahoo:INBOX:5"},
            {"id": ids["msg_foreign"], "account_id": ids["acc_foreign"], "provider": "yahoo", "external_message_id": "yahoo:INBOX:9"},
            {"id": ids["msg_gmail"], "account_id": ids["acc_gmail"], "provider": "google", "external_message_id": "g1"},
            {"id": ids["msg_ms"], "account_id": ids["acc_ms"], "provider": "microsoft", "external_message_id": "microsoft:inbox:m1"},
        ],
        "attachments": [
            {"id": ids["att_ok"], "message_id": ids["msg_own"], "filename": "factura.pdf", "mime_type": "application/pdf", "size": len(PDF), "storage_path": None},
            {"id": ids["att_foreign"], "message_id": ids["msg_foreign"], "filename": "factura.pdf", "mime_type": "application/pdf", "size": 10, "storage_path": None},
            {"id": ids["att_exe"], "message_id": ids["msg_own"], "filename": "setup.exe", "mime_type": "application/octet-stream", "size": 10, "storage_path": None},
            {"id": ids["att_double"], "message_id": ids["msg_own"], "filename": "factura.pdf.exe", "mime_type": "application/pdf", "size": 10, "storage_path": None},
            {"id": ids["att_mime"], "message_id": ids["msg_own"], "filename": "documento", "mime_type": "application/x-msdownload", "size": 10, "storage_path": None},
            {"id": ids["att_big"], "message_id": ids["msg_own"], "filename": "video.mp4", "mime_type": "video/mp4", "size": 26 * MB, "storage_path": None},
            {"id": ids["att_trav"], "message_id": ids["msg_own"], "filename": '../../etc/pa"ss\r\nSet-Cookie: x=1.pdf', "mime_type": "application/pdf", "size": 10, "storage_path": None},
            {"id": ids["att_gmail"], "message_id": ids["msg_gmail"], "filename": "factura.pdf", "mime_type": "application/pdf", "size": 1234, "storage_path": None},
            {"id": ids["att_ms"], "message_id": ids["msg_ms"], "filename": "factura.pdf", "mime_type": "application/pdf", "size": 2048, "storage_path": None},
            {"id": ids["att_item"], "message_id": ids["msg_ms"], "filename": "reenviado.eml", "mime_type": "message/rfc822", "size": 50, "storage_path": None},
        ],
    })
    return SimpleNamespace(db=db, ids=ids)


class _Spy:
    def __init__(self, content=b"bytes del adjunto"):
        self.calls, self.content = [], content

    def __call__(self, account, message, row, siblings):
        self.calls.append((account["id"], message["id"], row["id"]))
        return self.content


def _spy_all(svc, spy):
    return mock.patch.dict(svc.FETCHERS, {"imap": spy, "gmail": spy, "graph": spy})


def _writes(db):
    return [c for c in db.calls if c[1] != "select"]


# ------------------------------------------------------------- propiedad e ids
def test_cuenta_ajena_es_404_sin_contactar_proveedor(svc, world):
    spy = _Spy()
    with _spy_all(svc, spy), pytest.raises(HTTPException) as caught:
        svc.download_attachment(world.db, "w1", world.ids["att_foreign"])
    assert caught.value.status_code == 404 and spy.calls == []


@pytest.mark.parametrize("forged", ["../../etc/passwd", "1 OR 1=1", "", "00000000-0000-0000-0000-00000000000g", None])
def test_id_forjado_es_404(svc, world, forged):
    spy = _Spy()
    with _spy_all(svc, spy), pytest.raises(HTTPException) as caught:
        svc.download_attachment(world.db, "w1", forged if forged is not None else _id())
    assert caught.value.status_code == 404 and spy.calls == []


def test_listado_de_mensaje_ajeno_es_404(svc, world):
    with pytest.raises(HTTPException) as caught:
        svc.list_message_attachments(world.db, "w1", world.ids["msg_foreign"])
    assert caught.value.status_code == 404


def test_listado_propio_marca_descargables(svc, world):
    rows = {r["filename"]: r for r in svc.list_message_attachments(world.db, "w1", world.ids["msg_own"])}
    assert rows["factura.pdf"]["downloadable"] is True
    assert rows["setup.exe"]["downloadable"] is False
    assert rows["video.mp4"]["downloadable"] is False
    assert "storage_path" not in rows["factura.pdf"]


# ------------------------------------------------------------- tipo y tamaño
@pytest.mark.parametrize("key", ["att_exe", "att_double", "att_mime"])
def test_ejecutables_bloqueados(svc, world, key):
    spy = _Spy()
    with _spy_all(svc, spy), pytest.raises(HTTPException) as caught:
        svc.download_attachment(world.db, "w1", world.ids[key])
    assert caught.value.status_code == 415 and spy.calls == []


def test_tamano_guardado_excede_tope(svc, world):
    spy = _Spy()
    with _spy_all(svc, spy), pytest.raises(HTTPException) as caught:
        svc.download_attachment(world.db, "w1", world.ids["att_big"])
    assert caught.value.status_code == 413 and spy.calls == []


def test_bytes_recibidos_exceden_tope(svc, world):
    spy = _Spy(content=b"x" * (25 * MB + 1))
    with _spy_all(svc, spy), pytest.raises(HTTPException) as caught:
        svc.download_attachment(world.db, "w1", world.ids["att_ok"])
    assert caught.value.status_code == 413


def test_buzon_desconectado_es_409(svc, world):
    world.db.tables["communication_accounts"][0]["status"] = "needs_reauth"
    with _spy_all(svc, _Spy()), pytest.raises(HTTPException) as caught:
        svc.download_attachment(world.db, "w1", world.ids["att_ok"])
    assert caught.value.status_code == 409


# ------------------------------------------------------------- respuesta HTTP
def _ctx(workspace="w1"):
    return SimpleNamespace(workspace_id=workspace)


def test_ruta_sin_sesion_es_401(api):
    def no_context():
        raise HTTPException(status_code=401, detail={"status": "unauthorized"})

    with mock.patch.object(api, "require_request_context", no_context), pytest.raises(HTTPException) as caught:
        api.download(_id())
    assert caught.value.status_code == 401


def test_ruta_cabeceras_seguras_y_sin_guardar_bytes(api, svc, world):
    spy = _Spy(content=b"%PDF sintetico")
    with mock.patch.object(api, "require_request_context", _ctx), \
            mock.patch.object(api, "OAuthStorage", lambda: SimpleNamespace(client=world.db)), _spy_all(svc, spy):
        response = api.download(world.ids["att_trav"])
    disposition = response.headers["content-disposition"]
    assert disposition.startswith("attachment;")
    assert "/" not in disposition.split("filename*=")[0] and "\r" not in disposition and "\n" not in disposition
    assert "Set-Cookie" not in response.headers and "set-cookie" not in response.headers
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "no-store" in response.headers["cache-control"]
    assert response.body == b"%PDF sintetico"
    assert _writes(world.db) == []                                  # ni bytes ni storage_path
    assert all(a["storage_path"] is None for a in world.db.tables["attachments"])


def test_tipos_interpretables_se_sirven_como_binario(api, svc, world):
    world.db.tables["attachments"][0]["mime_type"] = "text/html"
    world.db.tables["attachments"][0]["filename"] = "pagina.html"
    with mock.patch.object(api, "require_request_context", _ctx), \
            mock.patch.object(api, "OAuthStorage", lambda: SimpleNamespace(client=world.db)), _spy_all(svc, _Spy()):
        response = api.download(world.ids["att_ok"])
    assert response.media_type == "application/octet-stream"


# ------------------------------------------------------------- proveedores reales (con fakes)
def test_imap_descarga_solo_la_parte_y_en_solo_lectura(svc, world):
    from app.services import guided_import_job_service as guided
    from app.services import yahoo_import

    server = FakeImapServer({"5": mail_with_attachments()})
    with mock.patch.object(guided, "_yahoo_secret", lambda account: ("p@yahoo.test", "x", False)), \
            mock.patch.object(yahoo_import, "_prepare_imap_secret", lambda a, p, **_: (a, p)), \
            mock.patch.object(yahoo_import, "_open_mailbox_client", lambda *a, **k: server):
        item = svc.download_attachment(world.db, "w1", world.ids["att_ok"])
    assert item.content == PDF
    assert [op for op in server.ops if op[0] == "SELECT"] == [("SELECT", '"INBOX"', True)]
    specs = [spec for _ids, spec in server.fetched_items()]
    assert specs == ["(UID BODYSTRUCTURE)", "(UID BODY.PEEK[2])"]
    assert {op[0] for op in server.ops} <= {"SELECT", "UID", "LOGOUT"}


class _Exec:
    def __init__(self, value):
        self.value = value

    def execute(self):
        return self.value


class _FakeGmailService:
    def __init__(self):
        self.ops = []

    def users(self):
        return self

    def messages(self):
        return self

    def attachments(self):
        self.ops.append(("attachments", {}))
        return self

    def get(self, **kwargs):
        self.ops.append(("get", kwargs))
        if "messageId" in kwargs:
            return _Exec({"data": base64.urlsafe_b64encode(b"PDF-GMAIL").decode().rstrip("=")})
        return _Exec({"payload": {"mimeType": "multipart/mixed", "parts": [
            {"mimeType": "text/plain", "filename": "", "body": {"data": "SG9sYQ"}},
            {"mimeType": "application/pdf", "filename": "factura.pdf", "partId": "1",
             "headers": [{"name": "Content-Disposition", "value": "attachment"}],
             "body": {"attachmentId": "ATT-PDF", "size": 1234}}]}})

    def __getattr__(self, name):
        def record(*_a, **kwargs):
            self.ops.append((name, kwargs))
            return self
        return record


def test_gmail_descarga_con_attachments_get_solo_bajo_demanda(svc, world):
    service = _FakeGmailService()
    with mock.patch("googleapiclient.discovery.build", lambda *a, **k: service), \
            mock.patch("app.api.auth.get_google_credentials_for_account", lambda *a, **k: None):
        item = svc.download_attachment(world.db, "w1", world.ids["att_gmail"])
    assert item.content == b"PDF-GMAIL"
    gets = [k for op, k in service.ops if op == "get"]
    assert gets[-1] == {"userId": "me", "messageId": "g1", "id": "ATT-PDF"}
    assert not [op for op, _ in service.ops if op in {"modify", "trash", "delete", "batchModify"}]


def _graph(calls, item_type="#microsoft.graph.fileAttachment"):
    def fake(_account, url, params=None):
        calls.append((url, params))
        if url.endswith("/attachments"):
            return {"value": [{"id": "A1", "name": "factura.pdf", "contentType": "application/pdf", "size": 2048, "isInline": False},
                              {"id": "A9", "name": "reenviado.eml", "contentType": "message/rfc822", "size": 50, "isInline": False}]}
        return {"@odata.type": item_type, "contentBytes": base64.b64encode(b"PDF-GRAPH").decode()}
    return fake


def test_graph_descarga_solo_get(svc, world):
    from app.services import microsoft_import

    calls = []
    with mock.patch.object(microsoft_import, "_graph_get_with_refresh", _graph(calls)):
        item = svc.download_attachment(world.db, "w1", world.ids["att_ms"])
    assert item.content == b"PDF-GRAPH"
    assert [u.rsplit("/me/messages/", 1)[1] for u, _ in calls] == ["m1/attachments", "m1/attachments/A1"]


def test_graph_adjunto_no_archivo_es_415(svc, world):
    from app.services import microsoft_import

    with mock.patch.object(microsoft_import, "_graph_get_with_refresh", _graph([], "#microsoft.graph.itemAttachment")), \
            pytest.raises(HTTPException) as caught:
        svc.download_attachment(world.db, "w1", world.ids["att_item"])
    assert caught.value.status_code == 415


def test_error_del_proveedor_no_filtra_detalle(svc, world):
    def boom(*_a):
        raise RuntimeError("token=secreto persona@correo.test")

    with mock.patch.dict(svc.FETCHERS, {"imap": boom}), pytest.raises(HTTPException) as caught:
        svc.download_attachment(world.db, "w1", world.ids["att_ok"])
    assert caught.value.status_code == 502
    assert "secreto" not in str(caught.value.detail) and "@" not in str(caught.value.detail)
