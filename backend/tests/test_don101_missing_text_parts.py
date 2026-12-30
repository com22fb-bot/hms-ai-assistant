"""DON-101: si BODY.PEEK[parte] no trae la parte de texto, se recupera con BODY.PEEK[] parcial."""
from __future__ import annotations

from app.services import imap_structure as st
from tests.imap_fake import FakeImapServer

MAIL = (
    b"From: a@example.com\r\nSubject: hola\r\nContent-Type: text/plain; charset=utf-8\r\n"
    b"Content-Transfer-Encoding: quoted-printable\r\n\r\nHola=20mundo\r\n"
)


class _DropSections:
    def __init__(self, base):
        self.base = base
        self.specs: list[str] = []

    def uid(self, command, *args):
        spec = str(args[-1])
        self.specs.append(spec)
        if "BODY.PEEK[1]" in spec and "BODYSTRUCTURE" not in spec:
            return "OK", [b"1 (UID 1)"]
        return self.base.uid(command, *args)


def test_missing_text_part_is_recovered_from_partial_full_body():
    client = _DropSections(FakeImapServer({"1": MAIL}))
    out = st.fetch_sections(client, "1", ["1"])
    assert b"Hola=20mundo" in out["1"]
    assert any("BODY.PEEK[]<0." in spec for spec in client.specs)


def test_present_text_part_does_not_request_full_body():
    base = FakeImapServer({"1": MAIL})
    out = st.fetch_sections(base, "1", ["1"])
    assert out["1"]
    assert not any(spec.endswith("BODY.PEEK[])") or "BODY.PEEK[]<" in spec for _uid, spec in base.fetched_items())
