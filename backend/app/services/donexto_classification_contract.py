"""Contrato de clasificación por evidencia sostenida (Grokbot de Donexto).

Construye el contexto que se le daría al modelo de inteligencia y valida su
salida estructurada: categoría, confianza y evidencia citada.

Detrás de ``DONEXTO_AI_CLASSIFICATION_CONTEXT_ENABLED`` (apagada por defecto).
No se conecta al clasificador en producción, no llama a ningún modelo y no
toca BRAIN_V1 ni ninguna otra bandera.

También incluye un clasificador de referencia determinista que aplica las
reglas de evidencia; sirve como línea base medible para la suite de regresión
del registro de modelos.
"""

from __future__ import annotations

import os
import re
import unicodedata
from typing import Any

from app.services.classification_catalog import identify_sender
from app.services.donexto_knowledge import (
    KNOWLEDGE_VERSION,
    classification_rules_text,
    knowledge_fingerprint,
)

CLASSIFICATION_CONTEXT_FLAG = "DONEXTO_AI_CLASSIFICATION_CONTEXT_ENABLED"
_TRUE = {"1", "true", "yes", "on", "si", "sí"}

CATEGORIES = (
    "money", "orders", "subscriptions", "work", "home", "health", "bills",
    "travel", "security", "government", "insurance", "education", "social",
    "events", "promos", "other",
)

EVIDENCE_SOURCES = ("sender_domain", "intent", "subject", "body", "attachment")

OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["category", "confidence", "evidence", "knowledge_version"],
    "properties": {
        "category": {"type": "string", "enum": list(CATEGORIES)},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "evidence": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["source", "quote"],
                "properties": {
                    "source": {"type": "string", "enum": list(EVIDENCE_SOURCES)},
                    "quote": {"type": "string"},
                },
            },
        },
        "knowledge_version": {"type": "string"},
        "needs_review": {"type": "boolean"},
        "reason": {"type": "string"},
    },
}


def classification_context_enabled() -> bool:
    return os.getenv(CLASSIFICATION_CONTEXT_FLAG, "false").strip().lower() in _TRUE


def build_classification_context() -> dict[str, Any]:
    """Contexto inyectable para el modelo de inteligencia (sin activar nada)."""
    instructions = "\n".join(
        [
            "Clasifica el correo de Donexto con evidencia sostenida.",
            "Prioridad: dominio real del remitente > intención del mensaje > evidencia en texto y adjuntos.",
            "Nunca decidas por una palabra suelta del asunto o del nombre del titular.",
            "Devuelve solo JSON con: category, confidence (0-1), evidence [{source, quote}], knowledge_version, needs_review.",
            "Cada elemento de evidence cita textualmente el dominio, la frase o el adjunto que sostiene la categoría.",
            "",
            classification_rules_text(),
        ]
    )
    return {
        "instructions": instructions,
        "output_schema": OUTPUT_SCHEMA,
        "knowledge_version": KNOWLEDGE_VERSION,
        "knowledge_fingerprint": knowledge_fingerprint(),
        "enabled": classification_context_enabled(),
    }


def classification_context_if_enabled() -> dict[str, Any] | None:
    """Punto de enchufe: None mientras la bandera esté apagada."""
    if not classification_context_enabled():
        return None
    return build_classification_context()


def validate_classification_output(output: Any) -> list[str]:
    """Errores del esquema de salida. Lista vacía = válido."""
    errors: list[str] = []
    if not isinstance(output, dict):
        return ["output_not_object"]
    allowed = set(OUTPUT_SCHEMA["properties"])
    for key in OUTPUT_SCHEMA["required"]:
        if key not in output:
            errors.append(f"missing:{key}")
    for key in output:
        if key not in allowed:
            errors.append(f"unexpected:{key}")
    if "category" in output and output["category"] not in CATEGORIES:
        errors.append("invalid_category")
    conf = output.get("confidence")
    if "confidence" in output and (
        isinstance(conf, bool) or not isinstance(conf, (int, float)) or not 0 <= conf <= 1
    ):
        errors.append("invalid_confidence")
    ev = output.get("evidence")
    if "evidence" in output:
        if not isinstance(ev, list):
            errors.append("evidence_not_list")
        else:
            if not ev and output.get("category") not in ("other", None):
                errors.append("evidence_required")
            for item in ev:
                if (
                    not isinstance(item, dict)
                    or item.get("source") not in EVIDENCE_SOURCES
                    or not isinstance(item.get("quote"), str)
                    or not item.get("quote", "").strip()
                ):
                    errors.append("invalid_evidence_item")
                    break
    if "knowledge_version" in output and output["knowledge_version"] != KNOWLEDGE_VERSION:
        errors.append("knowledge_version_mismatch")
    return errors


# ---------------------------------------------------------------------------
# Clasificador de referencia (determinista, sin modelo)
# ---------------------------------------------------------------------------

def _fold(text: str) -> str:
    text = unicodedata.normalize("NFD", text or "")
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    return text.lower()


_ORDER_EVIDENCE = re.compile(
    r"\b(pedido|order|paquete|package|rastreo|tracking|guia de envio|numero de guia|"
    r"en camino|enviado|shipped|entrega|delivered|delivery|out for delivery)\b"
)
_SHIPPING_VERB = re.compile(r"\b(envio|enviar|enviamos|enviare|te envio|le envio)\b")
_HEALTH_EVIDENCE = re.compile(
    r"\b(cita medica|consulta medica|hospital|farmacia|laboratorio|receta|resultados clinicos|"
    r"doctor|doctora|clinica|medical appointment|prescription|lab results)\b"
)
_HEALTH_WORD = re.compile(r"\b(salud|health)\b")
_SECURITY = re.compile(
    r"\b(codigo de verificacion|verification code|inicio de sesion|sign-?in|contrasena|password|"
    r"nuevo dispositivo|alerta de seguridad|security alert)\b"
)
_PROMO = re.compile(r"\b(oferta|descuento|promo|% off|sale|cupon|coupon|newsletter)\b")
_BILLS = re.compile(r"\b(factura|recibo|invoice|cfdi|estado de cuenta|statement|vencimiento|fecha limite)\b")
_TRAVEL = re.compile(r"\b(vuelo|flight|reservacion|reserva|booking|hotel|itinerario|check-?in)\b")
_GOV = re.compile(r"\b(sat|imss|issste|infonavit|declaracion|impuesto|tax|tramite)\b")
_SUBS = re.compile(r"\b(suscripcion|subscription|renovacion|renewal|membresia)\b")


def classify_with_evidence(
    *,
    sender: str,
    subject: str = "",
    body: str = "",
    attachments: list[str] | None = None,
) -> dict[str, Any]:
    """Salida estructurada con categoría, confianza y evidencia citada."""
    attachments = attachments or []
    subject_f, body_f = _fold(subject), _fold(body)
    attach_f = _fold(" ".join(attachments))
    text = " ".join([subject_f, body_f, attach_f])
    evidence: list[dict[str, str]] = []

    identity = identify_sender(sender)
    vertical = (identity or {}).get("vertical")
    domain = (identity or {}).get("host") or (identity or {}).get("domain")

    def result(category: str, confidence: float, reason: str, review: bool = False) -> dict[str, Any]:
        return {
            "category": category,
            "confidence": round(confidence, 2),
            "evidence": evidence,
            "knowledge_version": KNOWLEDGE_VERSION,
            "needs_review": review,
            "reason": reason,
        }

    if vertical == "bank":
        evidence.append({"source": "sender_domain", "quote": str(domain)})
        if _PROMO.search(text) and not _BILLS.search(text):
            m = _PROMO.search(text)
            evidence.append({"source": "intent", "quote": m.group(0)})
            return result("promos", 0.8, "banco con intención promocional")
        return result("money", 0.95, "dominio bancario/financiero del remitente")

    if _SECURITY.search(text):
        evidence.append({"source": "intent", "quote": _SECURITY.search(text).group(0)})
        return result("security", 0.85, "aviso de seguridad")

    if vertical == "commerce" or _ORDER_EVIDENCE.search(text):
        if vertical == "commerce":
            evidence.append({"source": "sender_domain", "quote": str(domain)})
        m = _ORDER_EVIDENCE.search(text)
        if m:
            evidence.append({"source": "subject" if m.group(0) in subject_f else "body", "quote": m.group(0)})
        if _PROMO.search(text) and not m:
            return result("promos", 0.7, "comercio con intención promocional")
        return result("orders", 0.85, "evidencia de compra o envío")

    if _HEALTH_EVIDENCE.search(text):
        evidence.append({"source": "intent", "quote": _HEALTH_EVIDENCE.search(text).group(0)})
        return result("health", 0.85, "evidencia sostenida de salud")

    for pattern, category, reason in (
        (_TRAVEL, "travel", "evidencia de viaje o reserva"),
        (_SUBS, "subscriptions", "evidencia de suscripción"),
        (_BILLS, "bills", "evidencia de factura o vencimiento"),
        (_GOV, "government", "evidencia de gobierno o trámite"),
    ):
        m = pattern.search(text)
        if m:
            evidence.append({"source": "subject" if m.group(0) in subject_f else "body", "quote": m.group(0)})
            return result(category, 0.75, reason)

    if _PROMO.search(text):
        evidence.append({"source": "intent", "quote": _PROMO.search(text).group(0)})
        return result("promos", 0.7, "intención promocional")

    # Palabras sueltas que NO bastan: se reportan como evidencia débil y se pide revisión.
    weak = _HEALTH_WORD.search(text) or _SHIPPING_VERB.search(text)
    if weak:
        evidence.append({"source": "subject" if weak.group(0) in subject_f else "body", "quote": weak.group(0)})
        return result("other", 0.3, "solo palabra suelta, sin evidencia sostenida", review=True)
    return result("other", 0.2, "sin evidencia suficiente", review=True)
