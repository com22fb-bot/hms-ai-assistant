"""P5 (2026-12-07): importación y exclusiones — enviados nunca se descartan y el
conteo de excluidos se conserva en el trabajo.

UNITARIAS. Datos sintéticos (*.test), sin red, sin buzones reales, FakeSupabase.
Reutiliza los espías de P1 (tests/test_p1_compuerta_exclusiones.py).
"""
from __future__ import annotations

import os
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_SECRET_KEY", "test-secret-key-not-real")
os.environ.setdefault("OAUTH_ENCRYPTION_KEY", "test-oauth-encryption-key-32chars!!")

import pytest

from app.services import import_categories as ic
from app.services import microsoft_import, yahoo_import
from tests.fake_supabase import FakeSupabase
from tests.imap_fake import FakeImapServer
from tests.test_p1_compuerta_exclusiones import (  # noqa: F401  (fixture brain)
    EXCLUDE, FakeGmail, _initial_job, _run_job, brain,
)

pytestmark = pytest.mark.unit

PROMO_SUBJECT = "Re: Promocion de tu plan, quiero cancelar"
PROMO_EXCLUDE = ["promos"]


def test_skip_message_no_descarta_enviados(brain):
    sender = "Persona <persona@gmail.test>"
    assert ic.skip_message(PROMO_EXCLUDE, sender, PROMO_SUBJECT, ["INBOX"]) is True   # control: recibido
    assert ic.skip_message(PROMO_EXCLUDE, sender, PROMO_SUBJECT, ["SENT"]) is False
    assert ic.skip_message(PROMO_EXCLUDE, sender, PROMO_SUBJECT, ["YAHOO", "sent"]) is False


def _full(uid: str) -> bytes:
    return (f"From: Persona <persona@correo.test>\r\nTo: Tienda <ofertas@tienda.test>\r\n"
            f"Subject: {PROMO_SUBJECT}\r\nMessage-ID: <{uid}@correo.test>\r\n"
            f"Content-Type: text/plain\r\n\r\ncuerpo {uid}\r\n").encode()


class _Imap(FakeImapServer):
    HEADER = "HEADER.FIELDS"

    def __init__(self):
        super().__init__({"5": _full("5")}, flags={"5": "\\Seen"})

    def uid(self, command, uid_set, *items):
        spec = items[-1] if items else ""
        if command == "FETCH" and self.HEADER in spec:
            self.ops.append(("UID", command, uid_set, spec))
            block = _full("5").split(b"\r\n\r\n")[0] + b"\r\n\r\n"
            return "OK", [(f"5 (UID 5 BODY[HEADER.FIELDS (FROM SUBJECT)] {{1}}".encode(), block), b")"]
        return super().uid(command, uid_set, *items)

    def list(self, *a, **k):
        return "OK", [b'(\\HasNoChildren) "/" "INBOX"', b'(\\HasNoChildren \\Sent) "/" "Elementos enviados"']


def _imap(folder, exclude):
    db = FakeSupabase({})
    refs = [yahoo_import.encode_yahoo_ref(folder, "5")]
    with mock.patch.object(yahoo_import, "OAuthStorage", lambda: SimpleNamespace(client=db)), \
            mock.patch.object(yahoo_import, "_prepare_imap_secret", lambda a, p, **_: (a, p)), \
            mock.patch.object(yahoo_import, "_open_mailbox_client", lambda *a, **k: _Imap()), \
            mock.patch.object(yahoo_import, "_get_or_create_thread", lambda **_: {"id": "t1"}):
        result = yahoo_import.sync_yahoo_page(account={"id": "acc-i", "email": "persona@correo.test"},
                                              app_password="x", refs=refs, offset=0,
                                              mailbox_provider="yahoo", exclude=exclude)
    return result, db


@pytest.mark.parametrize("folder", ["Sent", "Elementos enviados"])
def test_imap_enviado_no_se_descarta(brain, folder):
    result, db = _imap(folder, PROMO_EXCLUDE)
    assert (result["inserted"], result["skipped_excluded"], result["errors"]) == (1, 0, 0)
    assert db.tables["communication_messages"][0]["direction"] == "outbound"


def test_imap_recibido_igual_se_sigue_excluyendo(brain):
    result, db = _imap("INBOX", PROMO_EXCLUDE)
    assert (result["inserted"], result["skipped_excluded"]) == (0, 1)


def test_graph_compuerta_respeta_enviados(brain):
    head = {"id": "g1", "subject": PROMO_SUBJECT,
            "from": {"emailAddress": {"name": "Persona", "address": "persona@outlook.test"}}}
    with mock.patch.object(microsoft_import, "_graph_get_with_refresh", lambda *a, **k: head):
        sent = microsoft_import._graph_gate_decision({}, "g1", PROMO_EXCLUDE, ["MICROSOFT", "SENT"])
        inbox = microsoft_import._graph_gate_decision({}, "g1", PROMO_EXCLUDE, ["MICROSOFT", "INBOX"])
    assert sent.allowed and inbox.excluded


def test_trabajo_conserva_conteo_de_excluidos(brain):
    db = FakeSupabase({"gmail_sync_jobs": [_initial_job("acc-g", EXCLUDE)]})
    job, _ = _run_job(db, FakeGmail(), pages=2)
    assert job["status"] == "completed"
    assert job["metadata"].get("skipped_excluded", 0) >= 1
