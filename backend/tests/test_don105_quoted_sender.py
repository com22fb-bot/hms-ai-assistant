"""Cabeceras From completamente entre comillas (Yahoo) y casos adversarios."""
from __future__ import annotations

import base64
import os

import pytest

os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_SECRET_KEY", "test-secret-key-not-real")

from app.services import mail_insights
from app.services.classification_catalog.matching import sender_domain, sender_email
from app.services.gmail_sync import _format_sender
from app.services.mail_direction import normalize_address
from app.services.mail_insights import brand_for, build_insight
from app.services.microsoft_import import graph_address
from app.services.sender_identity import canonical_sender, format_sender, parse_sender
from scripts.backfill_quoted_senders import plan_changes, repair_participants, repaired_sender, write_backup


def b64(text: str, charset: str = "utf-8") -> str:
    return f"=?{charset}?B?{base64.b64encode(text.encode(charset)).decode('ascii')}?="


@pytest.mark.parametrize(
    "raw,name,address",
    [
        ('"Integración Sensorial <sensorial@example.test>"', "Integración Sensorial", "sensorial@example.test"),
        ('"Seguimiento de envíos <seguimiento@example.test>"', "Seguimiento de envíos", "seguimiento@example.test"),
        ('"Pérez, Juan <juan@example.test>"', "Pérez, Juan", "juan@example.test"),
        ('"Amazon.com <orders@example.test>"', "Amazon.com", "orders@example.test"),
        ('"<solo@example.test>"', "", "solo@example.test"),
        ('"=?utf-8?Q?Jos=C3=A9_P=C3=A9rez?= <jose@example.test>"', "José Pérez", "jose@example.test"),
        ('"' + b64("María López") + ' <maria@example.test>"', "María López", "maria@example.test"),
        ('"' + b64("Compañía", "iso-8859-1") + ' <contacto@example.test>"', "Compañía", "contacto@example.test"),
        ('"=?utf-8?Q?Mar=C3=ADa?= =?utf-8?Q?_L=C3=B3pez?= <maria@example.test>"', "María López", "maria@example.test"),
    ],
)
def test_wrapped_sender_roundtrip_and_summary(raw, name, address):
    identity = parse_sender(raw)
    assert identity.trusted
    assert (identity.display_name, identity.email) == (name, address)
    stored = _format_sender(raw)
    assert parse_sender(stored).email == address
    assert parse_sender(stored).display_name == name
    assert canonical_sender(stored) == stored
    assert sender_email(stored) == address
    assert sender_domain(stored) == address.rsplit("@", 1)[1]
    if name:
        assert brand_for(raw) == name
        assert brand_for(stored) == name
        message = {"sender": raw, "subject": "Reunión", "body_text": "¿Nos vemos mañana para revisar el documento?", "direction": "inbound"}
        insight = build_insight(message)
        assert insight["facts"]["brand"] == name
        assert all(name in text for text in insight["main_idea"].values()), insight["main_idea"]


@pytest.mark.parametrize(
    "name",
    [
        "aviso@banamex.com <x>",
        "aviso@banamex.com",
        "Soporte ceo@banamex.com",
        "soporte@real.test",
        "aviso＠banamex.com",
        "aviso﹫banamex.com",
        "=?utf-8?Q?aviso=40banamex.com?=",
        b64("aviso@banamex.com"),
        b64("aviso＠banamex.com"),
        "Aviso" + b64("@banamex.com"),
    ],
)
def test_wrapped_name_with_an_address_never_becomes_identity(name):
    raw = f'"{name} <x@atacante.test>"'
    identity = parse_sender(raw)
    assert not identity.trusted and identity.email == ""
    stored = canonical_sender(raw)
    assert parse_sender(stored).email == ""
    assert not sender_email(stored)
    assert not sender_domain(stored)
    assert "banamex" not in brand_for(raw).lower()
    assert "banamex" not in brand_for(stored).lower()


@pytest.mark.parametrize(
    "raw",
    [
        '"Ana" <a@example.test>, "Luis" <b@example.test>',
        '"Ana <a@example.test>", "Luis <b@example.test>"',
        '"Ana <a@example.test> Luis <b@example.test>"',
        '"Ana <a@example.test,b@example.test>"',
        '"Ana <a@example.test;b@example.test>"',
        '"Ana <a@b@example.test>"',
        '"Ana <a@example.test>" <b@example.test>"',
        '"grupo: Ana <a@example.test>;"',
        '"grupo: <a@example.test>"',
        '"Ana <a@example.test>" <b@example.test>',
        '"Ana <a@[127.0.0.1]>"',
        '"Ana <a@localhost>"',
        '"Ana <a..b@example.test>"',
        '"Ana <a@-example.test>"',
        '"Ana <@example.test>"',
        '"Ana <a@example.test.>"',
        '"Ana <"a"@example.test>"',
        '"Ana (comentario) <a@example.test>"',
        '""Ana <a@example.test>""',
        '"Ana <a@example.test>\r\nBcc: b@example.test"',
        '"Ana\nLuis <a@example.test>"',
        '"Ana\x00 <a@example.test>"',
        '"Ana\u202e <a@example.test>"',
        '"Ana\u200b <a@example.test>"',
        '"' + b64("Ana\r\nBcc: b@example.test") + ' <a@example.test>"',
        '"' + b64("Ana <b@example.test>") + ' <a@example.test>"',
        '"' + b64("Ana\u202e") + ' <a@example.test>"',
        '"' + b64(b64("=?" ) + "x") + ' <a@example.test>"',
        '"=?utf-8?B?!!!!?= <a@example.test>"',
        '"=?unknown-charset?Q?Ana?= <a@example.test>"',
        '"=?utf-8?Q?Ana?= =?broken <a@example.test>"',
        '"Ana <=?utf-8?Q?a=40example.test?=>"',
        '"' + b64("Ana <a@example.test>") + '"',
        '"' + b64('"Ana <a@example.test>"') + ' <b@example.test>"',
    ],
)
def test_ambiguous_or_invalid_wrapped_senders_are_rejected(raw):
    identity = parse_sender(raw)
    if raw == '"Ana <a@example.test>" <b@example.test>':
        # Cabecera RFC 5322 normal: la única dirección real es la exterior.
        assert identity.email == "b@example.test"
        return
    assert identity.email == "", (raw, identity)
    assert not identity.trusted
    stored = canonical_sender(raw)
    assert parse_sender(stored).email == "", (raw, stored, parse_sender(stored))


@pytest.mark.parametrize(
    "raw",
    [
        '"aviso@banamex.com" <x@atacante.test>',
        '"aviso@banamex.com, Soporte" <x@atacante.test>',
        '"Soporte ceo@banamex.com" <x@atacante.test>',
        "=?utf-8?Q?aviso=40banamex.com?= <x@atacante.test>",
        b64("aviso＠banamex.com") + " <x@atacante.test>",
        '"aviso＠banamex.com" <x@atacante.test>',
    ],
)
def test_standard_header_keeps_only_real_address(raw):
    for value in (raw, canonical_sender(raw)):
        assert parse_sender(value).email == "x@atacante.test", (value, parse_sender(value))
        assert sender_email(value) == "x@atacante.test"
        assert brand_for(value) == "x@atacante.test"


@pytest.mark.parametrize("graph_email", ["", "invalid", "a@example.test, b@example.test"])
@pytest.mark.parametrize(
    "name",
    [
        "Banco <aviso@banamex.com>",
        '"Banco <aviso@banamex.com>"',
        "<aviso@banamex.com>",
        "aviso@banamex.com",
        "=?utf-8?Q?Banco_=3Caviso=40banamex.com=3E?=",
    ],
)
def test_display_only_graph_sender_never_acquires_an_address(name, graph_email):
    stored = graph_address({"emailAddress": {"name": name, "address": graph_email}})
    for _ in range(3):
        assert parse_sender(stored).email == "", (stored, parse_sender(stored))
        assert not sender_email(stored)
        stored = canonical_sender(stored) if stored else stored


def test_graph_with_real_address_ignores_display_name():
    stored = graph_address({"emailAddress": {"name": "Banco <aviso@banamex.com>", "address": "x@atacante.test"}})
    assert parse_sender(stored).email == "x@atacante.test"
    assert sender_domain(stored) == "atacante.test"


def test_display_name_does_not_authenticate_brand_or_owner():
    raw = '"Banamex <x@atacante.test>"'
    identity = parse_sender(raw)
    assert identity.email == "x@atacante.test"
    assert identity.domain == "atacante.test"
    assert normalize_address(raw) == "x@atacante.test"
    invoice = build_insight({"sender": raw, "subject": "Pago", "body_text": "Hola, te escribo para confirmar la reunión del viernes.", "direction": "inbound"})
    assert invoice["facts"]["brand"] == "Banamex"  # texto visible; la identidad sigue siendo el dominio real
    assert brand_for('"Persona <aviso@bbva.mx>"') == "BBVA"


def test_multiple_addresses_have_no_summary_identity():
    raw = '"Ana <a@atacante.test>, Luis <b@banamex.com>"'
    assert parse_sender(raw).email == ""
    assert brand_for(raw) == ""
    insight = build_insight({"sender": raw, "subject": "Reunión", "body_text": "¿Nos vemos mañana para revisar el documento?", "direction": "inbound"})
    assert not insight["facts"]["brand"]
    assert mail_insights._SOMEONE["es"] in insight["main_idea"]["es"]


def test_invisible_characters_are_not_shown_in_summary():
    raw = '"Ana\u202e Pérez" <a@example.test>'
    assert "\u202e" not in brand_for(raw)


def test_backfill_plan_is_idempotent_and_preserves_other_participants():
    old = '"Ana <ana@example.test>"'
    bad = '"aviso@banamex.com <x@atacante.test>"'
    messages = [
        {"id": "m1", "thread_id": "t1", "provider": "yahoo", "sender": old},
        {"id": "m2", "thread_id": "t2", "provider": "yahoo", "sender": bad},
        {"id": "m3", "thread_id": "t3", "provider": "microsoft", "sender": old},
        {"id": "m4", "thread_id": "t4", "provider": "yahoo", "sender": "Luis <luis@example.test>"},
    ]
    threads = [
        {"id": "t1", "participants": old + ", yo@example.test"},
        {"id": "t2", "participants": bad},
        {"id": "t3", "participants": old},
        {"id": "t4", "participants": "Luis <luis@example.test>"},
    ]
    plan = plan_changes(messages, threads)
    assert plan == {
        "communication_messages": [{"id": "m1", "old": old, "new": "Ana <ana@example.test>"}],
        "communication_threads": [{"id": "t1", "old": old + ", yo@example.test", "new": "Ana <ana@example.test>, yo@example.test"}],
    }
    messages[0]["sender"] = plan["communication_messages"][0]["new"]
    threads[0]["participants"] = plan["communication_threads"][0]["new"]
    assert plan_changes(messages, threads) == {"communication_messages": [], "communication_threads": []}
    assert repaired_sender(format_sender("Ana <ana@example.test>", "")) == format_sender("Ana <ana@example.test>", "")
    embedded = "prefijo" + old
    assert repair_participants(embedded, {old: "Ana <ana@example.test>"}) == embedded


def test_backup_is_private_and_never_overwritten(tmp_path):
    path = tmp_path / "backup.json"
    write_backup(str(path), "account", {"communication_messages": []})
    assert path.stat().st_mode & 0o777 == 0o600
    original = path.read_text()
    with pytest.raises(FileExistsError):
        write_backup(str(path), "other", {})
    assert path.read_text() == original
