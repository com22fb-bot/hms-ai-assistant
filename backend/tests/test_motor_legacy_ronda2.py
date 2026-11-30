"""Regresión del motor legacy, ronda 2 (30-nov-2026): R2-D1 a R2-D3.

Tipo: UNITARIAS / INTEGRACIÓN EN MEMORIA (pipeline real sobre FakeSupabase).
Datos 100 % sintéticos: dominios *.example; los dominios de redes sociales solo
se usan como remitente ficticio para activar el catálogo de remitentes.
Informe: docs/auditorias/motor_legacy_ronda2_2026-11-30.md
"""
from __future__ import annotations

import pytest

from app.services import case_engine as ce
from app.services import safe_case_classifier as scc
from tests.motor_legacy_world import A1, at, link_of, msg, run_pending, triage_of, world


def classify(sender, subject, body, *, labels=("INBOX",)):
    m = msg("x", A1, sender, subject, body, at(10), labels=labels)
    return scc.classify_message(m, existing_case=None)


# --- R2-D1: seguridad de redes sociales conocidas clasificada como ruido social ---------------

@pytest.mark.parametrize("sender,subject,body", [
    ("security-noreply@linkedin.com", "Tu contraseña se ha cambiado",
     "Tu contraseña de LinkedIn se ha cambiado. Si no fuiste tú, restablece tu contraseña."),
    ("security@mail.instagram.com", "Restablece tu contraseña de Instagram", "Recibimos una solicitud para restablecer tu contraseña."),
    ("noreply@discord.com", "Tu código de acceso", "Tu código de acceso de Discord es 990011."),
    ("notification@facebookmail.com", "Actividad inusual en tu cuenta", "Detectamos actividad inusual en tu cuenta. Revisa tus inicios de sesión."),
])
def test_r2d1_seguridad_de_red_social_es_aviso(sender, subject, body):
    triage, _score, reason, creates = classify(sender, subject, body)
    assert triage == "notice", reason
    assert creates is False  # aviso visible, nunca un caso ni una acción


@pytest.mark.parametrize("sender,subject,body", [
    ("notification@facebookmail.com", "Tienes 3 notificaciones nuevas", "A Ana y a 2 personas más les gustó tu publicación."),
    ("messages-noreply@linkedin.com", "Juan te envió una invitación", "Acepta la invitación para ampliar tu red."),
])
def test_r2d1_contrato_notificacion_social_sigue_siendo_social(sender, subject, body):
    assert classify(sender, subject, body)[0] == "social"


def test_r2d1_dominio_parecido_no_hereda_la_identidad_social():
    # Un dominio que no es de la red social no entra a la rama "social" del catálogo.
    triage = classify("security@instagram-soporte.example", "Restablece tu contraseña", "Haz clic para restablecer tu contraseña.")[0]
    assert triage != "social"


# --- R2-D2: vinculación por asunto corroborada solo por el importe ----------------------------

TIENDA = "Pedidos <pedidos@tienda-x.example>"


def _dos(body1, body2, subject="Tu pedido ha sido confirmado"):
    db = world([msg("p1", A1, TIENDA, subject, body1, at(2)), msg("p2", A1, TIENDA, subject, body2, at(3))])
    run_pending(db)
    return db


def test_r2d2_mismo_importe_pedidos_distintos_no_se_unen():
    db = _dos("Pedido #A-555 por $499.00. Pago pendiente: favor de pagar en OXXO.",
              "Pedido #B-777 por $499.00. Pago pendiente: favor de pagar en OXXO.")
    assert link_of(db, "p1") and link_of(db, "p2")
    assert link_of(db, "p1") != link_of(db, "p2")


AGUA = "Cobranza <cobranza@agua-sur.example>"
OCT = "Recordatorio: saldo pendiente de $210.00. Favor de pagar a más tardar el 20 de octubre."
NOV = "Tiene un saldo pendiente de $210.00. Favor de pagar a más tardar el 20 de noviembre."


def test_r2d2_mismo_importe_cobros_de_meses_distintos_no_se_unen():
    db = world([msg("p1", A1, AGUA, "Aviso de cobro del servicio", OCT, at(12)),
                msg("p2", A1, AGUA, "Aviso de cobro del servicio", NOV, at(4, month=11))])
    run_pending(db)
    assert link_of(db, "p1"), "precondición: el cobro de octubre abre un caso"
    assert link_of(db, "p2") != link_of(db, "p1")


def test_r2d2_contrato_identificador_comun_si_vincula():
    db = _dos("Pedido 5512345 por $499.00. Pago pendiente: favor de pagar en OXXO.",
              "Recordatorio: pedido 5512345 por $499.00. Pago pendiente: favor de pagar en OXXO.")
    assert link_of(db, "p1") and link_of(db, "p1") == link_of(db, "p2")


def test_r2d2_evidencia_corroborante_unidad():
    case = {"requester_email": "pedidos@tienda-x.example", "title": "Pedido por $499.00", "summary": ""}
    assert ce._has_corroborating_evidence(case, "pedidos@tienda-x.example", "Otro pedido por $499.00") is False
    case["title"] = "Pedido 5512345 por $499.00"
    assert ce._has_corroborating_evidence(case, "pedidos@tienda-x.example", "Pedido 5512345") is True
    # Otro remitente nunca corrobora, aunque comparta identificador.
    assert ce._has_corroborating_evidence(case, "otro@tienda-x.example", "Pedido 5512345") is False


def test_r2d2_reproceso_no_une_por_importe_hacia_atras():
    # Orden inverso + reproceso: el cobro de noviembre llega antes que el recordatorio de octubre.
    db = world([msg("p2", A1, AGUA, "Aviso de cobro del servicio", NOV, at(4, month=11))])
    run_pending(db)
    db.tables["communication_messages"].append(msg("p1", A1, AGUA, "Aviso de cobro del servicio", OCT, at(12)))
    run_pending(db)
    assert link_of(db, "p1"), "precondición: el recordatorio de octubre abre un caso"
    for m in db.tables["communication_messages"]:
        m["case_processed"] = False
    run_pending(db)
    assert link_of(db, "p2") != link_of(db, "p1")


# --- R2-D3: restablecimiento de contraseña y nuevo acceso con otras redacciones ---------------

@pytest.mark.parametrize("subject,body", [
    ("Olvidaste tu contraseña del portal", "Recibimos una solicitud para cambiar el acceso al portal."),
    ("New login to Proveedor", "We noticed a new login to your account from Chrome on Windows."),
    ("Forgot your password?", "Use the link below to choose a new password."),
])
def test_r2d3_aviso_de_acceso_es_aviso(subject, body):
    assert classify("no-reply@portal.proveedor-dos.example", subject, body)[0] == "notice"


def test_r2d3_contrato_verificacion_de_correo_de_la_propia_plataforma_no_cambia():
    # D8 del corpus: la verificación de la propia plataforma es informativa; no se añadió "confirma tu correo".
    assert classify("support@donexto.com", "Verifica tu cuenta de Donexto",
                    "Confirma tu correo haciendo clic en el enlace para verificar tu cuenta.")[0] == "informational"


# --- Pérdida en la importación (NO corregida, fuera del motor) --------------------------------
# skip_message con la exclusión heredada "social" y BRAIN_V1 apagado salta los códigos y avisos
# de seguridad de redes sociales. Es un contrato explícito (tests/test_brain_v1.py::
# test_off_keeps_legacy_subject_and_skip) y debe coincidir con el plan de descarga del frontend
# (test_import_download_plan.py); cambiarlo es una decisión de producto del importador.


def test_r2_pipeline_seguridad_social_queda_visible():
    db = world([msg("s1", A1, "security-noreply@linkedin.com", "Tu contraseña se ha cambiado",
                    "Tu contraseña de LinkedIn se ha cambiado. Si no fuiste tú, restablece tu contraseña.", at(5))])
    run_pending(db)
    assert triage_of(db, "s1") == "notice"
    assert link_of(db, "s1") is None
