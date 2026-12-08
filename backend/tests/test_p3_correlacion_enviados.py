"""P3 (2026-12-07): correlación Recibido↔Enviado — C02/H05, C04 y C05/H19.

UNITARIAS. Datos sintéticos (*.test), sin red, sin buzones reales y sin BD real
(FakeSupabase en memoria). Cada prueba falla en main (b4a7270) y pasa con el fix.
"""
from __future__ import annotations

import os
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("SUPABASE_URL", "http://127.0.0.1:9")
os.environ.setdefault("SUPABASE_SECRET_KEY", "dummy-unit-test")
os.environ.setdefault("OAUTH_ENCRYPTION_KEY", "test-oauth-encryption-key-32chars!!")
os.environ["BRAIN_V1_ENABLED"] = "0"

import pytest

from app.services import case_engine as ce
from app.services import oauth_storage as os_mod
from app.services import safe_case_classifier as scc
from app.services import yahoo_import
from tests.fake_supabase import FakeSupabase, _Query
from tests.imap_fake import FakeImapServer

pytestmark = pytest.mark.unit

ACC_G = {"id": "acc-g", "workspace_id": "W", "provider": "google", "email": "persona@gmail.test", "status": "active"}
ACC_Y = {"id": "acc-y", "workspace_id": "W", "provider": "yahoo", "email": "persona@yahoo.test", "status": "active"}
ACC_X = {"id": "acc-x", "workspace_id": "OTRO", "provider": "google", "email": "ajeno@gmail.test", "status": "active"}


@pytest.fixture
def ordered(monkeypatch):
    """FakeSupabase.order() es no-op; aquí reproduce ORDER BY y limit reales."""
    orig = _Query.execute

    def _order(self, col, desc=False, **_k):
        self._order_spec = (col, desc)
        return self

    def _execute(self):
        res = orig(self)
        spec = getattr(self, "_order_spec", None)
        if spec and self.op == "select" and isinstance(res.data, list):
            res.data.sort(key=lambda r: str(r.get(spec[0]) or ""), reverse=spec[1])
        return res

    monkeypatch.setattr(_Query, "order", _order)
    monkeypatch.setattr(_Query, "execute", _execute)


def _world(monkeypatch, messages, accounts=(ACC_G,), cases=(), links=()):
    rows = [{"case_processed": False, "triage_category": "unreviewed", "triage_reason": None, "triaged_at": None,
             "labels": [], "cc": [], "bcc": [], "references_header": [], "in_reply_to": None, "is_unread": False,
             **m} for m in messages]
    db = FakeSupabase({"communication_accounts": list(accounts), "communication_messages": rows,
                       "intelligent_cases": list(cases), "case_messages": list(links), "case_events": [],
                       "case_participants": [], "case_notifications": [], "organizational_patterns": []})

    class _Storage:
        client = db

        def get_account(self, account_id):
            return next((a for a in db.tables["communication_accounts"] if a["id"] == account_id), None)

    monkeypatch.setattr(os_mod, "OAuthStorage", lambda *a, **k: _Storage())
    return db


def _msg(db, mid):
    return next(r for r in db.tables["communication_messages"] if r["id"] == mid)


REQ = {"id": "m-req", "account_id": "acc-g", "thread_id": "T1", "provider": "google",
       "sender": "Proveedor <proveedor@empresa.test>", "recipients": [{"name": "", "email": "persona@gmail.test"}],
       "subject": "Solicitud de documentos", "body_text": "Por favor envíanos tu constancia fiscal.",
       "received_at": "2026-11-20T15:00:00+00:00", "labels": ["INBOX"], "direction": "inbound",
       "internet_message_id": "<req-1@empresa.test>"}
REP = {"id": "m-rep", "account_id": "acc-g", "thread_id": "T1", "provider": "google",
       "sender": "Persona <persona@gmail.test>", "recipients": [{"name": "", "email": "proveedor@empresa.test"}],
       "subject": "Re: Solicitud de documentos", "body_text": "Adjunto los documentos solicitados.",
       "received_at": "2026-11-21T10:00:00+00:00", "labels": ["SENT"], "direction": "outbound",
       "internet_message_id": "<rep-1@gmail.test>", "in_reply_to": "<req-1@empresa.test>",
       "references_header": ["<req-1@empresa.test>"]}


# ------------------------------------------------------------------ C04
def test_c04_respuesta_en_lote_distinto_que_su_solicitud(monkeypatch, ordered):
    """Histórico con lote menor que la bandeja: la respuesta (más reciente) entra
    sola al lote. Antes: 'enviado sin caso' para siempre y el caso esperaba al usuario."""
    # FakeSupabase aplica limit antes que order: la respuesta va primero en la tabla
    # para que sea la única del lote, como en producción con ORDER BY received_at DESC.
    db = _world(monkeypatch, [REP, REQ])
    result = scc.classify_pending_messages(account_id="acc-g", workspace_id="W", limit=1)
    assert result["processed"] == 2 and result["errors"] == 0
    cases = db.tables["intelligent_cases"]
    assert len(cases) == 1
    assert cases[0]["waiting_on"] == "external"
    assert cases[0]["status"] != "resolved"                      # una respuesta nunca cierra
    linked = {l["message_id"] for l in db.tables["case_messages"]}
    assert linked == {"m-req", "m-rep"}
    assert _msg(db, "m-rep")["triage_category"] == "waiting_external"


def test_c04_no_agrega_padres_de_otra_cuenta_ni_ya_procesados(monkeypatch, ordered):
    other = {**REQ, "id": "m-req-y", "account_id": "acc-y"}
    done = {**REQ, "id": "m-req-done", "case_processed": True, "internet_message_id": "<req-1@empresa.test>"}
    db = _world(monkeypatch, [other, done, REP], accounts=(ACC_G, ACC_Y))
    extra = scc._with_pending_parents(db, "acc-g", [dict(REP)])
    assert [m["id"] for m in extra] == ["m-rep"]


def test_c04_error_de_lectura_no_cambia_el_lote(monkeypatch):
    class Broken:
        def table(self, _):
            raise RuntimeError("red")
    assert scc._with_pending_parents(Broken(), "acc-g", [dict(REP)]) == [dict(REP)]


# ------------------------------------------------------------------ C05 / H19
def _case_y():
    return {"id": "case-1", "workspace_id": "W", "account_id": "acc-y", "status": "new",
            "primary_thread_id": "TY", "normalized_subject": "confirma tu cita",
            "last_activity_at": "2026-11-20T15:00:00+00:00"}


CITA = {"id": "y-req", "account_id": "acc-y", "thread_id": "TY", "sender": "Clínica <citas@clinica.test>",
        "subject": "Confirma tu cita", "body_text": "Favor de confirmar.", "received_at": "2026-11-20T15:00:00+00:00",
        "labels": ["YAHOO", "INBOX"], "direction": "inbound", "internet_message_id": "<cita-1@clinica.test>"}


def test_c05_respuesta_desde_otra_cuenta_del_workspace(monkeypatch):
    db = _world(monkeypatch, [CITA], accounts=(ACC_Y, ACC_G), cases=[_case_y()],
                links=[{"case_id": "case-1", "message_id": "y-req"}])
    found = ce._find_case_by_reply_ids(client=db, account_id="acc-g", workspace_id="W",
                                       reply_ids=["<cita-1@clinica.test>"], cross_account=True)
    assert found and found["id"] == "case-1"
    # L2 intacto: las cabeceras de un tercero (no enviado) no cruzan de buzón.
    assert ce._find_case_by_reply_ids(client=db, account_id="acc-g", workspace_id="W",
                                      reply_ids=["<cita-1@clinica.test>"]) is None


def test_c05_flujo_completo_enviado_desde_otra_cuenta(monkeypatch, ordered):
    rep = {"id": "g-rep", "account_id": "acc-g", "thread_id": "TG", "provider": "google",
           "sender": "Persona <persona@gmail.test>", "recipients": [{"name": "", "email": "citas@clinica.test"}],
           "subject": "Re: Confirma tu cita", "body_text": "Confirmo mi asistencia.",
           "received_at": "2026-11-21T10:00:00+00:00", "labels": ["SENT"], "direction": "outbound",
           "internet_message_id": "<rep-9@gmail.test>", "in_reply_to": "<cita-1@clinica.test>"}
    db = _world(monkeypatch, [{**CITA, "case_processed": True}, rep], accounts=(ACC_Y, ACC_G),
                cases=[_case_y()], links=[{"case_id": "case-1", "message_id": "y-req"}])
    scc.classify_pending_messages(account_id="acc-g", workspace_id="W", limit=10)
    assert {"case_id": "case-1", "message_id": "g-rep"}.items() <= next(
        l for l in db.tables["case_messages"] if l["message_id"] == "g-rep").items()
    assert db.tables["intelligent_cases"][0]["waiting_on"] == "external"


def test_c05_no_cruza_workspaces(monkeypatch):
    foreign = {**CITA, "account_id": "acc-x"}
    case = {**_case_y(), "workspace_id": "OTRO", "account_id": "acc-x"}
    db = _world(monkeypatch, [foreign], accounts=(ACC_G, ACC_X), cases=[case],
                links=[{"case_id": "case-1", "message_id": "y-req"}])
    assert ce._find_case_by_reply_ids(client=db, account_id="acc-g", workspace_id="W",
                                      reply_ids=["<cita-1@clinica.test>"], cross_account=True) is None


def test_c05_sin_workspace_solo_misma_cuenta(monkeypatch):
    db = _world(monkeypatch, [CITA], accounts=(ACC_Y, ACC_G), cases=[_case_y()],
                links=[{"case_id": "case-1", "message_id": "y-req"}])
    assert ce._find_case_by_reply_ids(client=db, account_id="acc-g", workspace_id=None,
                                      reply_ids=["<cita-1@clinica.test>"], cross_account=True) is None


def test_c05_cuenta_falsificada_en_fila_no_amplia(monkeypatch):
    """Una fila de cuentas con workspace distinto al pedido (respuesta manipulada) se ignora."""
    class Lying:
        def __init__(self, db):
            self.db = db

        def table(self, name):
            q = self.db.table(name)
            if name == "communication_accounts":
                class _Q:
                    def select(s, *a, **k): return s
                    def eq(s, *a, **k): return s
                    def execute(s):
                        return SimpleNamespace(data=[{"id": "acc-x", "workspace_id": "OTRO"}])
                return _Q()
            return q
    foreign = {**CITA, "account_id": "acc-x"}
    db = _world(monkeypatch, [foreign], accounts=(ACC_G, ACC_X), cases=[{**_case_y(), "account_id": "acc-x"}],
                links=[{"case_id": "case-1", "message_id": "y-req"}])
    assert ce._workspace_account_ids(Lying(db), "W", "acc-g") == {"acc-g"}


def test_c05_error_al_leer_cuentas_falla_cerrado():
    class Broken:
        def table(self, _):
            raise RuntimeError("red")
    assert ce._workspace_account_ids(Broken(), "W", "acc-g") == {"acc-g"}


# ------------------------------------------------------------------ C02 / H05
def _full(uid: str) -> bytes:
    return (f"From: Persona <persona@correo.test>\r\nTo: Tienda <ventas@tienda.test>\r\n"
            f"Subject: Re: pedido {uid}\r\nMessage-ID: <{uid}@correo.test>\r\n"
            f"Content-Type: text/plain\r\n\r\ncuerpo {uid}\r\n").encode()


class _ImapConCarpetas(FakeImapServer):
    def __init__(self, listing):
        super().__init__({"7": _full("7")}, flags={"7": "\\Seen"})
        self.listing = listing

    def list(self, *a, **k):
        self.ops.append(("LIST",))
        if isinstance(self.listing, Exception):
            raise self.listing
        return "OK", self.listing


def _run(fake, folder, db):
    refs = [yahoo_import.encode_yahoo_ref(folder, "7")]
    with mock.patch.object(yahoo_import, "OAuthStorage", lambda: SimpleNamespace(client=db)), \
            mock.patch.object(yahoo_import, "_prepare_imap_secret", lambda a, p, **_: (a, p)), \
            mock.patch.object(yahoo_import, "_open_mailbox_client", lambda *a, **k: fake), \
            mock.patch.object(yahoo_import, "_get_or_create_thread", lambda **_: {"id": "t1"}):
        return yahoo_import.sync_yahoo_page(account={"id": "acc-i", "email": "persona@correo.test"},
                                            app_password="x", refs=refs, offset=0, mailbox_provider="icloud",
                                            exclude=[])


@pytest.mark.parametrize("folder", ["Elementos enviados", "Gesendete Elemente"])
def test_c02_carpeta_sent_por_bandera_se_guarda_outbound(folder):
    listing = [b'(\\HasNoChildren) "/" "INBOX"', f'(\\HasNoChildren \\Sent) "/" "{folder}"'.encode()]
    db = FakeSupabase({})
    result = _run(_ImapConCarpetas(listing), folder, db)
    assert result["inserted"] == 1
    row = db.tables["communication_messages"][0]
    assert row["direction"] == "outbound"
    assert row["labels"] == ["ICLOUD", "SENT"]


def test_c02_list_falla_conserva_rol_por_nombre():
    db = FakeSupabase({})
    result = _run(_ImapConCarpetas(OSError("corte")), "Elementos enviados", db)
    assert result["inserted"] == 1
    assert db.tables["communication_messages"][0]["direction"] == "inbound"   # comportamiento previo


def test_c02_nombre_conocido_no_pide_list():
    fake = _ImapConCarpetas([])
    db = FakeSupabase({})
    _run(fake, "INBOX", db)
    assert ("LIST",) not in fake.ops


# ------------------------------------------------------------------ Revisión Bugbot #229
def test_c05_references_falsificado_no_cruza_buzones(monkeypatch, ordered):
    """Un tercero mete en References el id de un mensaje de otro buzón; el usuario
    responde (enviado con In-Reply-To al mensaje del tercero, sin caso). El enviado
    NO debe unirse al caso del otro buzón por ese id copiado."""
    rep = {"id": "g-rep2", "account_id": "acc-g", "thread_id": "TG2", "provider": "google",
           "sender": "Persona <persona@gmail.test>", "recipients": [{"name": "", "email": "x@tercero.test"}],
           "subject": "Re: Hola", "body_text": "Gracias.", "received_at": "2026-11-21T10:00:00+00:00",
           "labels": ["SENT"], "direction": "outbound", "internet_message_id": "<rep-10@gmail.test>",
           "in_reply_to": "<tercero-1@tercero.test>",
           "references_header": ["<cita-1@clinica.test>", "<tercero-1@tercero.test>"]}
    db = _world(monkeypatch, [{**CITA, "case_processed": True}, rep], accounts=(ACC_Y, ACC_G),
                cases=[_case_y()], links=[{"case_id": "case-1", "message_id": "y-req"}])
    scc.classify_pending_messages(account_id="acc-g", workspace_id="W", limit=10)
    assert not [l for l in db.tables["case_messages"] if l["message_id"] == "g-rep2"]


def test_c04_cadena_references_larga_no_desplaza_al_padre(monkeypatch, ordered):
    chain = [f"<viejo-{i}@empresa.test>" for i in range(300)]
    rep = {**REP, "references_header": chain + ["<req-1@empresa.test>"]}
    db = _world(monkeypatch, [rep, REQ])
    result = scc.classify_pending_messages(account_id="acc-g", workspace_id="W", limit=1)
    assert result["processed"] == 2
    assert {l["message_id"] for l in db.tables["case_messages"]} == {"m-req", "m-rep"}
