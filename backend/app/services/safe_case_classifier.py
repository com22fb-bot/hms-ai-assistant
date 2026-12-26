from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import logging
import os
import re
import threading
import time
import uuid
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any

from postgrest.types import ReturnMethod

from app.services.motor_paquete_d import (
    build_outbound_reply_index,
    classify_motor_family,
    classify_outbound_k3,
    collect_sent_recipients,
    k5_ai_assist_enabled,
    k6_trusted_senders_enabled,
    load_explicit_trusted_senders,
    load_sent_recipients_from_db,
    matches_trusted_sender,
    order_post_sync_messages,
    outbound_has_later_reply,
    post_sync_order_enabled,
    propose_ai_candidate,
    is_suppressed_by_user_learning,
    m3_matter_grouping_enabled,
    is_payment_closing_receipt,
    should_rescue_spam_message,
)
from app.services.payment_signals import payment_failed, service_pause_or_trial_alert
from app.services.classification_catalog import (
    SECURITY_NOTICE_TERMS,
    identify_sender,
    is_marketing_local_part,
)
from app.services.classification_catalog.matching import sender_email as _sender_email
from app.services.mail_direction import (
    direction_from_labels,
    is_self_delivered,
    normalize_address,
    own_address_set,
)

logger = logging.getLogger(__name__)


CLASSIFIER_VERSION = "logistica1-triage-v6"

# Mecanismos de vinculación verificables (case_engine._find_case_for_message).
STRONG_LINK_MECHANISMS = frozenset({"thread", "reply_headers"})

# P0.1 (issue #195) + D1 (diagnóstico 30-nov-2026): alertas de seguridad que
# REQUIEREN acción del usuario. Desde D1 la decisión NO depende de que aparezca
# una frase: se evalúa el contexto de cada coincidencia (cláusula donde aparece,
# lo que va antes y después) y se separa en
#   alert          alerta real: pregunta/confirmación dirigida al usuario o una
#                  detección afirmada ("detectamos…", "we blocked…");
#   informational  mención condicional ("if you notice…", "si notas…"),
#                  negada ("no detectamos…") o de consejos;
#   promotional    publicidad o campaña sin detección afirmada;
#   reactivation   correo de reactivación ("since you've been gone");
#   ambiguous      mención sin instrucción ni detección afirmada.
# Solo "alert" crea acción. El origen automatizado (no-reply) NO invalida una
# alerta real; el origen promocional solo se ignora si no hay una alerta directa
# con detección afirmada (una alerta urgente gana a la exclusión promocional).
SECURITY_DIRECT_PATTERNS = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"¿\s*fuiste\s+t[uú]\s*\?",
        r"\bwas\s+(?:this|it)\s+you\s*\?",
        r"\bconfirm(?:a|e|ar)?\s+(?:la\s+)?actividad\b",
        r"\bconfirm(?:a|e|ar)?\s+que\s+fuiste\s+t[uú]\b",
        r"\bconfirm\s+(?:the\s+)?activity\b",
        r"\bconfirm\s+it\s+was\s+you\b",
        r"\bintento\s+de\s+inicio\s+de\s+sesi[oó]n\s+(?:sospechoso|bloqueado)\b",
        r"\bbloqueamos\s+un\s+intento\b",
        r"\bblocked\s+(?:a\s+)?(?:suspicious\s+)?sign[- ]?in\s+attempt\b",
        r"\bcritical\s+security\s+alert\b",
        r"\balerta\s+de\s+seguridad\s+cr[ií]tica\b",
        r"\b(?:your\s+account\s+(?:has\s+been|was|may\s+have\s+been)\s+compromised)\b",
        r"\btu\s+cuenta\s+(?:ha\s+sido|fue|pudo\s+haber\s+sido)\s+comprometida\b",
        # Paquete G (B2): alertas reales de seguridad (Google OAuth access grant, GitHub token/OAuth app, security disclosure)
        r"\bpermitiste\s+que\s+[^.\n]{1,60}\s+acceda\s+a\b",
        r"\byou\s+(?:granted|allowed)\s+[^.\n]{1,60}\s+access\s+to\s+your\s+(?:google\s+)?account\b",
        r"\b(?:fine-grained\s+)?personal\s+access\s+token\b[^\n]{0,60}\badded\s+to\s+your\s+account\b",
        r"\bthird-?party\s+(?:oauth|github)\s+application\b[^\n]{0,80}\b(?:added\s+to|authorized\s+(?:for|on|to\s+access))\s+your\s+account\b",
        r"\bplease\s+review\s+this\s+sign[- ]?in\b",
        r"\bdispositivo\s+no\s+reconocido(?:\s+detectado)?\b",
        r"\bunrecognized\s+device(?:\s+detected)?\b",
        r"\bsecurity\s+disclosure\b[^\n]{0,60}\brotate\s+(?:your\s+)?credentials?\b",
        r"\b(?:urgent\s+)?security\s+update\b[^\n]{0,60}\b(?:workspace|account)\s+may\s+be\s+at\s+risk\b",
        r"\bsecurity\s+incident\s+affecting\s+your\b",
    )
)

# Paquete G (B3): avisos operativos urgentes (caída/403, respaldo fallido, soporte humano).
_URGENT_OPS_SUBJECT_RE = re.compile(
    r"\b(?:(?:respaldo|backup)\b[^\n]{0,40}\b(?:fall[oó]|failed|alerta|error)|"
    r"alerta\s+de\s+respaldos?|"
    r"(?:ca[ií]do|is\s+down|se\s+cay[oó])\b\s*:?|"
    r"pide\s+hablar\s+con\s+una\s+persona|"
    r"requests?\s+human\s+(?:support|assistance))\b",
    re.IGNORECASE,
)
_GITHUB_REPO_TAG_RE = re.compile(r"\[[\w.-]+/[\w.-]+\]")


def is_urgent_operational_alert(subject: str, labels: set[str]) -> bool:
    """Paquete G (B3): fallos críticos de operación o escalación urgente a soporte humano."""
    if "CATEGORY_PROMOTIONS" in labels or "CATEGORY_SOCIAL" in labels:
        return False
    clean_subject = str(subject or "").strip()
    if not clean_subject or _GITHUB_REPO_TAG_RE.search(clean_subject):
        return False
    return bool(_URGENT_OPS_SUBJECT_RE.search(clean_subject))
SECURITY_MENTION_PATTERNS = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\bactividad\s+sospechosa\b",
        r"\bsuspicious\s+(?:activity|sign[- ]?in|login)\b",
        r"\binicio\s+de\s+sesi[oó]n\s+sospechoso\b",
    )
)
# Compatibilidad: el conjunto completo de frases vigiladas.
SECURITY_ACTION_PATTERNS = SECURITY_DIRECT_PATTERNS + SECURITY_MENTION_PATTERNS

_CLAUSE_BOUNDARY = re.compile(r"[.!\n;]|\?(?=\s)")
_SEC_CONDITIONAL = re.compile(
    r"\b(?:if|whenever|should)\s+(?:you\s+)?(?:ever\s+)?(?:notice|see|spot|suspect|detect|think|believe|find|receive|get)\b"
    r"|\bif\s+there\s+(?:is|are|was|were)\b|\bif\s+there'?s\b|\bin\s+case\s+(?:of|you)\b"
    r"|\bsi\s+(?:alguna\s+vez\s+)?(?:notas|ves|detectas|sospechas|observas|encuentras|recibes|identificas|hay|existe|notaras|vieras|detectaras|llegas\s+a\s+(?:ver|notar|detectar))\b"
    r"|\ben\s+caso\s+de\b|\bcuando\s+(?:notes|veas|detectes|sospeches)\b",
    re.IGNORECASE,
)
_SEC_TIPS = re.compile(
    r"\b(?:learn\s+(?:more|how)|tips?\b|how\s+to\s+(?:spot|recognize|protect|avoid)|consejos?|aprende|"
    r"c[oó]mo\s+(?:identificar|proteger|reconocer|evitar)|report\s+(?:any|it)|rep[oó]rtala?)",
    re.IGNORECASE,
)
# Negación que GOBIERNA la frase: un verbo de detección negado en la misma
# cláusula ("no detectamos…", "we did not detect any…") o un negador justo
# antes ("sin actividad sospechosa", "no suspicious login"). Un "No" suelto al
# inicio de la cláusula ("No reconocemos este dispositivo: detectamos…") NO
# anula la alerta (hallazgo de la revisión adversarial).
_SEC_NEGATION_BEFORE = re.compile(
    r"\b(?:no|not|never|nunca|didn'?t|did\s+not|haven'?t|have\s+not|hasn'?t|has\s+not|don'?t|do\s+not)\s+"
    r"(?:\w+\s+){0,3}?(?:detect\w*|notic\w*|see|seen|saw|found|find|encontr\w*|observ\w*|vimos|hay|hab[ií]a|registr\w*|identific\w*)\b"
    r"(?:(?!\b(?:but|pero|sin\s+embargo|however)\b).)*$"
    r"|\b(?:sin|ning[uú]n[ao]?|no|nothing|nada\s+de|zero|cero)\s*$",
    re.IGNORECASE,
)
_SEC_NEGATION_AFTER = re.compile(
    r"^\W*(?:(?:was|were|has\s+been|have\s+been|fue)\s+)?(?:not|no)\b|^\W*(?:ninguna|none|no\s+detectada)\b",
    re.IGNORECASE,
)
_SEC_ASSERTION = re.compile(
    r"\b(?:we\s+(?:have\s+)?(?:detected|noticed|blocked|found|observed|identified|saw|stopped)|"
    r"(?:detected|noticed|blocked|observed)\s+(?:a|an|some|unusual|suspicious)|"
    r"there\s+(?:was|were|has\s+been)|"
    r"(?:hemos\s+)?(?:detectamos|detectado|notamos|observamos|identificamos|bloqueamos|registramos)|"
    r"se\s+detect[oó]|hubo|someone\s+(?:tried|signed|logged|used)|alguien\s+(?:intent[oó]|inici[oó]|us[oó])|"
    r"unrecognized\s+device\s+detected|dispositivo\s+no\s+reconocido\s+detectado)\b",
    re.IGNORECASE,
)
_SEC_USER_ACTION = re.compile(
    r"\b(?:(?:change|reset|update|secure)\s+your\s+(?:password|account)|"
    r"cambi(?:a|e|ar)\s+(?:tu|su)\s+contrase[nñ]a|restablece|protege\s+tu\s+cuenta|"
    r"revis(?:a|e|ar)\s+(?:tu|su|la|esta)\s+(?:cuenta|actividad)|review\s+(?:your|the|this)\s+(?:activity|account|sign-?in)|"
    r"if\s+(?:this|it)\s+was(?:n'?t|\s+not)\s+you|if\s+you\s+did(?:n'?t|\s+not)|si\s+no\s+fuiste\s+t[uú]|"
    r"was\s+(?:this|it)\s+you|fuiste\s+t[uú]\s*\?)",
    re.IGNORECASE,
)
_SEC_REACTIVATION = re.compile(
    r"since\s+you'?ve\s+been\s+(?:gone|away)|we\s+miss\s+you|te\s+extra[nñ]amos|welcome\s+back|"
    r"bienvenid[oa]\s+de\s+(?:nuevo|vuelta)|come\s+back|it'?s\s+been\s+a\s+while|ha\s+pasado\s+(?:un\s+tiempo|mucho)|"
    r"\breactiv(?:ate|a|ar)\b",
    re.IGNORECASE,
)
_PROMO_SUBDOMAINS = ("return.", "news.", "newsletter.", "marketing.", "promo.", "promos.", "mkt.", "campaigns.")


class SecurityAssessment(tuple):
    """(kind, motivo). kind ∈ {alert, informational, promotional, reactivation, ambiguous} o None."""

    __slots__ = ()

    def __new__(cls, kind: str | None, why: str = ""):
        return super().__new__(cls, (kind, why))

    @property
    def kind(self) -> str | None:
        return self[0]

    @property
    def why(self) -> str:
        return self[1]


def _clause_around(text: str, start: int, end: int) -> tuple[str, str]:
    """Texto de la misma cláusula antes y después de la coincidencia (no una ventana fija)."""
    before_cut = 0
    for boundary in _CLAUSE_BOUNDARY.finditer(text, 0, start):
        before_cut = boundary.end()
    after = _CLAUSE_BOUNDARY.search(text, end)
    after_cut = after.start() if after else len(text)
    before = text[before_cut:start]
    # Ventana auxiliar (no única): como máximo las 12 palabras previas.
    words = before.split()
    if len(words) > 12:
        before = " ".join(words[-12:])
    return before, text[end:after_cut]


def _sender_promotional_context(sender: str, labels: set[str] | None) -> bool:
    from app.services.classification_catalog.matching import (
        sender_domain as _sender_domain,
    )

    domain = (_sender_domain(sender) or "").lower()
    return bool(
        _sender_is_promotional(sender)
        or is_marketing_local_part(sender)
        or (labels and "CATEGORY_PROMOTIONS" in labels)
        or any(domain.startswith(prefix) for prefix in _PROMO_SUBDOMAINS)
    )


_SEC_RISK_OBJECT = re.compile(
    r"\b(?:suspicious|unusual|unrecognized|new\s+(?:sign-?in|login|device)|sign-?in|log-?in|login\s+attempt|password|"
    r"sospechos[oa]|inusual|desconocid[oa]|no\s+reconocid[oa]|dispositivo\s+no\s+reconocido|"
    r"inicio\s+de\s+sesi[oó]n|intento\s+de\s+acceso|acceso\s+no\s+autorizado|contrase[nñ]a|"
    r"nuevo\s+dispositivo|unauthori[sz]ed|compromised|comprometid[oa])\b",
    re.IGNORECASE,
)
_SEC_INACTIVITY = re.compile(r"\b(?:inactivity|inactive|inactividad|inactiv[oa])\b", re.IGNORECASE)


def _risk_assertion(text: str) -> bool:
    """Detección afirmada CUYO OBJETO es un riesgo de seguridad, en la misma cláusula.

    "We noticed inactivity and want to confirm…" (reactivación comercial) no es
    una detección de riesgo: sin esto un remitente promocional ganaba la
    excepción de "alerta" (hallazgo del DRY-RUN comparativo del 30-nov-2026).
    """
    for match in _SEC_ASSERTION.finditer(text):
        before, after = _clause_around(text, match.start(), match.end())
        window = f"{before[-120:]} {match.group(0)} {after[:160]}"
        if _SEC_INACTIVITY.search(window):
            continue
        if _SEC_RISK_OBJECT.search(window):
            return True
    return False


def assess_security(text: str, *, sender: str = "", labels: set[str] | None = None) -> SecurityAssessment:
    """D1: clasifica una mención de seguridad por su contexto (ver comentario superior)."""
    value = text or ""
    direct_real = mention_real = False
    saw_conditional = saw_negation = saw_mention = saw_any = False
    for kind, patterns in (("direct", SECURITY_DIRECT_PATTERNS), ("mention", SECURITY_MENTION_PATTERNS)):
        for pattern in patterns:
            for match in pattern.finditer(value):
                saw_any = True
                before, after = _clause_around(value, match.start(), match.end())
                if _SEC_CONDITIONAL.search(before) or _SEC_TIPS.search(before):
                    saw_conditional = True
                    continue
                if _SEC_NEGATION_BEFORE.search(before) or _SEC_NEGATION_AFTER.search(after):
                    saw_negation = True
                    continue
                if kind == "direct":
                    direct_real = True
                else:
                    saw_mention = True
                    if _SEC_ASSERTION.search(before) or _SEC_ASSERTION.search(after) or _SEC_USER_ACTION.search(value):
                        mention_real = True
    if not saw_any:
        return SecurityAssessment(None)
    promotional = _sender_promotional_context(sender, labels)
    reactivation = bool(_SEC_REACTIVATION.search(value))
    if promotional or reactivation:
        # Una alerta urgente gana a la exclusión: pregunta/confirmación directa
        # Y una detección afirmada. Lo demás es campaña o reactivación.
        if direct_real and _risk_assertion(value):
            return SecurityAssessment("alert", "alerta directa con detección afirmada (remitente promocional)")
        return SecurityAssessment(
            "reactivation" if reactivation else "promotional",
            "frase de seguridad dentro de un correo de reactivación" if reactivation
            else "frase de seguridad dentro de publicidad",
        )
    if direct_real:
        return SecurityAssessment("alert", "pregunta o confirmación de actividad dirigida al usuario")
    if mention_real:
        return SecurityAssessment("alert", "actividad sospechosa afirmada con instrucción o detección")
    if saw_conditional or saw_negation:
        return SecurityAssessment("informational", "mención condicional, negada o de consejos")
    if saw_mention:
        return SecurityAssessment("ambiguous", "mención sin instrucción ni detección afirmada")
    return SecurityAssessment("ambiguous", "mención sin contexto suficiente")


# P0.2 (issue #195): mensajes que, aun relacionados con un caso abierto, son
# informativos (no crean acción pendiente ni cierran el caso por sí solos).
# Se conserva por compatibilidad; desde L9 la decisión la toma receipt_kind().
INFORMATIONAL_UPDATE_TERMS = (
    "pago recibido", "pago realizado", "pago exitoso", "pago aplicado",
    "hemos recibido tu pago", "recibimos tu pago", "tu pago fue recibido",
    "payment received", "payment successful", "thank you for your payment",
    "pagada", "pagado", "saldo $0", "saldo: $0", "comprobante de pago", "recibo de pago",
    "cancelación confirmada", "cancelacion confirmada", "fue cancelada", "fue cancelado",
    "ha sido cancelada", "ha sido cancelado", "subscription cancelled", "subscription canceled",
    "has been cancelled", "has been canceled",
)

# L9: recibos. Se distingue el TIPO de comprobante en vez de buscar subcadenas
# ("pagada" estaba dentro de "impagada"). No se extraen ni inventan importes.
_RECEIPT_ZERO = re.compile(
    r"\b(?:saldo|balance)(?:\s+(?:pendiente|actual|due|restante))?\s*:?\s*\$\s?0(?:[.,]00)?(?![\d.,]*[1-9])|"
    r"\bsaldo\s+cero\b|\bzero\s+balance\b|\bno\s+(?:tienes|hay)\s+saldo\s+pendiente\b|\bno\s+balance\s+due\b|\bnothing\s+(?:is\s+)?due\b",
    re.IGNORECASE,
)
_RECEIPT_PENDING = re.compile(
    r"\b(?:unpaid|not\s+(?:been\s+)?paid|no\s+(?:ha\s+sido\s+)?pagad[oa]|sin\s+pagar|impag\w*|pendiente\s+de\s+pago|pago\s+pendiente|"
    r"payment\s+(?:is\s+)?(?:due|pending|required|failed|declined)|balance\s+due|amount\s+due|saldo\s+(?:pendiente|a\s+pagar|por\s+pagar|restante|deudor)|"
    r"remaining\s+balance|adeudo|vencid[oa]|overdue|past\s+due|pago\s+parcial|partial\s+payment|abono\s+parcial|"
    r"pago\s+(?:rechazado|declinado)|por\s+pagar|total\s+a\s+pagar)\b",
    re.IGNORECASE,
)
# Reembolso SALDADO solo si se afirma que ya se emitió/procesó. Una mención sin
# afirmación ("los reembolsos se manejan con este formulario") es trámite abierto
# (hallazgo del DRY-RUN comparativo del 30-nov-2026).
_RECEIPT_REFUND = re.compile(
    r"\b(?:(?:reembolso|devoluci[oó]n)\s+(?:fue\s+|ha\s+sido\s+)?(?:procesad[oa]|emitid[oa]|realizad[oa]|aplicad[oa]|completad[oa]|aprobad[oa]|acreditad[oa])|"
    r"(?:hemos|ya)\s+(?:procesado|emitido|realizado|aplicado|acreditado)\s+(?:tu|su|el|la)\s+(?:reembolso|devoluci[oó]n)|"
    r"refund\s+(?:has\s+been\s+|was\s+|is\s+)?(?:issued|processed|completed|approved|sent)|"
    r"we(?:'ve|\s+have)?\s+(?:issued|processed|sent)\s+(?:a|your|the)\s+refund|(?:you(?:'ve|\s+have)\s+been|has\s+been|was)\s+refunded)\b",
    re.IGNORECASE,
)
_RECEIPT_REFUND_MENTION = re.compile(r"\b(?:reembolsos?|refunds?|devoluci[oó]n(?:es)?)\b", re.IGNORECASE)
_RECEIPT_PAID = re.compile(
    r"\b(?:pago\s+(?:recibido|realizado|exitoso|aplicado|confirmado)|hemos\s+recibido\s+tu\s+pago|recibimos\s+tu\s+pago|"
    r"tu\s+pago\s+fue\s+(?:recibido|aplicado)|payment\s+(?:received|successful|confirmed)|thank\s+you\s+for\s+your\s+payment|"
    r"gracias\s+por\s+tu\s+pago|pagad[oa]|paid(?:\s+in\s+full)?|comprobante\s+de\s+pago|recibo\s+de\s+pago)\b",
    re.IGNORECASE,
)
_RECEIPT_CANCELLED = re.compile(
    r"\b(?:cancelaci[oó]n\s+confirmada|(?:fue|ha\s+sido)\s+cancelad[oa]|subscription\s+cancell?ed|has\s+been\s+cancell?ed)\b",
    re.IGNORECASE,
)
_RECEIPT_ACK = re.compile(
    r"\b(?:acuse\s+de\s+recibo|hemos\s+recibido\s+tu\s+(?:solicitud|mensaje|correo)|recibimos\s+tu\s+(?:solicitud|mensaje|correo)|"
    r"we\s+(?:have\s+)?received\s+your\s+(?:request|message|email)|acknowledg(?:e)?ment)\b",
    re.IGNORECASE,
)
# Recibo genérico (sin saldo pendiente detectado): solo aviso, nunca caso ni cierre.
# Solo el SUSTANTIVO "recibo"/"comprobante" de una operación: "recibo tu
# mensaje" (verbo) o "envíame tu comprobante de domicilio" (solicitud) no son
# recibos (hallazgo de revisión del PR #222).
_RECEIPT_GENERIC = re.compile(
    r"\b(?:receipt|(?:tu|su|el|este|nuevo)\s+recibo(?!\s+de\s+domicilio)|"
    r"recibo\s+(?:de\s+(?:pago|compra|n[oó]mina|luz|agua|gas|tel[eé]fono|servicio|honorarios)|electr[oó]nico|digital|n[oú]m|no\.|#)|"
    r"ticket\s+de\s+compra|comprobante\s+de\s+(?:pago|compra|operaci[oó]n|transferencia|dep[oó]sito))\b",
    re.IGNORECASE,
)
RECEIPT_SETTLED_KINDS = frozenset({"zero_balance", "refund", "paid", "cancelled", "acknowledgment"})


def receipt_kind(text: str) -> str | None:
    """L9: zero_balance | pending | refund | refund_open | paid | cancelled | acknowledgment | receipt | None.

    El saldo cero se evalúa primero ("saldo pendiente: $0.00" es saldo cero); un
    saldo pendiente o un pago parcial ganan a "pagado".
    """
    value = text or ""
    if _RECEIPT_ZERO.search(value):
        return "zero_balance"
    if _RECEIPT_PENDING.search(value):
        return "pending"
    if _RECEIPT_REFUND.search(value):
        return "refund"
    if _RECEIPT_PAID.search(value):
        return "paid"
    if _RECEIPT_CANCELLED.search(value):
        return "cancelled"
    if _RECEIPT_ACK.search(value):
        return "acknowledgment"
    if _RECEIPT_REFUND_MENTION.search(value):
        return "refund_open"
    if _RECEIPT_GENERIC.search(value):
        return "receipt"
    return None


def requires_security_action(text: str) -> bool:
    return assess_security(text).kind == "alert"

PROMOTIONAL_MARKERS = (
    "newsletter",
    "marketing@",
    "promotions@",
    "subscribe@",
    "premium-updates@",
    "feature-updates@",
    "jobs-listings@",
    "career-interests-",
    "jooble.org",
    "academia-mail.com",
    "mg.remote.co",
    "mg.flexjobs.com",
    "openart.ai",
    "mail.cursor.com",
    "offers@",
    "deals@",
)

AUTOMATED_MARKERS = (
    "no-reply",
    "noreply",
    "no_reply",
    "do-not-reply",
    "donotreply",
    "mailer-daemon",
    "notifications@",
    "updates@",
    "welcome@",
    "hello@",
    "em@em1.",
    "system@",
)

NOTICE_TERMS = (
    "payment was declined",
    "pago rechazado",
    "pago declinado",
    "project is going to be paused",
    "project will be paused",
    "proyecto será pausado",
    "proyecto se pausará",
    "account suspended",
    "cuenta suspendida",
    "security alert",
    "alerta de seguridad",
    "verify your email",
    "verifica tu correo",
    "confirm your email",
    "confirme la dirección de correo",
    "password reset",
    "contraseña restablecida",
    "invoice overdue",
    "factura vencida",
    "subscription expired",
    "suscripción vencida",
    "final notice",
    "último aviso",
    "action required",
    "acción requerida",
    "service interruption",
    "interrupción del servicio",
    "estado de cuenta",
    "statement is ready",
    "account statement",
    "cargo aprobado",
    "compra aprobada",
    "purchase approved",
    "pedido enviado",
    "order shipped",
    "order delivered",
    "paquete entregado",
    "out for delivery",
    "tracking number",
    "número de guía",
    "reservación confirmada",
    "reservation confirmed",
    "booking confirmed",
    "boarding pass",
    "pase de embarque",
    "check-in is open",
    "check in is open",
    "disponible el check-in",
    "spei",
    "wire transfer",
    "depósito recibido",
    "deposit received",
)

DIRECT_ACTION_TERMS = (
    "favor de enviar",
    "favor de confirmar",
    "favor de revisar",
    "por favor envía",
    "por favor envia",
    "por favor confirma",
    "por favor revisa",
    "please send",
    "please confirm",
    "please review",
    "se solicita",
    "solicito que",
    "necesitamos que",
    "requerimos que",
    "puedes enviar",
    "podrías enviar",
    "puedes confirmar",
    "podrías confirmar",
    "can you send",
    "could you send",
    "can you confirm",
    "could you confirm",
    "quedo atento",
    "quedamos atentos",
)

PAYMENT_ACTION_TERMS = (
    "pendiente pago",
    "pendiente de pago",
    "pago pendiente",
    "requerimos pagar",
    "necesitamos pagar",
    "debemos pagar",
    "se debe pagar",
    "hay que pagar",
    "pagar la mensualidad",
    "factura por pagar",
    "payment due",
    "payment pending",
    "we need to pay",
)


DEADLINE_TERMS = (
    "antes del",
    "a más tardar",
    "fecha límite",
    "deadline",
    "vence el",
    "vencimiento",
)

REMINDER_TERMS = (
    "recordatorio",
    "reminder",
    "seguimiento",
    "follow up",
    "follow-up",
    "segunda solicitud",
    "second request",
    "espero tu respuesta",
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _message_direction(message: dict[str, Any]) -> str:
    return direction_from_labels(message.get("labels"), message.get("direction"))


def _text_has_any(text: str, terms: tuple[str, ...]) -> bool:
    return any(term in text for term in terms)


def _sender_is_promotional(sender: str) -> bool:
    normalized = sender.lower()
    return any(marker in normalized for marker in PROMOTIONAL_MARKERS)


def _sender_is_automated(sender: str) -> bool:
    normalized = sender.lower()
    return any(marker in normalized for marker in AUTOMATED_MARKERS)


def _classify_known_vertical(
    sender: str,
    short_text: str,
    existing_case: dict[str, Any] | None,
) -> tuple[str, int, str, bool] | None:
    identity = identify_sender(sender)
    if not identity:
        return None

    vertical = str(identity.get("vertical") or "")
    name = str(identity.get("name") or "remitente conocido")
    region = str(identity.get("region") or "")
    region_bit = f" ({region})" if region else ""

    if vertical == "social":
        if _text_has_any(short_text, SECURITY_NOTICE_TERMS):
            return (
                "notice",
                80,
                f"Seguridad de cuenta en {name}.",
                False,
            )
        return (
            "social",
            5,
            f"Red social: {name}. No genera un caso operativo.",
            False,
        )

    if vertical not in {"bank", "commerce", "travel"}:
        return None

    labels = {
        "bank": "banco",
        "commerce": "pedido o compra",
        "travel": "reservación o viaje",
    }
    kind = labels[vertical]
    marketing = is_marketing_local_part(sender)
    needs_action = _text_has_any(
        short_text,
        DIRECT_ACTION_TERMS + PAYMENT_ACTION_TERMS,
    )
    security_or_notice = _text_has_any(
        short_text,
        NOTICE_TERMS + SECURITY_NOTICE_TERMS,
    )

    if marketing and not needs_action and not security_or_notice:
        return (
            "promotional",
            5,
            f"Campaña comercial de {name}.",
            False,
        )
    if needs_action:
        return (
            "action_required",
            85,
            f"Hay un pago o trámite pendiente con {name}.",
            True,
        )
    if existing_case is not None:
        # P0.2: el caso abierto determina la vinculación, no la clasificación.
        return (
            "notice",
            70,
            f"Aviso de {kind} vinculado a un caso abierto con {name}.",
            True,
        )
    return (
        "notice",
        70,
        f"Aviso de {kind}: {name}{region_bit}.",
        False,
    )


OWN_CASE_EVIDENCE_REASON = (
    "Mensaje de una dirección propia del usuario dentro de un caso abierto; se agrega como evidencia "
    "sin cambiar de quién se espera la acción ni el estado."
)


def classify_message(
    message: dict[str, Any],
    *,
    existing_case: dict[str, Any] | None,
    own_addresses: set[str] | None = None,
    unknown_sender_review: bool = False,
    explicit_trusted_senders: set[str] | None = None,
    auto_trusted_senders: set[str] | None = None,
    known_case_senders: set[str] | None = None,
    has_later_reply: bool = False,
) -> tuple[str, int, str, bool]:
    """Clasificación legacy. unknown_sender_review=True conserva la regla previa
    a D2 (cualquier remitente con dirección válida → revisión); solo la usa
    BRAIN_V1 (apagado) como respaldo de su regla "ambiguous", para no cambiar su
    contrato. El motor legacy usa el valor por omisión (D2)."""
    labels = {str(item).upper() for item in (message.get("labels") or [])}
    sender = str(message.get("sender") or "")
    subject = str(message.get("subject") or "")
    body = str(message.get("body_text") or message.get("snippet") or "")
    short_text = f"{subject}\n{body[:1600]}".lower()
    self_delivered = is_self_delivered(labels)
    direction = _message_direction(message)

    if "DRAFT" in labels:
        return ("informational", 0, "Borrador excluido del flujo operativo.", False)
    if "SPAM" in labels or "JUNK" in labels:
        if not should_rescue_spam_message(
            message,
            existing_case=existing_case,
            explicit_trusted=explicit_trusted_senders,
            auto_trusted=auto_trusted_senders,
            known_case_senders=known_case_senders,
        ):
            return ("informational", 0, "Mensaje excluido por su ubicación en el proveedor.", False)
    elif "TRASH" in labels:
        if not (post_sync_order_enabled() and existing_case is not None):
            return ("informational", 0, "Mensaje excluido por su ubicación en el proveedor.", False)
    if direction == "outbound" and not self_delivered:
        return classify_outbound_k3(
            message,
            existing_case=existing_case,
            has_later_reply=has_later_reply,
            own_addresses=own_addresses,
        )

    # H4 (issue #195): un mensaje de otra dirección propia confirmada (otro
    # buzón conectado del mismo usuario) no es de un tercero externo.
    # D4: si pertenece a un caso abierto (hilo, In-Reply-To/References o
    # evidencia corroborada) se vincula como EVIDENCIA: "review" está en
    # _INFORMATIVE_TRIAGE de case_engine, así que no cambia waiting_on ni el
    # estado, no crea caso ni convierte la nota propia en compromiso externo.
    own = own_address_set(own_addresses)
    if own and normalize_address(sender) in own:
        if existing_case is not None:
            return (
                "review",
                30,
                OWN_CASE_EVIDENCE_REASON,
                True,
            )
        return (
            "review",
            30,
            "Mensaje de una dirección propia del usuario (otro buzón conectado); no se trata como externo ni crea caso automáticamente.",
            False,
        )

    # P0.1 + D1: solo una alerta REAL (contexto evaluado) requiere acción;
    # ninguna regla informativa posterior la anula. Una mención condicional,
    # negada o ambigua queda como aviso sin caso; una frase de seguridad dentro
    # de publicidad o reactivación sigue el flujo normal (promoción/automatizado).
    security = assess_security(short_text, sender=sender, labels=labels)
    if security.kind == "alert":
        return (
            "action_required",
            90,
            "Alerta de seguridad que pide confirmar una actividad o reporta actividad sospechosa. Verifica desde el sitio oficial, no desde enlaces del correo.",
            True,
        )
    if security.kind in {"informational", "ambiguous"} and existing_case is None:
        return (
            "notice",
            80,
            f"Aviso de seguridad informativo ({security.why}); no pide una acción concreta.",
            False,
        )

    # P4: cargo rechazado o pago fallido = obligación pendiente (prioridad
    # "cargos"). Va después de la alerta de seguridad real y antes de los avisos
    # de banco/seguridad que lo ocultaban. Un correo de promociones no cuenta.
    if (
        payment_failed(short_text, sender=sender, subject=subject)
        and "CATEGORY_PROMOTIONS" not in labels
        # Un comprobante saldado ("Pago recibido… Pagada") manda sobre el asunto
        # "Cargo fallido": no reabre la obligación (L9 / E04).
        and receipt_kind(short_text) not in RECEIPT_SETTLED_KINDS
    ):
        return (
            "action_required",
            85,
            "Cargo rechazado o pago fallido: revisa tu forma de pago desde el sitio oficial, no desde enlaces del correo.",
            True,
        )

    # Paquete G (B1): servicio por pausarse/suspenderse o prueba por vencer/terminada
    # evaluado antes de social y remitente automatizado.
    if (
        service_pause_or_trial_alert(short_text, sender=sender, subject=subject)
        and "CATEGORY_PROMOTIONS" not in labels
        and receipt_kind(short_text) not in RECEIPT_SETTLED_KINDS
    ):
        return (
            "action_required",
            82,
            "Servicio por pausarse, suspensión o prueba por vencer que requiere atención.",
            True,
        )

    # Paquete G (B3): avisos operativos urgentes (servicio caído, respaldo fallido, soporte humano).
    if is_urgent_operational_alert(subject, labels):
        return (
            "action_required",
            88,
            "Aviso operativo urgente (caída, respaldo fallido o solicitud de soporte humano).",
            True,
        )

    # P0.2 + L9: un caso abierto relacionado no convierte un recibo pagado, un
    # saldo cero, un reembolso, una cancelación o un acuse en acción pendiente.
    # Se vincula como evidencia informativa, sin cerrar el caso. Un saldo
    # pendiente o un pago parcial NO es informativo: sigue la clasificación.
    receipt = receipt_kind(short_text)
    if existing_case is not None and receipt in RECEIPT_SETTLED_KINDS:
        return (
            "informational",
            40,
            "Recibo o cancelación relacionado con un caso abierto; se agrega como evidencia sin crear acción pendiente ni cerrar el caso.",
            True,
        )

    # 19. 9.6 / 9.7: remitente confiable/especial marcado explícitamente por el usuario
    # abre caso por sí solo aunque no cumpla heurística genérica.
    if k6_trusted_senders_enabled() and matches_trusted_sender(sender, explicit_trusted_senders):
        return (
            "action_required",
            85,
            "Remitente confiable o especial configurado por el usuario (9.6/9.7): abre caso automáticamente.",
            True,
        )

    known = _classify_known_vertical(sender, short_text, existing_case)
    if known is not None:
        return known

    if _text_has_any(short_text, SECURITY_NOTICE_TERMS):
        return (
            "notice",
            80,
            "Aviso de seguridad o verificación de cuenta.",
            False,
        )
    if "CATEGORY_SOCIAL" in labels:
        return ("social", 5, "Mensaje de red social; no genera un caso operativo.", False)
    if "CATEGORY_PROMOTIONS" in labels or _sender_is_promotional(sender):
        return ("promotional", 5, "Publicidad, campaña, vacante masiva o boletín comercial.", False)
    # 21. Motor por familias (facturas/pagos, renovaciones, eventos) cuando no
    # fue resuelto por reglas de mayor precedencia (seguridad, cobro fallido, recibo).
    if not unknown_sender_review and existing_case is None:
        family_hit = classify_motor_family(short_text=short_text, labels=labels, receipt=receipt, sender=sender)
        if family_hit is not None:
            _fam, fam_cat, fam_score, fam_reason, fam_actionable = family_hit
            return (fam_cat, fam_score, fam_reason, fam_actionable)

    if _text_has_any(short_text, NOTICE_TERMS):
        return ("notice", 70, "Aviso importante para revisión, sin convertirlo automáticamente en caso.", False)
    if "CATEGORY_FORUMS" in labels:
        return ("informational", 10, "Mensaje de foro o lista informativa.", False)
    if _sender_is_automated(sender):
        # L8: un acuse automático dentro del hilo de un caso (hilo o
        # In-Reply-To/References, nunca clave de evento ni asunto) se vincula
        # como evidencia informativa. No es acción, no es respuesta humana y
        # case_engine no cambia por él waiting_on, prioridad, estado ni actividad.
        if existing_case is not None and existing_case.get("_link_mechanism") in STRONG_LINK_MECHANISMS:
            return (
                "automated",
                10,
                "Acuse automático dentro del hilo de un caso abierto; se agrega como evidencia sin cambiar el estado, la prioridad ni de quién se espera la acción.",
                True,
            )
        return ("automated", 10, "Remitente automatizado sin una solicitud humana directa.", False)
    if existing_case is not None:
        # P0.2: el mensaje sigue la clasificación por su propio contenido; el
        # caso abierto solo determina la vinculación (existing_case viene de
        # hilo, In-Reply-To/References o evidencia corroborada, nunca del
        # asunto solo).
        linked = _classify_by_content(message, subject, short_text, labels, self_delivered, unknown_sender_review)
        if linked[0] == "action_required":
            return linked
        return (linked[0], linked[1], "Continuación de un caso abierto: " + linked[2], True)
    result = _classify_by_content(message, subject, short_text, labels, self_delivered, unknown_sender_review)
    # 19. K6: destinatario previo de Enviados con pregunta/hilo humano no se pierde como ruido informativo
    if (
        result[0] == "informational"
        and k6_trusted_senders_enabled()
        and matches_trusted_sender(sender, auto_trusted_senders)
        and (_has_question(short_text) or bool(message.get("in_reply_to")))
    ):
        return (
            "review",
            max(result[1], 45),
            "Remitente confiable por Enviados previos (K6): requiere revisión humana.",
            False,
        )
    return result


def _classify_by_content(
    message: dict[str, Any],
    subject: str,
    short_text: str,
    labels: set[str],
    self_delivered: bool,
    unknown_sender_review: bool = False,
) -> tuple[str, int, str, bool]:
    sender = str(message.get("sender") or "")

    score = 20
    reasons: list[str] = []
    if any(term in short_text for term in DIRECT_ACTION_TERMS):
        score += 55
        reasons.append("contiene una solicitud directa")
    if any(term in short_text for term in PAYMENT_ACTION_TERMS):
        score += 60
        reasons.append("contiene una obligación o pago pendiente")
    if any(term in short_text for term in DEADLINE_TERMS):
        score += 20
        reasons.append("incluye una fecha límite")
    if any(term in short_text for term in REMINDER_TERMS):
        score += 25
        reasons.append("es un seguimiento o recordatorio")
    if "?" in subject and reasons:
        score += 10
        reasons.append("el asunto contiene una pregunta")
    if bool(message.get("is_unread")):
        score += 5
    score = min(score, 100)

    if score >= 70 and reasons:
        prefix = "Nota enviada a la misma cuenta: " if self_delivered else "Se detectó que "
        return ("action_required", score, prefix + ", ".join(reasons) + ".", True)
    # D2: una dirección de remitente válida YA NO es señal de relevancia (antes
    # "or _sender_email(sender)" mandaba casi todo a revisión). La revisión
    # exige una señal positiva verificable; sin ninguna, el mensaje es
    # informativo. Umbral documentado en docs/auditorias/motor_legacy_correcciones_2026-11-30.md.
    # L9: un comprobante saldado (pagado, saldo cero, reembolso, cancelación,
    # acuse o recibo genérico) SIN caso es un AVISO: visible, sin obligación
    # pendiente, sin crear caso. No se extraen ni inventan importes.
    if unknown_sender_review:
        # Contrato previo a D2, exclusivo de BRAIN_V1 (ver classify_message).
        if "CATEGORY_PERSONAL" in labels or _sender_email(sender) or self_delivered:
            return ("review", max(score, 30), "Mensaje personal sin una solicitud suficientemente clara; requiere revisión humana.", False)
        return ("informational", score, "No se detectó una solicitud operativa clara.", False)
    if not reasons and not self_delivered and "CATEGORY_PERSONAL" not in labels and not _human_conversation(
        message, sender, short_text, labels
    ):
        receipt = receipt_kind(short_text)
        if receipt in RECEIPT_SETTLED_KINDS or receipt == "receipt":
            return ("notice", 60, RECEIPT_NOTICE_REASONS[receipt], False)
    review_signal = _review_signal(message, sender, short_text, labels, self_delivered, reasons)
    if review_signal:
        return ("review", max(score, 30), f"Requiere revisión humana: {review_signal}; sin una solicitud suficientemente clara.", False)
    return ("informational", score, "No se detectó una solicitud operativa clara.", False)


# D2: señales positivas de revisión (transacción, incidente, obligación).
REVIEW_TRANSACTION_TERMS = (
    "factura", "invoice", "cfdi", "estado de cuenta", "account statement",
    "cotización", "cotizacion", "quotation", "contrato", "contract",
    "monto a pagar", "amount due", "balance due", "saldo pendiente",
)
_SCHEDULED_RE = re.compile(r"\b(?:citas?|appointments?|consulta\s+m[eé]dica)\b", re.IGNORECASE)
RECEIPT_NOTICE_REASONS = {
    "paid": "Comprobante de pago: aviso sin obligación pendiente; no crea caso.",
    "zero_balance": "Saldo cero: aviso sin obligación pendiente; no crea caso.",
    "refund": "Reembolso o devolución: aviso sin obligación pendiente; no crea caso.",
    "cancelled": "Cancelación confirmada: aviso sin obligación pendiente; no crea caso.",
    "acknowledgment": "Acuse de recibo: aviso sin obligación pendiente; no crea caso.",
    "receipt": "Recibo o ticket sin saldo pendiente detectado: aviso; no crea caso.",
}
# Trámites oficiales o fiscales (categoría protegida): revisión, nunca informativo.
REVIEW_OFFICIAL_TERMS = (
    "constancia", "situación fiscal", "situacion fiscal", "trámite", "tramite",
    "requerimiento", "citatorio", "notificación oficial", "notificacion oficial",
    "multa", "infracción", "infraccion", "declaración anual", "declaracion anual",
)
REVIEW_INCIDENT_TERMS = (
    "incidente", "incident", "falla en", "outage", "aclaración", "aclaracion",
    "reclamación", "reclamacion", "disputa", "dispute", "queja", "complaint",
)
# Urgencia operativa, cobranza o salud: el DRY-RUN comparativo del 30-nov-2026
# mostró avisos de caída/respaldo fallido, cobranza, suspensión de servicio y
# mensajes de consultorio que sin esto bajaban de revisión a informativo.
REVIEW_URGENT_TERMS = (
    "action needed", "action required", "acción requerida", "accion requerida",
    "requiere tu acción", "requiere tu accion", "will be paused", "going to be paused",
    "will be suspended", "será suspendid", "sera suspendid", "será pausad", "sera pausad",
    "cobranza", "extrajudicial", "falló", "fallo:", "failed", "caído", "caido:",
    "is down", "se cayó", "consultorio", "clínica", "clinica",
)
# Proveedores de correo de consumo: señal CONTEXTUAL de remitente persona, solo
# combinada con la ausencia de marcadores masivos o automáticos.
CONSUMER_MAIL_DOMAINS = (
    "gmail.com", "googlemail.com", "yahoo.com", "yahoo.com.mx", "ymail.com", "hotmail.com",
    "hotmail.es", "outlook.com", "outlook.es", "live.com", "live.com.mx", "msn.com",
    "icloud.com", "me.com", "mac.com", "aol.com", "proton.me", "protonmail.com",
    "prodigy.net.mx", "gmx.com",
)
BULK_MAIL_MARKERS = (
    "unsubscribe", "darte de baja", "darse de baja", "cancelar suscripción", "cancelar suscripcion",
    "view in browser", "ver en el navegador", "ver en tu navegador", "preferencias de correo",
    "email preferences", "manage preferences",
)


_URL_RE = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)


def _has_question(short_text: str) -> bool:
    """'?' de una pregunta, no de la query de una URL (revisión PR #222)."""
    window = short_text[:800]
    # Un '?' sin parámetros detrás (seguido de espacio o del fin REAL del
    # texto, no del corte de 800) es pregunta, aunque vaya pegado a un enlace
    # ("…¿lo viste en https://x.example/a?"). Una query "?id=…" cortada justo
    # en el límite no cuenta (revisión PR #222, REV07).
    for match in re.finditer(r"\?", window):
        nxt = short_text[match.end():match.end() + 1]
        if nxt == "" or nxt.isspace():
            return True
    return "?" in _URL_RE.sub(" ", window)


def _human_conversation(message: dict[str, Any], sender: str, short_text: str, labels: set[str]) -> bool:
    """Respuesta o pregunta de una persona (no automatizada ni masiva)."""
    full_body = str(message.get("body_text") or message.get("snippet") or "").lower()
    if _text_has_any(short_text, BULK_MAIL_MARKERS) or _text_has_any(full_body, BULK_MAIL_MARKERS):
        return False
    if _sender_is_automated(sender) or _sender_is_promotional(sender) or is_marketing_local_part(sender):
        return False
    if message.get("in_reply_to"):
        return True
    return _has_question(short_text) and "CATEGORY_PROMOTIONS" not in labels


def _review_signal(
    message: dict[str, Any],
    sender: str,
    short_text: str,
    labels: set[str],
    self_delivered: bool,
    reasons: list[str],
) -> str | None:
    if self_delivered:
        return "nota enviada a la misma cuenta"
    if "CATEGORY_PERSONAL" in labels:
        return "el proveedor lo marca como personal"
    if reasons:
        return ", ".join(reasons)
    receipt = receipt_kind(short_text)
    if receipt == "pending":
        return "saldo, pago pendiente o vencimiento"
    if receipt == "refund_open":
        return "reembolso o devolución sin confirmar"
    if receipt in RECEIPT_SETTLED_KINDS:
        if _human_conversation(message, sender, short_text, labels):
            # Una persona que responde o pregunta gana al comprobante (PR #222).
            return "respuesta o pregunta de una persona sobre un comprobante"
        return None  # comprobante saldado o acuse: informativo (L9)
    if _text_has_any(short_text, REVIEW_TRANSACTION_TERMS):
        return "transacción o documento comercial"
    if _SCHEDULED_RE.search(short_text):
        return "cita o compromiso agendado"
    if _text_has_any(short_text, REVIEW_OFFICIAL_TERMS):
        return "trámite oficial o fiscal"
    if _text_has_any(short_text, REVIEW_INCIDENT_TERMS):
        return "incidente o aclaración"
    if _text_has_any(short_text, REVIEW_URGENT_TERMS):
        return "urgencia operativa, cobranza o salud"
    # Los marcadores masivos suelen ir al pie: se buscan en el cuerpo completo.
    full_body = str(message.get("body_text") or message.get("snippet") or "").lower()
    bulk = _text_has_any(short_text, BULK_MAIL_MARKERS) or _text_has_any(full_body, BULK_MAIL_MARKERS)
    automated = _sender_is_automated(sender) or _sender_is_promotional(sender) or is_marketing_local_part(sender)
    if message.get("in_reply_to") and not automated and not bulk:
        return "respuesta dentro de una conversación"
    if _has_question(short_text) and not automated and not bulk and "CATEGORY_PROMOTIONS" not in labels:
        return "pregunta dirigida al usuario"
    email = _sender_email(sender) or ""
    domain = email.rsplit("@", 1)[-1] if "@" in email else ""
    if domain in CONSUMER_MAIL_DOMAINS and not automated and not bulk:
        return "remitente persona (proveedor de consumo) sin marcadores masivos"
    return None


def _mark_without_case(
    *,
    client: Any,
    message: dict[str, Any],
    category: str,
    score: int,
    reason: str,
) -> None:
    from app.services.case_engine import normalize_subject

    subject = str(message.get("subject") or "")
    direction = _message_direction(message)
    now = _now_iso()

    (
        client.table("communication_messages")
        .update(
            {
                "normalized_subject": normalize_subject(subject),
                "direction": direction,
                "case_processed": True,
                "processed_at": now,
                "triage_category": category,
                "actionability_score": score,
                "triage_reason": reason,
                "triaged_at": now,
            }
        )
        .eq("id", str(message["id"]))
        .execute()
    )


# CONC-01: reclamación atómica por mensaje. Un UPDATE condicionado (una sola
# sentencia en Postgres, atómica a nivel fila) marca el mensaje como
# "classifying"; solo el trabajador que recibe la fila de vuelta lo procesa.
# La reclamación caduca para que un proceso muerto no deje mensajes atascados.
CLAIM_CATEGORY = "classifying"
RETRY_CATEGORY = "retry_pending"
CLAIM_LEASE = timedelta(minutes=10)


def _iso_z(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def batch_classify_enabled() -> bool:
    """Paquete G (A2): reclamación, precarga y confirmación por lote (reversible por env)."""
    return os.getenv("BATCH_CLASSIFY_ENABLED", "true").strip().lower() in {"1", "true", "yes", "on"}


def batch_commit_workers() -> int:
    """Paquete G + G2: hilos concurrentes con cliente HTTP aislado por hilo (1..16)."""
    raw = os.getenv("BATCH_CLASSIFY_COMMIT_WORKERS", "").strip()
    if raw:
        try:
            return min(max(int(raw), 1), 16)
        except ValueError:
            pass
    return 6


def _make_worker_client(base_client: Any) -> Any:
    """Paquete G2: crea un cliente Supabase/HTTP propio por worker para no compartir httpx entre hilos."""
    factory = getattr(base_client, "new_worker_client", None)
    if callable(factory):
        return factory()
    raw_url = getattr(base_client, "supabase_url", None)
    raw_key = getattr(base_client, "supabase_key", None)
    # supabase-py 2.31 expone supabase_url como yarl.URL, no como str.
    url = str(raw_url or "")
    key = str(raw_key or "")
    valid_url = isinstance(raw_url, str) or url.startswith(("https://", "http://"))
    valid_key = isinstance(raw_key, str)
    if valid_url and valid_key and url and key:
        from supabase import create_client
        from supabase.lib.client_options import SyncClientOptions
        from app.database.supabase import _keep_admin_on_service_key

        worker_client = create_client(
            url,
            key,
            options=SyncClientOptions(
                auto_refresh_token=False,
                persist_session=False,
            ),
        )
        _keep_admin_on_service_key(worker_client)
        return worker_client
    return base_client


def _close_worker_client(worker_client: Any, base_client: Any) -> None:
    """Cierra limpiamente las sesiones HTTP del cliente de worker si es una instancia aparte."""
    if worker_client is None or worker_client is base_client:
        return
    closer = getattr(worker_client, "close", None)
    if callable(closer):
        try:
            closer()
        except Exception:
            pass
    for attr in ("postgrest", "auth"):
        sub = getattr(worker_client, attr, None)
        if sub is None:
            continue
        for sess_attr in ("session", "_http_client"):
            sess = getattr(sub, sess_attr, None)
            if sess is not None and callable(getattr(sess, "close", None)):
                try:
                    sess.close()
                except Exception:
                    pass


def _is_message_already_committed(client: Any, message_id: str, token: str) -> str:
    """Verifica en BD el estado real de un mensaje tras un error transitorio de transporte.

    Devuelve:
      - "committed": la RPC sí guardó case_processed=True en el servidor.
      - "held": el mensaje sigue reclamado por este trabajador (se puede reintentar).
      - "lost": otro trabajador tomó la reclamación.
      - "unknown": no se pudo consultar.
    """
    try:
        resp = (
            client.table("communication_messages")
            .select("id,case_processed,triage_reason")
            .eq("id", str(message_id))
            .limit(1)
            .execute()
        )
        rows = getattr(resp, "data", None) or []
        if not rows or not isinstance(rows[0], dict):
            return "unknown"
        row = rows[0]
        if row.get("case_processed") is True:
            return "committed"
        if str(row.get("triage_reason") or "") == str(token):
            return "held"
        return "lost"
    except Exception:
        return "unknown"


def _release_message_claim(client: Any, message_id: str, token: str) -> bool:
    """Paquete G2: libera explícitamente la reserva 'classifying' si este worker aún posee el testigo."""
    try:
        (
            client.table("communication_messages")
            .update(
                {
                    "triage_category": "unreviewed",
                    "triage_reason": None,
                    "triaged_at": None,
                },
                returning=ReturnMethod.minimal,
            )
            .eq("id", str(message_id))
            .eq("triage_reason", token)
            .eq("case_processed", False)
            .execute()
        )
        return True
    except Exception:
        return False


def _claim_messages_batch(client: Any, message_ids: list[str]) -> dict[str, str] | None:
    """Paquete G (A2): reclama un lote completo con 1 UPDATE + 1 SELECT atómicos (CONC-01).

    Devuelve {message_id: token} con los IDs confirmados, o None si el cliente no
    soporta update con .in_() (para respaldar con _claim_message_token uno a uno).
    """
    unique_ids = list(dict.fromkeys(str(mid) for mid in message_ids if mid))
    if not unique_ids:
        return {}
    now = datetime.now(timezone.utc)
    token = f"{CLAIM_CATEGORY}:{uuid.uuid4()}"
    stale = '"' + _iso_z(now - CLAIM_LEASE) + '"'
    try:
        (
            client.table("communication_messages")
            .update(
                {
                    "triage_category": CLAIM_CATEGORY,
                    "triaged_at": _iso_z(now),
                    "triage_reason": token,
                },
                returning=ReturnMethod.minimal,
            )
            .in_("id", unique_ids)
            .eq("case_processed", False)
            .or_(
                "triage_category.is.null,"
                f"triage_category.neq.{CLAIM_CATEGORY},"
                f"triaged_at.lt.{stale}"
            )
            .execute()
        )
        confirm = (
            client.table("communication_messages")
            .select("id")
            .in_("id", unique_ids)
            .eq("triage_reason", token)
            .eq("case_processed", False)
            .execute()
        )
        rows = getattr(confirm, "data", None) or []
        if not isinstance(rows, list):
            return None
        wanted = set(unique_ids)
        return {
            str(row["id"]): token
            for row in rows
            if isinstance(row, dict) and str(row.get("id") or "") in wanted
        }
    except Exception:
        return None


def _claim_message(client: Any, message_id: str) -> bool:
    return _claim_message_token(client, message_id) is not None


def _claim_message_token(client: Any, message_id: str) -> str | None:
    """Reclama el mensaje con un UPDATE condicionado y lo CONFIRMA con un SELECT.

    Comprobado contra PostgREST 12.2.3 real: PostgREST vuelve a aplicar los
    filtros de la URL sobre las filas devueltas por el UPDATE (pgrst_source).
    Como el filtro de reclamación usa las mismas columnas que se cambian
    (triage_category, triaged_at), la representación llega vacía (data=[],
    count=0) aunque la fila SÍ se haya actualizado. Por eso no se usa
    response.data ni count como prueba: cada reclamación escribe un testigo
    único en triage_reason y se confirma leyendo la fila por ese testigo.
    Falla cerrado: si no se confirma, el mensaje no se procesa en esta pasada.
    """
    now = datetime.now(timezone.utc)
    token = f"{CLAIM_CATEGORY}:{uuid.uuid4()}"
    stale = '"' + _iso_z(now - CLAIM_LEASE) + '"'
    (
        client.table("communication_messages")
        .update(
            {
                "triage_category": CLAIM_CATEGORY,
                "triaged_at": _iso_z(now),
                "triage_reason": token,
            },
            returning=ReturnMethod.minimal,
        )
        .eq("id", message_id)
        .eq("case_processed", False)
        .or_(
            "triage_category.is.null,"
            f"triage_category.neq.{CLAIM_CATEGORY},"
            f"triaged_at.lt.{stale}"
        )
        .execute()
    )
    confirm = (
        client.table("communication_messages")
        .select("id")
        .eq("id", message_id)
        .eq("triage_reason", token)
        .eq("case_processed", False)
        .limit(1)
        .execute()
    )
    rows = getattr(confirm, "data", None) or []
    if len(rows) == 1 and str(rows[0].get("id")) == str(message_id):
        return token
    return None


_DEFAULT_CLAIM_MESSAGE_TOKEN = _claim_message_token


def _find_case_in_preloaded(
    *,
    open_cases: list[dict[str, Any]],
    reply_case_map: dict[str, dict[str, Any]],
    account_id: str,
    workspace_id: str,
    thread_id: str | None,
    normalized_subject: str,
    reply_ids: list[str] | None,
    sender_email: str | None,
    evidence_text: str | None,
    received_at: str | None,
    event_key: str | None = None,
    legacy_event_key: str | None = None,
    window_days: int = 7,
    recipient_emails: list[str] | None = None,
    own_reply_parent: str | None = None,
    is_outbound: bool = False,
) -> dict[str, Any] | None:
    """Paquete G + G2: resolución en memoria con paridad completa con _find_case_for_message."""
    from app.services.case_engine import (
        _event_recipients_compatible,
        _has_corroborating_evidence,
        _outbound_matches_case_recipient,
        _sort_case_candidates,
        _tag,
        event_domain,
        parse_timestamp,
    )
    from app.services.motor_paquete_d import matter_corroborates_case

    if not open_cases:
        return None

    if thread_id:
        t_matches = [
            c for c in open_cases
            if str(c.get("account_id") or "") == str(account_id)
            and str(c.get("primary_thread_id") or "") == str(thread_id)
        ]
        if t_matches:
            return _tag(_sort_case_candidates(t_matches)[0], "thread")

    if reply_case_map:
        lookup_ids = list(reply_ids or [])
        if own_reply_parent and str(own_reply_parent).strip():
            lookup_ids.append(str(own_reply_parent))
        for rid in lookup_ids:
            clean = str(rid or "").strip().strip("<>")
            if not clean:
                continue
            found = reply_case_map.get(clean) or reply_case_map.get(f"<{clean}>")
            if found is not None:
                return _tag(found, "reply_headers")

    if event_key:
        anchor = parse_timestamp(received_at)
        if anchor is not None:
            window = timedelta(days=window_days)
            keys = [event_key] + (
                [legacy_event_key] if legacy_event_key and legacy_event_key != event_key else []
            )
            message_domain = event_domain(sender_email)
            for key in keys:
                ek_matches = [
                    c for c in open_cases
                    if str(c.get("workspace_id") or "") == str(workspace_id)
                    and isinstance(c.get("metadata"), dict)
                    and str(c["metadata"].get("event_key") or "") == str(key)
                ]
                for candidate in _sort_case_candidates(ek_matches):
                    last = parse_timestamp(candidate.get("last_activity_at"))
                    opened = parse_timestamp(candidate.get("opened_at")) or last
                    if last is None or opened is None or not (opened - window <= anchor <= last + window):
                        continue
                    if key != event_key:
                        if not message_domain or event_domain(candidate.get("requester_email")) != message_domain:
                            continue
                    if not _event_recipients_compatible(candidate, account_id, recipient_emails):
                        continue
                    return _tag(candidate, "event_key")

    if normalized_subject and ((sender_email and evidence_text) or (is_outbound and recipient_emails)):
        s_matches = [
            c for c in open_cases
            if str(c.get("workspace_id") or "") == str(workspace_id)
            and str(c.get("normalized_subject") or "") == str(normalized_subject)
        ]
        for candidate in _sort_case_candidates(s_matches):
            if is_outbound and _outbound_matches_case_recipient(candidate, recipient_emails, normalized_subject):
                return _tag(candidate, "subject_corroborated")
            if sender_email and evidence_text and _has_corroborating_evidence(candidate, sender_email, evidence_text):
                return _tag(candidate, "subject_corroborated")

    if m3_matter_grouping_enabled() and sender_email and evidence_text:
        msg_dt = parse_timestamp(received_at)
        for candidate in _sort_case_candidates(open_cases)[:40]:
            if str(candidate.get("workspace_id") or "") != str(workspace_id):
                continue
            if matter_corroborates_case(
                candidate,
                sender_email=sender_email,
                evidence_text=evidence_text,
                received_at=msg_dt,
                case_activity_at=parse_timestamp(
                    candidate.get("last_activity_at") or candidate.get("opened_at")
                ),
            ):
                return _tag(candidate, "matter_corroborated")

    return None


def _targeted_preload_cases(
    client: Any,
    workspace_id: str,
    account_id: str,
    messages: list[dict[str, Any]],
    open_cases: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Completa la precarga cuando el workspace tiene más de 200 casos abiertos."""
    from app.services.case_engine import (
        _event_recipient_list,
        _rows,
        _sender_parts,
        event_key_for,
        legacy_event_key_for,
        normalize_subject,
    )

    result = list(open_cases)
    seen = {str(c.get("id")) for c in result if c.get("id")}

    def add(rows: list[dict[str, Any]]) -> None:
        for row in rows:
            cid = str(row.get("id") or "")
            if cid and cid not in seen and str(row.get("workspace_id") or "") == str(workspace_id):
                seen.add(cid)
                result.append(row)

    threads: list[str] = []
    subjects: list[str] = []
    events: list[str] = []
    senders: list[str] = []
    for msg in messages:
        if msg.get("thread_id"):
            threads.append(str(msg["thread_id"]))
        subject = normalize_subject(str(msg.get("subject") or ""))
        if subject:
            subjects.append(subject)
        sender = _sender_parts(msg.get("sender"))[1]
        if sender:
            senders.append(str(sender))
        evidence = f"{msg.get('subject') or ''}\n{msg.get('body_text') or msg.get('snippet') or ''}"
        event = event_key_for(sender, evidence, recipient_emails=_event_recipient_list(msg))
        if event and event[0]:
            events.append(str(event[0]))
            legacy = legacy_event_key_for(sender, evidence)
            if legacy:
                events.append(str(legacy))

    def base():
        return (
            client.table("intelligent_cases")
            .select("*")
            .eq("workspace_id", workspace_id)
            .in_("status", ["new", "analyzing", "in_progress", "delegated", "waiting_internal", "waiting_external", "waiting"])
        )

    for column, values in (
        ("primary_thread_id", threads),
        ("normalized_subject", subjects),
        ("metadata->>event_key", events),
        ("requester_email", senders),
    ):
        unique = list(dict.fromkeys(values))
        for idx in range(0, len(unique), 50):
            chunk = unique[idx : idx + 50]
            offset = 0
            while True:
                query = base().in_(column, chunk)
                if column == "primary_thread_id":
                    query = query.eq("account_id", account_id)
                page_size = 500
                if callable(getattr(query, "range", None)):
                    rows = _rows(
                        query.order("id", desc=False)
                        .range(offset, offset + page_size - 1)
                        .execute()
                    )
                else:
                    rows = _rows(query.limit(page_size).execute())
                before = len(result)
                add(rows)
                if len(rows) < page_size or not callable(getattr(query, "range", None)):
                    break
                offset += len(rows)
                if len(result) == before:
                    break

    add(_rows(
        base()
        .order("last_activity_at", desc=True)
        .order("id", desc=False)
        .limit(40)
        .execute()
    ))
    return result


def _case_after_buffered_write(
    case_row: Any,
    open_cases: list[dict[str, Any]],
    ops: list[dict[str, Any]],
    existing_case: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Reconstruye en memoria el caso confirmado; process_message devuelve solo su id."""
    if isinstance(case_row, dict):
        return case_row
    cid = str(case_row or "")
    if not cid:
        return None
    found: dict[str, Any] | None = None
    for case in open_cases:
        if str(case.get("id") or "") == cid:
            found = dict(case)
            break
    if found is None and isinstance(existing_case, dict) and str(existing_case.get("id") or "") == cid:
        found = dict(existing_case)
    for op in ops or []:
        if op.get("table") != "intelligent_cases":
            continue
        if op.get("kind") == "insert":
            row = op.get("row") or {}
            if str(row.get("id") or "") == cid:
                found = dict(row)
        elif op.get("kind") == "update" and found is not None:
            where = op.get("where") or {}
            if str(where.get("id") or "") != cid:
                continue
            if any(str(found.get(k)) != str(v) for k, v in where.items() if k != "id"):
                continue
            found.update(op.get("set") or {})
    if found is not None:
        found.pop("_link_mechanism", None)
    return found


def historical_active_case_days() -> int | None:
    """Ventana de casos activos para descargas históricas. 0/off desactiva el archivado."""
    raw = os.getenv("HISTORICAL_ACTIVE_CASE_DAYS", "180").strip().lower()
    if raw in {"0", "-1", "off", "false", "no", "disabled"}:
        return None
    try:
        value = int(raw)
    except ValueError:
        return 180
    return value if value > 0 else None


def is_historical_archive_message(
    message: dict[str, Any],
    *,
    now: datetime | None = None,
) -> bool:
    days = historical_active_case_days()
    if days is None:
        return False
    raw = message.get("received_at")
    if not raw:
        return False
    try:
        received = raw if isinstance(raw, datetime) else datetime.fromisoformat(
            str(raw).replace("Z", "+00:00")
        )
    except (TypeError, ValueError):
        return False
    if received.tzinfo is None:
        received = received.replace(tzinfo=timezone.utc)
    current = now or datetime.now(timezone.utc)
    return received < current - timedelta(days=days)


def _preload_reply_case_map(
    client: Any,
    account_id: str,
    workspace_id: str,
    messages: list[dict[str, Any]],
    open_cases: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Paquete G (A2): precarga mapeo internet_message_id -> caso abierto en 2 consultas por lote."""
    from app.services.case_engine import _rows, message_reply_ids

    if not open_cases:
        return {}
    cases_by_id = {str(c["id"]): c for c in open_cases if c.get("id")}
    all_reply_ids: list[str] = []
    for msg in messages:
        for rid in message_reply_ids(msg):
            clean = str(rid or "").strip().strip("<>")
            if clean:
                all_reply_ids.append(clean)
                all_reply_ids.append(f"<{clean}>")
    unique_rids = list(dict.fromkeys(all_reply_ids))
    if not unique_rids:
        return {}
    try:
        parent_msgs: list[dict[str, Any]] = []
        for idx in range(0, len(unique_rids), 200):
            chunk = unique_rids[idx : idx + 200]
            parent_msgs.extend(
                _rows(
                    client.table("communication_messages")
                    .select("id,internet_message_id")
                    .eq("account_id", account_id)
                    .in_("internet_message_id", chunk)
                    .execute()
                )
            )
        if not parent_msgs:
            return {}
        mid_by_id = {
            str(r["id"]): str(r["internet_message_id"]).strip()
            for r in parent_msgs
            if r.get("id") and r.get("internet_message_id")
        }
        links = _rows(
            client.table("case_messages")
            .select("case_id,message_id")
            .in_("message_id", list(mid_by_id.keys()))
            .execute()
        )
        missing_ids = list(dict.fromkeys(
            str(link.get("case_id"))
            for link in links
            if link.get("case_id") and str(link.get("case_id")) not in cases_by_id
        ))
        if missing_ids and len(open_cases) >= 200:
            for idx in range(0, len(missing_ids), 100):
                extra_cases = _rows(
                    client.table("intelligent_cases")
                    .select("*")
                    .eq("workspace_id", workspace_id)
                    .in_("id", missing_ids[idx : idx + 100])
                    .in_("status", ["new", "analyzing", "in_progress", "delegated", "waiting_internal", "waiting_external", "waiting"])
                    .execute()
                )
                for extra_case in extra_cases:
                    if str(extra_case.get("workspace_id") or "") == str(workspace_id) and extra_case.get("id"):
                        cases_by_id[str(extra_case["id"])] = extra_case
                        open_cases.append(extra_case)

        out: dict[str, dict[str, Any]] = {}
        for link in links:
            cid = str(link.get("case_id") or "")
            pid = str(link.get("message_id") or "")
            case = cases_by_id.get(cid)
            inet_id = mid_by_id.get(pid)
            if case and inet_id and str(case.get("workspace_id") or "") == str(workspace_id):
                out[inet_id] = case
                out[inet_id.strip("<>")] = case
        return out
    except Exception:
        return {}


def _chronological_key(message: dict[str, Any]) -> tuple[int, float, str]:
    """L10: orden total determinista (fecha UTC válida, id); sin fecha válida, al final."""
    from app.services.case_engine import parse_timestamp

    moment = parse_timestamp(message.get("received_at"))
    if moment is None:
        return (1, 0.0, str(message.get("id") or ""))
    return (0, moment.timestamp(), str(message.get("id") or ""))


_PENDING_SELECT = (
    "id,thread_id,account_id,external_message_id,sender,"
    "recipients,cc,bcc,subject,body_text,snippet,"
    "received_at,labels,is_unread,direction,case_processed,"
    "in_reply_to,references_header,triage_category,internet_message_id"
)


def _with_pending_parents(
    client: Any,
    account_id: str,
    messages: list[dict[str, Any]],
    *,
    received_after: str | None = None,
) -> list[dict[str, Any]]:
    """P3 · C04: una respuesta ENVIADA cuyo mensaje padre (In-Reply-To/References)
    sigue pendiente en la misma cuenta pero quedó fuera del lote (la selección
    es "más recientes primero") se procesaría sin caso y nunca se revisaría.
    Se agrega el padre pendiente al lote; el orden cronológico ascendente (L10)
    lo procesa antes que la respuesta. Solo lectura; misma cuenta y pendientes;
    si la consulta falla, el lote queda como estaba (comportamiento previo)."""
    from app.services.case_engine import _rows, reply_id_variants

    present = {str(m.get("id")) for m in messages}
    # Solo el padre DIRECTO (In-Reply-To): una cadena References larga podría
    # desplazar al padre fuera del límite (revisión Bugbot #229).
    wanted: list[str] = sorted(
        {
            str(message.get("in_reply_to")).strip()
            for message in messages
            if _message_direction(message) == "outbound"
            and str(message.get("in_reply_to") or "").strip()
        }
    )
    if not wanted:
        return messages
    try:
        query = (
            client.table("communication_messages")
            .select(_PENDING_SELECT)
            .eq("account_id", account_id)
            .eq("case_processed", False)
            .in_("internet_message_id", reply_id_variants(wanted))
        )
        if received_after:
            query = query.gte("received_at", received_after)
        parents = _rows(query.limit(3 * len(wanted) + 10).execute())
    except Exception:
        return messages
    extra = [
        row for row in parents
        if row.get("id")
        and str(row["id"]) not in present
        and str(row.get("account_id") or "") == str(account_id)
        and not row.get("case_processed")
    ]
    return messages + extra


def _with_pending_thread_siblings(
    client: Any,
    account_id: str,
    messages: list[dict[str, Any]],
    *,
    received_after: str | None = None,
) -> list[dict[str, Any]]:
    """M4: completa hilos del lote con otros mensajes pendientes del mismo hilo/cuenta.

    Evita que un hilo se parta entre dos lotes distintos (p. ej. mensaje nuevo en
    lote 1 y mensaje original más antiguo en lote 2), lo que hacía depender el
    número de casos del tamaño de lote o del orden de corte.
    """
    from app.services.case_engine import _rows

    present = {str(m.get("id")) for m in messages}
    thread_ids = sorted(
        {
            str(m.get("thread_id")).strip()
            for m in messages
            if str(m.get("thread_id") or "").strip()
        }
    )
    if not thread_ids:
        return messages
    try:
        query = (
            client.table("communication_messages")
            .select(_PENDING_SELECT)
            .eq("account_id", account_id)
            .eq("case_processed", False)
            .in_("thread_id", thread_ids)
        )
        if received_after:
            query = query.gte("received_at", received_after)
        siblings = _rows(query.limit(max(len(thread_ids) * 10, 100)).execute())
    except Exception:
        return messages
    extra = [
        row
        for row in siblings
        if row.get("id")
        and str(row["id"]) not in present
        and str(row.get("account_id") or "") == str(account_id)
        and not row.get("case_processed")
    ]
    return messages + extra


def _workspace_user_country(client: Any, workspace_id: str) -> str:
    """Pais del usuario (profiles.locale / timezone del dueno). Best-effort, MX por defecto."""
    from app.services.region_normalization import country_from_locale

    try:
        owners = (
            client.table("workspaces")
            .select("owner_profile_id")
            .eq("id", workspace_id)
            .limit(1)
            .execute()
        )
        rows = getattr(owners, "data", None) or []
        owner = rows[0].get("owner_profile_id") if rows and isinstance(rows[0], dict) else None
        if not owner:
            members = (
                client.table("workspace_members")
                .select("profile_id,role")
                .eq("workspace_id", workspace_id)
                .limit(5)
                .execute()
            )
            mrows = getattr(members, "data", None) or []
            ordered = sorted(
                (m for m in mrows if isinstance(m, dict) and m.get("profile_id")),
                key=lambda m: 0 if m.get("role") == "owner" else 1,
            )
            owner = ordered[0]["profile_id"] if ordered else None
        if not owner:
            return "MX"
        prof = (
            client.table("profiles")
            .select("locale,timezone")
            .eq("id", owner)
            .limit(1)
            .execute()
        )
        prows = getattr(prof, "data", None) or []
        if not prows or not isinstance(prows[0], dict):
            return "MX"
        return country_from_locale(prows[0].get("locale"), prows[0].get("timezone"))
    except Exception:
        return "MX"


def _region_summary_for_batch(client: Any, workspace_id: str, messages: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Paquete F2 (arranque comercial CA/EU): describe regiones, monedas y fechas del lote.

    Solo informativo: no cambia categorias, casos ni exclusiones.
    """
    try:
        from app.services.region_normalization import summarize_mail_regions

        return summarize_mail_regions(messages, user_country=_workspace_user_country(client, workspace_id))
    except Exception:
        logger.info("region_normalization_summary_failed", exc_info=True)
        return None



def classify_pending_messages(
    *,
    account_id: str,
    workspace_id: str,
    limit: int = 100,
    message_ids: list[str] | None = None,
    received_after: str | None = None,
    oldest_first: bool = False,
    historical_backfill: bool = False,
) -> dict[str, Any]:
    from app.services.case_engine import (
        _event_recipient_list,
        _find_case_for_message,
        _rows,
        _sender_parts,
        event_key_for,
        is_thread_case_unique_violation,
        legacy_event_key_for,
        message_reply_ids,
        normalize_subject,
        process_message,
        thread_case_lock,
    )
    from app.services.conc01_fenced_writes import (
        BufferedClient,
        ClaimLost,
        commit_fenced,
    )
    from app.services.oauth_storage import OAuthStorage

    storage = OAuthStorage()
    account = storage.get_account(account_id)

    if not account:
        raise RuntimeError("La cuenta de correo ya no existe.")

    if str(account.get("workspace_id") or "") != workspace_id:
        raise RuntimeError(
            "La cuenta no pertenece al workspace del trabajo."
        )

    client = storage.client
    safe_limit = min(max(limit, 1), 500)

    # H4 (issue #195): identidad propia a nivel usuario = correos de todos los
    # buzones conectados del workspace. Sin esquema nuevo; si la consulta
    # falla se usa solo el correo del buzón actual.
    own_addresses = own_address_set([account.get("email")])
    try:
        own_addresses |= own_address_set(
            row.get("email")
            for row in _rows(
                client.table("communication_accounts")
                .select("email,workspace_id")
                .eq("workspace_id", workspace_id)
                .execute()
            )
            if str(row.get("workspace_id") or workspace_id) == str(workspace_id)
        )
    except Exception as error:
        # Revisión adversarial (D4): antes el error se ignoraba y una nota del
        # otro buzón propio podía tratarse como de un tercero (falla abierta).
        # Ahora el lote no se procesa: nada se escribe y se reintenta después.
        raise RuntimeError(
            "No se pudieron leer los buzones propios del workspace; el lote se omite (falla cerrado)."
        ) from error

    if message_ids is not None and not message_ids:
        messages: list[dict[str, Any]] = []
        explicit_trusted = set()
        auto_trusted = set()
        known_case_senders = set()
        inbound_by_thread = {}
        replied_msg_ids = set()
        preloaded_open_cases = []
    else:
        query = (
            client.table("communication_messages")
            .select(
                "id,thread_id,account_id,external_message_id,sender,"
                "recipients,cc,bcc,subject,body_text,snippet,"
                "received_at,labels,is_unread,direction,case_processed,"
                "in_reply_to,references_header,triage_category,internet_message_id"
            )
            .eq("account_id", account_id)
            .eq("case_processed", False)
        )
        if message_ids is not None:
            query = query.in_("id", list(dict.fromkeys(message_ids)))
        if received_after:
            query = query.gte("received_at", received_after)
        # La SELECCIÓN del lote no cambia (los más recientes primero, como en
        # producción); L10: el lote seleccionado se PROCESA en orden
        # cronológico ascendente y determinista (fecha, id), igual que el
        # DRY-RUN, para que la respuesta se vea después de su mensaje padre.
        response = (
            query.order("received_at", desc=not oldest_first)
            .order("id", desc=False)
            .limit(safe_limit)
            .execute()
        )
        messages = _with_pending_parents(
            client, account_id, _rows(response), received_after=received_after
        )
        if message_ids is None:
            messages = _with_pending_thread_siblings(
                client, account_id, messages, received_after=received_after
            )
        # 19. K6 + 9.6/9.7: cargar remitentes confiables (enviados + explícitos)
        explicit_trusted = load_explicit_trusted_senders(
            client, account_id=account_id, workspace_id=workspace_id
        )
        auto_trusted = collect_sent_recipients(messages, own_addresses=own_addresses) | load_sent_recipients_from_db(
            client, account_id, own_addresses=own_addresses
        )
        known_case_threads: set[str] = set()
        known_case_senders: set[str] = set()
        preloaded_open_cases: list[dict[str, Any]] | None = None
        try:
            open_cases = _rows(
                client.table("intelligent_cases")
                .select("*")
                .eq("workspace_id", workspace_id)
                .in_("status", ["new", "analyzing", "in_progress", "delegated", "waiting_internal", "waiting_external", "waiting"])
                .limit(200)
                .execute()
            )
            if len(open_cases) >= 200:
                open_cases = _targeted_preload_cases(
                    client, workspace_id, account_id, messages, list(open_cases)
                )
            preloaded_open_cases = list(open_cases)
            for oc in open_cases:
                if oc.get("primary_thread_id"):
                    known_case_threads.add(str(oc["primary_thread_id"]))
                if oc.get("requester_email"):
                    known_case_senders.add(normalize_address(oc["requester_email"]))
        except Exception:
            preloaded_open_cases = None

        inbound_by_thread, replied_msg_ids = build_outbound_reply_index(messages)
        messages = order_post_sync_messages(
            messages,
            known_case_threads=known_case_threads,
            known_case_senders=known_case_senders,
            explicit_trusted=explicit_trusted,
            auto_trusted=auto_trusted,
            chronological_key_fn=_chronological_key,
        )

    # Paquete F2: normalizacion regional CA/EU conectada a la clasificacion real.
    region_summary = _region_summary_for_batch(client, workspace_id, messages)

    from app.services.brain_v1 import brain_v1_enabled

    if brain_v1_enabled():
        from app.services.brain_v1.engine import classify_pending_messages_v1

        v1_result = classify_pending_messages_v1(
            client=client,
            account_id=account_id,
            workspace_id=workspace_id,
            messages=messages,
        )
        if isinstance(v1_result, dict) and region_summary is not None:
            v1_result["region_normalization"] = region_summary
        return v1_result
    processed = 0
    created_cases = 0
    linked_cases = 0
    without_case = 0
    errors = 0
    categories: Counter[str] = Counter()
    ai_suggestions: list[dict[str, Any]] = []
    error_details: list[dict[str, str]] = []

    skipped_claimed = 0
    lost_claims = 0
    use_batch = batch_classify_enabled() and len(messages) > 1
    batch_claims: dict[str, str] | None = None
    if use_batch and _claim_message_token is _DEFAULT_CLAIM_MESSAGE_TOKEN:
        batch_claims = _claim_messages_batch(
            client, [str(m["id"]) for m in messages if m.get("id")]
        )
    reply_case_map: dict[str, dict[str, Any]] = {}
    if use_batch and preloaded_open_cases is not None:
        reply_case_map = _preload_reply_case_map(
            client, account_id, workspace_id, messages, preloaded_open_cases
        )
    # Cola de confirmaciones sin caso para enviarlas en paralelo al final del lote.
    pending_without_case: list[tuple[dict[str, Any], str, list[dict[str, Any]], str]] = []
    # Si un mensaje crea un caso en el lote, invalidamos el caché para los siguientes.
    cache_dirty = False

    for message in messages:
        msg_id_str = str(message["id"])
        if batch_claims is not None:
            claim_token = batch_claims.get(msg_id_str)
        else:
            claim_token = _claim_message_token(client, msg_id_str)
        if claim_token is None:
            # Otro trabajador lo tiene (o ya quedó procesado): no se cuenta dos veces.
            skipped_claimed += 1
            continue
        # CONC-01 R2 + M2: lock por hilo en proceso + RPC atómica con reintento
        # único ante colisión 23505 (otro trabajador creó el caso del mismo hilo).
        msg_thread_id = str(message.get("thread_id")) if message.get("thread_id") else None
        try:
            with thread_case_lock(account_id, msg_thread_id):
                for attempt in range(2):
                    wclient = BufferedClient(client)
                    if historical_backfill and is_historical_archive_message(message):
                        category = "informational"
                        score = 0
                        reason = (
                            f"Archivo histórico: correo de más de "
                            f"{historical_active_case_days()} días; se conserva sin abrir un caso activo."
                        )
                        _mark_without_case(
                            client=wclient,
                            message=message,
                            category=category,
                            score=score,
                            reason=reason,
                        )
                        outcome = "without_case"
                        if use_batch and batch_commit_workers() > 1:
                            pending_without_case.append(
                                (message, claim_token, list(wclient.ops), category)
                            )
                            break
                        commit_fenced(
                            client,
                            str(message["id"]),
                            claim_token,
                            wclient.ops,
                            workspace_id=workspace_id,
                            account_id=account_id,
                        )
                        without_case += 1
                        break
                    normalized_subject = normalize_subject(
                        str(message.get("subject") or "")
                    )
                    msg_sender_email = _sender_parts(message.get("sender"))[1]
                    msg_recipients = _event_recipient_list(message)
                    evidence_text = f"{message.get('subject') or ''}\n{message.get('body_text') or message.get('snippet') or ''}"
                    msg_is_outbound = _message_direction(message) == "outbound"
                    own_reply_parent = message.get("in_reply_to") if msg_is_outbound else None
                    msg_event = event_key_for(
                        msg_sender_email,
                        evidence_text,
                        recipient_emails=msg_recipients,
                    )
                    msg_event_key = msg_event[0] if msg_event else None
                    msg_window_days = msg_event[1] if msg_event else 7
                    msg_legacy_event_key = (
                        legacy_event_key_for(msg_sender_email, evidence_text)
                        if msg_event_key
                        else None
                    )
                    if (
                        use_batch
                        and attempt == 0
                        and cache_dirty
                        and preloaded_open_cases is not None
                    ):
                        # Refresca una sola vez por lote en lugar de consultar por cada mensaje.
                        try:
                            refreshed = list(_rows(
                                client.table("intelligent_cases")
                                .select("*")
                                .eq("workspace_id", workspace_id)
                                .in_("status", ["new", "analyzing", "in_progress", "delegated",
                                                "waiting_internal", "waiting_external", "waiting"])
                                .limit(200)
                                .execute()
                            ))
                            if len(refreshed) >= 200:
                                refreshed = _targeted_preload_cases(
                                    client, workspace_id, account_id, messages, refreshed
                                )
                            preloaded_open_cases[:] = refreshed
                            reply_case_map.clear()
                            reply_case_map.update(_preload_reply_case_map(
                                client, account_id, workspace_id, messages, preloaded_open_cases
                            ))
                            cache_dirty = False
                        except Exception:
                            preloaded_open_cases = None

                    used_preload = False
                    if (
                        use_batch
                        and attempt == 0
                        and not cache_dirty
                        and preloaded_open_cases is not None
                    ):
                        used_preload = True
                        existing_case = _find_case_in_preloaded(
                            open_cases=preloaded_open_cases,
                            reply_case_map=reply_case_map,
                            account_id=account_id,
                            workspace_id=workspace_id,
                            thread_id=msg_thread_id,
                            normalized_subject=normalized_subject,
                            reply_ids=message_reply_ids(message),
                            sender_email=msg_sender_email,
                            evidence_text=evidence_text,
                            received_at=message.get("received_at"),
                            event_key=msg_event_key,
                            legacy_event_key=msg_legacy_event_key,
                            window_days=msg_window_days,
                            recipient_emails=msg_recipients,
                            own_reply_parent=own_reply_parent,
                            is_outbound=msg_is_outbound,
                        )
                    else:
                        existing_case = _find_case_for_message(
                            client=client,
                            account_id=account_id,
                            thread_id=msg_thread_id,
                            normalized_subject=normalized_subject,
                            workspace_id=workspace_id,
                            event_key=msg_event_key,
                            received_at=message.get("received_at"),
                            window_days=msg_window_days,
                            reply_ids=message_reply_ids(message),
                            sender_email=msg_sender_email,
                            evidence_text=evidence_text,
                            recipient_emails=msg_recipients,
                            legacy_event_key=msg_legacy_event_key,
                            own_reply_parent=own_reply_parent,
                            is_outbound=msg_is_outbound,
                        )
                    if used_preload:
                        def _cached_lookup(_found=existing_case, _msg=message, **lookup: Any):
                            # Un enviado puede responder a un mensaje de otro buzón del
                            # workspace; esa búsqueda cruzada conserva la consulta directa.
                            if (
                                _found is None
                                and lookup.get("own_reply_parent")
                                and lookup.get("is_outbound")
                            ):
                                return False, None
                            return True, (dict(_found) if isinstance(_found, dict) else None)

                        wclient.preloaded_case_lookup = _cached_lookup

                    has_reply = (
                        outbound_has_later_reply(
                            message,
                            inbound_by_thread=inbound_by_thread,
                            replied_msg_ids=replied_msg_ids,
                        )
                        if _message_direction(message) == "outbound"
                        else False
                    )
                    category, score, reason, actionable = classify_message(
                        message,
                        existing_case=existing_case,
                        own_addresses=own_addresses,
                        explicit_trusted_senders=explicit_trusted,
                        auto_trusted_senders=auto_trusted,
                        known_case_senders=known_case_senders,
                        has_later_reply=has_reply,
                    )
                    outcome = "without_case"
                    # 17. M3 (Paquete D): un comprobante de pago (paid / zero_balance)
                    # ligado a un caso abierto se procesa como evidencia para cerrarlo,
                    # aunque su triaje sea informativo (notice).
                    if (
                        not actionable
                        and existing_case is not None
                        and m3_matter_grouping_enabled()
                        and "DRAFT" not in {str(x).upper() for x in (message.get("labels") or [])}
                        and is_payment_closing_receipt(
                            receipt_kind(
                                f"{message.get('subject') or ''}\n{message.get('body_text') or message.get('snippet') or ''}"
                            )
                        )
                    ):
                        actionable = True
                    # 23. K5 (Paquete D): si el usuario cancelo/descarto antes este
                    # remitente+asunto (o el remitente 2+ veces), no se abre caso nuevo.
                    # Las alertas de seguridad nunca se suprimen.
                    if (
                        actionable
                        and existing_case is None
                        and k5_ai_assist_enabled()
                        and "seguridad" not in str(reason or "").lower()
                        and is_suppressed_by_user_learning(
                            client,
                            workspace_id=workspace_id,
                            sender_email=message.get("sender"),
                            subject=message.get("subject"),
                        )
                    ):
                        actionable = False
                        category = "review"
                        reason = "Suprimido por aprendizaje del usuario (K5: cancelar ensena)."
                    case_row: dict[str, Any] | None = None
                    if actionable:
                        case_row, result = process_message(
                            client=wclient,
                            workspace_id=workspace_id,
                            account_id=account_id,
                            message=message,
                            triage_category=category,
                            # D4: una nota propia es evidencia; no es un recordatorio
                            # del tercero ni escala riesgo/prioridad (revisión PR #222).
                            escalate=reason != OWN_CASE_EVIDENCE_REASON,
                        )
                        if result == "rejected":
                            raise RuntimeError("process_message rechazó el mensaje por alcance")
                        (
                            wclient.table("communication_messages")
                            .update(
                                {
                                    "triage_category": category,
                                    "actionability_score": score,
                                    "triage_reason": reason,
                                    "triaged_at": _now_iso(),
                                }
                            )
                            .eq("id", str(message["id"]))
                            .execute()
                        )
                        outcome = "created" if result == "created" else "linked"
                    else:
                        _mark_without_case(
                            client=wclient,
                            message=message,
                            category=category,
                            score=score,
                            reason=reason,
                        )
                        if use_batch and batch_commit_workers() > 1:
                            pending_without_case.append((message, claim_token, list(wclient.ops), category))
                            break

                    try:
                        commit_fenced(
                            client,
                            str(message["id"]),
                            claim_token,
                            wclient.ops,
                            workspace_id=workspace_id,
                            account_id=account_id,
                        )
                    except Exception as commit_error:
                        if (
                            attempt == 0
                            and msg_thread_id
                            and is_thread_case_unique_violation(commit_error)
                        ):
                            logger.info(
                                "conc01_thread_dedupe_retry message=%s thread=%s",
                                message.get("id"),
                                msg_thread_id,
                            )
                            continue
                        raise

                    if outcome in {"created", "linked"}:
                        if outcome == "created":
                            created_cases += 1
                        else:
                            linked_cases += 1
                        # Paquete G2: mantener sincronizado el caché precargado en memoria
                        # para que el 2.º mensaje del mismo tema/hilo en el mismo lote lo encuentre.
                        if preloaded_open_cases is not None and not isinstance(case_row, dict):
                            reconstructed = _case_after_buffered_write(
                                case_row, preloaded_open_cases, wclient.ops, existing_case
                            )
                            if reconstructed is not None:
                                case_row = reconstructed
                        if (
                            preloaded_open_cases is not None
                            and isinstance(case_row, dict)
                            and case_row.get("id")
                        ):
                            cid_str = str(case_row["id"])
                            replaced = False
                            closed = str(case_row.get("status") or "new") in {
                                "resolved", "closed", "archived"
                            }
                            for idx_oc, oc in enumerate(preloaded_open_cases):
                                if str(oc.get("id") or "") == cid_str:
                                    if closed:
                                        preloaded_open_cases.pop(idx_oc)
                                    else:
                                        preloaded_open_cases[idx_oc] = case_row
                                    replaced = True
                                    break
                            if not replaced and not closed:
                                preloaded_open_cases.append(case_row)
                            if closed:
                                for reply_key in [
                                    k for k, v in reply_case_map.items()
                                    if str(v.get("id") or "") == cid_str
                                ]:
                                    reply_case_map.pop(reply_key, None)
                            for raw_mid in (
                                () if closed else (
                                    message.get("internet_message_id"),
                                    message.get("rfc_message_id"),
                                )
                            ):
                                clean_mid = str(raw_mid or "").strip().strip("<>")
                                if clean_mid:
                                    reply_case_map[clean_mid] = case_row
                                    reply_case_map[f"<{clean_mid}>"] = case_row
                        else:
                            cache_dirty = True
                    else:
                        without_case += 1
                        if k5_ai_assist_enabled() and category in {"review", "informational"}:
                            suggestion = propose_ai_candidate(
                                message,
                                client=client,
                                workspace_id=workspace_id,
                            )
                            if suggestion is not None:
                                ai_suggestions.append(suggestion)
                    break

            if not (outcome == "without_case" and use_batch and batch_commit_workers() > 1):
                categories[category] += 1
                processed += 1

        except ClaimLost:
            # Otro trabajador tiene la reclamación: este no escribió nada.
            lost_claims += 1
            continue
        except Exception as error:
            errors += 1
            error_text = str(error)[:1200]
            now = _now_iso()
            logger.warning(
                "classify_pending_messages failed message=%s err=%s: %s",
                message.get("id"),
                type(error).__name__,
                error_text,
            )

            # Un error aislado no detiene la reclasificación. CONC-01: el primer
            # fallo deja el mensaje pendiente y visible ("retry_pending") para
            # un reintento; el segundo lo cierra en revisión humana. Así nunca
            # se repite infinitamente ni se pierde en silencio.
            final = message.get("triage_category") == RETRY_CATEGORY
            ebuf = BufferedClient(client)
            (
                ebuf.table("communication_messages")
                .update(
                    {
                        "case_processed": final,
                        "processed_at": now,
                        "triage_category": "review" if final else RETRY_CATEGORY,
                        "actionability_score": 0,
                        "triage_reason": (
                            "Revisión necesaria por incidencia técnica: "
                            + error_text
                        ),
                        "triaged_at": now,
                    }
                )
                .eq("id", str(message.get("id") or ""))
                .execute()
            )
            try:
                # La marca de error también exige la propiedad vigente.
                commit_fenced(client, str(message["id"]), claim_token, ebuf.ops,
                              workspace_id=workspace_id, account_id=account_id)
            except ClaimLost:
                lost_claims += 1
                errors -= 1
                continue
            except Exception:
                # Paquete G2: liberar la reserva para no dejar el mensaje atorado en 'classifying'.
                _release_message_claim(client, str(message["id"]), claim_token)
                logger.warning("conc01: no se pudo registrar el error de %s", message.get("id"))
                continue
            categories["review" if final else RETRY_CATEGORY] += 1
            if final:
                without_case += 1
                processed += 1

            if len(error_details) < 20:
                error_details.append(
                    {
                        "message_id": str(
                            message.get("id") or ""
                        ),
                        "error": error_text,
                    }
                )

    if pending_without_case:
        thread_local = threading.local()
        created_worker_clients: list[Any] = []
        created_lock = threading.Lock()
        workers = min(batch_commit_workers(), len(pending_without_case))

        def _get_thread_client() -> Any:
            if workers <= 1:
                return client
            wc = getattr(thread_local, "client", None)
            if wc is None:
                wc = _make_worker_client(client)
                thread_local.client = wc
                if wc is not client:
                    with created_lock:
                        created_worker_clients.append(wc)
            return wc

        def _commit_one_without_case(
            item: tuple[dict[str, Any], str, list[dict[str, Any]], str]
        ) -> tuple[str, dict[str, Any], str, Exception | None]:
            msg, tok, ops, cat = item
            msg_id = str(msg["id"])
            wc = _get_thread_client()
            last_exc: Exception | None = None
            max_attempts = 3
            for retry_idx in range(max_attempts):
                try:
                    commit_fenced(
                        wc,
                        msg_id,
                        tok,
                        ops,
                        workspace_id=workspace_id,
                        account_id=account_id,
                    )
                    return ("ok", msg, cat, None)
                except ClaimLost as cl_err:
                    # Si un intento previo falló en transporte pero SÍ guardó en Postgres,
                    # el reintento recibe ClaimLost: verificar antes de marcar 'lost'.
                    if retry_idx > 0 and _is_message_already_committed(wc, msg_id, tok) == "committed":
                        return ("ok", msg, cat, None)
                    return ("lost", msg, cat, cl_err)
                except Exception as exc:
                    last_exc = exc
                    state = _is_message_already_committed(wc, msg_id, tok)
                    if state == "committed":
                        return ("ok", msg, cat, None)
                    if state == "lost":
                        return ("lost", msg, cat, None)
                    if retry_idx + 1 < max_attempts:
                        time.sleep(0.08 * (retry_idx + 1))
                        continue
            # Fallo persistente tras reintentos: liberar la reserva explícitamente
            # para no dejar nunca el mensaje atorado en 'classifying'.
            if not _release_message_claim(wc, msg_id, tok):
                _release_message_claim(client, msg_id, tok)
            return ("error", msg, cat, last_exc)

        try:
            if workers > 1:
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    batch_results = list(pool.map(_commit_one_without_case, pending_without_case))
            else:
                batch_results = [_commit_one_without_case(item) for item in pending_without_case]
        finally:
            for wc in created_worker_clients:
                _close_worker_client(wc, client)

        for status_tag, msg, cat, exc in batch_results:
            if status_tag == "ok":
                without_case += 1
                categories[cat] += 1
                processed += 1
                if k5_ai_assist_enabled() and cat in {"review", "informational"}:
                    suggestion = propose_ai_candidate(
                        msg,
                        client=client,
                        workspace_id=workspace_id,
                    )
                    if suggestion is not None:
                        ai_suggestions.append(suggestion)
            elif status_tag == "lost":
                lost_claims += 1
            else:
                errors += 1
                if len(error_details) < 20:
                    error_details.append(
                        {"message_id": str(msg.get("id") or ""), "error": str(exc)[:1200]}
                    )

    return {
        "status": "ok" if errors == 0 else "partial",
        "classifier_version": CLASSIFIER_VERSION,
        "found": len(messages),
        "processed": processed,
        "created_cases": created_cases,
        "linked_cases": linked_cases,
        "without_case": without_case,
        "errors": errors,
        "skipped_claimed": skipped_claimed,
        "lost_claims": lost_claims,
        "categories": dict(categories),
        "error_details": error_details,
        "ai_suggestions_count": len(ai_suggestions),
        "ai_suggestions": ai_suggestions,
        "region_normalization": region_summary,
    }
