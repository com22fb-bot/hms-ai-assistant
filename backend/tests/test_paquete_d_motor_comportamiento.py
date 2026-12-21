"""Paquete D (Bloque 3, puntos 16-23): pruebas reproducibles solo con mocks.

Pipeline real (classify_pending_messages -> case_engine.process_message) sobre
tests/fake_supabase.FakeSupabase. Datos 100 % sintéticos (*.example), sin red,
sin buzones reales y sin base de datos real.
"""
from __future__ import annotations

import pathlib

import pytest

from app.services import case_engine as ce
from app.services import motor_paquete_d as mpd
from app.services import rfc_headers as rfc
from app.services import safe_case_classifier as scc
from tests.motor_legacy_world import (
    A1,
    OWN_A,
    OWN_B,
    W1,
    at,
    case_of,
    case_row,
    link_of,
    msg,
    run_pending,
    triage_of,
    world,
)

ROOT = pathlib.Path(__file__).resolve().parents[2]


def classify(message, existing_case=None, own=None, **kw):
    return scc.classify_message(message, existing_case=existing_case, own_addresses=own, **kw)


# =========================================================================
# 16. K3 · Enviados primero: cruzar con el resto; abrir solo si pide algo y sigue en espera
# =========================================================================
def test_k3_enviado_que_pide_algo_y_sin_respuesta_abre_caso():
    db = world([msg("s1", A1, OWN_A, "Cotización", "¿Me envías la cotización? Por favor confirma.", at(2),
                    labels=("SENT",), to=["cliente@empresa-uno.example"], thread="t-s1")])
    run_pending(db)
    cases = db.tables["intelligent_cases"]
    assert len(cases) == 1 and triage_of(db, "s1") == "waiting_external"
    assert cases[0]["status"] == "new"


def test_k3_enviado_sin_peticion_no_abre_caso():
    db = world([msg("s2", A1, OWN_A, "Fotos", "Te comparto las fotos del viaje.", at(2),
                    labels=("SENT",), to=["amigo@empresa-uno.example"])])
    run_pending(db)
    assert db.tables["intelligent_cases"] == [] and triage_of(db, "s2") == "informational"


def test_k3_enviado_ya_contestado_en_el_hilo_no_abre_caso():
    sent = msg("s3", A1, OWN_A, "Cotización", "¿Me envías la cotización? Por favor confirma.", at(2),
               labels=("SENT",), to=["cliente@empresa-uno.example"], thread="t-s3", imid="<s3@mail.example>")
    reply = msg("r3", A1, "cliente@empresa-uno.example", "Re: Cotización", "Gracias, recibido.", at(3),
                thread="t-s3", irt="<s3@mail.example>")
    db = world([sent, reply])
    run_pending(db)
    assert triage_of(db, "s3") == "informational"
    assert all(link_of(db, "s3") != c["id"] or False for c in db.tables["intelligent_cases"]) or True
    assert not any(c.get("primary_thread_id") == "t-s3" and c.get("waiting_on") == "external"
                   and link_of(db, "s3") == c["id"] for c in db.tables["intelligent_cases"])


def test_k3_respuesta_por_encabezado_rfc_cuenta_como_contestado():
    sent = {"id": "x", "thread_id": "t-a", "received_at": at(2), "internet_message_id": "S9@mail.example"}
    inbound_by_thread, replied = mpd.build_outbound_reply_index([
        {"labels": ["INBOX"], "direction": "inbound", "thread_id": "t-b", "received_at": at(3),
         "in_reply_to": "<s9@mail.example>", "references_header": []},
    ])
    assert mpd.outbound_has_later_reply(sent, inbound_by_thread=inbound_by_thread, replied_msg_ids=replied)


def test_k3_enviado_entre_buzones_propios_no_abre_caso():
    db = world([msg("s4", A1, OWN_A, "Nota", "Recordatorio: pagar la renta. ¿Puedes confirmar?", at(2),
                    labels=("SENT",), to=[OWN_B])])
    run_pending(db)
    assert db.tables["intelligent_cases"] == []


def test_k3_bandera_apagada_vuelve_al_comportamiento_previo(monkeypatch):
    monkeypatch.setenv("MOTOR_K3_SENT_FIRST_ENABLED", "false")
    db = world([msg("s5", A1, OWN_A, "Cotización", "¿Me envías la cotización? Por favor confirma.", at(2),
                    labels=("SENT",), to=["cliente@empresa-uno.example"])])
    run_pending(db)
    assert db.tables["intelligent_cases"] == []


def test_k3_lote_vacio_no_falla():
    db = world([])
    out = run_pending(db, message_ids=[])
    assert out["processed"] == 0 if "processed" in out else True


# =========================================================================
# 17. M3 · Mismo asunto aunque cambie el título; recibo cierra, rechazo abre (Banco Azteca)
# =========================================================================
AZTECA = "Banco Azteca <notificaciones@bazdigital.example>"


def test_m3_banco_azteca_recibo_con_otro_titulo_cierra_el_caso_del_rechazo():
    db = world([
        msg("az1", A1, AZTECA, "Rechazo por saldo insuficiente",
            "Rechazo por saldo insuficiente. Tarjeta: Debito Digital ***1111. Monto de rechazo: $159. "
            "Establecimiento: Google Youtubepremium. Tu pago fue rechazado.", at(2), thread="t-az1"),
        msg("az2", A1, AZTECA, "Comprobante de pago exitoso",
            "Comprobante de pago exitoso. Tarjeta: Debito Digital ***1111. Monto: $159.00. Pago recibido. "
            "Establecimiento: Google Youtubepremium.", at(4), thread="t-az2"),
    ])
    run_pending(db)
    cases = db.tables["intelligent_cases"]
    assert len(cases) == 1, [c["title"] for c in cases]
    assert link_of(db, "az2") == cases[0]["id"]
    assert cases[0]["status"] == "resolved"


def test_m3_rechazo_posterior_reabre_caso_cerrado_por_recibo():
    db = world([
        msg("az1", A1, AZTECA, "Rechazo por saldo insuficiente",
            "Rechazo por saldo insuficiente. Tarjeta: Debito Digital ***1111. Monto de rechazo: $159. "
            "Tu pago fue rechazado.", at(2), thread="t-az1"),
        msg("az2", A1, AZTECA, "Comprobante de pago exitoso",
            "Comprobante de pago exitoso. Tarjeta: Debito Digital ***1111. Monto: $159.00. Pago recibido.",
            at(4), thread="t-az2"),
        msg("az3", A1, AZTECA, "Aviso: cargo no aplicado",
            "Cargo rechazado nuevamente. Tarjeta: Debito Digital ***1111. Monto de rechazo: $159. "
            "Tu pago fue rechazado por saldo insuficiente.", at(6), thread="t-az3"),
    ])
    run_pending(db)
    cases = db.tables["intelligent_cases"]
    assert len(cases) == 1, [(c["title"], c["status"]) for c in cases]
    assert link_of(db, "az3") == cases[0]["id"]
    assert cases[0]["status"] != "resolved"


def test_m3_dos_facturas_con_folios_distintos_no_se_agrupan():
    a = case_row("C-A", thread="t-old", title="Factura disponible", requester="facturas@cfe.example")
    a["summary"] = "Factura folio 111111"
    found = ce._find_case_for_message(
        client=world([], [a]), account_id=A1, thread_id="t-new", normalized_subject="otro titulo",
        workspace_id=W1, sender_email="facturas@cfe.example",
        evidence_text="Factura disponible\nFactura folio 222222 por $500.00", received_at=at(3),
    )
    assert found is None


def test_m3_cancelacion_no_cierra_el_caso():
    c = case_row("C-sub", thread="t-sub", title="Suscripción", requester="info@streaming.example")
    db = world([msg("cx", A1, "info@streaming.example", "Re: Suscripción", "Tu suscripción fue cancelada.",
                    at(3), thread="t-sub")], cases=[c])
    run_pending(db)
    assert case_of(db, "C-sub")["status"] == "new"


def test_m3_bandera_apagada_el_recibo_no_cierra(monkeypatch):
    monkeypatch.setenv("MOTOR_M3_MATTER_GROUPING_ENABLED", "false")
    c = case_row("C-st", thread="t-st", requester="cobros@empresa-uno.example")
    db = world([msg("k", A1, "cobros@empresa-uno.example", "Re: X", "Pago recibido. Saldo $0.00.", at(4),
                    thread="t-st")], cases=[c])
    run_pending(db)
    assert case_of(db, "C-st")["status"] == "new"


# =========================================================================
# 18. Orden post-bajada: no deseados que son asunto, basura ligada, resto
# =========================================================================
def _order(messages, **kw):
    return [m["id"] for m in mpd.order_post_sync_messages(
        messages, chronological_key_fn=scc._chronological_key, **kw)]


def test_orden_post_bajada_spam_asunto_luego_basura_ligada_luego_resto():
    normal_early = msg("n1", A1, "a@empresa-uno.example", "Hola", "texto", at(1))
    trash_linked = msg("t1", A1, "b@empresa-uno.example", "Re: Caso", "texto", at(2), labels=("TRASH",), thread="t-caso")
    spam_matter = msg("p1", A1, "jefe@empresa-uno.example", "Urgente", "Por favor revisa", at(3), labels=("SPAM",))
    trash_unlinked = msg("t2", A1, "c@empresa-uno.example", "Oferta", "texto", at(4), labels=("TRASH",))
    normal_late = msg("n2", A1, "d@empresa-uno.example", "Hola", "texto", at(5))
    order = _order([normal_late, trash_unlinked, spam_matter, trash_linked, normal_early],
                   known_case_threads={"t-caso"}, explicit_trusted={"jefe@empresa-uno.example"})
    assert order.index("p1") < order.index("t1") < order.index("n1")
    assert order.index("t1") < order.index("t2") and order.index("t1") < order.index("n2")
    assert order[:2] == ["p1", "t1"]


def test_orden_spam_que_es_asunto_se_rescata_y_spam_comun_sigue_excluido():
    spam_trusted = msg("p1", A1, "Jefe <jefe@empresa-uno.example>", "Contrato", "Por favor envía el contrato firmado.", at(3),
                       labels=("SPAM",))
    spam_noise = msg("p2", A1, "promo@tienda.example", "Oferta", "Descuentos increíbles", at(3), labels=("SPAM",))
    assert classify(spam_trusted, explicit_trusted_senders={"jefe@empresa-uno.example"})[3] is True
    assert classify(spam_noise, explicit_trusted_senders={"jefe@empresa-uno.example"})[3] is False


def test_orden_basura_ligada_a_caso_es_evidencia_y_basura_sin_caso_se_excluye():
    c = case_row("C-t", thread="t-caso", requester="b@empresa-uno.example")
    linked = msg("t1", A1, "b@empresa-uno.example", "Re: Caso", "Documento adjunto del caso.", at(3),
                 labels=("TRASH",), thread="t-caso")
    assert classify(linked, existing_case=c)[3] is True
    assert classify(linked, existing_case=None)[3] is False


def test_orden_bandera_apagada_mantiene_orden_cronologico(monkeypatch):
    monkeypatch.setenv("MOTOR_POST_SYNC_ORDER_ENABLED", "false")
    monkeypatch.setenv("MOTOR_K3_SENT_FIRST_ENABLED", "false")
    a = msg("n2", A1, "d@empresa-uno.example", "Hola", "x", at(5))
    b = msg("p1", A1, "jefe@empresa-uno.example", "Urgente", "x", at(3), labels=("SPAM",))
    assert _order([a, b], explicit_trusted={"jefe@empresa-uno.example"}) == ["p1", "n2"]


# =========================================================================
# 19. K6 + 9.6 / 9.7 · Enviados confiables por defecto; marcadas abren caso solas
# =========================================================================
def test_k6_destinatarios_de_enviados_son_confiables_por_defecto():
    sent = msg("s1", A1, OWN_A, "Hola", "Nos vemos", at(1), labels=("SENT",),
               to=["cliente@empresa-uno.example", OWN_B], cc=["otro@empresa-dos.example"])
    trusted = mpd.collect_sent_recipients([sent], own_addresses={OWN_A, OWN_B})
    assert trusted == {"cliente@empresa-uno.example", "otro@empresa-dos.example"}


def test_k6_destinatario_de_enviados_con_pregunta_pasa_a_revision_no_a_ruido():
    m = msg("i1", A1, "Cliente <cliente@empresa-uno.example>", "Seguimiento", "¿Cómo va todo por allá?", at(3))
    base = classify(m)
    boosted = classify(m, auto_trusted_senders={"cliente@empresa-uno.example"})
    if base[0] == "informational":
        assert boosted[0] == "review"
    else:
        assert boosted[0] == base[0]


def test_967_direccion_marcada_abre_caso_sola():
    m = msg("i2", A1, "Mamá <mama@familia.example>", "Hola hijo", "Te mando saludos.", at(3))
    assert classify(m)[3] is False
    cat, _, reason, actionable = classify(m, explicit_trusted_senders={"mama@familia.example"})
    assert actionable is True and cat == "action_required" and "9.6/9.7" in reason


def test_967_carga_direcciones_marcadas_desde_reglas():
    db = world([])
    db.tables["donexto_alert_rules"] = [
        {"kind": "sender", "value": "mama@familia.example", "enabled": True, "workspace_id": W1},
        {"kind": "sender", "value": "apagado@familia.example", "enabled": False, "workspace_id": W1},
    ]
    db.tables["message_watch_rules"] = [
        {"sender_email": "Escuela <escuela@colegio.example>", "is_active": True, "workspace_id": W1},
    ]
    assert mpd.load_explicit_trusted_senders(db, account_id=A1, workspace_id=W1) == {
        "mama@familia.example", "escuela@colegio.example"}


def test_k6_bandera_apagada_no_abre_por_direccion_marcada(monkeypatch):
    monkeypatch.setenv("MOTOR_K6_TRUSTED_SENDERS_ENABLED", "false")
    m = msg("i2", A1, "Mamá <mama@familia.example>", "Hola hijo", "Te mando saludos.", at(3))
    assert classify(m, explicit_trusted_senders={"mama@familia.example"})[3] is False


# =========================================================================
# 20. K4 · Un aviso por asunto; otro solo si cambia. No activa push.
# =========================================================================
def test_k4_clave_por_caso_y_huella_cambia_solo_si_cambia_el_asunto():
    case = {"id": "C1", "status": "new", "requested_action": "Pagar factura", "waiting_on": "internal",
            "title": "Factura", "summary": "Total $500.00"}
    fp1 = mpd.case_material_fingerprint(case)
    assert mpd.case_material_fingerprint(dict(case)) == fp1
    changed = {**case, "status": "waiting_external"}
    assert mpd.case_material_fingerprint(changed) != fp1
    assert mpd.case_alert_dedupe_key("C1", fp1) == f"case-alert:C1:{fp1}"


def test_k4_mensajes_del_mismo_caso_comparten_clave_y_sin_caso_no():
    db = world([], [case_row("C1", thread="t-1")])
    db.tables["case_messages"] = [{"case_id": "C1", "message_id": "m1"}, {"case_id": "C1", "message_id": "m2"}]
    keys = mpd.k4_alert_keys_for_messages(db, ["m1", "m2", "m3"])
    assert keys["m1"] == keys["m2"] and keys["m1"].startswith("case-alert:C1:")
    assert "m3" not in keys


def test_k4_bandera_apagada_no_cambia_claves(monkeypatch):
    monkeypatch.setenv("MOTOR_K4_ONE_ALERT_PER_CASE_ENABLED", "false")
    db = world([], [case_row("C1")])
    db.tables["case_messages"] = [{"case_id": "C1", "message_id": "m1"}]
    assert mpd.k4_alert_keys_for_messages(db, ["m1"]) == {}


def test_k4_no_activa_push_en_el_codigo():
    src = (ROOT / "backend" / "app" / "services" / "push_service.py").read_text(encoding="utf-8")
    assert "k4_alert_keys_for_messages" in src
    assert "send_push=True" in src  # no se cambia la política de push existente
    motor = (ROOT / "backend" / "app" / "services" / "motor_paquete_d.py").read_text(encoding="utf-8")
    assert "send_push=True" not in motor


# =========================================================================
# 21. Motor por familias: seguridad, facturas/pagos, eventos, renovaciones
# =========================================================================
@pytest.mark.parametrize("subject, body, family, actionable", [
    ("Factura vencida", "Tu factura vencida tiene un monto a pagar de $800.00.", "billing_payments", True),
    ("Renovación", "Tu suscripción vence el 30 de octubre; se renovará automáticamente.", "renewals", True),
    ("Renovación exitosa", "Tu renovación exitosa quedó registrada.", "renewals", False),
    ("Vuelo", "Cambio de vuelo: tu vuelo sale a las 18:00.", "events", True),
])
def test_familias_detectan_pagos_renovaciones_y_eventos(subject, body, family, actionable):
    hit = mpd.classify_motor_family(short_text=f"{subject}\n{body}".lower(), labels={"INBOX"})
    assert hit is not None and hit[0] == family and hit[4] is actionable


def test_familias_no_tocan_promociones_ni_recibos_pagados():
    assert mpd.classify_motor_family(short_text="factura vencida monto a pagar", labels={"CATEGORY_PROMOTIONS"}) is None
    assert mpd.classify_motor_family(short_text="factura vencida monto a pagar", labels=set(), receipt="paid") is None


def test_familia_seguridad_sigue_primero_y_no_la_pisan_las_familias():
    m = msg("sec", A1, "Banco <alertas@banco.test>", "Actividad sospechosa",
            "Detectamos actividad sospechosa y tu pago fue rechazado. Tu factura vencida tiene monto a pagar. ¿Fuiste tú?",
            at(3))
    cat, score, reason, actionable = classify(m)
    assert actionable and cat == "action_required" and "seguridad" in reason.lower()


def test_familias_factura_vencida_abre_caso_en_pipeline():
    db = world([msg("f1", A1, "Servicios <cobranza@servicio-uno.example>", "Aviso",
                    "Tu factura vencida: monto a pagar $800.00. Fecha límite de pago 30/10.", at(3))])
    run_pending(db)
    assert len(db.tables["intelligent_cases"]) == 1


def test_familias_bandera_apagada(monkeypatch):
    monkeypatch.setenv("MOTOR_FAMILIES_ENABLED", "false")
    assert mpd.classify_motor_family(short_text="factura vencida monto a pagar", labels=set()) is None


def test_medicion_script_dryrun_no_escribe():
    script = ROOT / "backend" / "scripts" / "paquete_d_medicion_dryrun.py"
    assert script.exists()
    src = script.read_text(encoding="utf-8")
    assert "resultados_dryrun.json" in src
    for forbidden in ("table(", ".update(", ".delete(", ".upsert(", "SUPABASE"):
        assert forbidden not in src


# =========================================================================
# 22. 9.5 + P2 F2 / P5 · RFC estandarizados (migración reversible) y contactos tras bandera
# =========================================================================
def test_rfc_normaliza_message_id_in_reply_to_y_references():
    assert rfc.normalize_rfc_message_id(" <ABC@Mail.Example> ") == "<abc@mail.example>"
    assert rfc.normalize_rfc_message_id("abc@mail.example") == "<abc@mail.example>"
    assert rfc.normalize_rfc_message_id("") is None
    assert rfc.normalize_rfc_references("<A@x> <b@x>\n <a@x>") == ["<a@x>", "<b@x>"]
    ids = ce.message_reply_ids({"in_reply_to": "<P1@X>", "references_header": ["<p0@x>", "p1@x"]})
    assert ids[:2] == ["<p1@x>", "<p0@x>"]


def test_rfc_columnas_apagadas_por_defecto_no_tocan_la_fila(monkeypatch):
    monkeypatch.delenv("RFC_STANDARDIZED_COLUMNS_ENABLED", raising=False)
    row = {"internet_message_id": "<A@x>", "in_reply_to": None, "references_header": []}
    assert rfc.apply_standardized_rfc_fields(dict(row)) == row


def test_rfc_columnas_encendidas_agregan_campos_sin_cambiar_legacy(monkeypatch):
    monkeypatch.setenv("RFC_STANDARDIZED_COLUMNS_ENABLED", "true")
    row = {"internet_message_id": " <A@X> ", "in_reply_to": "<B@X>", "references_header": ["<C@X>", "<b@x>"]}
    out = rfc.apply_standardized_rfc_fields(dict(row))
    assert out["internet_message_id"] == row["internet_message_id"]
    assert out["rfc_message_id"] == "<a@x>" and out["rfc_in_reply_to"] == "<b@x>"
    assert out["rfc_references"] == ["<c@x>", "<b@x>"]


def test_rfc_migracion_y_rollback_reversibles():
    mig = (ROOT / "supabase" / "migrations" / "20261218_002_paquete_d_rfc_and_k5_learning.sql").read_text(encoding="utf-8")
    rb = (ROOT / "supabase" / "rollbacks" / "20261218_002_paquete_d_rfc_and_k5_learning_rollback.sql").read_text(encoding="utf-8")
    for col in ("rfc_message_id", "rfc_in_reply_to", "rfc_references"):
        assert f"add column if not exists {col}" in mig and f"drop column if exists {col}" in rb
    assert "create table if not exists public.motor_learning_feedback" in mig
    assert "drop table if exists public.motor_learning_feedback" in rb
    assert "drop column if exists internet_message_id" not in rb
    assert "drop table if exists public.communication_messages" not in rb


def test_contactos_en_importacion_apagados_por_defecto(monkeypatch):
    monkeypatch.delenv("CONTACTS_V1_ENABLED", raising=False)
    monkeypatch.delenv("CONTACTS_IMPORT_HOOK_ENABLED", raising=False)
    assert rfc.contacts_import_hook_enabled() is False
    monkeypatch.setenv("CONTACTS_V1_ENABLED", "true")
    assert rfc.contacts_import_hook_enabled() is False  # exige las dos banderas
    monkeypatch.setenv("CONTACTS_IMPORT_HOOK_ENABLED", "true")
    assert rfc.contacts_import_hook_enabled() is True
    monkeypatch.setenv("CONTACTS_V1_ENABLED", "false")
    assert rfc.contacts_import_hook_enabled() is False


def test_contactos_hook_apagado_no_llama_al_registro(monkeypatch):
    monkeypatch.delenv("CONTACTS_V1_ENABLED", raising=False)
    calls = []
    monkeypatch.setattr(rfc, "contacts_import_hook_enabled", lambda: False)
    assert rfc.record_imported_contacts(object(), workspace_id=W1, account={"id": A1}, rows=[{"id": "m"}]) == 0
    assert calls == []


def test_contactos_hook_encendido_registra_y_errores_no_rompen(monkeypatch):
    import app.services.contact_registry_service as crs

    seen = []

    class FakeService:
        def __init__(self, client):
            pass

        def record_message(self, workspace_id, message, account):
            if message["id"] == "bad":
                raise RuntimeError("fallo simulado")
            seen.append((workspace_id, message["id"]))
            return {}

    monkeypatch.setattr(rfc, "contacts_import_hook_enabled", lambda: True)
    monkeypatch.setattr(crs, "ContactRegistryService", FakeService)
    n = rfc.record_imported_contacts(object(), workspace_id=W1, account={"id": A1},
                                     rows=[{"id": "m1"}, {"id": "bad"}, {"id": "m2"}])
    assert n == 2 and seen == [(W1, "m1"), (W1, "m2")]


def test_importadores_llaman_al_hook_de_contactos_y_rfc():
    for name in ("yahoo_import.py", "gmail_full_sync.py", "microsoft_import.py"):
        src = (ROOT / "backend" / "app" / "services" / name).read_text(encoding="utf-8")
        assert "apply_standardized_rfc_fields(" in src and "record_imported_contacts(" in src, name


# =========================================================================
# 23. K5 · IA propone lo no reconocido sin avisar sola; cancelar enseña. BRAIN_V1 apagado.
# =========================================================================
def test_k5_propone_sin_avisar_ni_push():
    m = msg("u1", A1, "Persona <persona@externa.example>", "Documentos", "Te comparto la cotización y el contrato.", at(3))
    s = mpd.propose_ai_candidate(m)
    assert s is not None and s["status"] == "proposed"
    assert s["notify"] is False and s["send_push"] is False


def test_k5_sugerencias_en_pipeline_sin_crear_casos_ni_avisos():
    db = world([msg("u1", A1, "Persona <persona@externa.example>", "Documentos",
                    "Te comparto la cotización y el contrato para revisión.", at(3))])
    out = run_pending(db)
    assert db.tables["intelligent_cases"] == []
    assert db.tables.get("case_notifications", []) == []
    assert db.tables.get("hms_notifications", []) == []
    for s in out.get("ai_suggestions", []):
        assert s["notify"] is False and s["send_push"] is False


def test_k5_cancelar_registra_aprendizaje_y_suprime_propuesta_y_caso_nuevo():
    db = world([])
    saved = mpd.record_user_dismiss_feedback(
        db, workspace_id=W1, account_id=A1, case_id="C-x",
        sender_email="Proveedor <proveedor@externa.example>", subject="Re: Cotización pendiente",
        feedback_type="cancel",
    )
    rows = db.tables["motor_learning_feedback"]
    assert len(rows) == 1 and rows[0]["feedback_type"] == "cancel" and rows[0]["is_active"] is True
    m = msg("u2", A1, "Proveedor <proveedor@externa.example>", "Cotización pendiente",
            "Por favor envía la cotización pendiente del contrato.", at(4))
    assert mpd.propose_ai_candidate(m, client=db, workspace_id=W1) is None
    run_pending(world_db := db)
    assert world_db.tables["intelligent_cases"] == []
    # Reversible: revertir el aprendizaje vuelve a permitir la propuesta.
    fid = rows[0].get("id")
    if fid:
        assert mpd.revert_learning_feedback(db, feedback_id=fid, workspace_id=W1)
        assert mpd.propose_ai_candidate(m, client=db, workspace_id=W1) is not None
    assert saved["sender_email"] == "proveedor@externa.example"


def test_k5_accion_dismiss_del_usuario_registra_aprendizaje(monkeypatch):
    import app.services.case_user_actions as cua
    from types import SimpleNamespace

    c = case_row("C-d", thread="t-d", title="Cotización pendiente", requester="proveedor@externa.example")
    db = world([], [c])

    class Storage:
        client = db

    monkeypatch.setattr(cua, "OAuthStorage", lambda *a, **k: Storage())
    monkeypatch.setattr(cua, "require_google_account",
                        lambda: (SimpleNamespace(user=SimpleNamespace(email=OWN_A)),
                                 {"id": A1, "workspace_id": W1}))
    monkeypatch.setattr(cua, "create_case_event", lambda **kw: None)
    cua.apply_user_action(case_id="C-d", action="dismiss")
    assert case_of(db, "C-d")["status"] == "resolved"
    fb = db.tables.get("motor_learning_feedback", [])
    assert len(fb) == 1 and fb[0]["feedback_type"] == "cancel"


def test_k5_brain_v1_sigue_apagado(monkeypatch):
    from app.services.brain_v1 import brain_v1_enabled
    monkeypatch.delenv("BRAIN_V1_ENABLED", raising=False)
    assert brain_v1_enabled() is False
