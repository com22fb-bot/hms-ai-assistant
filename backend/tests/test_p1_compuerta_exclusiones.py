"""Pendiente 1 (2026-12-07): compuerta única de exclusiones antes de descargar.

Pruebas sintéticas con espías que registran las operaciones reales pedidas al
proveedor (formato de Gmail, ítems de UID FETCH en IMAP y ``$select`` de Graph).
Sin red, sin buzones reales y sin base de datos real (FakeSupabase en memoria).
Remitentes ficticios (*.test) salvo plataformas sociales públicas del catálogo.

Criterios (docs/auditorias/pendiente1_aclaracion_final_2026-12-07.md §5):
  CA-1 lo excluido nunca pide cuerpo; CA-2 nunca pide adjuntos;
  CA-3 lo permitido sí se descarga; CA-4 metadatos insuficientes nunca autorizan;
  CA-5 errores de consulta nunca autorizan; CA-6 rutas heredadas respetan
  exclusiones; CA-7 los 5 caminos; CA-8 igual con BRAIN_V1 encendido y apagado;
  CA-9 sin pérdidas ni duplicados; CA-10 originales intactos.
"""
from __future__ import annotations

import base64
import os
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_SECRET_KEY", "test-secret-key-not-real")
os.environ.setdefault("OAUTH_ENCRYPTION_KEY", "test-oauth-encryption-key-32chars!!")

from fastapi import HTTPException

from app.services import gmail_full_sync, gmail_sync, microsoft_import, yahoo_import
from tests.fake_supabase import FakeSupabase

pytestmark = pytest.mark.unit

BACKEND = Path(__file__).resolve().parents[1]
REASONS = {"metadata_unavailable", "metadata_incomplete", "metadata_request_failed"}

# Decisiones que no dependen de BRAIN_V1 (ni seguridad, ni códigos, ni phishing).
EXCLUDED_FROM = "YouTube <noreply@youtube.com>"
EXCLUDED_SUBJECT = "Nuevo video de tu canal favorito"
ALLOWED_FROM = "Ferreteria Ejemplo <ventas@ferreteria-ejemplo.test>"
ALLOWED_SUBJECT = "Tu cotizacion de materiales"  # ASCII: cabeceras IMAP crudas
EXCLUDE = ["social"]


@pytest.fixture(params=[True, False], ids=["brain_on", "brain_off"])
def brain(request, monkeypatch):
    monkeypatch.setenv("BRAIN_V1_ENABLED", "true" if request.param else "false")
    return request.param


def _counters_ok(result: dict) -> bool:
    return result["page_found"] == (
        result["inserted"] + result["duplicates"] + result.get("skipped_excluded", 0) + result["errors"]
    )


def _initial_job(account_id: str, exclude: list[str], created_at: str = "2026-11-01T00:00:00+00:00") -> dict:
    return {
        "id": f"job-initial-{account_id}",
        "account_id": account_id,
        "workspace_id": "w1",
        "mode": "historical",
        "status": "completed",
        "created_at": created_at,
        "metadata": {"guided_import": True, "guided_mode": "initial", "exclude": exclude},
    }


# --------------------------------------------------------------------------- Gmail API
def _b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode()


GMAIL_MESSAGES = {
    "m1": (EXCLUDED_FROM, EXCLUDED_SUBJECT, ["INBOX", "CATEGORY_SOCIAL"]),
    "m2": (ALLOWED_FROM, ALLOWED_SUBJECT, ["INBOX", "UNREAD"]),
}


class _Exec:
    def __init__(self, fn):
        self.fn = fn

    def execute(self):
        return self.fn()


class FakeGmail:
    """Espía de la API de Gmail: registra cada operación y su formato."""

    def __init__(self, ids=("m1", "m2"), metadata_mode=None):
        self.ids = list(ids)
        self.ops: list[tuple[str, dict]] = []
        self.metadata_mode = metadata_mode or {}

    def users(self):
        return self

    def messages(self):
        return self

    def list(self, **kwargs):
        self.ops.append(("list", kwargs))
        return _Exec(lambda: {"messages": [{"id": i, "threadId": f"t-{i}"} for i in self.ids]})

    def get(self, **kwargs):
        self.ops.append(("get", kwargs))
        mid = kwargs["id"]
        sender, subject, labels = GMAIL_MESSAGES[mid]
        headers = [{"name": "From", "value": sender}, {"name": "Subject", "value": subject}]
        if kwargs.get("format") == "metadata":
            mode = self.metadata_mode.get(mid, "ok")

            def meta():
                if mode == "raises":
                    raise RuntimeError("fallo de red simulado")
                if mode == "empty":
                    return {}
                if mode == "mismatch":
                    return {"id": "otro", "labelIds": labels, "payload": {"headers": headers}}
                if mode == "no_id":
                    return {"labelIds": labels, "payload": {"headers": headers}}
                if mode == "no_headers":
                    return {"id": mid, "labelIds": labels, "payload": {}}
                if mode == "no_from":
                    return {"id": mid, "labelIds": labels, "payload": {"headers": headers[1:]}}
                if mode == "not_dict":
                    return ["basura"]
                return {"id": mid, "labelIds": labels, "payload": {"headers": headers}}

            return _Exec(meta)
        return _Exec(lambda: {
            "id": mid,
            "threadId": f"t-{mid}",
            "labelIds": labels,
            "snippet": "hola",
            "payload": {"mimeType": "text/plain", "headers": headers, "body": {"data": _b64("cuerpo")}},
        })

    def __getattr__(self, name):  # modify, trash, delete, attachments, batchModify...
        def record(*_a, **kwargs):
            self.ops.append((name, kwargs))
            return self
        return record

    def formats(self, mid=None):
        return [k.get("format") for op, k in self.ops if op == "get" and (mid is None or k.get("id") == mid)]

    def full_ids(self):
        return [k["id"] for op, k in self.ops if op == "get" and k.get("format") == "full"]


def _gmail_storage(db, account_id="acc-g"):
    return SimpleNamespace(
        client=db,
        get_account=lambda aid: {"id": aid, "email": "persona@gmail.test", "workspace_id": "w1"},
    )


def _run_gmail_page(fake, db, **kwargs):
    with mock.patch.object(gmail_full_sync, "build", lambda *a, **k: fake), \
            mock.patch.object(gmail_full_sync, "OAuthStorage", lambda: _gmail_storage(db)), \
            mock.patch.object(gmail_full_sync, "_get_or_create_thread", lambda **_: {"id": "t1"}):
        return gmail_full_sync.sync_gmail_page(credentials=None, account_id="acc-g", **kwargs)


def _run_gmail_legacy(fake, db, **kwargs):
    with mock.patch.object(gmail_sync, "build", lambda *a, **k: fake), \
            mock.patch.object(gmail_sync, "OAuthStorage", lambda: _gmail_storage(db)), \
            mock.patch.object(gmail_sync, "_get_or_create_thread", lambda **_: {"id": "t1"}):
        return gmail_sync.sync_gmail_messages(credentials=None, account_id="acc-g", **kwargs)


def test_gmail_guiada_excluido_no_pide_cuerpo_ni_adjuntos(brain):
    fake, db = FakeGmail(), FakeSupabase({})
    result = _run_gmail_page(fake, db, exclude=EXCLUDE)
    assert fake.formats("m1") == ["metadata"]          # CA-1
    assert fake.full_ids() == ["m2"]                   # CA-3
    assert not [op for op, _ in fake.ops if op not in {"list", "get"}]  # CA-2 / CA-10
    assert (result["inserted"], result["skipped_excluded"], result["errors"]) == (1, 1, 0)
    rows = db.tables["communication_messages"]
    assert [r["external_message_id"] for r in rows] == ["m2"]
    assert rows[0]["subject"] == ALLOWED_SUBJECT       # CA-9: el id corresponde a su mensaje
    assert _counters_ok(result)


@pytest.mark.parametrize("mode", ["empty", "mismatch", "no_id", "no_headers", "no_from", "not_dict", "raises"])
def test_gmail_metadatos_insuficientes_no_autorizan_descarga(brain, mode):
    fake, db = FakeGmail(ids=["m2"], metadata_mode={"m2": mode}), FakeSupabase({})
    result = _run_gmail_page(fake, db, exclude=EXCLUDE)
    assert fake.full_ids() == []                       # CA-4 / CA-5
    assert result["errors"] == 1 and result["inserted"] == 0
    assert result["error_details"][0]["code"] in REASONS
    assert not db.tables.get("communication_messages")  # ninguna fila guardada
    assert _counters_ok(result)


def test_gmail_sin_exclusiones_flujo_actual(brain):
    fake, db = FakeGmail(), FakeSupabase({})
    result = _run_gmail_page(fake, db, exclude=[])
    assert fake.formats() == ["full", "full"]          # sin etapa de metadatos
    assert result["inserted"] == 2


def test_gmail_reejecucion_idempotente(brain):
    fake, db = FakeGmail(), FakeSupabase({})
    first = _run_gmail_page(fake, db, exclude=EXCLUDE)
    fake2 = FakeGmail()
    second = _run_gmail_page(fake2, db, exclude=EXCLUDE)
    assert first["inserted"] == 1
    assert (second["inserted"], second["duplicates"], second["skipped_excluded"]) == (0, 1, 1)
    assert fake2.full_ids() == []
    assert len(db.tables["communication_messages"]) == 1
    assert _counters_ok(second)


# ------------------------------------------------------------ rutas heredadas de Gmail
def test_sync_all_hereda_exclusiones_de_la_inicial(brain):
    """R6 (/gmail/sync-all) y R7 llaman a sync_gmail_page sin exclusiones."""
    fake = FakeGmail()
    db = FakeSupabase({"gmail_sync_jobs": [_initial_job("acc-g", EXCLUDE)]})
    result = _run_gmail_page(fake, db)
    assert fake.full_ids() == ["m2"]
    assert result["skipped_excluded"] == 1


def test_sync_legado_hereda_exclusiones(brain):
    """R5 (/gmail/sync → sync_gmail_messages)."""
    fake = FakeGmail()
    db = FakeSupabase({"gmail_sync_jobs": [_initial_job("acc-g", EXCLUDE)]})
    result = _run_gmail_legacy(fake, db)
    assert fake.formats("m1") == ["metadata"]
    assert fake.full_ids() == ["m2"]
    assert result["skipped_excluded"] == 1 and result["inserted"] == 1


def test_sync_legado_acepta_exclusiones_explicitas(brain):
    fake, db = FakeGmail(), FakeSupabase({})
    result = _run_gmail_legacy(fake, db, exclude=EXCLUDE)
    assert fake.full_ids() == ["m2"]
    assert result["skipped_excluded"] == 1


def test_sync_legado_metadatos_vacios_no_descarga(brain):
    fake = FakeGmail(ids=["m2"], metadata_mode={"m2": "empty"})
    db = FakeSupabase({"gmail_sync_jobs": [_initial_job("acc-g", EXCLUDE)]})
    result = _run_gmail_legacy(fake, db)
    assert fake.full_ids() == []
    assert result["errors"] == 1 and result["error_details"][0]["code"] in REASONS


class _BrokenJobsDB(FakeSupabase):
    def table(self, name):
        if name == "gmail_sync_jobs":
            raise RuntimeError("consulta de preferencias caída")
        return super().table(name)


@pytest.mark.parametrize("runner", ["page", "legacy"])
def test_preferencia_ilegible_falla_cerrado(brain, runner):
    """Si no se puede leer la preferencia de exclusiones no se descarga nada."""
    fake, db = FakeGmail(), _BrokenJobsDB({})
    with pytest.raises(HTTPException) as caught:
        (_run_gmail_page if runner == "page" else _run_gmail_legacy)(fake, db)
    assert caught.value.status_code == 503
    assert caught.value.detail["code"] == "exclusion_policy_unavailable"
    assert fake.ops == []


def test_preferencia_malformada_falla_cerrado(brain):
    """metadata.exclude como texto (no lista) no puede convertirse en «sin exclusiones»."""
    job = _initial_job("acc-g", EXCLUDE)
    job["metadata"]["exclude"] = "social"
    fake, db = FakeGmail(), FakeSupabase({"gmail_sync_jobs": [job]})
    with pytest.raises(HTTPException) as caught:
        _run_gmail_page(fake, db)
    assert caught.value.status_code == 503
    assert fake.ops == []


def test_trabajo_legado_reanudado_hereda_exclusiones(brain):
    """R7: un trabajo gmail_sync_jobs antiguo (creado antes del cambio) reanudado al arrancar."""
    from app.services import gmail_sync_job_service as gjs

    fake = FakeGmail()
    db = FakeSupabase({"gmail_sync_jobs": [_initial_job("acc-g", EXCLUDE)]})
    job = {"id": "legacy-1", "account_id": "acc-g", "workspace_id": "w1", "mode": "incremental",
           "status": "running", "batch_size": 50, "query": None, "next_page_token": None,
           "process_cases": False, "metadata": {"created_from": "startup_resume"}}
    store = {"legacy-1": job}

    def update(job_id, values):
        store[job_id].update(values)
        return store[job_id]

    with mock.patch.object(gjs, "settings", SimpleNamespace(data_mutations_enabled=True)), \
            mock.patch.object(gjs, "_job_or_404", lambda job_id: dict(store[job_id])), \
            mock.patch.object(gjs, "_update_job", update), \
            mock.patch.object(gjs, "_storage", lambda: SimpleNamespace(client=db)), \
            mock.patch("app.api.auth.get_google_credentials_for_account", lambda *a, **k: None), \
            mock.patch.object(gmail_full_sync, "build", lambda *a, **k: fake), \
            mock.patch.object(gmail_full_sync, "OAuthStorage", lambda: _gmail_storage(db)), \
            mock.patch.object(gmail_full_sync, "_get_or_create_thread", lambda **_: {"id": "t1"}):
        gjs._run_sync_job("legacy-1")
    assert store["legacy-1"]["status"] == "completed"
    assert fake.full_ids() == ["m2"]
    assert store["legacy-1"]["messages_inserted"] == 1


def test_inicial_completada_visible_tras_muchas_incrementales():
    """La sincronización automática crea un trabajo guiado cada ciclo; la inicial no debe
    salir de la ventana de 30 trabajos (si sale, se pierde la herencia de exclusiones)."""
    from app.services import guided_import_job_service as gis

    newer = [
        {"id": f"inc-{n}", "account_id": "acc-g", "mode": "incremental", "status": "completed",
         "created_at": f"2026-11-{10 + n // 10:02d}T00:{n % 60:02d}:00+00:00",
         "metadata": {"guided_import": True, "guided_mode": "incremental"}}
        for n in range(40)
    ]
    # Orden de producción: más reciente primero; la inicial queda en la posición 41.
    db = FakeSupabase({"gmail_sync_jobs": newer + [_initial_job("acc-g", EXCLUDE)]})
    with mock.patch.object(gis, "_storage", lambda: SimpleNamespace(client=db)):
        found = gis._completed_initial_job("acc-g")
    assert found is not None and found["id"] == "job-initial-acc-g"


# ------------------------------------------------------------------------------ IMAP
HEADER_MARK = b"HEADER.FIELDS"
IMAP_MESSAGES = {
    "1": (EXCLUDED_FROM, EXCLUDED_SUBJECT),
    "2": (ALLOWED_FROM, ALLOWED_SUBJECT),
    "3": ("Papeleria Ejemplo <hola@papeleria-ejemplo.test>", "Pedido listo para recoger"),
}


def _imap_headers(uid: str) -> bytes:
    sender, subject = IMAP_MESSAGES[uid]
    return f"From: {sender}\r\nSubject: {subject}\r\n\r\n".encode()


def _imap_full(uid: str) -> bytes:
    sender, subject = IMAP_MESSAGES[uid]
    return (f"From: {sender}\r\nSubject: {subject}\r\nMessage-ID: <{uid}@ejemplo.test>\r\n"
            f"Content-Type: text/plain\r\n\r\ncuerpo {uid}\r\n").encode()


class FakeImap:
    """Espía IMAP: registra SELECT (y su modo) y los ítems exactos de cada UID FETCH."""

    def __init__(self, header_mode: str = "ok", target: str = "2"):
        self.header_mode, self.target = header_mode, target
        self.ops: list[tuple] = []

    def select(self, mailbox, readonly=False):
        self.ops.append(("SELECT", mailbox, readonly))
        return "OK", [b"3"]

    def logout(self):
        self.ops.append(("LOGOUT",))
        return "BYE", []

    def uid(self, command, uid_set, *items):
        spec = items[-1] if items else ""
        self.ops.append(("UID", command, uid_set, spec))
        if command != "FETCH":
            return "OK", [b""]
        uids = [u for u in str(uid_set).split(",") if u]
        if HEADER_MARK.decode() in spec:
            return self._headers(uids)
        out = []
        for u in uids:
            out.append((f"{u} (UID {u} FLAGS (\\Seen) BODY[] {{1}}".encode(), _imap_full(u)))
            out.append(b")")
        return "OK", out

    def _headers(self, uids):
        mode = self.header_mode
        if mode == "raises":
            raise OSError("conexión cortada")
        if mode == "no":
            return "NO", [b"servidor ocupado"]
        out = []
        for u in uids:
            block = _imap_headers(u)
            uid_label = u
            if u == self.target:
                if mode == "empty":
                    continue
                if mode == "missing":
                    continue
                if mode == "incomplete":
                    block = block[: block.index(b"\r\nSubject")]  # sin cierre de bloque
                if mode == "no_from":
                    block = block[block.index(b"Subject"):]
                if mode == "blank":
                    block = b"\r\n"
                if mode == "foreign_uid":
                    uid_label = "99"
                if mode == "no_uid":
                    out.append((f"{u} (BODY[HEADER.FIELDS (FROM SUBJECT)] {{1}}".encode(), block))
                    out.append(b")")
                    continue
                if mode == "duplicate":
                    out.append((f"{u} (UID {u} BODY[HEADER.FIELDS (FROM SUBJECT)] {{1}}".encode(),
                                _imap_headers("1")))
                    out.append(b")")
            out.append((f"{u} (UID {uid_label} BODY[HEADER.FIELDS (FROM SUBJECT)] {{1}}".encode(), block))
            out.append(b")")
        if mode == "empty" and not out:
            return "OK", []
        return "OK", out

    def __getattr__(self, name):  # store, expunge, copy, move, append...
        def record(*args, **kwargs):
            self.ops.append((name.upper(), args, kwargs))
            return "OK", []
        return record

    def fetch_items(self, kind):
        found = []
        for op in self.ops:
            if op[0] == "UID" and op[1] == "FETCH":
                is_header = HEADER_MARK.decode() in op[3]
                if (kind == "header") == is_header:
                    found.extend(str(op[2]).split(","))
        return found


IMAP_PROVIDERS = ["gmail_imap", "yahoo", "icloud"]


def _run_imap(fake, db, provider, uids=("1", "2"), exclude=EXCLUDE):
    refs = [yahoo_import.encode_yahoo_ref("INBOX", u) for u in uids]
    with mock.patch.object(yahoo_import, "OAuthStorage", lambda: SimpleNamespace(client=db)), \
            mock.patch.object(yahoo_import, "_prepare_imap_secret", lambda a, p, **_: (a, p)), \
            mock.patch.object(yahoo_import, "_open_mailbox_client", lambda *a, **k: fake), \
            mock.patch.object(yahoo_import, "_get_or_create_thread", lambda **_: {"id": "t1"}):
        return yahoo_import.sync_yahoo_page(
            account={"id": "acc-i", "email": "persona@correo.test"}, app_password="x", refs=refs,
            offset=0, mailbox_provider=provider, exclude=exclude,
        )


@pytest.mark.parametrize("provider", IMAP_PROVIDERS)
def test_imap_excluido_no_pide_cuerpo(brain, provider):
    fake, db = FakeImap(), FakeSupabase({})
    result = _run_imap(fake, db, provider)
    assert "1" not in fake.fetch_items("full")         # CA-1 / CA-2 (BODY[] trae adjuntos)
    assert fake.fetch_items("full") == ["2"]           # CA-3
    assert sorted(fake.fetch_items("header")) == ["1", "2"]
    assert (result["inserted"], result["skipped_excluded"], result["errors"]) == (1, 1, 0)
    rows = db.tables["communication_messages"]
    assert [r["external_message_id"] for r in rows] == [f"{provider}:INBOX:2"]
    assert rows[0]["subject"] == ALLOWED_SUBJECT
    assert _counters_ok(result)


@pytest.mark.parametrize("provider", IMAP_PROVIDERS)
@pytest.mark.parametrize("mode", ["no", "empty", "missing", "incomplete", "no_from", "blank",
                                  "foreign_uid", "no_uid", "duplicate", "raises"])
def test_imap_metadatos_insuficientes_no_autorizan(brain, provider, mode):
    fake, db = FakeImap(header_mode=mode, target="2"), FakeSupabase({})
    result = _run_imap(fake, db, provider, uids=("2", "3"))
    full = fake.fetch_items("full")
    assert "2" not in full                              # CA-4 / CA-5
    if mode in {"no", "raises"}:
        assert full == []                               # todo el lote sin metadatos
        assert result["errors"] == 2
    else:
        assert full == ["3"]                            # el resto del lote sigue intacto
        assert result["errors"] == 1 and result["inserted"] == 1
    assert all(d.get("code") in REASONS for d in result["error_details"])
    assert _counters_ok(result)


@pytest.mark.parametrize("provider", IMAP_PROVIDERS)
def test_imap_originales_intactos_y_reejecucion(brain, provider):
    db = FakeSupabase({})
    fake1 = FakeImap()
    first = _run_imap(fake1, db, provider, uids=("1", "2", "3"))
    fake2 = FakeImap()
    second = _run_imap(fake2, db, provider, uids=("1", "2", "3"))
    for fake in (fake1, fake2):
        kinds = {op[0] for op in fake.ops}
        assert kinds <= {"SELECT", "UID", "LOGOUT"}     # CA-10: sin STORE/EXPUNGE/MOVE/COPY
        assert all(op[2] is True for op in fake.ops if op[0] == "SELECT")
        assert all("PEEK" in op[3] for op in fake.ops if op[0] == "UID" and op[1] == "FETCH")
    assert first["inserted"] == 2 and second["inserted"] == 0
    assert (second["duplicates"], second["skipped_excluded"]) == (2, 1)
    assert fake2.fetch_items("full") == []
    ids = sorted(r["external_message_id"] for r in db.tables["communication_messages"])
    assert ids == [f"{provider}:INBOX:2", f"{provider}:INBOX:3"]
    subjects = {r["external_message_id"]: r["subject"] for r in db.tables["communication_messages"]}
    assert subjects[f"{provider}:INBOX:3"] == IMAP_MESSAGES["3"][1]  # CA-9: UID ↔ mensaje
    assert _counters_ok(second)


@pytest.mark.parametrize("provider", IMAP_PROVIDERS)
def test_imap_sin_exclusiones_flujo_actual(brain, provider):
    fake, db = FakeImap(), FakeSupabase({})
    result = _run_imap(fake, db, provider, exclude=[])
    assert fake.fetch_items("header") == []
    assert sorted(fake.fetch_items("full")) == ["1", "2"]
    assert result["inserted"] == 2


# ------------------------------------------------------------------- Microsoft Graph
GRAPH_MESSAGES = {
    "g1": ("noreply@youtube.com", "YouTube", EXCLUDED_SUBJECT),
    "g2": ("ventas@ferreteria-ejemplo.test", "Ferreteria Ejemplo", ALLOWED_SUBJECT),
}


class FakeGraph:
    def __init__(self, head_mode: str = "ok"):
        self.head_mode = head_mode
        self.calls: list[tuple[str, str]] = []

    def __call__(self, _account, url, params=None):
        select = (params or {}).get("$select", "")
        mid = url.rsplit("/", 1)[-1]
        self.calls.append((mid, select))
        address, name, subject = GRAPH_MESSAGES[mid]
        base = {"id": mid, "subject": subject, "from": {"emailAddress": {"address": address, "name": name}}}
        if select == microsoft_import.MICROSOFT_HEADER_SELECT:
            mode = self.head_mode
            if mode == "raises":
                raise RuntimeError("Graph 503 simulado")
            if mode == "empty":
                return {}
            if mode == "mismatch":
                return {**base, "id": "otro"}
            if mode == "no_id":
                return {k: v for k, v in base.items() if k != "id"}
            if mode == "no_from":
                return {"id": mid, "subject": subject}
            if mode == "blank_from":
                return {**base, "from": {"emailAddress": {"address": "", "name": ""}}}
            return base
        return {**base, "body": {"contentType": "text", "content": "cuerpo"}, "bodyPreview": "cuerpo",
                "hasAttachments": False, "isRead": False, "conversationId": f"c-{mid}"}

    def full_ids(self):
        return [m for m, s in self.calls if s == microsoft_import.MICROSOFT_SELECT]

    def head_ids(self):
        return [m for m, s in self.calls if s == microsoft_import.MICROSOFT_HEADER_SELECT]


def _run_graph(fake, db, ids=("g1", "g2"), exclude=EXCLUDE):
    refs = [microsoft_import.encode_microsoft_ref("inbox", m) for m in ids]
    with mock.patch.object(microsoft_import, "OAuthStorage", lambda: SimpleNamespace(client=db)), \
            mock.patch.object(microsoft_import, "_graph_get_with_refresh", fake), \
            mock.patch.object(microsoft_import, "_get_or_create_thread", lambda **_: {"id": "t1"}):
        return microsoft_import.sync_microsoft_page(
            account={"id": "acc-m", "email": "persona@outlook.test"}, refs=refs, offset=0, exclude=exclude,
        )


def test_graph_excluido_no_pide_cuerpo(brain):
    fake, db = FakeGraph(), FakeSupabase({})
    result = _run_graph(fake, db)
    assert fake.head_ids() == ["g1", "g2"]
    assert fake.full_ids() == ["g2"]                   # CA-1 / CA-3
    assert (result["inserted"], result["skipped_excluded"], result["errors"]) == (1, 1, 0)
    assert _counters_ok(result)


@pytest.mark.parametrize("mode", ["empty", "mismatch", "no_id", "no_from", "blank_from", "raises"])
def test_graph_metadatos_insuficientes_no_autorizan(brain, mode):
    fake, db = FakeGraph(head_mode=mode), FakeSupabase({})
    result = _run_graph(fake, db, ids=("g2",))
    assert fake.full_ids() == []                       # CA-4 / CA-5
    assert result["errors"] == 1 and result["inserted"] == 0
    assert result["error_details"][0]["code"] in REASONS
    assert _counters_ok(result)


def test_graph_sin_exclusiones_flujo_actual(brain):
    fake, db = FakeGraph(), FakeSupabase({})
    result = _run_graph(fake, db, exclude=[])
    assert fake.head_ids() == [] and fake.full_ids() == ["g1", "g2"]
    assert result["inserted"] == 2


def test_graph_solo_lectura():
    """CA-10: el importador de Graph solo usa GET (sin PATCH/DELETE/move/copy)."""
    for name in ("app/services/microsoft_import.py", "app/services/microsoft_oauth.py"):
        source = (BACKEND / name).read_text(encoding="utf-8")
        for forbidden in ("httpx.patch", "httpx.delete", "httpx.put", "/move", "/copy", '"PATCH"', '"DELETE"'):
            assert forbidden not in source, (name, forbidden)


# ------------------------------------------------- autorrevisión adversarial (P1)
def _run_job(db, fake, job_extra=None, pages=1):
    from app.services import gmail_sync_job_service as gjs

    job = {"id": "legacy-2", "account_id": "acc-g", "workspace_id": "w1", "mode": "incremental",
           "status": "running", "batch_size": 50, "query": None, "next_page_token": None,
           "process_cases": False, "max_retries": 1, "metadata": {}, **(job_extra or {})}
    store = {"legacy-2": job}
    resolve_calls = []
    real_resolve = gmail_full_sync.resolve_exclusions
    remaining = {"pages": pages}

    def resolve(client, account_id, explicit):
        resolve_calls.append(explicit)
        return real_resolve(client, account_id, explicit)

    real_page = gmail_full_sync.sync_gmail_page

    def page(**kwargs):
        result = real_page(**kwargs)
        remaining["pages"] -= 1
        if remaining["pages"] > 0:
            result = {**result, "has_more": True, "next_page_token": f"p{remaining['pages']}"}
        return result

    def update(job_id, values):
        store[job_id].update(values)
        return store[job_id]

    with mock.patch.object(gjs, "settings", SimpleNamespace(data_mutations_enabled=True)), \
            mock.patch.object(gjs, "_job_or_404", lambda job_id: dict(store[job_id])), \
            mock.patch.object(gjs, "_update_job", update), \
            mock.patch.object(gjs, "_storage", lambda: SimpleNamespace(client=FakeSupabase({}))), \
            mock.patch.object(gjs, "record_incident", lambda **_: None), \
            mock.patch.object(gjs.time, "sleep", lambda *_: None), \
            mock.patch.object(gjs, "sync_gmail_page", page), \
            mock.patch("app.api.auth.get_google_credentials_for_account", lambda *a, **k: None), \
            mock.patch.object(gmail_full_sync, "resolve_exclusions", resolve), \
            mock.patch.object(gmail_full_sync, "build", lambda *a, **k: fake), \
            mock.patch.object(gmail_full_sync, "OAuthStorage", lambda: _gmail_storage(db)), \
            mock.patch.object(gmail_full_sync, "_get_or_create_thread", lambda **_: {"id": "t1"}):
        gjs._run_sync_job("legacy-2")
    return store["legacy-2"], resolve_calls


def test_trabajo_resuelve_preferencia_en_cada_pagina(brain):
    """Sin caché en memoria: cada página vuelve a leer la preferencia heredada."""
    db = FakeSupabase({"gmail_sync_jobs": [_initial_job("acc-g", EXCLUDE)]})
    fake = FakeGmail()
    job, calls = _run_job(db, fake, pages=2)
    assert calls == [None, None]
    assert job["status"] == "completed"
    assert "m1" not in fake.full_ids()


def test_trabajo_con_preferencia_ilegible_no_descarga(brain):
    fake = FakeGmail()
    job, _ = _run_job(_BrokenJobsDB({}), fake)
    assert fake.ops == []
    assert job["status"] == "failed"
    assert "exclusion_policy_unavailable" in str(job["last_error"])


def test_guiada_no_convierte_exclude_malformado_en_sin_exclusiones():
    """_run_job pasaba list(metadata.exclude): un texto «social» se volvía letras y
    clean_exclude lo dejaba vacío (falla abierta). Ahora usa exclusions_from_job."""
    from app.services import guided_import_job_service as gis
    from app.services.import_exclusion_policy import ExclusionPolicyError, exclusions_from_job

    source = (BACKEND / "app/services/guided_import_job_service.py").read_text(encoding="utf-8")
    assert 'list((job.get("metadata") or {}).get("exclude") or [])' not in source
    assert source.count("exclude=exclusions_from_job(job)") == 4
    assert gis.exclusions_from_job is exclusions_from_job
    with pytest.raises(ExclusionPolicyError):
        exclusions_from_job({"metadata": {"exclude": "social"}})


def test_rutas_heredadas_no_fuerzan_lista_vacia():
    """Ninguna ruta heredada puede pasar exclude=[] (eso anularía la herencia)."""
    for name in ("app/api/gmail.py", "app/services/gmail_sync_job_service.py", "main.py",
                 "app/services/automatic_mail_scheduler.py"):
        source = (BACKEND / name).read_text(encoding="utf-8")
        assert "exclude=[]" not in source and "exclude=None" not in source, name
