"""P4 (8-dic-2026): "pago no autorizado" de cleverbridge = cobro fallido.

Aprobado por Héctor. Los 2 correos de la muestra (misma referencia) deben crear
UN caso de pago. No debe capturar "retiros no autorizados" (publicidad de
seguridad de Clip) ni cambiar el caso de BBVA.
"""
from __future__ import annotations

import os

os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_SECRET_KEY", "test-secret-key-not-real")
os.environ.setdefault("OAUTH_ENCRYPTION_KEY", "test-oauth-encryption-key-32chars!!")

import pytest

from app.services import safe_case_classifier as scc
from app.services.payment_signals import payment_failed
from tests.test_p3_correlacion_enviados import _world, ordered  # noqa: F401
from tests.test_p4_motor_cargos_fallidos import _m

pytestmark = pytest.mark.unit

CLEVER = "Cleverbridge / Piriform Software Ltd <no-reply@cleverbridge.test>"
SUBJECT = "N.º de referencia 544604406: pago no autorizado para CCleaner Professional"
BODY = (
    "Estimado(a) cliente, Sentimos comunicarle que su pago no ha sido autorizado. "
    "Su número de referencia de Cleverbridge para este pedido es 544604406. "
    "Es posible que el número de tarjeta de crédito se haya introducido incorrectamente."
)
BBVA_SUBJECT = "Cliente BBVA México: Conozca el estatus actual de su crédito."


@pytest.mark.parametrize("text", [
    SUBJECT,
    "Sentimos comunicarle que su pago no ha sido autorizado.",
    "Your payment was not authorized",
    "Payment not authorised",
])
def test_detecta_pago_no_autorizado(text):
    assert payment_failed(text)


@pytest.mark.parametrize("text", [
    "usó el nip para realizar retiros no autorizados.",
    "Aprende a evitar compras no autorizadas",
    "Descuento autorizado para liquidar su crédito",
])
def test_no_detecta_otros_no_autorizados(text):
    assert not payment_failed(text)


def test_clasificador_cleverbridge_es_accion():
    m = _m("c1", CLEVER, SUBJECT, BODY, 8)
    cat, _score, reason, actionable = scc.classify_message(m, existing_case=None)
    assert (cat, actionable) == ("action_required", True)
    assert "pago fallido" in reason


def test_motor_dos_correos_cleverbridge_un_solo_caso(monkeypatch, ordered):
    msgs = [
        _m("c1", CLEVER, SUBJECT, BODY, 3),
        _m("c2", CLEVER, SUBJECT, BODY, 5),
    ]
    db = _world(monkeypatch, msgs)
    scc.classify_pending_messages(account_id="acc-g", workspace_id="W", limit=10)
    cases = db.tables["intelligent_cases"]
    assert len(cases) == 1
    assert cases[0]["case_type"] == "payment"
    assert len({l["message_id"] for l in db.tables["case_messages"]}) == 2
    assert len(db.tables["case_notifications"]) == 1
