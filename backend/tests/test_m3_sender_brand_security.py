"""Seguridad M3: la agrupación por marca solo se autoriza por el remitente real.

Hallazgo alto de la revisión de seguridad del PR #258: la marca sacada del
CUERPO del correo (p. ej. "Banco Azteca", "PayPal", "Amazon") permitía que un
remitente ajeno se agrupara a un caso abierto y lo cerrara ("Pago recibido")
o reabriera (rechazo) si coincidía el monto o el folio.

Pipeline real (classify_pending_messages -> case_engine.process_message) sobre
FakeSupabase. Datos 100 % sintéticos (*.example y proveedores genéricos con
nombres ficticios), sin red, sin buzones reales.
"""
from __future__ import annotations

import pytest

from app.services import case_engine as ce
from app.services import motor_paquete_d as mpd
from tests.motor_legacy_world import (
    A1,
    W1,
    at,
    case_row,
    link_of,
    msg,
    run_pending,
    world,
)

AZTECA = "Banco Azteca <notificaciones@bazdigital.example>"
AZTECA_RECHAZO = (
    "Rechazo por saldo insuficiente. Tarjeta: Debito Digital ***1111. Monto de rechazo: $159. "
    "Establecimiento: Google Youtubepremium. Tu pago fue rechazado."
)
AZTECA_RECIBO = (
    "Comprobante de pago exitoso. Tarjeta: Debito Digital ***1111. Monto: $159.00. Pago recibido. "
    "Establecimiento: Google Youtubepremium."
)

AJENO_RECIBO_CUERPO = (
    "Banco Azteca. Comprobante de pago exitoso. Tarjeta: Debito Digital ***1111. Monto: $159.00. "
    "Pago recibido. Establecimiento: Google Youtubepremium."
)
AJENO_RECHAZO_CUERPO = (
    "Banco Azteca: Cargo rechazado. Tarjeta: Debito Digital ***1111. Monto de rechazo: $159. "
    "Tu pago fue rechazado por saldo insuficiente."
)


def _rechazo_azteca(mid="az1", sender=AZTECA, body=AZTECA_RECHAZO, day=2):
    return msg(mid, A1, sender, "Rechazo por saldo insuficiente", body, at(day), thread=f"t-{mid}")


def _case_by_requester(db, requester):
    rows = [c for c in db.tables["intelligent_cases"] if c["requester_email"] == requester]
    assert len(rows) == 1, [(c["title"], c["requester_email"]) for c in db.tables["intelligent_cases"]]
    return rows[0]


def _azteca_case(requester="notificaciones@bazdigital.example", status="new"):
    c = case_row("C-az", thread="t-az1", title="Rechazo por saldo insuficiente", requester=requester,
                 status=status, last_activity_at=at(2))
    c["summary"] = AZTECA_RECHAZO
    return c


# ---------------------------------------------------------------------------
# Remitente ajeno que menciona la marca en el cuerpo: NO corrobora / NO cierra
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("ajeno", [
    "Promo <ofertas@tienda-rara.example>",
    "Avisos <avisos@otro-comercio.example>",
    "Banco Azteca <falso@sitio-cualquiera.example>",  # nombre visible falsificado
])
@pytest.mark.parametrize("marca_texto", [
    "Banco Azteca",
    "PayPal",
    "Amazon",
])
def test_remitente_ajeno_que_menciona_marca_y_mismo_monto_no_corrobora(ajeno, marca_texto):
    case = _azteca_case()
    body = AJENO_RECIBO_CUERPO.replace("Banco Azteca", marca_texto)
    assert mpd.matter_corroborates_case(
        case, sender_email=ajeno, evidence_text=f"Comprobante de pago exitoso\n{body}",
        received_at=None, case_activity_at=None,
    ) is False


@pytest.mark.parametrize("ajeno", [
    "Promo <ofertas@tienda-rara.example>",
    "Banco Azteca <falso@sitio-cualquiera.example>",
])
def test_remitente_ajeno_con_pago_recibido_no_cierra_el_caso(ajeno):
    db = world([
        _rechazo_azteca(),
        msg("x2", A1, ajeno, "Comprobante de pago exitoso", AJENO_RECIBO_CUERPO, at(4), thread="t-x2"),
    ])
    run_pending(db)
    azteca = _case_by_requester(db, "notificaciones@bazdigital.example")
    assert azteca["status"] != "resolved"
    assert link_of(db, "x2") != azteca["id"]


def test_remitente_ajeno_con_mismo_folio_no_se_agrupa():
    case = case_row("C-f", thread="t-f", title="Factura disponible", requester="facturas@cfe.example")
    case["summary"] = "Factura folio 445566 por $500.00 de CFE"
    found = ce._find_case_for_message(
        client=world([], [case]), account_id=A1, thread_id="t-new", normalized_subject="otro titulo",
        workspace_id=W1, sender_email="ventas@tienda-rara.example",
        evidence_text="Aviso CFE\nPago recibido. Factura folio 445566 por $500.00", received_at=at(3),
    )
    assert found is None


# ---------------------------------------------------------------------------
# Remitente ajeno con rechazo: NO reabre un caso cerrado
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("ajeno", [
    "Promo <ofertas@tienda-rara.example>",
    "Persona <otro@gmail.com>",
])
def test_remitente_ajeno_con_rechazo_no_reabre_caso_cerrado(ajeno):
    db = world([
        _rechazo_azteca(),
        msg("az2", A1, AZTECA, "Comprobante de pago exitoso", AZTECA_RECIBO, at(4), thread="t-az2"),
        msg("x3", A1, ajeno, "Cargo no aplicado", AJENO_RECHAZO_CUERPO, at(6), thread="t-x3"),
    ])
    run_pending(db)
    azteca = _case_by_requester(db, "notificaciones@bazdigital.example")
    assert azteca["status"] == "resolved"
    assert link_of(db, "x3") != azteca["id"]


def test_busqueda_de_reapertura_ignora_remitente_ajeno():
    closed = _azteca_case(status="resolved")
    found = ce._find_resolved_case_for_reopen(
        client=world([], [closed]), account_id=A1, workspace_id=W1, thread_id="t-x3",
        sender_email="ofertas@tienda-rara.example", evidence_text=AJENO_RECHAZO_CUERPO, received_at=at(6),
    )
    assert found is None


# ---------------------------------------------------------------------------
# Dos cuentas distintas de correo gratuito: NO se agrupan por marca
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("dominio", ["gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "icloud.com", "proton.me"])
def test_dos_cuentas_genericas_distintas_no_se_agrupan(dominio):
    case = _azteca_case(requester=f"alguien@{dominio}")
    case["summary"] = "Banco Azteca: " + AZTECA_RECHAZO
    assert mpd.matter_corroborates_case(
        case, sender_email=f"otro@{dominio}", evidence_text="Banco Azteca: " + AZTECA_RECIBO,
        received_at=None, case_activity_at=None,
    ) is False
    # El mismo remitente genérico exacto sí puede corroborar.
    assert mpd.matter_corroborates_case(
        case, sender_email=f"alguien@{dominio}", evidence_text=AZTECA_RECIBO,
        received_at=None, case_activity_at=None,
    ) is True


def test_gmail_distinto_con_misma_marca_y_monto_no_cierra_en_pipeline():
    db = world([
        _rechazo_azteca("g1", "Alguien <alguien@gmail.com>", "Banco Azteca: " + AZTECA_RECHAZO),
        msg("g2", A1, "Otro <otro@gmail.com>", "Comprobante de pago exitoso",
            "Banco Azteca. " + AZTECA_RECIBO, at(4), thread="t-g2"),
    ])
    run_pending(db)
    primero = _case_by_requester(db, "alguien@gmail.com")
    assert primero["status"] != "resolved"
    assert link_of(db, "g2") != primero["id"]


def test_marca_desde_dominio_ignora_cuerpo_y_dominios_genericos():
    assert mpd.extract_sender_domain_brand("Promo <ofertas@tienda-rara.example>") == ""
    assert mpd.extract_sender_domain_brand("Banco Azteca <falso@sitio-cualquiera.example>") == ""
    for generic in ("a@gmail.com", "a@yahoo.com.mx", "a@outlook.es", "a@hotmail.com", "a@live.com",
                    "a@icloud.com", "a@proton.me", "a@protonmail.com", "a@mail.gmail.com"):
        assert mpd.extract_sender_domain_brand(generic) == "", generic
    assert mpd.extract_sender_domain_brand(None) == ""


# ---------------------------------------------------------------------------
# Casos legítimos: mismo remitente o dominios oficiales de la misma marca
# ---------------------------------------------------------------------------
def test_mismo_remitente_recibo_cierra_y_rechazo_reabre():
    db = world([
        _rechazo_azteca(),
        msg("az2", A1, AZTECA, "Comprobante de pago exitoso", AZTECA_RECIBO, at(4), thread="t-az2"),
        msg("az3", A1, AZTECA, "Aviso: cargo no aplicado",
            "Cargo rechazado nuevamente. Tarjeta: Debito Digital ***1111. Monto de rechazo: $159. "
            "Tu pago fue rechazado por saldo insuficiente.", at(6), thread="t-az3"),
    ])
    run_pending(db)
    cases = db.tables["intelligent_cases"]
    assert len(cases) == 1
    assert link_of(db, "az2") == cases[0]["id"]
    assert link_of(db, "az3") == cases[0]["id"]
    assert cases[0]["status"] != "resolved"


@pytest.mark.parametrize("otro_oficial", [
    "Banco Azteca <avisos@bancoazteca.example>",
    "Banco Azteca <avisos@bancoazteca.com.mx>",
    "Banco Azteca <alertas@bazdigital.com.mx>",
    "Banco Azteca <avisos@avisos.bancoazteca.com.mx>",  # subdominio oficial
])
def test_dos_dominios_oficiales_de_la_misma_marca_cierran_el_caso(otro_oficial):
    db = world([
        _rechazo_azteca(),
        msg("az2", A1, otro_oficial, "Comprobante de pago exitoso", AZTECA_RECIBO, at(4), thread="t-az2"),
    ])
    run_pending(db)
    cases = db.tables["intelligent_cases"]
    assert len(cases) == 1, [(c["title"], c["status"]) for c in cases]
    assert link_of(db, "az2") == cases[0]["id"]
    assert cases[0]["status"] == "resolved"


def test_dominio_oficial_de_la_misma_marca_reabre_caso_cerrado():
    db = world([
        _rechazo_azteca(),
        msg("az2", A1, AZTECA, "Comprobante de pago exitoso", AZTECA_RECIBO, at(4), thread="t-az2"),
        msg("az3", A1, "Banco Azteca <avisos@bancoazteca.com.mx>", "Aviso: cargo no aplicado",
            "Cargo rechazado nuevamente. Tarjeta: Debito Digital ***1111. Monto de rechazo: $159. "
            "Tu pago fue rechazado por saldo insuficiente.", at(6), thread="t-az3"),
    ])
    run_pending(db)
    cases = db.tables["intelligent_cases"]
    assert len(cases) == 1, [(c["title"], c["status"]) for c in cases]
    assert link_of(db, "az3") == cases[0]["id"]
    assert cases[0]["status"] != "resolved"


def test_bandera_m3_apagada_sigue_desactivando_la_agrupacion(monkeypatch):
    monkeypatch.setenv("MOTOR_M3_MATTER_GROUPING_ENABLED", "false")
    assert mpd.matter_corroborates_case(
        _azteca_case(), sender_email="avisos@bancoazteca.com.mx", evidence_text=AZTECA_RECIBO,
        received_at=None, case_activity_at=None,
    ) is False
    db = world([
        _rechazo_azteca(),
        msg("az2", A1, AZTECA, "Comprobante de pago exitoso", AZTECA_RECIBO, at(4), thread="t-az2"),
    ])
    run_pending(db)
    azteca = _case_by_requester(db, "notificaciones@bazdigital.example")
    assert azteca["status"] != "resolved"


# ---------------------------------------------------------------------------
# Revisión del PR #260: sufijos de segundo nivel (.co.uk) y dominios parecidos
# ---------------------------------------------------------------------------
def test_sufijos_de_segundo_nivel_no_colapsan_dominios_distintos():
    for e in ("a@banco.co.uk", "a@tienda.co.uk", "a@avisos.gov.uk"):
        assert mpd.extract_sender_domain_brand(e) == "", e
    case = case_row("C-uk", thread="t-uk", title="Pago pendiente", requester="cobros@banco.co.uk")
    case["summary"] = "Pago pendiente. Referencia 778899 por $250.00"
    assert mpd.matter_corroborates_case(
        case, sender_email="ofertas@tienda.co.uk",
        evidence_text="Pago recibido. Referencia 778899 por $250.00",
        received_at=None, case_activity_at=None,
    ) is False
    # Otro buzón del mismo dominio no oficial tampoco corrobora por marca.
    assert mpd.matter_corroborates_case(
        case, sender_email="avisos@banco.co.uk",
        evidence_text="Pago recibido. Referencia 778899 por $250.00",
        received_at=None, case_activity_at=None,
    ) is False
    # El mismo remitente exacto sí.
    assert mpd.matter_corroborates_case(
        case, sender_email="cobros@banco.co.uk",
        evidence_text="Pago recibido. Referencia 778899 por $250.00",
        received_at=None, case_activity_at=None,
    ) is True


@pytest.mark.parametrize("parecido", ["cobros@paypal.xyz", "cobros@paypal.tk", "avisos@azteca.com",
                                      "avisos@stripe.net", "avisos@amazon.xyz"])
def test_dominio_parecido_en_otro_tld_no_cuenta_como_la_marca(parecido):
    brand = parecido.split("@")[1].split(".")[0]
    canonical = {"azteca": "bancoazteca"}.get(brand, brand)
    assert mpd.extract_sender_domain_brand(parecido) != canonical


def test_paypal_parecido_no_cierra_caso_de_paypal_oficial():
    case = case_row("C-pp", thread="t-pp", title="Pago pendiente", requester="service@paypal.com")
    case["summary"] = "Pago pendiente. Referencia 556677 por $320.00"
    body = "PayPal: Pago recibido. Referencia 556677 por $320.00"
    assert mpd.matter_corroborates_case(case, sender_email="cobros@paypal.xyz", evidence_text=body,
                                        received_at=None, case_activity_at=None) is False
    assert mpd.matter_corroborates_case(case, sender_email="avisos@paypal.com.mx", evidence_text=body,
                                        received_at=None, case_activity_at=None) is True


# ---------------------------------------------------------------------------
# Revisión del PR #260 (2): dominios compartidos / multi-inquilino y correo
# gratuito no listado nunca cuentan como marca
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("dominio", [
    "empresa-a.onmicrosoft.com", "uk.com", "sendgrid.net", "mail.ru", "yandex.ru",
])
def test_dominios_compartidos_o_gratuitos_no_listados_no_agrupan_por_marca(dominio):
    a = f"uno@{dominio}" if dominio != "uk.com" else "uno@banco.uk.com"
    b = f"dos@{dominio}" if dominio != "uk.com" else "dos@tienda.uk.com"
    assert mpd.extract_sender_domain_brand(a) == ""
    case = case_row("C-sh", thread="t-sh", title="Pago pendiente", requester=a)
    case["summary"] = "Pago pendiente. Referencia 778899 por $250.00"
    body = "Pago recibido. Referencia 778899 por $250.00"
    assert mpd.matter_corroborates_case(case, sender_email=b, evidence_text=body,
                                        received_at=None, case_activity_at=None) is False
    assert mpd.matter_corroborates_case(case, sender_email=a, evidence_text=body,
                                        received_at=None, case_activity_at=None) is True
