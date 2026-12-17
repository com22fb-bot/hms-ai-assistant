"""Paquete 2 (bloqueadores y seguridad): S7, S9 (API), C1 y S4.

Todo con datos sintéticos; no se lee ningún buzón real ni se procesa correo real.
"""
from __future__ import annotations

import importlib
import os
from types import SimpleNamespace
from unittest import mock

import pytest
os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_SECRET_KEY", "test-secret-key-not-real")
os.environ.setdefault("OAUTH_ENCRYPTION_KEY", "test-oauth-encryption-key-32chars!!")

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, Response
from fastapi.testclient import TestClient

pytestmark = pytest.mark.unit


# ------------------------------------------------------------------ S7 adjuntos
@pytest.fixture
def api():
    return importlib.import_module("app.api.attachments")


@pytest.fixture
def fresh_limits():
    from collections import defaultdict

    from app.security import rate_limit

    with mock.patch.object(rate_limit, "_hits", defaultdict(list)) as hits:
        yield hits


def _ctx(user="u1", workspace="w1"):
    return SimpleNamespace(user=SimpleNamespace(id=user), workspace_id=workspace)


def _fake_item():
    return SimpleNamespace(content=b"%PDF sintetico", filename="a.pdf", mime_type="application/pdf")


def test_s7_descarga_bloquea_al_pasar_el_tope_por_minuto(api, fresh_limits):
    calls = []

    def fake_download(client, workspace_id, attachment_id):
        calls.append(attachment_id)
        return _fake_item()

    with mock.patch.object(api, "require_request_context", lambda: _ctx()), \
            mock.patch.object(api, "OAuthStorage", lambda: SimpleNamespace(client=None)), \
            mock.patch.object(api, "download_attachment", fake_download):
        for _ in range(api.DOWNLOAD_MAX_PER_MINUTE):
            assert api.download("x").status_code == 200
        with pytest.raises(HTTPException) as caught:
            api.download("x")
    assert caught.value.status_code == 429
    assert caught.value.detail["status"] == "rate_limited"
    assert caught.value.headers["Retry-After"] == "60"
    # El intento bloqueado no llegó al proveedor.
    assert len(calls) == api.DOWNLOAD_MAX_PER_MINUTE


def test_s7_el_tope_es_por_usuario(api, fresh_limits):
    with mock.patch.object(api, "OAuthStorage", lambda: SimpleNamespace(client=None)), \
            mock.patch.object(api, "download_attachment", lambda *a: _fake_item()):
        with mock.patch.object(api, "require_request_context", lambda: _ctx("u1")):
            for _ in range(api.DOWNLOAD_MAX_PER_MINUTE):
                api.download("x")
            with pytest.raises(HTTPException):
                api.download("x")
        with mock.patch.object(api, "require_request_context", lambda: _ctx("u2")):
            assert api.download("x").status_code == 200


def test_s7_tope_por_hora(api, fresh_limits):
    with mock.patch.object(api, "DOWNLOAD_MAX_PER_MINUTE", 10_000), \
            mock.patch.object(api, "DOWNLOAD_MAX_PER_HOUR", 3), \
            mock.patch.object(api, "require_request_context", lambda: _ctx()), \
            mock.patch.object(api, "OAuthStorage", lambda: SimpleNamespace(client=None)), \
            mock.patch.object(api, "download_attachment", lambda *a: _fake_item()):
        for _ in range(3):
            api.download("x")
        with pytest.raises(HTTPException) as caught:
            api.download("x")
    assert caught.value.status_code == 429 and caught.value.headers["Retry-After"] == "3600"


def test_s7_listado_tambien_tiene_tope(api, fresh_limits):
    with mock.patch.object(api, "LIST_MAX_PER_MINUTE", 2), \
            mock.patch.object(api, "require_request_context", lambda: _ctx()), \
            mock.patch.object(api, "OAuthStorage", lambda: SimpleNamespace(client=None)), \
            mock.patch.object(api, "list_message_attachments", lambda *a: []):
        api.message_attachments("m")
        api.message_attachments("m")
        with pytest.raises(HTTPException) as caught:
            api.message_attachments("m")
    assert caught.value.status_code == 429


# ------------------------------------------------------------------ S9 cabeceras API
def _app_with_headers():
    from app.middleware.security_headers import SecurityHeadersMiddleware

    app = FastAPI()

    @app.get("/json")
    def json_route():
        return {"ok": True}

    @app.get("/html")
    def html_route():
        return HTMLResponse("<html><body><script>1</script></body></html>")

    @app.get("/own-csp")
    def own_csp():
        return Response(b"x", headers={"Content-Security-Policy": "default-src 'none'; sandbox"})

    @app.get("/boom")
    def boom():
        raise HTTPException(status_code=403, detail="no")

    app.add_middleware(SecurityHeadersMiddleware)
    return TestClient(app)


def test_s9_api_agrega_cabeceras_en_toda_respuesta():
    client = _app_with_headers()
    for path, code in (("/json", 200), ("/html", 200), ("/boom", 403)):
        response = client.get(path)
        assert response.status_code == code
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["x-frame-options"] == "DENY"
        assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
        assert "max-age=31536000" in response.headers["strict-transport-security"]


def test_s9_api_no_limita_scripts_de_paginas_de_callback():
    csp = _app_with_headers().get("/html").headers["content-security-policy"]
    assert "script-src" not in csp and "default-src" not in csp and "style-src" not in csp


def test_s9_api_respeta_la_csp_propia_de_la_ruta():
    response = _app_with_headers().get("/own-csp")
    assert response.headers.get_list("content-security-policy") == ["default-src 'none'; sandbox"]


def test_s9_main_registra_el_middleware():
    source = open(__file__.replace("tests/test_paquete2_seguridad.py", "main.py"), encoding="utf-8").read()
    assert "app.add_middleware(SecurityHeadersMiddleware)" in source


# ------------------------------------------------------------------ C1 Outlook
def test_c1_graph_pide_las_cabeceras_de_internet():
    mi = importlib.import_module("app.services.microsoft_import")
    assert "internetMessageHeaders" in mi.MICROSOFT_SELECT.split(",")


def test_c1_lee_in_reply_to_y_references():
    mi = importlib.import_module("app.services.microsoft_import")
    payload = {
        "internetMessageHeaders": [
            {"name": "Message-ID", "value": "<c@x.test>"},
            {"name": "in-reply-to", "value": "<b@x.test>"},
            {"name": "References", "value": "<a@x.test>\r\n <b@x.test>"},
        ]
    }
    assert mi.graph_reply_headers(payload) == ("<b@x.test>", ["<a@x.test>", "<b@x.test>"])


@pytest.mark.parametrize(
    "payload",
    [{}, None, {"internetMessageHeaders": None}, {"internetMessageHeaders": "x"},
     {"internetMessageHeaders": [{"name": "In-Reply-To", "value": "  "}, "basura"]}],
)
def test_c1_sin_cabeceras_queda_igual_que_antes(payload):
    mi = importlib.import_module("app.services.microsoft_import")
    assert mi.graph_reply_headers(payload) == (None, [])


def test_c1_el_insert_ya_no_deja_vacios_fijos():
    import inspect

    mi = importlib.import_module("app.services.microsoft_import")
    source = inspect.getsource(mi.sync_microsoft_page)
    assert '"in_reply_to": None' not in source
    assert '"in_reply_to": reply_to' in source and '"references_header": reply_references' in source


# ------------------------------------------------------------------ S4 compuerta
@pytest.mark.parametrize(
    "path",
    ["/dashboard", "/cases/dashboard", "/agenda", "/messages/attachments/x/download", "/messages/inbox"],
)
def test_s4_el_tablero_y_el_correo_exigen_sesion(path):
    from app.middleware.authentication_context import AuthenticationContextMiddleware

    request = SimpleNamespace(method="GET", url=SimpleNamespace(path=path))
    assert AuthenticationContextMiddleware._requires_identity(request)
