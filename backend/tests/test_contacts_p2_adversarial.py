"""P2 · Autorrevisión adversarial de CONTACTS_V1 F0/F1 (sintético, sin red, sin BD real).

Cada prueba reproduce un defecto encontrado en la revisión independiente del PR #219
(ya en main como eed3826) y falla sin la corrección de esta rama:

- D1 valores en memoria confiados: un ``account`` forjado (id de otra cuenta con el
  workspace propio) bastaba para escribir; ahora la cuenta se relee de la BD.
- D2 búsqueda que deja pasar todo: si la libreta propia llega sin el buzón del mensaje
  (consulta vacía), la dirección propia se registraba como contacto externo.
- D3 entrada forjada fuera de rango: un mensaje con >1000 destinatarios borraba los
  participantes previos y fallaba al insertar (registro a medias); ahora se valida
  todo antes de escribir.
- D4 enlace a alcance ajeno: ``decided_by`` aceptaba cualquier perfil, aunque no
  fuera miembro del workspace.
- D5 éxito presumido: si el UPDATE del alias no devolvía filas se respondía como si
  la decisión se hubiera guardado.
"""
from __future__ import annotations

import os

import pytest

os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_SECRET_KEY", "test-secret-key-not-real")
os.environ.setdefault("OAUTH_ENCRYPTION_KEY", "test-oauth-encryption-key-32chars!!")

from app.services import contact_registry_service as svc  # noqa: E402
from app.services.contact_registry_repository import (  # noqa: E402
    ContactRegistryError,
    ContactRegistryRepository,
)
from tests.contacts_fakes import ContactsFakeSupabase  # noqa: E402

WS, WS2 = "00000000-0000-4000-8000-0000000000a1", "00000000-0000-4000-8000-0000000000b2"
ACC_G = {"id": "acc-g", "workspace_id": WS, "provider": "google", "email": "usuario.sintetico@gmail.com"}
ACC_OTHER = {"id": "acc-o", "workspace_id": WS2, "provider": "google", "email": "otra.persona@gmail.com"}
MEMBER, OUTSIDER = "perfil-miembro", "perfil-ajeno"
NEW_TABLES = ("message_participants", "contact_addresses", "own_address_aliases")


def msg(mid, account, *, sender, to=(), direction="inbound"):
    return {"id": mid, "account_id": account["id"], "provider": account["provider"], "sender": sender,
            "recipients": [{"name": "", "email": e} for e in to], "cc": [], "bcc": [],
            "direction": direction, "received_at": "2026-11-01T10:00:00+00:00"}


@pytest.fixture()
def db():
    return ContactsFakeSupabase({
        "communication_accounts": [dict(ACC_G), dict(ACC_OTHER)],
        "workspace_members": [
            {"workspace_id": WS, "profile_id": MEMBER, "status": "active", "deleted_at": None},
            {"workspace_id": WS2, "profile_id": OUTSIDER, "status": "active", "deleted_at": None},
            {"workspace_id": WS, "profile_id": "perfil-invitado", "status": "invited", "deleted_at": None},
            {"workspace_id": WS, "profile_id": "perfil-suspendido", "status": "suspended", "deleted_at": None},
            {"workspace_id": WS, "profile_id": "perfil-removido", "status": "removed", "deleted_at": None},
            {"workspace_id": WS, "profile_id": "perfil-borrado", "status": "active",
             "deleted_at": "2026-11-30T00:00:00+00:00"},
        ],
    })


@pytest.fixture(autouse=True)
def on(monkeypatch):
    monkeypatch.setenv("CONTACTS_V1_ENABLED", "true")


def new_table_writes(db):
    return [c for c in db.writes() if c[0] in NEW_TABLES]


# ------------------------------------------------------------------ D1
def test_d1_cuenta_forjada_con_workspace_propio_no_escribe(db):
    forged = {**ACC_OTHER, "workspace_id": WS}            # id ajeno, workspace propio (en memoria)
    with pytest.raises(ContactRegistryError):
        svc.ContactRegistryService(db).record_message(WS, msg("m9", forged, sender="ana@cliente.test"), forged)
    assert new_table_writes(db) == []


def test_d1_cuenta_inexistente_no_escribe(db):
    ghost = {"id": "acc-fantasma", "workspace_id": WS, "provider": "google", "email": "usuario.sintetico@gmail.com"}
    with pytest.raises(ContactRegistryError):
        svc.ContactRegistryService(db).record_message(WS, msg("m1", ghost, sender="ana@cliente.test"), ghost)
    assert new_table_writes(db) == []


def test_d1_proveedor_sale_de_la_bd_no_del_dict(db):
    forged = {**ACC_G, "provider": "x" * 40}               # rompería el CHECK de provider
    svc.ContactRegistryService(db).record_message(WS, msg("m1", ACC_G, sender="ana@cliente.test"), forged)
    assert {r["provider"] for r in db.tables["message_participants"]} == {"google"}


def test_d1_buzon_sin_direccion_confiable_falla_cerrado(db):
    db.tables["communication_accounts"][0]["email"] = "no-es-un-correo"
    with pytest.raises(ContactRegistryError):
        svc.ContactRegistryService(db).record_message(
            WS, msg("m1", ACC_G, sender="ana@cliente.test", to=["usuario.sintetico@gmail.com"]), ACC_G)
    assert new_table_writes(db) == []


# ------------------------------------------------------------------ D2
def test_d2_libreta_propia_vacia_no_convierte_lo_propio_en_contacto(db, monkeypatch):
    repo = ContactRegistryRepository(db)
    monkeypatch.setattr(repo, "list_account_emails", lambda _ws: [])   # consulta que "no encontró nada"
    s = svc.ContactRegistryService(db, repo)
    with pytest.raises(ContactRegistryError):
        s.record_message(WS, msg("m1", ACC_G, sender="ana@cliente.test", to=["usuario.sintetico@gmail.com"]), ACC_G)
    assert new_table_writes(db) == []
    assert db.tables.get("contact_addresses", []) == []


# ------------------------------------------------------------------ D3
def test_d3_mensaje_con_mas_de_mil_destinatarios_no_deja_registro_a_medias(db):
    s = svc.ContactRegistryService(db)
    s.record_message(WS, msg("m1", ACC_G, sender="ana@cliente.test", to=["luis@cliente.test"]), ACC_G)
    before = sorted((r["role"], r["position"], r["address_norm"]) for r in db.tables["message_participants"])
    writes_before = len(db.writes())
    huge = [f"d{i}@masivo.test" for i in range(1001)]
    with pytest.raises(ContactRegistryError):
        s.record_message(WS, msg("m1", ACC_G, sender="ana@cliente.test", to=huge), ACC_G)
    after = sorted((r["role"], r["position"], r["address_norm"]) for r in db.tables["message_participants"])
    assert after == before and len(db.writes()) == writes_before


_OUT_OF_RANGE = [
    ("position", 1000), ("position", -1), ("position", True), ("position", "3"),
    ("role", "bcc2"), ("source", "otra"), ("direction", "lateral"),
    ("address_original", "a" * 999), ("display_name", "n" * 301), ("parse_reason", "r" * 65),
    ("parse_reason", ""), ("provider", "p" * 33), ("flags", ["f"] * 9), ("flags", "texto"),
    ("occurred_at", None), ("account_id", None),
]


@pytest.mark.parametrize("field,value", _OUT_OF_RANGE, ids=[f"{f}-{i}" for i, (f, _) in enumerate(_OUT_OF_RANGE)])
def test_d3_fila_fuera_de_rango_se_rechaza_antes_de_escribir(db, field, value):
    row = {"message_id": "m1", "workspace_id": WS, "account_id": "acc-g", "role": "from", "position": 0,
           "address_original": "ana@cliente.test", "address_norm": "ana@cliente.test", "display_name": None,
           "parse_status": "ok", "parse_reason": "ok", "source": "stored_sender", "provider": "google",
           "direction": "inbound", "occurred_at": "2026-11-01T10:00:00+00:00", "is_own": False, "flags": []}
    repo = ContactRegistryRepository(db)
    repo.replace_message_participants(WS, "m1", [row])            # la fila válida sí entra
    n = len(db.writes())
    with pytest.raises(ContactRegistryError):
        repo.replace_message_participants(WS, "m1", [{**row, field: value}])
    assert len(db.writes()) == n and len(db.tables["message_participants"]) == 1


def test_d3_participantes_de_dos_cuentas_en_un_mensaje_se_rechazan(db):
    base = {"message_id": "m1", "workspace_id": WS, "role": "to", "address_original": "a@x.test",
            "address_norm": "a@x.test", "display_name": None, "parse_status": "ok", "parse_reason": "ok",
            "source": "stored_recipients", "provider": "google", "direction": "inbound",
            "occurred_at": "2026-11-01T10:00:00+00:00", "is_own": False, "flags": []}
    with pytest.raises(ContactRegistryError):
        ContactRegistryRepository(db).replace_message_participants(
            WS, "m1", [{**base, "account_id": "acc-g", "position": 0},
                       {**base, "account_id": "acc-o", "position": 1, "address_norm": "b@x.test"}])
    assert db.writes() == []


# ------------------------------------------------------------------ D4
def test_d4_decided_by_de_otro_workspace_se_rechaza(db):
    s = svc.ContactRegistryService(db)
    with pytest.raises(ContactRegistryError):
        s.decide_alias(WS, "yo@alias-propio.test", "confirmed", OUTSIDER)
    with pytest.raises(ContactRegistryError):
        s.decide_alias(WS, "yo@alias-propio.test", "confirmed", "perfil-inexistente")
    assert new_table_writes(db) == []


@pytest.mark.parametrize("profile", ["perfil-invitado", "perfil-suspendido", "perfil-removido", "perfil-borrado"])
def test_d4_miembro_no_activo_no_puede_decidir(db, profile):
    """Bugbot #228: solo un miembro activo y no borrado decide un alias."""
    with pytest.raises(ContactRegistryError):
        svc.ContactRegistryService(db).decide_alias(WS, "yo@alias-propio.test", "confirmed", profile)
    assert new_table_writes(db) == []


def test_d4_decided_by_miembro_y_sin_autor_se_aceptan(db):
    s = svc.ContactRegistryService(db)
    assert s.decide_alias(WS, "yo@alias-propio.test", "confirmed", MEMBER)["decided_by"] == MEMBER
    assert s.decide_alias(WS, "yo@alias-propio.test", "rejected", None)["status"] == "rejected"


# ------------------------------------------------------------------ D5
def test_d5_update_sin_filas_no_se_presume_exito(db, monkeypatch):
    repo = ContactRegistryRepository(db)
    repo.record_detected_alias(WS, "yo@alias-propio.test", {"reason": "from_of_outbound"})
    real_get = repo.get_alias
    calls = {"n": 0}

    def get_then_vanish(ws, norm):
        calls["n"] += 1
        row = real_get(ws, norm)
        if calls["n"] == 1:
            db.tables["own_address_aliases"].clear()            # otro proceso lo borra entre leer y actualizar
        return row

    monkeypatch.setattr(repo, "get_alias", get_then_vanish)
    with pytest.raises(ContactRegistryError):
        repo.decide_alias(WS, "yo@alias-propio.test", "confirmed", None)
