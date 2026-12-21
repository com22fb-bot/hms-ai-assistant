"""Regresión del motor legacy: correcciones D1–D5 y contratos L1–L10 (30-nov-2026).

Tipo: UNITARIAS / INTEGRACIÓN EN MEMORIA. Pipeline real (safe_case_classifier.
classify_pending_messages → case_engine.process_message → commit_fenced) sobre
tests/fake_supabase.FakeSupabase. Datos 100 % sintéticos (*.example), sin red.
Cada prueba lleva el ID de la matriz de regresión
(docs/auditorias/motor_legacy_correcciones_2026-11-30.md).
"""
from __future__ import annotations

import copy
import pathlib
import re

import pytest

from app.services import case_engine as ce
from app.services import safe_case_classifier as scc
from tests.motor_legacy_world import (
    A1,
    A2,
    B1,
    OWN_A,
    OWN_B,
    W1,
    W2,
    at,
    case_of,
    case_row,
    link_of,
    msg,
    partition,
    run_pending,
    shuffled,
    triage_of,
    world,
)

PROV = "no-reply@cuentas.proveedor-uno.example"


def classify(sender, subject, body, *, labels=("INBOX",), existing_case=None, own=None, **extra):
    message = {"sender": sender, "subject": subject, "body_text": body, "labels": list(labels), "is_unread": True}
    message.update(extra)
    return scc.classify_message(message, existing_case=existing_case, own_addresses=own)


# =========================================================================
# D1 · Seguridad: contexto, no palabras sueltas
# =========================================================================
@pytest.mark.parametrize("mid, subject, body", [
    ("S01", "Inicio de sesión sospechoso", "Detectamos un inicio de sesión sospechoso en tu cuenta. ¿Fuiste tú? Revisa la actividad."),
    ("S02", "Security notice", "Your account may have been compromised. Change your password now."),
    ("S04", "Unusual activity", "We detected unusual activity on your account. Please confirm the activity was you."),
    ("S08", "Sign-in blocked", "We blocked a sign-in attempt to your account from an unknown device."),
    ("S11a", "Alerta", "Hemos detectado actividad sospechosa en tu cuenta. Cambia tu contraseña."),
    ("S11b", "Alert", "We detected suspicious activity on your account. Review your activity."),
    ("S11c", "Nuevo acceso", "Alguien inició sesión en tu cuenta. ¿Fuiste tú?"),
    ("S11d", "New sign-in", "Someone signed in to your account. Was this you?"),
])
def test_d1_alerta_real_requiere_accion(mid, subject, body):
    cat, score, _, actionable = classify(PROV, subject, body)
    assert (cat, score, actionable) == ("action_required", 90, True), mid


@pytest.mark.parametrize("mid, sender, subject, body", [
    ("S05a", PROV, "New login to your account", "A new login to your account was recorded. If you notice suspicious activity, change your password."),
    ("S05b", PROV, "Nuevo inicio de sesión", "Se registró un inicio de sesión. Si notas actividad sospechosa, cambia tu contraseña."),
    ("S05c", PROV, "Security tips", "Learn how to spot suspicious activity and keep your account safe."),
    ("S09a", PROV, "Resumen de seguridad", "No detectamos actividad sospechosa en tu cuenta este mes."),
    ("S09b", PROV, "Security summary", "We did not detect any suspicious activity on your account."),
    ("S10", PROV, "Actividad sospechosa", "Resumen mensual de seguridad de la cuenta."),
])
def test_d1_mencion_informativa_negada_o_ambigua_no_crea_caso(mid, sender, subject, body):
    cat, _, _, actionable = classify(sender, subject, body)
    assert not actionable and cat == "notice", mid


def test_d1_s06_marketing_con_frase_de_seguridad_no_es_alerta():
    cat, _, _, actionable = classify("newsletter@tienda-uno.example", "Plan premium",
                                     "Protege tu cuenta: nuestro plan detecta suspicious activity por ti. Confirm the activity alerts today!")
    assert not actionable and cat in {"promotional", "notice"}


def test_d1_s07_reactivacion_no_es_alerta():
    cat, _, _, actionable = classify("no-reply@return.musica-uno.example", "A lot's changed since you've been gone.",
                                     "Log back in and confirm the activity on your account to restore your playlists.")
    assert not actionable and cat in {"automated", "promotional", "notice", "informational"}


def test_d1_s13_alerta_urgente_gana_a_exclusion_promocional():
    cat, _, _, actionable = classify("marketing@banco-uno.example", "Cargo inusual",
                                     "Detectamos un cargo inusual con tu tarjeta. ¿Fuiste tú? Confirma la actividad.")
    assert actionable and cat == "action_required"


def test_d1_s08_origen_automatizado_no_invalida_alerta():
    assert scc._sender_is_automated(PROV)
    assert classify(PROV, "Alerta", "Bloqueamos un intento de inicio de sesión. Revisa la actividad.")[3]


def test_d1_s12_mismo_aviso_en_dos_buzones_un_solo_caso():
    body = "Detectamos un inicio de sesión sospechoso en tu cuenta. ¿Fuiste tú?"
    m1 = msg("s12a", A1, PROV, "Alerta de seguridad", body, at(5), to=[OWN_A])
    m2 = msg("s12b", A2, PROV, "Alerta de seguridad", body, at(5, 10, 1), to=[OWN_A])
    db = world([m1, m2])
    run_pending(db, A1)
    run_pending(db, A2)
    assert link_of(db, "s12a") is not None and link_of(db, "s12a") == link_of(db, "s12b")
    assert len(db.tables["intelligent_cases"]) == 1


def test_d1_assess_security_tipos():
    assert scc.assess_security("¿fuiste tú?").kind == "alert"
    assert scc.assess_security("if you see suspicious activity, tell us").kind == "informational"
    assert scc.assess_security("nada que ver").kind is None
    assert scc.assess_security("confirm the activity", sender="newsletter@x.example").kind == "promotional"


# =========================================================================
# D2 · Revisión solo con señales positivas
# =========================================================================
@pytest.mark.parametrize("domain", ["gmail.com", "yahoo.com", "outlook.com", "icloud.com"])
def test_d2_i01_persona_en_proveedor_de_consumo_va_a_revision(domain):
    cat, _, reason, actionable = classify(f"fulano.prueba@{domain}", "Fotos", "Te mando las fotos de ayer.")
    assert cat == "review" and not actionable and "proveedor de consumo" in reason


def test_d2_i02_consumo_con_pie_masivo_es_informativo():
    body = "Novedades de la semana." + " texto" * 400 + " Para darte de baja haz clic aquí (unsubscribe)."
    assert classify("boletin.prueba@gmail.com", "Novedades", body)[0] == "informational"


@pytest.mark.parametrize("mid, sender, subject, body, expected", [
    ("I03", "info@empresa-uno.example", "Novedades de noviembre", "Conoce nuestras novedades.", "informational"),
    ("I05", "contacto@empresa-uno.example", "Contrato", "Por favor envía el contrato firmado antes del viernes.", "action_required"),
    ("I06", "newsletter@empresa-uno.example", "Boletín", "Lo más leído del mes.", "promotional"),
    ("I08", "pedidos@tienda-uno.example", "Pedido confirmado", "Tu pedido 4455 fue confirmado. Gracias por tu compra.", "informational"),
    ("I09", "facturas@empresa-uno.example", "Factura F-2026-77", "Adjuntamos la factura F-2026-77 por $1,200.00.", "review"),
    ("I10", "cobros@empresa-uno.example", "Pago recibido", "Gracias por tu pago. Tu factura quedó pagada.", "notice"),
    ("I11", "contacto@empresa-uno.example", "Entrega", "¿Podrías confirmar la fecha de entrega?", "action_required"),
    ("I12", "avisos@empresa-uno.example", "Documento", "Tu documento vence el 15 de diciembre.", "review"),
    ("I13", "ventas@empresa-uno.example", "Seguimiento", "Seguimiento a nuestra conversación de la semana pasada.", "review"),
    ("I16", "contacto@empresa-uno.example", "", "", "informational"),
    ("I17", "citas@clinica-uno.example", "Cita confirmada", "Su cita quedó confirmada para el martes.", "review"),
    ("I18", "avisos@gobierno-uno.example", "Constancia", "Tu constancia de situación fiscal fue generada.", "review"),
    ("I19", "soporte@empresa-uno.example", "Incidente", "Registramos un incidente con tu servicio.", "review"),
])
def test_d2_matriz_de_senales(mid, sender, subject, body, expected):
    assert classify(sender, subject, body)[0] == expected, mid


def test_d2_i04_remitente_conocido_informativo_es_aviso():
    cat, _, _, actionable = classify("avisos@bbva.mx", "Tu estado de cuenta", "Consulta tu estado de cuenta en la app.")
    assert cat == "notice" and not actionable


def test_d2_i15_etiqueta_personal_va_a_revision():
    assert classify("x@empresa-uno.example", "Hola", "Nos vemos.", labels=("INBOX", "CATEGORY_PERSONAL"))[0] == "review"


def test_d2_i20_respuesta_humana_en_conversacion_va_a_revision():
    cat = classify("contacto@empresa-uno.example", "Re: propuesta", "Lo reviso y te aviso.", in_reply_to="<p@mail.example>")[0]
    assert cat == "review"


def test_d2_brain_v1_conserva_su_contrato_previo():
    m = {"sender": "ana@amigos.example", "subject": "hola", "body_text": "oye, luego vemos", "labels": ["INBOX"]}
    assert scc.classify_message(m, existing_case=None)[0] == "informational"
    assert scc.classify_message(m, existing_case=None, unknown_sender_review=True)[0] == "review"


# =========================================================================
# D3 · last_activity_at monotónico
# =========================================================================
@pytest.mark.parametrize("fid, existing, candidate, expected", [
    ("F01", at(10), at(5), None),                                  # más antiguo: no retrocede
    ("F02", at(10), at(10), None),                                 # igual: no escribe
    ("F03", at(10), at(11), at(11)),                               # posterior: avanza
    ("F04", at(10), None, None),                                   # faltante
    ("F05", at(10), "no-es-fecha", None),                          # inválido
    ("F06", "2026-10-01T10:00:00+00:00", "2026-10-01T05:00:00-06:00", "2026-10-01T11:00:00+00:00"),  # otra zona
    ("F06b", "2026-10-01T10:00:00Z", "2026-10-01T09:59:59-00:00", None),
    ("F06c", None, at(3), at(3)),                                  # caso sin actividad previa
    ("F06d", "basura", at(3), at(3)),
])
def test_d3_monotonic_activity(fid, existing, candidate, expected):
    assert ce.monotonic_activity(existing, candidate) == expected, fid


def test_d3_f12_acuse_automatico_no_cuenta_como_actividad():
    assert ce.monotonic_activity(at(1), at(9), counts=False) is None


def _thread_case_world(extra_msgs, *, last=at(20)):
    c = case_row("C-th", thread="t-hilo", opened_at=at(1), last_activity_at=last, title="Pedido especial")
    return world(extra_msgs, cases=[c])


def test_d3_f01_vincular_historico_no_retrocede():
    db = _thread_case_world([msg("old", A1, "cliente@empresa-uno.example", "Re: Pedido especial",
                                 "Por favor confirma el pedido.", at(3), thread="t-hilo")])
    run_pending(db)
    assert link_of(db, "old") == "C-th"
    assert case_of(db, "C-th")["last_activity_at"] == at(20)


def test_d3_f09_historico_y_reciente_en_cualquier_orden_da_el_maximo():
    for order in (["a", "b"], ["b", "a"]):
        msgs = {"a": msg("a", A1, "cliente@empresa-uno.example", "Re: X", "Por favor confirma.", at(25), thread="t-hilo"),
                "b": msg("b", A1, "cliente@empresa-uno.example", "Re: X", "Por favor confirma.", at(4), thread="t-hilo")}
        db = _thread_case_world([msgs[k] for k in order])
        run_pending(db)
        assert case_of(db, "C-th")["last_activity_at"] == "2026-10-25T10:00:00+00:00"


def test_d3_f07_dos_trabajadores_concurrentes_nunca_retroceden():
    """Ambos leen el mismo caso; A (más reciente) confirma primero; B (más antiguo,
    pero posterior a la lectura) confirma después: su compare-and-set no aplica."""
    from app.services.conc01_fenced_writes import BufferedClient, commit_fenced

    c = case_row("C-cc", thread="t-cc", opened_at=at(1), last_activity_at=at(2))
    ma = msg("ma", A1, "cliente@empresa-uno.example", "Re: X", "Por favor confirma.", at(9), thread="t-cc")
    mb = msg("mb", A1, "cliente@empresa-uno.example", "Re: X", "Por favor confirma.", at(5), thread="t-cc")
    db = world([ma, mb], cases=[c])
    bufs = {}
    for m in (ma, mb):
        row = next(r for r in db.tables["communication_messages"] if r["id"] == m["id"])
        row["triage_reason"] = f"classifying:00000000-0000-4000-8000-00000000000{1 if m is ma else 2}"
        bufs[m["id"]] = BufferedClient(db)
        ce.process_message(client=bufs[m["id"]], workspace_id=W1, account_id=A1, message=m, triage_category="action_required")
    commit_fenced(db, "ma", "classifying:00000000-0000-4000-8000-000000000001", bufs["ma"].ops, workspace_id=W1, account_id=A1)
    assert case_of(db, "C-cc")["last_activity_at"] == at(9)
    commit_fenced(db, "mb", "classifying:00000000-0000-4000-8000-000000000002", bufs["mb"].ops, workspace_id=W1, account_id=A1)
    assert case_of(db, "C-cc")["last_activity_at"] == at(9)
    assert case_of(db, "C-cc")["source_count"] >= 2


def test_d3_f08_reprocesamiento_idempotente():
    db = _thread_case_world([msg("r1", A1, "cliente@empresa-uno.example", "Re: X", "Por favor confirma.", at(22), thread="t-hilo")])
    run_pending(db)
    before = copy.deepcopy(case_of(db, "C-th"))
    for row in db.tables["communication_messages"]:
        row["case_processed"] = False  # fuerza una segunda pasada sobre el mismo mensaje
        row["triage_category"] = None
    run_pending(db)
    assert len([r for r in db.tables["case_messages"] if r["message_id"] == "r1"]) == 1
    assert case_of(db, "C-th") == before


def test_d3_f11_orden_de_casos_no_se_altera_por_historico():
    a = case_row("C-A", thread="t-a", opened_at=at(1), last_activity_at=at(20))
    b = case_row("C-B", thread="t-b", opened_at=at(1), last_activity_at=at(15))
    db = world([msg("h", A1, "cliente@empresa-uno.example", "Re: A", "Por favor confirma.", at(2), thread="t-a")], cases=[a, b])
    run_pending(db)
    ordered = sorted(db.tables["intelligent_cases"], key=lambda c: c["last_activity_at"], reverse=True)
    assert [c["id"] for c in ordered] == ["C-A", "C-B"]


# =========================================================================
# D4 · Mensajes de dirección propia en un caso
# =========================================================================
def test_d4_o01_propio_en_caso_abierto_se_vincula_sin_cambiar_estado():
    c = case_row("C-own", thread="t-own", waiting_on="external", status="in_progress", last_activity_at=at(3))
    m = msg("o1", A1, OWN_B, "Pendiente Pago", "Pendiente pago de la factura.", at(4), thread="t-own")
    db = world([m], cases=[c])
    run_pending(db)
    case = case_of(db, "C-own")
    assert link_of(db, "o1") == "C-own" and triage_of(db, "o1") == "review"
    assert case["waiting_on"] == "external" and case["status"] == "in_progress"
    assert len(db.tables["intelligent_cases"]) == 1


@pytest.mark.parametrize("waiting", ["internal", "external"])
def test_d4_o06_nota_propia_preserva_waiting_on(waiting):
    c = case_row("C-w", thread="t-w", waiting_on=waiting, last_activity_at=at(3))
    db = world([msg("o6", A1, OWN_B, "Nota", "Nota para mí.", at(4), thread="t-w")], cases=[c])
    run_pending(db)
    assert case_of(db, "C-w")["waiting_on"] == waiting and link_of(db, "o6") == "C-w"


def test_d4_o02_propio_sin_caso_no_crea_caso():
    db = world([msg("o2", A1, OWN_B, "Pendiente", "Por favor paga la factura urgente.", at(4))])
    run_pending(db)
    assert link_of(db, "o2") is None and triage_of(db, "o2") == "review"
    assert db.tables["intelligent_cases"] == []


def test_d4_o03_enviado_en_caso_espera_al_tercero_y_no_cierra():
    c = case_row("C-s", thread="t-s", waiting_on="internal", last_activity_at=at(3))
    db = world([msg("o3", A1, OWN_A, "Re: X", "Te envío lo solicitado.", at(4), labels=("SENT",), thread="t-s",
                    to=["cliente@empresa-uno.example"])], cases=[c])
    run_pending(db)
    case = case_of(db, "C-s")
    assert link_of(db, "o3") == "C-s" and case["waiting_on"] == "external" and case["status"] == "new"
    assert case["last_activity_at"] == at(4)  # un enviado SÍ es actividad


def test_d4_o05_o08_respuesta_del_tercero_despues_del_enviado():
    c = case_row("C-r", thread="t-r", waiting_on="external", last_activity_at=at(3))
    out = msg("o8a", A1, OWN_A, "Re: X", "Te envío lo solicitado.", at(4), labels=("SENT",), thread="t-r", imid="<o8a@mail.example>",
              to=["cliente@empresa-uno.example"])
    rep = msg("o8b", A1, "cliente@empresa-uno.example", "Re: X", "Gracias, por favor confirma el envío.", at(5),
              thread="t-otro", irt="<o8a@mail.example>")
    db = world([out, rep], cases=[c])
    run_pending(db)
    assert link_of(db, "o8b") == "C-r" and case_of(db, "C-r")["waiting_on"] == "internal"


# =========================================================================
# D5 · Clave de evento por dominio registrable
# =========================================================================
@pytest.mark.parametrize("email, domain", [
    ("info@x.com", "x.com"), ("verify@x.ai", "x.ai"), ("a@mail.x.com", "x.com"), ("a@notify.mail.x.ai", "x.ai"),
    ("avisos@e.bbva.com.mx", "bbva.com.mx"), ("a@bbva.mx", "bbva.mx"), ("a@shop.tienda.co.uk", "tienda.co.uk"),
    ("security@facebookmail.com", "facebook.com"), ("info@twitter.com", "x.com"), ("a@desconocido-uno.example", "desconocido-uno.example"),
    ("sin-arroba", ""), ("", ""),
])
def test_d5_event_domain(email, domain):
    assert ce.event_domain(email) == domain


def test_d5_x_com_y_x_ai_no_comparten_clave():
    t = "Alerta de seguridad: nuevo inicio de sesión"
    assert ce.event_key_for("info@x.com", t)[0] == "x.com:security_alert"
    assert ce.event_key_for("info@x.ai", t)[0] == "x.ai:security_alert"


def test_d5_mismo_tema_marcas_distintas_no_se_agrupan():
    body = "We detected a suspicious login to your account. Was this you?"
    db = world([msg("k1", A1, "info@x.com", "Security alert", body, at(5)),
                msg("k2", A1, "info@x.ai", "Security alert", body, at(5, 11))])
    run_pending(db)
    assert link_of(db, "k1") and link_of(db, "k2") and link_of(db, "k1") != link_of(db, "k2")


def test_d5_clave_legada_solo_del_mismo_dominio():
    legacy = case_row("C-leg", event_key="x:security_alert", requester="info@x.com", opened_at=at(5), last_activity_at=at(5))
    body = "We detected a suspicious login to your account. Was this you?"
    db = world([msg("k3", A1, "info@x.ai", "Security alert", body, at(6)),
                msg("k4", A1, "info@x.com", "Security alert", body, at(6, 12))], cases=[legacy])
    run_pending(db)
    assert link_of(db, "k4") == "C-leg"
    assert link_of(db, "k3") not in (None, "C-leg")


# =========================================================================
# L1 · Enviados: contrato
# =========================================================================
def test_l1_enviado_aislado_no_crea_caso():
    db = world([msg("l1", A1, OWN_A, "Cotización", "¿Me envías la cotización? Por favor confirma.", at(4), labels=("SENT",),
                    to=["cliente@empresa-uno.example"])])
    run_pending(db)
    # Paquete D (16. K3): enviado aislado que PIDE algo y sigue en espera abre caso.
    assert len(db.tables["intelligent_cases"]) == 1 and triage_of(db, "l1") == "waiting_external"


def test_l1_enviado_entre_buzones_propios_sin_caso_no_crea_caso():
    db = world([msg("l1b", A1, OWN_A, "Nota", "Recordatorio: pagar la renta.", at(4), labels=("SENT",), to=[OWN_B])])
    run_pending(db)
    assert db.tables["intelligent_cases"] == []


# =========================================================================
# L2 · Aislamiento por buzón / workspace / usuario (FASE 4.4)
# =========================================================================
def test_l2_dos_workspaces_mismo_remitente_asunto_y_evento_no_se_mezclan():
    body = "Detectamos un inicio de sesión sospechoso en tu cuenta. ¿Fuiste tú?"
    db = world([msg("w1m", A1, PROV, "Alerta de seguridad", body, at(5)),
                msg("w2m", B1, PROV, "Alerta de seguridad", body, at(5, 10, 5))])
    run_pending(db, A1)
    run_pending(db, B1)
    c1, c2 = case_of(db, link_of(db, "w1m")), case_of(db, link_of(db, "w2m"))
    assert c1["workspace_id"] == W1 and c2["workspace_id"] == W2 and c1["id"] != c2["id"]


def test_l2_mismo_thread_id_en_otro_buzon_no_vincula():
    c = case_row("C-b", account=A2, thread="t-compartido", last_activity_at=at(3))
    db = world([msg("l2t", A1, "cliente@empresa-uno.example", "Hola", "Por favor confirma.", at(4), thread="t-compartido")], cases=[c])
    run_pending(db)
    assert link_of(db, "l2t") != "C-b"


def test_l2_encabezados_a_mensaje_de_otro_buzon_no_vinculan():
    c = case_row("C-hb", account=A2, thread="t-hb", last_activity_at=at(3))
    parent = dict(msg("par", A2, "cliente@empresa-uno.example", "X", "x", at(2), thread="t-hb", imid="<par@mail.example>"),
                  case_processed=True)
    child = msg("chi", A1, "cliente@empresa-uno.example", "Re: X", "Por favor confirma.", at(4), irt="<par@mail.example>")
    db = world([parent, child], cases=[c], links=[{"case_id": "C-hb", "message_id": "par"}])
    run_pending(db, A1)
    assert link_of(db, "chi") != "C-hb"


def test_l2_evento_cross_buzon_sin_destinatarios_no_vincula():
    c = case_row("C-ev", account=A2, event_key="proveedor-uno.example:security_alert", opened_at=at(5), last_activity_at=at(5))
    body = "Detectamos un inicio de sesión sospechoso en tu cuenta. ¿Fuiste tú?"
    db = world([msg("ev1", A1, PROV, "Alerta de seguridad", body, at(6), to=[OWN_A])], cases=[c])
    run_pending(db)
    assert link_of(db, "ev1") != "C-ev"


def test_l2_mismo_proveedor_cuentas_afectadas_distintas_no_se_agrupan():
    body = "Detectamos un inicio de sesión sospechoso en tu cuenta. ¿Fuiste tú?"
    db = world([msg("ra", A1, PROV, "Alerta de seguridad", body, at(6), to=[OWN_A]),
                msg("rb", A1, PROV, "Alerta de seguridad", body, at(6, 11), to=["alias.otro@correo-a.example"])])
    run_pending(db)
    assert link_of(db, "ra") != link_of(db, "rb")


def test_l2_case_lookup_rechaza_fila_de_otro_workspace():
    foreign = case_row("C-x", workspace=W2, account=B1, title="Factura 123456", requester="f@empresa-uno.example",
                       last_activity_at=at(3))
    found = ce._find_case_for_message(
        client=world(cases=[foreign]), account_id=A1, thread_id=None, normalized_subject=foreign["normalized_subject"],
        workspace_id=W1, sender_email="f@empresa-uno.example", evidence_text="Factura 123456")
    assert found is None


# =========================================================================
# L3 / L4 · Encabezados incompletos, hilos fragmentados e IDs inestables
# =========================================================================
def test_l3_solo_references_vincula_y_registra_mecanismo():
    c = case_row("C-ref", thread="t-orig", last_activity_at=at(3))
    parent = dict(msg("p1", A1, "cliente@empresa-uno.example", "X", "x", at(2), thread="t-orig", imid="<p1@mail.example>"),
                  case_processed=True)
    child = msg("c1", A1, "cliente@empresa-uno.example", "Re: X", "Por favor confirma.", at(4), thread="t-nuevo",
                refs=["<raiz@mail.example>", "<p1@mail.example>"])
    db = world([parent, child], cases=[c], links=[{"case_id": "C-ref", "message_id": "p1"}])
    run_pending(db)
    assert link_of(db, "c1") == "C-ref"
    event = next(e for e in db.tables["case_events"] if e.get("message_id") == "c1")
    assert event["metadata"]["link_mechanism"] == "reply_headers"
    assert event["metadata"]["headers_present"] == {"internet_message_id": True, "in_reply_to": False,
                                                    "references": True, "thread_id": True}


def test_l3_sin_encabezados_mismo_asunto_no_se_inventa_relacion():
    c = case_row("C-s3", thread="t-otro-s3", title="Propuesta", requester="cliente@empresa-uno.example", last_activity_at=at(3))
    db = world([msg("s3", A1, "cliente@empresa-uno.example", "Propuesta", "Por favor confirma.", at(4), imid="<s3@mail.example>")],
               cases=[c])
    run_pending(db)
    assert link_of(db, "s3") != "C-s3"


def test_l4_l10_hilo_fragmentado_y_reordenado_se_procesa_cronologicamente():
    """La respuesta llega con otro thread_id (IMAP inestable) y la tabla la entrega ANTES que su padre."""
    parent = msg("pa", A1, "cliente@empresa-uno.example", "Contrato", "Por favor envía el contrato firmado.", at(4),
                 thread="t-1", imid="<pa@mail.example>")
    reply = msg("rp", A1, "cliente@empresa-uno.example", "Re: Contrato", "Seguimiento: por favor envía el contrato.", at(6),
                thread="t-2", irt="<pa@mail.example>", refs=["<pa@mail.example>"])
    db = world([reply, parent])
    run_pending(db)
    assert link_of(db, "pa") is not None and link_of(db, "pa") == link_of(db, "rp")


# =========================================================================
# L6 · Ventana de 7 días (contrato: parámetro fijo, límites inclusivos)
# =========================================================================
def _sec(mid, received_at, account=A1):
    return msg(mid, account, PROV, "Alerta de seguridad", "Detectamos un inicio de sesión sospechoso en tu cuenta. ¿Fuiste tú?", received_at)


def test_l6_ventana_es_siete_dias():
    assert ce.EVENT_WINDOW_DAYS["security_alert"] == 7


def test_l6_limite_exacto_inclusivo_y_un_segundo_fuera():
    db = world([_sec("e0", at(1)), _sec("e7", at(8))])
    run_pending(db)
    assert link_of(db, "e0") == link_of(db, "e7")
    db = world([_sec("f0", at(1)), _sec("f7", at(8, 10, 0, 1))])
    run_pending(db)
    assert link_of(db, "f0") != link_of(db, "f7")


def test_l6_ventana_deslizante_y_eventos_independientes():
    db = world([_sec("g1", at(1)), _sec("g2", at(6)), _sec("g3", at(11)), _sec("g4", at(25))])
    run_pending(db)
    assert link_of(db, "g1") == link_of(db, "g2") == link_of(db, "g3")
    assert link_of(db, "g4") != link_of(db, "g1")


def test_l6_mensaje_muy_anterior_a_la_apertura_no_se_agrupa():
    c = case_row("C-new", event_key="proveedor-uno.example:security_alert", opened_at=at(20), last_activity_at=at(20),
                 event_recipients=[OWN_A])
    db = world([_sec("viejo", at(1))], cases=[c])
    run_pending(db)
    assert link_of(db, "viejo") != "C-new"


def test_l6_fecha_invalida_no_agrupa_por_evento():
    c = case_row("C-i", event_key="proveedor-uno.example:security_alert", opened_at=at(5), last_activity_at=at(5))
    found = ce._find_case_for_message(client=world(cases=[c]), account_id=A1, thread_id=None, normalized_subject="x",
                                      workspace_id=W1, event_key="proveedor-uno.example:security_alert",
                                      received_at="no-es-fecha", window_days=7)
    assert found is None


def test_l6_mismo_mensaje_no_duplica_alerta():
    db = world([_sec("d1", at(3))])
    run_pending(db)
    for row in db.tables["communication_messages"]:
        row["case_processed"] = False
    run_pending(db)
    assert len(db.tables["intelligent_cases"]) == 1 and len(db.tables["case_messages"]) == 1


# =========================================================================
# L7 · Estados: el motor solo crea "new" y nunca cierra
# =========================================================================
@pytest.mark.parametrize("status", ["new", "in_progress", "waiting_external", "delegated"])
@pytest.mark.parametrize("kind", ["ack", "outbound", "paid", "reply"])
def test_l7_ningun_mensaje_cambia_ni_cierra_el_estado(status, kind):
    c = case_row("C-st", thread="t-st", status=status, last_activity_at=at(3), requester="cobros@empresa-uno.example")
    m = {
        "ack": msg("k", A1, "no-reply@empresa-uno.example", "Re: X", "Hemos recibido tu mensaje.", at(4), thread="t-st"),
        "outbound": msg("k", A1, OWN_A, "Re: X", "Listo.", at(4), labels=("SENT",), thread="t-st", to=["c@empresa-uno.example"]),
        "paid": msg("k", A1, "cobros@empresa-uno.example", "Re: X", "Pago recibido. Saldo $0.00.", at(4), thread="t-st"),
        "reply": msg("k", A1, "cobros@empresa-uno.example", "Re: X", "Por favor confirma.", at(4), thread="t-st"),
    }[kind]
    db = world([m], cases=[c])
    run_pending(db)
    if kind == "paid":
        # Paquete D (17. M3): un recibo de pago vinculado cierra el caso.
        assert case_of(db, "C-st")["status"] == "resolved" and link_of(db, "k") == "C-st"
    else:
        assert case_of(db, "C-st")["status"] == status and link_of(db, "k") == "C-st"


def test_l7_caso_cerrado_no_se_reabre_ni_se_vincula():
    c = case_row("C-cl", thread="t-cl", status="closed", last_activity_at=at(3))
    db = world([msg("cl", A1, "cliente@empresa-uno.example", "Re: X", "Por favor confirma.", at(4), thread="t-cl")], cases=[c])
    run_pending(db)
    assert case_of(db, "C-cl")["status"] == "closed" and link_of(db, "cl") != "C-cl"


def test_l7_motor_solo_escribe_new_al_crear():
    db = world([msg("n1", A1, "contacto@empresa-uno.example", "Contrato", "Por favor envía el contrato firmado.", at(4))])
    run_pending(db)
    assert [c["status"] for c in db.tables["intelligent_cases"]] == ["new"]
    src = pathlib.Path(ce.__file__).read_text(encoding="utf-8")
    assert not re.search(r'"status"\s*:\s*"(?:resolved|closed|archived)"', src)


# =========================================================================
# L8 · Acuses automáticos dentro del hilo
# =========================================================================
@pytest.mark.parametrize("body", [
    "Hemos recibido tu pago. Este es un mensaje automático.",
    "Your package was delivered. This is an automated message.",
    "Tu reservación fue registrada. Mensaje automático.",
    "Hemos recibido tu solicitud y la atenderemos pronto.",
    "Thank you for your email. This is an automatic reply.",
])
def test_l8_acuse_en_hilo_se_vincula_como_evidencia_sin_cambiar_nada(body):
    c = case_row("C-ack", thread="t-ack", waiting_on="external", priority="normal", risk=40, last_activity_at=at(3))
    db = world([msg("ack", A1, "no-reply@empresa-uno.example", "Re: Solicitud urgente", body + " urgente", at(4), thread="t-ack")],
               cases=[c])
    run_pending(db)
    case = case_of(db, "C-ack")
    assert link_of(db, "ack") == "C-ack" and triage_of(db, "ack") in {"automated", "informational"}
    if "recibido tu pago" in body:
        # Paquete D (17. M3): el recibo de pago cierra el caso vinculado.
        assert case["status"] == "resolved"
        return
    assert (case["waiting_on"], case["priority"], case["risk_score"], case["status"]) == ("external", "normal", 40, "new")
    if triage_of(db, "ack") == "automated":
        # Acuse sin contenido de recibo: solo evidencia, no cuenta como actividad.
        assert case["last_activity_at"] == at(3)
        event = next(e for e in db.tables["case_events"] if e.get("message_id") == "ack")
        assert event["title"] == "Acuse automático vinculado" and event["metadata"]["automated_ack"] is True
    else:
        # Acuse con contenido de recibo (L9, P0.2): evidencia informativa; cuenta como actividad.
        assert case["last_activity_at"] == at(4)


def test_l8_acuse_solo_por_asunto_no_se_vincula():
    c = case_row("C-a2", thread="t-otro-a2", title="Follow-up 778899", requester="no-reply@empresa-uno.example", last_activity_at=at(3))
    db = world([msg("a2", A1, "no-reply@empresa-uno.example", "Follow-up 778899", "Acuse 778899.", at(4))], cases=[c])
    run_pending(db)
    assert link_of(db, "a2") is None and triage_of(db, "a2") == "automated"


def test_l8_acuse_sin_caso_no_crea_caso():
    db = world([msg("a3", A1, "no-reply@empresa-uno.example", "Recibido", "Hemos recibido tu solicitud.", at(4))])
    run_pending(db)
    assert db.tables["intelligent_cases"] == []


# =========================================================================
# L9 · Recibos
# =========================================================================
@pytest.mark.parametrize("text, kind", [
    ("Pago recibido. Gracias.", "paid"),
    ("Tu saldo: $0.00", "zero_balance"),
    ("Saldo pendiente: $0.00", "zero_balance"),
    ("Saldo pendiente: $1,250.00. Vence el 10-dic.", "pending"),
    ("Recibimos un pago parcial; saldo restante $300.00", "pending"),
    ("Tu factura impagada", "pending"),
    ("Tu factura no ha sido pagada", "pending"),
    ("Payment due by Dec 10", "pending"),
    ("Your refund has been processed", "refund"),
    ("Tu suscripción fue cancelada", "cancelled"),
    ("Acuse de recibo de tu trámite", "acknowledgment"),
    ("Your receipt from Tienda", "receipt"),
    ("Hola, ¿cómo estás?", None),
])
def test_l9_tipos_de_recibo(text, kind):
    assert scc.receipt_kind(text.lower()) == kind


def test_l9_recibo_pagado_con_caso_es_evidencia_y_pendiente_no():
    case = case_row("C-p", requester="cobros@empresa-uno.example")
    paid = classify("cobros@empresa-uno.example", "Pago", "Pago recibido.", existing_case=case)
    assert paid[0] == "informational" and paid[3] is True
    pending = classify("cobros@empresa-uno.example", "Pago", "Pago parcial recibido; saldo restante $300.00.", existing_case=case)
    assert pending[0] != "informational" and pending[3] is True


def test_l9_sin_caso_pagado_es_aviso_y_pendiente_es_revision():
    assert classify("cobros@empresa-uno.example", "Pago", "Pago recibido. Gracias.")[:1] == ("notice",)
    assert classify("cobros@empresa-uno.example", "Pago", "Pago recibido. Gracias.")[3] is False
    assert classify("cobros@empresa-uno.example", "Estado", "Saldo pendiente $500.00.")[0] == "review"


def test_l9_palabra_receipt_no_crea_caso():
    db = world([msg("rc", A1, "tickets@tienda-uno.example", "Your receipt", "Receipt 7788 for your purchase.", at(4))])
    run_pending(db)
    assert db.tables["intelligent_cases"] == []


# =========================================================================
# L10 · Orden de procesamiento: ascendente, descendente, aleatorio, repetido
# =========================================================================
def _order_fixture():
    sec = "Detectamos un inicio de sesión sospechoso en tu cuenta. ¿Fuiste tú?"
    return [
        msg("q1", A1, "contacto@empresa-uno.example", "Contrato 556677", "Por favor envía el contrato 556677 firmado.", at(2),
            thread="t-q", imid="<q1@mail.example>"),
        msg("q2", A1, OWN_A, "Re: Contrato 556677", "Lo envío mañana.", at(3), labels=("SENT",), thread="t-q2",
            imid="<q2@mail.example>", irt="<q1@mail.example>", to=["contacto@empresa-uno.example"]),
        msg("q3", A1, "contacto@empresa-uno.example", "Re: Contrato 556677", "Seguimiento: ¿lo enviaste?", at(6),
            thread="t-q3", irt="<q2@mail.example>", refs=["<q1@mail.example>", "<q2@mail.example>"]),
        msg("q4", A1, "no-reply@empresa-uno.example", "Re: Contrato 556677", "Hemos recibido tu mensaje.", at(6, 11), thread="t-q"),
        msg("q5", A1, PROV, "Alerta de seguridad", sec, at(4)),
        msg("q6", A1, PROV, "Alerta de seguridad", sec, at(9)),
        msg("q7", A1, PROV, "Alerta de seguridad", sec, at(14)),
        msg("q8", A1, "boletin@empresa-uno.example", "Novedades", "Lo nuevo del mes.", at(5)),
    ]


def _outcome(db):
    cases = {c["id"]: c for c in db.tables["intelligent_cases"]}
    by_msg = {m["id"]: m.get("triage_category") for m in db.tables["communication_messages"]}
    groups = partition(db)
    activity = sorted((sorted(g), cases[link_of(db, sorted(g)[0])]["last_activity_at"],
                       cases[link_of(db, sorted(g)[0])]["waiting_on"]) for g in groups)
    return groups, by_msg, activity


@pytest.mark.parametrize("order", ["asc", "desc", "random1", "random2", "random3"])
def test_l10_resultado_identico_en_cualquier_orden_de_entrada(order):
    base = _order_fixture()
    reference = world(base)
    run_pending(reference)
    msgs = {"asc": base, "desc": list(reversed(base))}.get(order) or shuffled(base, seed=int(order[-1]))
    db = world(msgs)
    run_pending(db)
    assert _outcome(db) == _outcome(reference)
    assert {frozenset({"q1", "q2", "q3", "q4"}), frozenset({"q5", "q6", "q7"})} == partition(reference)


def test_l10_procesamiento_repetido_es_idempotente():
    db = world(_order_fixture())
    run_pending(db)
    first = _outcome(db)
    second_summary = run_pending(db)
    assert second_summary["found"] == 0 and _outcome(db) == first


def test_l10_diferencia_legitima_documentada_lotes_en_orden_inverso():
    """Contrato: dentro de un lote el orden es cronológico. Entre lotes (limit
    pequeño con backlog) el más reciente se procesa antes; una respuesta sin
    hilo ni encabezados resolubles en ese momento puede quedar fuera. Se fija
    el comportamiento: nunca crea vínculos incorrectos ni duplica mensajes."""
    db = world(_order_fixture())
    for mid in ["q8", "q7", "q6", "q5", "q4", "q3", "q2", "q1"]:
        run_pending(db, message_ids=[mid])
    for group in partition(db):
        assert group <= {"q1", "q2", "q3", "q4"} or group <= {"q5", "q6", "q7"}
    assert len(db.tables["case_messages"]) == len({r["message_id"] for r in db.tables["case_messages"]})


# =========================================================================
# L5 · Privacidad de las fixtures
# =========================================================================
def test_l5_fixtures_solo_con_dominios_ficticios():
    here = pathlib.Path(__file__).parent
    allowed = re.compile(r"@(?:[\w-]+\.)*(?:example|gmail\.com|yahoo\.com|outlook\.com|icloud\.com|x\.com|x\.ai|bbva\.mx|"
                         r"bbva\.com\.mx|tienda\.co\.uk|facebookmail\.com|twitter\.com|mail\.x\.com|notify\.mail\.x\.ai)\b")
    for name in ("test_motor_legacy_correcciones.py", "motor_legacy_world.py"):
        text = (here / name).read_text(encoding="utf-8")
        for address in re.findall(r"[\w.+-]+@[\w.-]+\.[a-z]{2,}", text):
            assert allowed.search(address), f"{name}: dirección no ficticia {address}"
        for address in re.findall(r"[\w.+-]+@(?:gmail|yahoo|outlook|icloud)\.com", text):
            assert address.split("@")[0] in {"fulano.prueba", "boletin.prueba"}, address


# =========================================================================
# Revisión adversarial: un test por hallazgo corregido (ADV-xx)
# =========================================================================
def test_adv01_no_inicial_no_anula_una_alerta_real():
    """Falso negativo encontrado: un "No" al inicio de la cláusula anulaba la alerta."""
    body = "No reconocemos este dispositivo: detectamos actividad sospechosa en tu cuenta. Cambia tu contraseña."
    assert classify(PROV, "Alerta", body)[0] == "action_required"


def test_adv02_negacion_seguida_de_pero_no_anula():
    body = "No detectamos problemas de pago, pero sí actividad sospechosa: ¿fuiste tú?"
    assert classify(PROV, "Alerta", body)[0] == "action_required"


def test_adv03_error_al_leer_buzones_propios_falla_cerrado():
    """Antes el error se ignoraba (falla abierta) y una nota propia podía tratarse como externa."""
    db = world([msg("ad3", A1, OWN_B, "Pendiente", "Por favor paga la factura antes del viernes, urgente.", at(4))])
    original = db.table

    def table(name):
        if name == "communication_accounts":
            raise ConnectionError("consulta caída")
        return original(name)

    db.table = table
    with pytest.raises(RuntimeError, match="falla cerrado"):
        run_pending(db)
    db.table = original
    assert db.tables["intelligent_cases"] == [] and triage_of(db, "ad3") is None


class _LyingClient:
    """Devuelve SIEMPRE una fila de otro workspace/cuenta, ignore los filtros (respuesta forjada)."""

    def __init__(self, row):
        self.row = row

    def table(self, _name):
        client = self

        class Q:
            def __getattr__(self, _attr):
                return lambda *a, **k: self

            def execute(self):
                return type("R", (), {"data": [dict(client.row)]})()

        return Q()


def test_adv04_respuesta_forjada_de_otro_alcance_nunca_se_acepta():
    foreign = case_row("C-forjado", workspace=W2, account=B1, title="Factura 123456", requester="f@empresa-uno.example",
                       event_key="proveedor-uno.example:security_alert", opened_at=at(5), last_activity_at=at(5))
    found = ce._find_case_for_message(
        client=_LyingClient(foreign), account_id=A1, thread_id="t-x", normalized_subject=foreign["normalized_subject"],
        workspace_id=W1, event_key="proveedor-uno.example:security_alert", received_at=at(6), window_days=7,
        reply_ids=["<p@mail.example>"], sender_email="f@empresa-uno.example", evidence_text="Factura 123456",
        recipient_emails=[OWN_A])
    assert found is None


@pytest.mark.parametrize("mechanism", [None, "event_key", "subject_corroborated", "otro"])
def test_adv05_acuse_solo_se_vincula_con_mecanismo_verificable(mechanism):
    existing = case_row("C-m")
    if mechanism:
        existing[ce.LINK_MECHANISM_KEY] = mechanism
    assert classify("no-reply@empresa-uno.example", "Re: X", "Mensaje automático.", existing_case=existing)[3] is False
    existing[ce.LINK_MECHANISM_KEY] = "reply_headers"
    assert classify("no-reply@empresa-uno.example", "Re: X", "Mensaje automático.", existing_case=existing)[3] is True


def test_adv06_orden_cronologico_con_microsegundos_y_zonas():
    rows = [{"id": "b", "received_at": "2026-10-01T10:00:00.500000+00:00"},
            {"id": "a", "received_at": "2026-10-01T04:00:00-06:00"},
            {"id": "c", "received_at": None},
            {"id": "d", "received_at": "2026-10-01T10:00:00.400000Z"}]
    assert [r["id"] for r in sorted(rows, key=scc._chronological_key)] == ["a", "d", "b", "c"]


# =========================================================================
# Hallazgos del DRY-RUN comparativo (solo lectura) del 30-nov-2026.
# Fixtures sintéticos equivalentes; ningún dato real.
# =========================================================================
REACTIVATION_BODY = (
    "A lot's changed since you've been gone. We noticed inactivity and want to confirm "
    "you're still using this account. Is this thing on? Logging in keeps your account secure.\n"
    "Confirm activity\nNo action needed if you no longer plan to use your account.\n"
    "You receive news and promotions. Unsubscribe."
)


def test_adv07_reactivacion_con_inactividad_no_es_alerta():
    assessment = scc.assess_security(REACTIVATION_BODY.lower(), sender="Servicio <hello@return.servicio.example>")
    assert assessment.kind == "reactivation"
    result = classify("Servicio <hello@return.servicio.example>", "A lot's changed since you've been gone.", REACTIVATION_BODY)
    assert result[0] != "action_required" and result[3] is False


def test_adv08_promocional_con_riesgo_afirmado_sigue_siendo_alerta():
    body = "We detected a suspicious sign-in to your account. Was this you? Confirm the activity."
    assessment = scc.assess_security(body.lower(), sender="Servicio <news@news.servicio.example>")
    assert assessment.kind == "alert"


@pytest.mark.parametrize("text, kind", [
    ("Los reembolsos se manejan a través de este formulario: envíalo con tu cuenta.", "refund_open"),
    ("Refunds for subscriptions are handled through this form.", "refund_open"),
    ("Tu reembolso fue procesado.", "refund"),
    ("We have issued your refund.", "refund"),
    ("Pago recibido. Consulta nuestra política de devoluciones.", "paid"),
])
def test_adv09_reembolso_sin_afirmar_no_es_saldado(text, kind):
    assert scc.receipt_kind(text.lower()) == kind


def test_adv09_respuesta_de_soporte_con_formulario_de_reembolso_pide_revision():
    result = classify(
        "Soporte <support@proveedor.example>", "Re: Reclamo: pagué y no se activó",
        "Gracias por contactarnos. Los reembolsos se manejan a través de este formulario; envíalo con tu cuenta.",
    )
    assert result[0] == "review", result


@pytest.mark.parametrize("subject, body", [
    ("Servicio caído: https://app.servicio.example=403", "Monitor: el sitio respondió 403 durante 10 minutos."),
    ("Respaldo semanal FALLÓ", "El trabajo de respaldo terminó con error."),
    ("Your project is going to be paused", "Your project has been inactive and is going to be paused in 7 days."),
    ("COBRANZA EXTRAJUDICIAL", "Le informamos sobre un adeudo con su cuenta."),
    ("Nuevo mensaje del consultorio", "Tienes un nuevo mensaje del consultorio. Ingresa para leerlo."),
])
def test_adv10_urgencia_operativa_no_baja_a_informativo(subject, body):
    result = classify("Avisos <avisos@servicio.example>", subject, body)
    assert result[0] in {"review", "action_required", "notice"}, result


def test_adv10_sin_embargo_no_es_urgencia():
    result = classify("Boletín <hola@tienda.example>", "Novedades", "Sin embargo, hoy tenemos nuevos productos para ti.")
    assert result[0] not in {"review", "action_required"}, result


# =========================================================================
# Matriz FASE 5 · categorías Compras, Reservas y Pagos (fixtures sintéticos)
# =========================================================================
@pytest.mark.parametrize("mid, subject, body, expected, creates_case", [
    ("R01", "Reservación confirmada", "Tu reservación para el 12 de diciembre está confirmada. Código ABC123.", "notice", False),
    ("R02", "Reservación pendiente de pago",
     "Tu reservación tiene un pago pendiente; complétalo antes del 5 de diciembre.", "action_required", True),
    ("C01", "Tu compra", "Gracias por tu compra. Tu pedido 7788 llegará el jueves.", "informational", False),
])
def test_matriz_compras_y_reservas(mid, subject, body, expected, creates_case):
    result = classify("reservas@viajes-uno.example", subject, body)
    assert result[0] == expected and result[3] is creates_case, (mid, result)


# =========================================================================
# Hallazgos de la revisión automática del PR #222 (Bugbot), con prueba cada uno
# =========================================================================
def test_rev01_nota_propia_urgente_no_escala_recordatorio_ni_prioridad():
    c = case_row("C-r1", thread="t-r1", waiting_on="external", status="in_progress",
                 last_activity_at=at(3), priority="normal", risk=40)
    m = msg("r1", A1, OWN_B, "Recordatorio urgente", "Recordatorio urgente: revisar esto hoy, es urgente.", at(4), thread="t-r1")
    db = world([m], cases=[c])
    run_pending(db)
    case = case_of(db, "C-r1")
    assert link_of(db, "r1") == "C-r1"
    assert case["reminder_count"] == 0 and case["priority"] == "normal" and case["risk_score"] == 40
    assert case["waiting_on"] == "external" and case["status"] == "in_progress"
    titles = [e.get("title") for e in db.tables.get("case_events", []) if e.get("case_id") == "C-r1"]
    assert "Recordatorio recibido" not in titles, titles


def test_rev02_any_ya_no_cuenta_como_negador():
    assert not scc._SEC_NEGATION_BEFORE.search("please review any ")
    assert scc._SEC_NEGATION_BEFORE.search("there was no ")


@pytest.mark.parametrize("body", [
    "We detected a new sign-in and ask you to review any suspicious activity on your account.",
    "Revisa cualquier actividad sospechosa: detectamos un acceso desde un dispositivo nuevo.",
])
def test_rev02_any_no_es_negacion(body):
    assert scc.assess_security(body.lower(), sender="Seguridad <seguridad@servicio.example>").kind == "alert"


@pytest.mark.parametrize("text, kind", [
    ("Hola, recibo tu mensaje y te respondo mañana.", None),
    ("¿Me envías tu comprobante de domicilio para el trámite?", None),
    ("Adjunto tu recibo de pago de noviembre.", "paid"),
    ("Tu recibo electrónico está disponible.", "receipt"),
    ("Comprobante de transferencia SPEI.", "receipt"),
])
def test_rev03_recibo_verbo_y_comprobante_de_domicilio_no_son_recibos(text, kind):
    assert scc.receipt_kind(text.lower()) == kind


def test_rev03_respuesta_humana_con_la_palabra_recibo_va_a_revision():
    result = classify("Ana Prueba <ana.prueba@empresa-uno.example>", "Re: documentos",
                      "Te comparto el recibo de pago que me pediste, ¿lo puedes revisar?",
                      in_reply_to="<orig@empresa-uno.example>")
    assert result[0] in {"review", "action_required"}, result


def test_rev04_nota_propia_vinculada_no_genera_evento_de_alta_severidad():
    c = case_row("C-r4", thread="t-r4", waiting_on="external", status="in_progress", last_activity_at=at(3))
    m = msg("r4", A1, OWN_B, "Recordatorio urgente", "Recordatorio urgente: es urgente, revisar hoy.", at(4), thread="t-r4")
    db = world([m], cases=[c])
    run_pending(db)
    events = [e for e in db.tables.get("case_events", []) if e.get("case_id") == "C-r4"]
    assert events and all(int(e.get("level") or e.get("event_level") or 1) <= 1 for e in events), events


@pytest.mark.parametrize("sender", ["tickets@tienda-uno.example", "cobros@empresa-uno.example"])
def test_rev05_url_con_query_no_es_pregunta(sender):
    body = "Pago recibido. Gracias. Consulta tu comprobante en https://tienda-uno.example/r?id=123&t=abc"
    assert classify(sender, "Pago recibido", body)[0] == "notice"
    assert classify(sender, "Pago recibido", "Pago recibido. ¿Necesitas factura?")[0] == "review"


@pytest.mark.parametrize("body", [
    "Hola, ¿ya revisaste el documento en https://docs.empresa-uno.example/d/123?",
    "Hola, ¿ya revisaste el documento en https://docs.empresa-uno.example/d/123? Avísame.",
])
def test_rev06_pregunta_que_termina_en_enlace_sigue_siendo_pregunta(body):
    assert scc._has_question(body.lower())
    assert classify("Ana Prueba <ana.prueba@empresa-uno.example>", "Documento", body)[0] in {"review", "action_required"}


def test_rev07_query_cortada_en_el_limite_no_es_pregunta():
    prefix = "pago recibido. " + "x" * (799 - len("pago recibido. ") - len("https://t.example/r"))
    text = prefix + "https://t.example/r?id=123&t=abc"
    assert text[799] == "?" and not scc._has_question(text)
    assert scc._has_question("pago recibido. ¿necesitas factura?")
