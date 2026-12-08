"""P4 (7-dic-2026): motor legacy — cargos rechazados y pagos fallidos.

UNITARIAS, sintéticas (*.test), sin red, FakeSupabase. Fallan en main (b6d3440)
y pasan con el cambio. Línea base real (en seco, solo lectura): 5 casos de 1,633;
los cobros fallidos de Stripe, bancos y suscripciones quedaban como "aviso".
"""
from __future__ import annotations

import os

os.environ.setdefault("SUPABASE_URL", "http://127.0.0.1:9")
os.environ.setdefault("SUPABASE_SECRET_KEY", "dummy-unit-test")
os.environ["BRAIN_V1_ENABLED"] = "0"

import pytest

from app.services import case_engine as ce
from app.services import safe_case_classifier as scc
from app.services.payment_signals import payment_failed, payment_failed_signature
from tests.test_p3_correlacion_enviados import _world, ordered  # noqa: F401  (fixture)

pytestmark = pytest.mark.unit

STRIPE = "Stripe <invoice+statements@stripe.test>"


def _m(mid, sender, subject, body, day, labels=("INBOX",)):
    return {"id": mid, "account_id": "acc-g", "thread_id": f"T-{mid}", "provider": "google", "sender": sender,
            "recipients": [{"name": "", "email": "persona@gmail.test"}], "subject": subject, "body_text": body,
            "received_at": f"2026-10-{day:02d}T15:00:00+00:00", "labels": list(labels), "direction": "inbound",
            "internet_message_id": f"<{mid}@x.test>"}


@pytest.mark.parametrize("text", [
    "$40.90 payment to Comercio Uno was unsuccessful again",
    "Rechazo por saldo insuficiente",
    "Tu pago fue rechazado. Actualiza tu tarjeta.",
    "No pudimos procesar tu pago de la suscripción",
    "Modifica tu forma de pago ahora para seguir usando el servicio",
    "Your card was declined",
    "We had a problem billing your account. Please update your payment method.",
])
def test_detecta_cobro_fallido(text):
    assert payment_failed(text)


@pytest.mark.parametrize("text", [
    "Your receipt from Comercio Uno — payment successful",
    "Tarjeta de crédito sin rechazos, aprobación garantizada",
    "Your $5 coupon is waiting. To finish signing up, update your payment method to start using Music",
    "Pago recibido, gracias",
    "Alerta de seguridad: nuevo inicio de sesión",
])
def test_no_detecta_sin_cobro_fallido(text):
    assert not payment_failed(text)


def test_clasificador_cobro_fallido_es_accion():
    m = _m("s1", STRIPE, "$40.90 payment to Comercio Uno was unsuccessful", "Your payment was unsuccessful.", 8)
    cat, score, reason, actionable = scc.classify_message(m, existing_case=None)
    assert (cat, actionable) == ("action_required", True)
    assert "sitio oficial" in reason


def test_recibo_pagado_manda_sobre_asunto_fallido():
    m = _m("s2", STRIPE, "Cargo fallido", "Pago recibido, referencia TX-123456. Pagada.", 8)
    assert scc.classify_message(m, existing_case=None)[0] != "action_required"


def test_promociones_no_crea_caso():
    m = _m("s3", STRIPE, "Payment failed? Not with us", "Your payment failed elsewhere", 8, labels=("INBOX", "CATEGORY_PROMOTIONS"))
    assert scc.classify_message(m, existing_case=None)[0] != "action_required"


def test_firma_agrupa_reintentos_y_separa_comercios():
    a = payment_failed_signature("$40.90 payment to Comercio Uno was unsuccessful again")
    b = payment_failed_signature("$40.90 payment to Comercio Uno was unsuccessful")
    c = payment_failed_signature("MXN$376.46 payment to Comercio Dos was unsuccessful")
    assert a == b and a != c


def test_motor_un_caso_por_cobro_y_reintentos_sin_notificar(monkeypatch, ordered):
    msgs = [_m("u1", STRIPE, "$40.90 payment to Comercio Uno was unsuccessful", "Your payment was unsuccessful.", 1),
            _m("u2", STRIPE, "$40.90 payment to Comercio Uno was unsuccessful again", "Urgent: your payment was unsuccessful again.", 4),
            _m("u3", STRIPE, "$40.90 payment to Comercio Uno was unsuccessful again", "Urgent reminder: your payment was unsuccessful.", 7),
            _m("d1", STRIPE, "$5.00 payment to Comercio Dos was unsuccessful", "Your payment was unsuccessful.", 5)]
    db = _world(monkeypatch, msgs)
    scc.classify_pending_messages(account_id="acc-g", workspace_id="W", limit=10)
    cases = db.tables["intelligent_cases"]
    assert len(cases) == 2                                       # un caso por comercio
    assert all(c["case_type"] == "payment" for c in cases)
    links = {}
    for l in db.tables["case_messages"]:
        links.setdefault(l["case_id"], set()).add(l["message_id"])
    assert sorted(len(v) for v in links.values()) == [1, 3]
    assert len(db.tables["case_notifications"]) == 2            # solo "Nuevo caso", sin un aviso por reintento
    assert all(c["status"] != "resolved" for c in cases)


def test_seguridad_real_sigue_primero():
    m = _m("x1", "Banco <alertas@banco.test>", "Actividad sospechosa",
           "Detectamos actividad sospechosa y tu pago fue rechazado. Confirma si fuiste tú.", 8)
    assert "seguridad" in scc.classify_message(m, existing_case=None)[2].lower()
