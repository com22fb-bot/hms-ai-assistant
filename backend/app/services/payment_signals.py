"""P4 (7-dic-2026): señal de cargo rechazado o pago fallido para el motor legacy.

Un cobro que NO se pudo hacer (tarjeta rechazada, fondos insuficientes, "actualiza
tu forma de pago para seguir usando…") es una obligación pendiente del usuario
(prioridad "cargos" de Héctor). Antes caía como aviso de banco o de seguridad y
nunca creaba caso. Sin dependencias para que lo usen el clasificador y el motor.
"""
from __future__ import annotations

import re

_PAYMENT_FAILED_RE = re.compile(
    r"\bpayment\b[^\n]{0,60}?\b(?:was\s+|has\s+)?(?:unsuccessful|failed|declined)\b|"
    r"\b(?:card|tarjeta)\b[^\n]{0,30}?\b(?:was\s+)?(?:declined|rechazada|declinada)\b|"
    r"\b(?:pago|cargo|cobro|domiciliaci[oó]n|transacci[oó]n|compra)\s+(?:fue\s+|ha\s+sido\s+)?"
    r"(?:rechazad[oa]|declinad[oa]|fallid[oa]|no\s+(?:fue\s+)?(?:procesad[oa]|aprobad[oa]|exitos[oa]|realizad[oa]))\b|"
    r"\brechazo\s+por\s+saldo\s+insuficiente\b|\bsaldo\s+insuficiente\b|\binsufficient\s+funds\b|"
    r"\bno\s+(?:pudimos|se\s+pudo|hemos\s+podido)\s+(?:procesar|cobrar|realizar|completar)\s+(?:tu|el|su)\s+(?:pago|cargo|cobro)\b|"
    r"\bwe\s+(?:couldn'?t|could\s+not|were\s+unable\s+to)\s+(?:process|charge|collect)\b|"
    r"\b(?:actualiza|modifica|cambia)r?\s+(?:tu|su)\s+(?:forma|m[eé]todo|medio)\s+de\s+pago\b[^\n]{0,40}?\b(?:seguir|continuar|evitar|mantener)\b|"
    r"\bupdate\s+your\s+(?:payment\s+(?:method|details|information)|billing\s+(?:info|information|details))\b|"
    # P4 (8-dic-2026, aprobado por Héctor): "pago no autorizado" de un procesador
    # de pagos (cleverbridge: "Sentimos comunicarle que su pago no ha sido
    # autorizado"). Solo "pago/payment" en singular, no "retiros no autorizados".
    r"\bpago\s+no\s+(?:ha\s+sido\s+|fue\s+)?autorizado\b|"
    r"\bpayment\s+(?:was\s+|has\s+been\s+)?not\s+authori[sz]ed\b|"
    # Paquete G: cobros fallidos y suspensiones por falta de pago que antes caían en automated/social/review.
    r"\b(?:couldn'?t|could\s+not|unable\s+to|failed\s+to)\s+(?:process|charge|collect)\s+(?:your\s+|the\s+)?payment\b|"
    r"\berror\s+(?:de|en\s+el)\s+pago\b|\bpayment\s+error\b|\bproblem\s+billing\b|"
    r"\bunpaid\s+invoice\b|\bfactura\s+impagada\b|\bpaused\s+due\s+to\s+(?:an?\s+)?unpaid\b|"
    r"\b(?:se\s+)?(?:suspendi[oó]|paus[oó])\s+(?:tu|su|la)\s+(?:suscripci[oó]n|membres[ií]a)\b|"
    r"\b(?:your\s+)?(?:subscription|membership|projects?|account)\s+(?:has\s+been\s+|was\s+|were\s+|is\s+)?(?:paused|suspended)\b[^\n]{0,60}\b(?:payment|billing|invoice|unpaid|pago|cobro|factura)\b",
    re.IGNORECASE,
)

# Paquete G: servicio por pausarse/suspenderse o prueba por vencer/terminada.
_SERVICE_PAUSE_OR_TRIAL_RE = re.compile(
    r"\b(?:project|proyecto|servicio|service|cuenta|account)\b[^\n]{0,70}\b"
    r"(?:is\s+going\s+to\s+be\s+paused|will\s+be\s+paused|ser[aá]\s+pausad[oa]|"
    r"will\s+be\s+suspended|ser[aá]\s+suspendid[oa])\b|"
    r"\b(?:your\s+)?(?:free\s+)?trial\s+(?:ends\s+soon|expires\s+(?:today|tomorrow|soon|in\s+\d+\s+days?)|has\s+ended)\b|"
    r"\b(?:tu|la)\s+(?:versi[oó]n\s+de\s+)?prueba\b[^\n]{0,50}\b"
    r"(?:termina\s+en\s+\d+\s+d[ií]as?|termin[oó]|lleg[oó]\s+a\s+su\s+fin|vence\s+(?:hoy|ma[nñ]ana|pronto))\b|"
    r"\bse\s+cancel[oó]\s+tu\s+membres[ií]a\b[^\n]{0,60}\brestabl[eé]cela\b",
    re.IGNORECASE,
)
# Frases de publicidad que mencionan rechazos sin que haya un cobro fallido.
_PROMO_GUARD_RE = re.compile(
    r"\b(?:sin\s+rechazos|evita\s+(?:rechazos|que\s+te\s+rechacen)|never\s+get\s+declined|"
    r"aprobaci[oó]n\s+garantizada|pre-?aprobad[oa]|coupon|cup[oó]n|"
    r"to\s+finish\s+signing\s+up|(?:payment\s+method|forma\s+de\s+pago)\s+(?:to|para)\s+"
    r"(?:start|begin|get\s+started|enjoy|try|empezar|comenzar|activar|probar|disfrutar))\b",
    re.IGNORECASE,
)


def payment_failed(text: str | None) -> bool:
    value = str(text or "")
    return bool(_PAYMENT_FAILED_RE.search(value)) and not _PROMO_GUARD_RE.search(value)


def service_pause_or_trial_alert(text: str | None) -> bool:
    """Paquete G: servicio por pausarse/suspenderse o prueba por vencer/terminada."""
    value = str(text or "")
    return bool(_SERVICE_PAUSE_OR_TRIAL_RE.search(value)) and not _PROMO_GUARD_RE.search(value)


def payment_failed_signature(subject: str | None) -> str:
    """Firma estable del asunto: sin dígitos, montos ni signos (agrupa reintentos
    del MISMO cobro y separa comercios distintos del mismo procesador)."""
    value = re.sub(r"[\d$€£.,#:()\[\]\-]+", " ", str(subject or "").lower())
    value = re.sub(r"\b(?:again|de\s+nuevo|nuevamente|re|fwd?|rv)\b", " ", value)
    return re.sub(r"\s+", " ", value).strip()[:80]
