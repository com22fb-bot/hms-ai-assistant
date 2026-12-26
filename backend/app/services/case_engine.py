from __future__ import annotations

from contextlib import contextmanager
import os
import re
import threading
import weakref
from datetime import datetime, timezone
import logging
from typing import Any, Iterator

from fastapi import HTTPException

from app.services.mail_direction import direction_from_labels
from app.services.event_engine import create_case_event
from app.services.learning_engine import register_pattern
from app.security.identity import require_google_account
from app.services.oauth_storage import OAuthStorage
from app.services.motor_paquete_d import (
    is_payment_closing_receipt,
    m3_matter_grouping_enabled,
    matter_corroborates_case,
)
from app.services.payment_signals import payment_failed as _paquete_d_payment_failed
from app.services.rfc_headers import extract_rfc_reply_ids
from app.services.sender_identity import parse_sender
from app.utils.html_text import strip_css_noise


_INFORMATIVE_TRIAGE = frozenset({"informational", "notice", "review", "automated"})

_THREAD_LOCKS_GUARD = threading.Lock()
_THREAD_LOCKS: "weakref.WeakValueDictionary[tuple[str, str], threading.RLock]" = weakref.WeakValueDictionary()


@contextmanager
def thread_case_lock(account_id: str, thread_id: str | None) -> Iterator[None]:
    """M2 (CONC-01): serializa en proceso la creación/vinculación de casos del mismo hilo."""
    if not thread_id:
        yield
        return
    key = (str(account_id), str(thread_id))
    with _THREAD_LOCKS_GUARD:
        lock = _THREAD_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _THREAD_LOCKS[key] = lock
    with lock:
        yield


def is_thread_case_unique_violation(error: BaseException) -> bool:
    """Detecta colisión 23505 en uq_intelligent_cases_open_account_thread."""
    code = str(getattr(error, "code", "") or getattr(error, "pgcode", "") or "")
    text = f"{code} {error}".lower()
    if "uq_intelligent_cases_open_account_thread" in text:
        return True
    return ("23505" in text or "duplicate key" in text) and "primary_thread_id" in text


def _case_sort_key(case: dict[str, Any]) -> tuple[int, float, str]:
    """M4: orden total determinista (last_activity_at DESC, id ASC)."""
    moment = parse_timestamp(case.get("last_activity_at"))
    if moment is None:
        return (1, 0.0, str(case.get("id") or ""))
    return (0, -moment.timestamp(), str(case.get("id") or ""))


def _sort_case_candidates(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(candidates, key=_case_sort_key)

_OPEN_STATUSES = [
    "new",
    "analyzing",
    "in_progress",
    "delegated",
    "waiting_internal",
    "waiting_external",
]

_REMINDER_TERMS = (
    "recordatorio",
    "reminder",
    "seguimiento",
    "follow up",
    "follow-up",
    "segunda solicitud",
    "second request",
    "urgente",
    "urgent",
)

_CRITICAL_TERMS = (
    "legal",
    "demanda",
    "lawsuit",
    "fraude",
    "fraud",
    "suspensión",
    "suspension",
    "vencido",
    "overdue",
    "último aviso",
    "final notice",
)

_REQUEST_TERMS = (
    "favor de",
    "por favor",
    "please",
    "se solicita",
    "necesitamos",
    "need",
    "required",
    "requerimos",
    "quedo atento",
    "confirmar",
    "confirm",
    "enviar",
    "send",
)


# --- Agrupación por evento (catalogo-maestro.yaml · agrupacion) -------------
import re as _re
from datetime import timedelta as _td

_SECURITY_RE = _re.compile(
    r"(alerta de seguridad|security alert|nuevo inicio de sesi[oó]n|new sign-?in|"
    r"nuevo dispositivo|new device|dispositivo no reconocido|unrecognized device|actividad (inusual|sospechosa)|unusual activity|"
    r"suspicious (activity|sign)|alerte de s[eé]curit[eé]|avviso di sicurezza|alerta de seguran[cç]a|"
    r"contrase[nñ]a (se ha )?(cambiado|actualizado)|password (changed|was changed|reset))",
    _re.I,
)
_CODE_RE = _re.compile(
    r"(c[oó]digo de (verificaci[oó]n|seguridad|acceso)|verification code|security code|"
    r"one[- ]time (pass(word|code)|code)|\botp\b|es tu c[oó]digo|is your .{0,30}code|"
    r"code de v[eé]rification|codice di verifica|c[oó]digo de verifica[cç][aã]o)",
    _re.I,
)
_CODE_DIGITS = _re.compile(r"(?<![\d-])\d{4,8}(?![\d-])")
_GENERIC_LABELS = {"mail", "email", "accounts", "account", "noreply", "no-reply", "info",
                   "notifications", "notification", "alerts", "news", "em", "e", "m", "mg", "www"}
_SECOND_LEVEL = {"com", "co", "net", "org", "gob", "gov", "edu", "ac"}
EVENT_WINDOW_DAYS = {
    "security_alert": 7,
    "security_access": 180,
    "security_token": 180,
    "security_disclosure": 30,
    "ops_alert": 14,
    "trial_alert": 90,
    "verification_code": 1,
    "payment_failed": 14,
}

_GOOGLE_ACCESS_GRANT_ES_RE = _re.compile(
    r"permitiste\s+que\s+([^.\n]{1,60}?)\s+acceda\s+a\b", _re.I
)
_GOOGLE_ACCESS_GRANT_EN_RE = _re.compile(
    r"you\s+(?:granted|allowed)\s+([^.\n]{1,60}?)\s+access\s+to\b", _re.I
)
_SECURITY_TARGET_EMAIL_RE = _re.compile(
    r"(?:para|for)\s+([a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,})", _re.I
)
_GITHUB_TOKEN_OAUTH_RE = _re.compile(
    r"\b(?:(?:fine-grained\s+)?personal\s+access\s+token|third-?party\s+(?:oauth|github)\s+application)\b"
    r"[^\n]{0,80}\b(?:added\s+to|authorized\s+(?:for|on|to\s+access)|created\s+(?:for|on))\s+your\s+account\b",
    _re.I,
)
_SECURITY_DISCLOSURE_RE = _re.compile(
    r"\b(?:security\s+disclosure|rotate\s+(?:your\s+)?credentials?|security\s+incident\s+affecting\s+your|"
    r"security\s+update\b[^\n]{0,60}\bmay\s+be\s+at\s+risk)\b",
    _re.I,
)
_OPS_ALERT_RE = _re.compile(
    r"\b(?:(?:respaldo|backup)\b[^\n]{0,40}\b(?:fall[oó]|failed|alerta|error)|"
    r"alerta\s+de\s+respaldos?|(?:ca[ií]do|is\s+down|se\s+cay[oó])\b\s*:?|pide\s+hablar\s+con\s+una\s+persona)\b",
    _re.I,
)


def _slug(value: str, limit: int = 36) -> str:
    cleaned = _re.sub(r"[^a-z0-9]+", "-", (value or "").strip().lower()).strip("-")
    return cleaned[:limit] or "general"


def brand_of_email(email: str | None) -> str:
    """accounts.google.com / noreply@google.com -> google; e.bbva.mx -> bbva."""
    domain = str(email or "").split("@")[-1].strip().lower().strip(">")
    labels = [part for part in domain.split(".") if part]
    if len(labels) > 1:
        labels.pop()
    if len(labels) > 1 and labels[-1] in _SECOND_LEVEL:
        labels.pop()
    while labels and labels[-1] in _GENERIC_LABELS:
        labels.pop()
    return labels[-1] if labels else ""


# D5 (diagnóstico 30-nov-2026): la CLAVE DE EVENTO ya no usa la marca visual
# (brand_of_email descarta el TLD y x.com / x.ai daban la misma "x"). Usa el
# dominio registrable completo (etiqueta + sufijo, con sufijos de dos niveles
# como com.mx o co.uk). brand_of_email se conserva solo como marca visual.
# Equivalencias EXPLÍCITAS y documentadas (mismo proveedor, dominios de envío):
EVENT_DOMAIN_ALIASES = {
    "facebookmail.com": "facebook.com",  # Meta envía las alertas de Facebook desde facebookmail.com
    "twitter.com": "x.com",              # X Corp. (antes Twitter) usa ambos dominios
}


def registrable_domain(email: str | None) -> str:
    """accounts.google.com -> google.com; e.bbva.com.mx -> bbva.com.mx; mail.x.ai -> x.ai."""
    domain = str(email or "").split("@")[-1].strip().lower().strip("<>").rstrip(".")
    labels = [part for part in domain.split(".") if part]
    if len(labels) < 2:
        return ""
    keep = 2
    if len(labels) >= 3 and labels[-2] in _SECOND_LEVEL:
        keep = 3
    return ".".join(labels[-keep:])


def event_domain(email: str | None) -> str:
    domain = registrable_domain(email)
    return EVENT_DOMAIN_ALIASES.get(domain, domain)


_APP_SUFFIX_RE = _re.compile(r"\s+(?:mail|app|bot|web|mobile|client|desktop)$", _re.I)


def _normalize_access_app_slug(raw_app: str | None) -> str:
    cleaned = _re.sub(r"[\"'\u201c\u201d\u2018\u2019]+", "", str(raw_app or "")).strip()
    stripped = _APP_SUFFIX_RE.sub("", cleaned).strip()
    return _slug(stripped or cleaned or "app")


def event_topic(text: str, *, sender: str | None = None) -> str | None:
    raw = text or ""
    if _CODE_RE.search(raw):
        return "verification_code"
    if _GOOGLE_ACCESS_GRANT_ES_RE.search(raw) or _GOOGLE_ACCESS_GRANT_EN_RE.search(raw):
        return "security_access"
    if _GITHUB_TOKEN_OAUTH_RE.search(raw):
        return "security_token"
    if _SECURITY_DISCLOSURE_RE.search(raw):
        return "security_disclosure"
    if _SECURITY_RE.search(raw):
        return "security_alert"
    # P4: reintentos del mismo cobro fallido se agrupan en un solo caso.
    from app.services.payment_signals import payment_failed, service_pause_or_trial_alert

    if payment_failed(raw, sender=sender):
        return "payment_failed"
    if service_pause_or_trial_alert(raw, sender=sender):
        return "trial_alert"
    first_line = raw.split("\n", 1)[0]
    if _OPS_ALERT_RE.search(first_line) and not _re.search(r"\[[\w.-]+/[\w.-]+\]", first_line):
        return "ops_alert"
    return None


def event_key_for(
    sender_email: str | None,
    text: str,
    *,
    recipient_emails: list[str] | None = None,
) -> tuple[str, int] | None:
    """Clave de evento por usuario: dominio registrable + tema (D5). Ventana en días."""
    raw = text or ""
    topic = event_topic(raw, sender=sender_email)
    domain = event_domain(sender_email)
    if not topic or not domain:
        return None
    if topic == "payment_failed":
        # P4: el dominio solo no basta (stripe.com cobra a nombre de muchos
        # comercios); se agrega la firma del asunto (primera línea del texto).
        from app.services.payment_signals import payment_failed_signature

        signature = payment_failed_signature(raw.split("\n", 1)[0])
        return f"{domain}:{topic}:{signature}", EVENT_WINDOW_DAYS[topic]
    if topic == "security_access":
        # Paquete G + G2: agrupa alertas de acceso OAuth por cuenta + app normalizada.
        m_app = _GOOGLE_ACCESS_GRANT_ES_RE.search(raw) or _GOOGLE_ACCESS_GRANT_EN_RE.search(raw)
        app_slug = _normalize_access_app_slug(m_app.group(1) if m_app else "app")
        m_acct = _SECURITY_TARGET_EMAIL_RE.search(raw[:500])
        acct_raw = m_acct.group(1) if m_acct else ""
        if not acct_raw and recipient_emails:
            for rec in recipient_emails:
                cleaned_rec = str(rec or "").strip().lower()
                if "@" in cleaned_rec:
                    acct_raw = cleaned_rec
                    break
        acct_slug = _slug(acct_raw or "primary", limit=40)
        return f"{domain}:security_access:{acct_slug}:{app_slug}", EVENT_WINDOW_DAYS[topic]
    if topic == "security_token":
        return f"{domain}:security_token", EVENT_WINDOW_DAYS[topic]
    if topic == "security_disclosure":
        return f"{domain}:security_disclosure", EVENT_WINDOW_DAYS[topic]
    if topic == "trial_alert":
        return f"{domain}:trial_alert", EVENT_WINDOW_DAYS[topic]
    if topic == "ops_alert":
        sig = _slug(raw.split("\n", 1)[0], limit=48)
        return f"{domain}:ops_alert:{sig}", EVENT_WINDOW_DAYS[topic]
    return f"{domain}:{topic}", EVENT_WINDOW_DAYS[topic]


def legacy_event_key_for(sender_email: str | None, text: str) -> str | None:
    """Clave anterior a D5 (marca + tema). Solo para encontrar casos ya abiertos
    con ese formato; el candidato se acepta si su solicitante es del MISMO
    dominio de evento (así x.ai no se une a un caso legado de x.com)."""
    topic = event_topic(text, sender=sender_email)
    brand = brand_of_email(sender_email)
    if not topic or not brand or topic in {
        "payment_failed",
        "security_access",
        "security_token",
        "security_disclosure",
        "trial_alert",
        "ops_alert",
    }:
        # payment_failed es nuevo (P4): no hay casos con el formato anterior.
        return None
    return f"{brand}:{topic}"


def parse_timestamp(value: Any) -> datetime | None:
    """D3: fecha normalizada en UTC con zona; None si falta o no es válida.

    Una fecha sin zona se interpreta como UTC (así la guarda el importador).
    """
    if isinstance(value, datetime):
        moment = value
    elif isinstance(value, str) and value.strip():
        text = value.strip()
        if text.endswith(("Z", "z")):
            text = text[:-1] + "+00:00"
        try:
            moment = datetime.fromisoformat(text)
        except ValueError:
            return None
    else:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def mask_codes(text: str | None) -> str | None:
    """Nunca mostrar códigos de verificación (decisión 2)."""
    if text is None:
        return None
    return _CODE_DIGITS.sub("••••••", text)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _to_iso(value: datetime | str | None) -> str:
    if isinstance(value, str) and value:
        return value

    if isinstance(value, datetime):
        current = value
    else:
        current = _utc_now()

    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)

    return current.astimezone(timezone.utc).isoformat()


def _rows(response: Any) -> list[dict[str, Any]]:
    data = getattr(response, "data", None)

    if isinstance(data, list):
        return [
            item
            for item in data
            if isinstance(item, dict)
        ]

    if isinstance(data, dict):
        return [data]

    return []


def _first_row(response: Any) -> dict[str, Any] | None:
    rows = _rows(response)
    return rows[0] if rows else None


def _brain_v1_on() -> bool:
    from app.services.brain_v1 import brain_v1_enabled

    return brain_v1_enabled()


def normalize_subject(subject: str | None) -> str:
    value = (subject or "").strip().lower()

    prefix_pattern = re.compile(
        r"^(?:(?:re|fw|fwd|rv|enc|aw|wg)\s*:\s*|\[(?:e|ext|external|externo)\]\s*)+",
        flags=re.IGNORECASE,
    )

    previous = None

    while value != previous:
        previous = value
        value = prefix_pattern.sub("", value).strip()

    if _brain_v1_on():
        # C4: "Recordatorio: Factura X" y "Factura X" son el mismo asunto.
        notice_prefix = re.compile(
            r"^(?:(?:re|fw|fwd|rv|enc|aw|wg|recordatorio|reminder|aviso|[uú]ltimo aviso|"
            r"segundo aviso|final notice|friendly reminder)\s*:\s*)+",
            flags=re.IGNORECASE,
        )
        previous = None
        while value != previous:
            previous = value
            value = notice_prefix.sub("", value).strip()

    value = re.sub(r"\[[^\]]{1,30}\]", " ", value)
    value = re.sub(r"\s+", " ", value)
    value = re.sub(r"[^\wáéíóúüñ@#\-/ ]+", " ", value)
    value = re.sub(r"\s+", " ", value).strip()

    return value[:500]


def _message_direction(message: dict[str, Any]) -> str:
    return direction_from_labels(message.get("labels"), message.get("direction"))


def _sender_parts(sender: str | None) -> tuple[str | None, str | None]:
    """(nombre, dirección) del remitente; la dirección nunca sale del nombre (H01)."""
    identity = parse_sender(sender)

    return (
        identity.display_name or None,
        identity.email_lower or None,
    )


def _recipient_emails(message: dict[str, Any]) -> list[str]:
    result: list[str] = []

    for field in ("recipients", "cc", "bcc"):
        for item in message.get(field) or []:
            if not isinstance(item, dict):
                continue

            email = str(item.get("email") or "").strip().lower()

            if email:
                result.append(email)

    return list(dict.fromkeys(result))


def _classify_case_type(text: str) -> str:
    normalized = text.lower()

    categories = {
        "invoice": (
            "factura",
            "invoice",
            "cfdi",
            "billing",
        ),
        "payment": (
            "pago",
            "payment",
            "transferencia",
            "deposit",
            "cobro",
        ),
        "quotation": (
            "cotización",
            "cotizacion",
            "quotation",
            "quote",
            "estimate",
        ),
        "meeting": (
            "reunión",
            "reunion",
            "meeting",
            "calendar",
            "cita",
        ),
        "document": (
            "documento",
            "document",
            "archivo",
            "file",
            "contrato",
            "contract",
        ),
        "support": (
            "error",
            "falla",
            "incident",
            "incidencia",
            "support",
            "soporte",
        ),
    }

    for case_type, terms in categories.items():
        if any(term in normalized for term in terms):
            return case_type

    return "general"


def _requested_action(text: str) -> str | None:
    normalized = " ".join(text.split())

    for term in _REQUEST_TERMS:
        position = normalized.lower().find(term)

        if position >= 0:
            return normalized[position:position + 350]

    return None


def _risk_and_priority(
    *,
    text: str,
    is_unread: bool,
    reminder_count: int,
) -> tuple[int, str, int]:
    normalized = text.lower()
    risk = 20
    event_level = 1

    if is_unread:
        risk += 8

    if any(term in normalized for term in _REQUEST_TERMS):
        risk += 12

    if any(term in normalized for term in _REMINDER_TERMS):
        risk += 18
        event_level = 2

    if any(term in normalized for term in _CRITICAL_TERMS):
        risk += 35
        event_level = 4

    risk += min(reminder_count * 12, 30)
    risk = min(risk, 100)

    if risk >= 80:
        priority = "critical"
    elif risk >= 55:
        priority = "high"
    elif risk <= 20:
        priority = "low"
    else:
        priority = "normal"

    return risk, priority, event_level


def _active_context() -> tuple[OAuthStorage, dict[str, Any]]:
    _, account = require_google_account()
    return OAuthStorage(), account


LINK_MECHANISM_KEY = "_link_mechanism"


def _tag(found: dict[str, Any] | None, mechanism: str) -> dict[str, Any] | None:
    """L3: registra con qué mecanismo se encontró el caso (no se persiste en la fila)."""
    if found is not None:
        found = dict(found)
        found[LINK_MECHANISM_KEY] = mechanism
    return found


def _event_recipients_compatible(
    case: dict[str, Any], account_id: str, recipient_emails: list[str] | None
) -> bool:
    """L2/L5: identidad del evento por destinatario (la cuenta afectada).

    - Mismo buzón: se vincula salvo que ambos destinatarios se conozcan y no
      coincidan (dos cuentas distintas del mismo proveedor).
    - Otro buzón del workspace: solo si ambos se conocen y coinciden; sin ese
      dato no hay contexto suficiente y no se vincula (se crea o revisa aparte).
    """
    raw_metadata = case.get("metadata")
    metadata: dict[str, Any] = raw_metadata if isinstance(raw_metadata, dict) else {}
    case_recipients = {
        str(item).strip().lower() for item in (metadata.get("event_recipients") or []) if str(item or "").strip()
    }
    message_recipients = {str(item).strip().lower() for item in (recipient_emails or []) if str(item or "").strip()}
    both_known = bool(case_recipients and message_recipients)
    if str(case.get("account_id") or "") == str(account_id or ""):
        return not both_known or bool(case_recipients & message_recipients)
    return both_known and bool(case_recipients & message_recipients)


def _find_case_by_event_key(
    *,
    client: Any,
    account_id: str,
    scope_column: str,
    scope_value: Any,
    event_key: str,
    legacy_event_key: str | None,
    sender_email: str | None,
    received_at: str | None,
    window_days: int,
    recipient_emails: list[str] | None,
) -> dict[str, Any] | None:
    """L6: ventana SIMÉTRICA sobre el intervalo de actividad del caso.

    El mensaje se agrupa si cae a ≤ window_days del intervalo
    [opened_at, last_activity_at] (límites inclusivos). Sin fecha válida del
    mensaje NO se agrupa por evento (falla cerrado; antes se omitía la ventana).
    """
    anchor = parse_timestamp(received_at)
    if anchor is None:
        return None
    window = _td(days=window_days)
    lower = (anchor - window).isoformat()
    upper = (anchor + window).isoformat()
    keys = [event_key] + ([legacy_event_key] if legacy_event_key and legacy_event_key != event_key else [])
    message_domain = event_domain(sender_email)
    for key in keys:
        candidates = _rows(
            client.table("intelligent_cases")
            .select("*")
            .eq(scope_column, scope_value)
            .eq("metadata->>event_key", key)
            .in_("status", _OPEN_STATUSES)
            .gte("last_activity_at", lower)
            .lte("opened_at", upper)
            .order("last_activity_at", desc=True)
            .order("id", desc=False)
            .limit(20)
            .execute()
        )
        for candidate in _sort_case_candidates(candidates):
            if str(candidate.get(scope_column) or "") != str(scope_value or ""):
                continue
            last = parse_timestamp(candidate.get("last_activity_at"))
            opened = parse_timestamp(candidate.get("opened_at")) or last
            if last is None or opened is None or not (opened - window <= anchor <= last + window):
                continue
            if key != event_key:
                # Clave legada (marca sin TLD): solo si el solicitante es del mismo dominio.
                if not message_domain or event_domain(candidate.get("requester_email")) != message_domain:
                    continue
            if not _event_recipients_compatible(candidate, account_id, recipient_emails):
                continue
            return candidate
    return None


def _outbound_matches_case_recipient(
    case: dict[str, Any],
    recipient_emails: list[str] | None,
    normalized_subject: str,
) -> bool:
    """Paquete G2: vincula seguimientos enviados por el dueño al caso abierto del destinatario."""
    if not normalized_subject or len(normalized_subject.strip()) < 4:
        return False
    requester = str(case.get("requester_email") or "").strip().lower()
    if not requester or not recipient_emails:
        return False
    recs = [str(r or "").strip().lower() for r in recipient_emails if str(r or "").strip()]
    if requester in recs:
        return True
    if len(normalized_subject.strip()) >= 8:
        req_domain = event_domain(requester)
        if req_domain and any(event_domain(r) == req_domain for r in recs):
            return True
    return False


def _find_case_for_message(
    *,
    client: Any,
    account_id: str,
    thread_id: str | None,
    normalized_subject: str,
    workspace_id: str | None = None,
    event_key: str | None = None,
    received_at: str | None = None,
    window_days: int = 7,
    reply_ids: list[str] | None = None,
    sender_email: str | None = None,
    evidence_text: str | None = None,
    recipient_emails: list[str] | None = None,
    legacy_event_key: str | None = None,
    own_reply_parent: str | None = None,
    is_outbound: bool = False,
) -> dict[str, Any] | None:
    """Busca el caso abierto del mismo evento.

    Jerarquía de correlación (FASE 4.2, contrato documentado):
    1. Mismo hilo del MISMO buzón (thread_id).                → "thread"
    2. In-Reply-To/References a un mensaje del MISMO buzón
       vinculado a un caso del workspace.                     → "reply_headers"
    3. Clave de evento (dominio registrable + tema) dentro de la ventana
       simétrica y con destinatario compatible (workspace).   → "event_key"
    4. Asunto normalizado SOLO con evidencia corroborante (mismo remitente que
       el solicitante y un identificador común) (workspace).  → "subject_corroborated"
    5. Sin evidencia suficiente: None (revisión, no vinculación).
    El asunto por sí solo nunca basta. El caso devuelto lleva el mecanismo en
    "_link_mechanism" (solo en memoria).
    """
    if thread_id:
        response = (
            client.table("intelligent_cases")
            .select("*")
            .eq("account_id", account_id)
            .eq("primary_thread_id", thread_id)
            .in_("status", _OPEN_STATUSES)
            .order("last_activity_at", desc=True)
            .order("id", desc=False)
            .limit(1)
            .execute()
        )
        matches = [
            row
            for row in _rows(response)
            if str(row.get("account_id") or "") == str(account_id)
        ]
        found = _sort_case_candidates(matches)[0] if matches else None
        if found:
            return _tag(found, "thread")

    if reply_ids:
        found = _find_case_by_reply_ids(
            client=client,
            account_id=account_id,
            reply_ids=reply_ids,
            workspace_id=workspace_id,
        )
        # P3 · C05/H19: un ENVIADO del usuario puede responder a un mensaje de otro
        # buzón del mismo workspace. Solo se confía en su In-Reply-To (padre
        # directo), nunca en la cadena References copiada del mensaje entrante,
        # que un tercero puede haber falsificado (revisión Bugbot #229).
        if not found and own_reply_parent and str(own_reply_parent).strip():
            found = _find_case_by_reply_ids(
                client=client,
                account_id=account_id,
                reply_ids=[str(own_reply_parent)],
                workspace_id=workspace_id,
                cross_account=True,
            )
        if found:
            return _tag(found, "reply_headers")

    scope_column, scope_value = (
        ("workspace_id", workspace_id) if workspace_id else ("account_id", account_id)
    )

    if event_key:
        found = _find_case_by_event_key(
            client=client,
            account_id=account_id,
            scope_column=scope_column,
            scope_value=scope_value,
            event_key=event_key,
            legacy_event_key=legacy_event_key,
            sender_email=sender_email,
            received_at=received_at,
            window_days=window_days,
            recipient_emails=recipient_emails,
        )
        if found:
            return _tag(found, "event_key")

    if normalized_subject and ((sender_email and evidence_text) or (is_outbound and recipient_emails)):
        candidates = _rows(
            client.table("intelligent_cases")
            .select("*")
            .eq(scope_column, scope_value)
            .eq("normalized_subject", normalized_subject)
            .in_("status", _OPEN_STATUSES)
            .order("last_activity_at", desc=True)
            .order("id", desc=False)
            .limit(20)
            .execute()
        )
        for candidate in _sort_case_candidates(candidates):
            if str(candidate.get(scope_column) or "") != str(scope_value or ""):
                continue
            if is_outbound and _outbound_matches_case_recipient(candidate, recipient_emails, normalized_subject):
                return _tag(candidate, "subject_corroborated")
            if sender_email and evidence_text and _has_corroborating_evidence(candidate, sender_email, evidence_text):
                return _tag(candidate, "subject_corroborated")

    # 17. M3: agrupar el mismo asunto real aunque cambie el título del correo
    # (ej. Banco Azteca: "Cargo rechazado" -> "Comprobante de pago exitoso").
    if m3_matter_grouping_enabled() and sender_email and evidence_text:
        matter_candidates = _rows(
            client.table("intelligent_cases")
            .select("*")
            .eq(scope_column, scope_value)
            .in_("status", _OPEN_STATUSES)
            .order("last_activity_at", desc=True)
            .order("id", desc=False)
            .limit(40)
            .execute()
        )
        msg_dt = parse_timestamp(received_at)
        for candidate in _sort_case_candidates(matter_candidates):
            if str(candidate.get(scope_column) or "") != str(scope_value or ""):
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


def _has_deactivated_case_for_thread(
    *,
    client: Any,
    account_id: str,
    workspace_id: str | None,
    thread_id: str | None,
) -> bool:
    """9.12 (Paquete E): un caso desactivado manualmente no debe volver a abrirse solo."""
    if not thread_id:
        return False
    scope_column, scope_value = (
        ("workspace_id", workspace_id) if workspace_id else ("account_id", account_id)
    )
    rows = _rows(
        client.table("intelligent_cases")
        .select("id,status,metadata,primary_thread_id")
        .eq(scope_column, scope_value)
        .eq("primary_thread_id", str(thread_id))
        .eq("status", "archived")
        .limit(5)
        .execute()
    )
    return any(
        isinstance(row.get("metadata"), dict) and row["metadata"].get("deactivated") is True
        for row in rows
    )


def _find_resolved_case_for_reopen(
    *,
    client: Any,
    account_id: str,
    workspace_id: str | None,
    thread_id: str | None,
    sender_email: str | None,
    evidence_text: str,
    received_at: str | None,
) -> dict[str, Any] | None:
    """M3: busca un caso cerrado recientemente del mismo asunto para reabrirlo ante un cobro rechazado."""
    if not m3_matter_grouping_enabled():
        return None
    scope_column, scope_value = (
        ("workspace_id", workspace_id) if workspace_id else ("account_id", account_id)
    )
    candidates = _rows(
        client.table("intelligent_cases")
        .select("*")
        .eq(scope_column, scope_value)
        .eq("status", "resolved")
        .order("last_activity_at", desc=True)
        .order("id", desc=False)
        .limit(30)
        .execute()
    )
    msg_dt = parse_timestamp(received_at)
    for candidate in _sort_case_candidates(candidates):
        if str(candidate.get(scope_column) or "") != str(scope_value or ""):
            continue
        if isinstance(candidate.get("metadata"), dict) and candidate["metadata"].get("deactivated") is True:
            continue
        if thread_id and str(candidate.get("primary_thread_id") or "") == str(thread_id):
            return _tag(candidate, "thread_reopen")
        if matter_corroborates_case(
            candidate,
            sender_email=sender_email,
            evidence_text=evidence_text,
            received_at=msg_dt,
            case_activity_at=parse_timestamp(
                candidate.get("last_activity_at") or candidate.get("opened_at")
            ),
        ):
            return _tag(candidate, "matter_reopen")
    return None


_IDENTIFIER_RE = re.compile(r"\b(?:[a-z]{1,6}[-#]?)?\d{5,}\b", re.IGNORECASE)
_AMOUNT_RE = re.compile(r"\$\s?(\d[\d,]*\.\d{2})")


def _identifiers(text: str | None) -> set[str]:
    value = str(text or "").lower()
    ids = {m.group(0).replace("#", "").replace("-", "") for m in _IDENTIFIER_RE.finditer(value)}
    ids |= {
        "$" + m.group(1).replace(",", "")
        for m in _AMOUNT_RE.finditer(value)
        if m.group(1).replace(",", "") not in {"0.00"}
    }
    return ids


def _has_corroborating_evidence(
    case: dict[str, Any], sender_email: str, evidence_text: str
) -> bool:
    """Evidencia mínima para asociar por asunto sin hilo (P0.2)."""
    requester = str(case.get("requester_email") or "").strip().lower()
    if not requester or requester != str(sender_email or "").strip().lower():
        return False
    case_ids = _identifiers(f"{case.get('title') or ''}\n{case.get('summary') or ''}")
    return bool(case_ids & _identifiers(evidence_text))


def reply_id_variants(reply_ids: list[str]) -> list[str]:
    """Variantes con y sin <> de cada Message-ID referenciado."""
    wanted = [str(item).strip() for item in reply_ids if str(item or "").strip()]
    return sorted({v for item in wanted for v in (item, item.strip("<>"), f"<{item.strip('<>')}>")})


def _workspace_account_ids(client: Any, workspace_id: str | None, account_id: str) -> set[str]:
    """Cuentas del workspace (P3 · C05). Falla cerrado: ante error, solo la actual."""
    accounts = {str(account_id)}
    if not workspace_id:
        return accounts
    try:
        rows = _rows(
            client.table("communication_accounts")
            .select("id,workspace_id")
            .eq("workspace_id", workspace_id)
            .execute()
        )
    except Exception:
        return accounts
    for row in rows:
        if row.get("id") and str(row.get("workspace_id") or "") == str(workspace_id):
            accounts.add(str(row["id"]))
    return accounts


def _find_case_by_reply_ids(
    *,
    client: Any,
    account_id: str,
    reply_ids: list[str],
    workspace_id: str | None = None,
    cross_account: bool = False,
) -> dict[str, Any] | None:
    """Caso abierto referenciado por In-Reply-To/References.

    Aislamiento (P0, issue #195): mismo criterio que _find_case_for_message.
    Con workspace_id solo casos de ese workspace; sin él, solo de la cuenta.
    Además se comprueba el alcance de la fila devuelta (defensa en profundidad):
    no se confía en que case_messages apunte a un caso del mismo alcance.
    """
    scope_column, scope_value = (
        ("workspace_id", workspace_id) if workspace_id else ("account_id", account_id)
    )
    wanted = [str(item).strip() for item in reply_ids if str(item or "").strip()]
    if not wanted:
        return None
    variants = reply_id_variants(wanted)
    # P3 · C05/H19: con cross_account=True (solo el In-Reply-To de un ENVIADO del
    # usuario) el padre puede estar en OTRO buzón del mismo workspace. Solo enviados:
    # las cabeceras de un tercero siguen limitadas al mismo buzón (L2), porque un
    # remitente externo puede falsificar In-Reply-To. Las cuentas se leen del
    # workspace y se recomprueban por fila; ante error, solo la cuenta actual.
    scope_accounts = (
        _workspace_account_ids(client, workspace_id, account_id)
        if cross_account and workspace_id
        else {str(account_id)}
    )
    parents = _rows(
        client.table("communication_messages")
        .select("id,account_id")
        .in_("account_id", sorted(scope_accounts))
        .in_("internet_message_id", variants)
        .execute()
    )
    parent_ids = [
        str(row["id"])
        for row in parents
        if row.get("id") and str(row.get("account_id") or "") in scope_accounts
    ]
    if not parent_ids:
        return None
    links = _rows(
        client.table("case_messages")
        .select("case_id")
        .in_("message_id", parent_ids)
        .execute()
    )
    case_ids = list(dict.fromkeys(str(row["case_id"]) for row in links if row.get("case_id")))
    if not case_ids:
        return None
    reply_matches = [
        row
        for row in _rows(
            client.table("intelligent_cases")
            .select("*")
            .eq(scope_column, scope_value)
            .in_("id", case_ids)
            .in_("status", _OPEN_STATUSES)
            .order("last_activity_at", desc=True)
            .order("id", desc=False)
            .limit(1)
            .execute()
        )
        if str(row.get(scope_column) or "") == str(scope_value or "")
    ]
    found = _sort_case_candidates(reply_matches)[0] if reply_matches else None
    if not found or str(found.get(scope_column) or "") != str(scope_value or ""):
        return None
    if found.get("status") not in _OPEN_STATUSES:
        return None
    return found


def message_reply_ids(message: dict[str, Any]) -> list[str]:
    ids = extract_rfc_reply_ids(message)
    raw_irt = message.get("in_reply_to")
    if raw_irt and str(raw_irt).strip() not in ids:
        ids.append(str(raw_irt).strip())
    return ids


def _upsert_participant(
    *,
    client: Any,
    case_id: str,
    email: str,
    display_name: str | None,
    participant_role: str,
    seen_at: str,
) -> None:
    normalized_email = email.strip().lower()

    if not normalized_email:
        return

    response = (
        client.table("case_participants")
        .select("*")
        .eq("case_id", case_id)
        .eq("email", normalized_email)
        .limit(1)
        .execute()
    )

    existing = _first_row(response)

    if not existing:
        try:
            (
                client.table("case_participants")
                .insert(
                    {
                        "case_id": case_id,
                        "email": normalized_email,
                        "display_name": display_name,
                        "participant_role": participant_role,
                        "message_count": 1,
                        "first_seen_at": seen_at,
                        "last_seen_at": seen_at,
                    }
                )
                .execute()
            )
            return
        except Exception as err:
            err_txt = str(err).lower()
            if "23505" not in err_txt and "duplicate key" not in err_txt:
                raise
            # Idempotente ante concurrencia: relee y actualiza.
            existing = _first_row(
                client.table("case_participants")
                .select("*")
                .eq("case_id", case_id)
                .eq("email", normalized_email)
                .limit(1)
                .execute()
            )
            if not existing:
                return

    (
        client.table("case_participants")
        .update(
            {
                "display_name": (
                    display_name
                    or existing.get("display_name")
                ),
                "participant_role": (
                    participant_role
                    if participant_role != "participant"
                    else existing.get("participant_role")
                ),
                "message_count": int(
                    existing.get("message_count") or 0
                ) + 1,
                "last_seen_at": seen_at,
            }
        )
        .eq("id", existing["id"])
        .execute()
    )


def _update_learning(
    *,
    client: Any,
    workspace_id: str,
    case_type: str,
    requester_email: str | None,
    recipient_emails: list[str],
) -> None:
    if requester_email and "@" in requester_email:
        domain = requester_email.split("@", 1)[1]

        register_pattern(
            client=client,
            workspace_id=workspace_id,
            pattern_type="requester_domain_case_type",
            pattern_key=f"{domain}:{case_type}",
            pattern_value={
                "requester_domain": domain,
                "case_type": case_type,
            },
        )

    for recipient in recipient_emails:
        register_pattern(
            client=client,
            workspace_id=workspace_id,
            pattern_type="case_routing",
            pattern_key=f"{case_type}:{recipient}",
            pattern_value={
                "case_type": case_type,
                "usual_recipient": recipient,
            },
        )

logger = logging.getLogger(__name__)


def _scope_guard(
    *,
    client: Any,
    workspace_id: str,
    account_id: str,
    message: dict[str, Any],
) -> tuple[bool, str | None]:
    """Envoltura fail-closed: cualquier error de consulta equivale a rechazo."""
    if not account_id or not workspace_id or not message.get("id"):
        logger.warning("process_message rechazado: contexto incompleto")
        return False, None
    try:
        return _scope_guard_checks(
            client=client,
            workspace_id=str(workspace_id),
            account_id=str(account_id),
            message=message,
        )
    except Exception as error:  # noqa: BLE001 - fail closed
        logger.warning(
            "process_message rechazado: error al verificar alcance (%s)",
            type(error).__name__,
        )
        return False, None


def _scope_guard_checks(
    *,
    client: Any,
    workspace_id: str,
    account_id: str,
    message: dict[str, Any],
) -> tuple[bool, str | None]:
    """P0 #195: defensa en profundidad antes de crear o vincular casos.

    Devuelve (permitido, case_id_existente). Rechaza si el mensaje no es de la
    cuenta indicada o la cuenta no pertenece al workspace indicado. Si el
    mensaje ya tiene vínculo en case_messages devuelve ese case_id para salir
    antes de crear ningún caso.
    """
    message_id = str(message["id"])
    # Nunca se acepta el valor en memoria como prueba: se lee la fila persistida.
    row = _first_row(
        client.table("communication_messages")
        .select("id,account_id").eq("id", message_id).limit(1).execute()
    )
    msg_account = row.get("account_id") if row else None
    if str(msg_account or "") != str(account_id):
        logger.warning(
            "process_message rechazado: el mensaje %s no pertenece a la cuenta indicada",
            message_id,
        )
        return False, None
    account = _first_row(
        client.table("communication_accounts")
        .select("id,workspace_id").eq("id", str(account_id)).limit(1).execute()
    )
    if not account or str(account.get("workspace_id") or "") != str(workspace_id):
        logger.warning(
            "process_message rechazado: la cuenta del mensaje %s no pertenece al workspace indicado",
            message_id,
        )
        return False, None
    link = _first_row(
        client.table("case_messages")
        .select("case_id").eq("message_id", message_id).limit(1).execute()
    )
    if link:
        linked = _first_row(
            client.table("intelligent_cases")
            .select("id,workspace_id").eq("id", str(link["case_id"])).limit(1).execute()
        )
        if not linked or str(linked.get("workspace_id") or "") != str(workspace_id):
            logger.warning(
                "process_message rechazado: el mensaje %s ya está vinculado a un caso fuera del workspace autorizado",
                message_id,
            )
            return False, None
        return True, str(link["case_id"])
    return True, None


def monotonic_activity(existing: Any, candidate: Any, *, counts: bool = True) -> str | None:
    """D3: nuevo last_activity_at (ISO UTC) solo si AVANZA; None si no hay que escribir.

    Contrato de actividad: cuentan los recibidos, respuestas humanas, enviados,
    informativos y avisos vinculados; NO cuentan los acuses automáticos
    (counts=False). Fecha del mensaje faltante o inválida: no se escribe.
    """
    if not counts:
        return None
    moment = parse_timestamp(candidate)
    if moment is None:
        return None
    current = parse_timestamp(existing)
    if current is not None and moment <= current:
        return None
    return moment.isoformat()


def correlation_headers_present(message: dict[str, Any]) -> dict[str, bool]:
    """L3: registra explícitamente qué datos de correlación tenía el mensaje.

    La ausencia de In-Reply-To/References NO prueba que no haya relación; solo
    que no hay evidencia verificable para vincular por encabezados.
    """
    refs = message.get("references_header")
    return {
        "internet_message_id": bool(message.get("internet_message_id")),
        "in_reply_to": bool(message.get("in_reply_to")),
        "references": bool(refs.split() if isinstance(refs, str) else refs),
        "thread_id": bool(message.get("thread_id")),
    }


def _event_recipient_list(message: dict[str, Any]) -> list[str]:
    """Destinatarios To/Cc (sin Bcc) que identifican la cuenta afectada; máx. 10."""
    result: list[str] = []
    for field in ("recipients", "cc"):
        for item in message.get(field) or []:
            email = str(item.get("email") if isinstance(item, dict) else item or "").strip().lower()
            if email and "@" in email and email not in result:
                result.append(email)
    return result[:10]


def process_message(
    *,
    client: Any,
    workspace_id: str,
    account_id: str,
    message: dict[str, Any],
    triage_category: str | None = None,
    escalate: bool = True,
) -> tuple[str, str]:
    thread_id = str(message.get("thread_id")) if message.get("thread_id") else None
    with thread_case_lock(account_id, thread_id):
        return _process_message_unlocked(
            client=client,
            workspace_id=workspace_id,
            account_id=account_id,
            message=message,
            triage_category=triage_category,
            escalate=escalate,
        )


def _process_message_unlocked(
    *,
    client: Any,
    workspace_id: str,
    account_id: str,
    message: dict[str, Any],
    triage_category: str | None = None,
    escalate: bool = True,
) -> tuple[str, str]:
    message_id = str(message["id"])
    allowed, linked_case_id = _scope_guard(
        client=client,
        workspace_id=workspace_id,
        account_id=account_id,
        message=message,
    )
    if not allowed:
        return "", "rejected"
    if linked_case_id:
        # Ya vinculado: no se crea un caso huérfano ni un segundo vínculo.
        # CONC-01: si un proceso murió tras vincular y antes de marcar el
        # mensaje, se completa la marca aquí para que no quede atascado.
        (
            client.table("communication_messages")
            .update({"case_processed": True, "processed_at": _to_iso(None)})
            .eq("id", message_id)
            .eq("case_processed", False)
            .execute()
        )
        return linked_case_id, "already_linked"
    received_at = _to_iso(message.get("received_at"))
    subject = strip_css_noise(str(message.get("subject") or "")) or "(Sin asunto)"
    body = str(message.get("body_text") or message.get("snippet") or "")
    if "{" in body:
        body = strip_css_noise(body)
    normalized_subject = normalize_subject(subject)
    direction = _message_direction(message)
    sender_name, sender_email = _sender_parts(message.get("sender"))
    recipient_emails = _recipient_emails(message)
    text = f"{subject}\n{body}"
    case_type = _classify_case_type(text)
    is_reminder = any(
        term in text.lower()
        for term in _REMINDER_TERMS
    )

    event = event_key_for(sender_email, text, recipient_emails=_event_recipient_list(message))
    event_key = event[0] if event else None
    if event_key and ":payment_failed:" in event_key:
        case_type = "payment"  # P4: un cobro fallido es un caso de pago
    legacy_event_key = legacy_event_key_for(sender_email, text) if event_key else None
    is_code = bool(event_key and event_key.endswith(":verification_code"))
    if is_code:
        subject = mask_codes(subject) or subject
        body = mask_codes(body) or body
        text = f"{subject}\n{body}"
        normalized_subject = normalize_subject(subject)

    lookup_args = dict(
        client=client,
        account_id=account_id,
        thread_id=(
            str(message.get("thread_id"))
            if message.get("thread_id")
            else None
        ),
        normalized_subject=normalized_subject,
        workspace_id=workspace_id,
        event_key=event_key,
        received_at=received_at,
        window_days=event[1] if event else 7,
        reply_ids=message_reply_ids(message),
        sender_email=sender_email,
        evidence_text=text,
        recipient_emails=_event_recipient_list(message),
        legacy_event_key=legacy_event_key,
        own_reply_parent=message.get("in_reply_to") if direction == "outbound" else None,
        is_outbound=direction == "outbound",
    )
    cached_lookup = (
        getattr(client, "preloaded_case_lookup", None)
        if type(client).__name__ == "BufferedClient"
        else None
    )
    used_cached = False
    existing_case = None
    if callable(cached_lookup):
        used_cached, existing_case = cached_lookup(**lookup_args)
    if not used_cached:
        existing_case = _find_case_for_message(**lookup_args)
    link_mechanism = (existing_case or {}).get(LINK_MECHANISM_KEY)

    # CONC-01: un caso creado por un intento anterior que falló antes de
    # insertar su case_message se reutiliza en vez de crear otro.
    if existing_case is None:
        existing_case = _first_row(
            client.table("intelligent_cases")
            .select("*")
            .eq("workspace_id", workspace_id)
            .eq("metadata->>source_message_id", message_id)
            .limit(1)
            .execute()
        )
        orphan = existing_case is not None
    else:
        orphan = False

    # 25. 9.12: si el usuario desactivo manualmente el caso de este hilo,
    # no se abre ni se reactiva automaticamente hasta que el usuario lo reactive.
    if existing_case is None and _has_deactivated_case_for_thread(
        client=client,
        account_id=account_id,
        workspace_id=workspace_id,
        thread_id=str(message.get("thread_id")) if message.get("thread_id") else None,
    ):
        (
            client.table("communication_messages")
            .update({"case_processed": True, "processed_at": _to_iso(None)})
            .eq("id", message_id)
            .eq("case_processed", False)
            .execute()
        )
        return None, "deactivated_case"

    # 17. M3: un rechazo/cobro fallido reabre un caso cerrado recientemente del mismo asunto
    reopened_case = False
    if existing_case is None and _paquete_d_payment_failed(text, sender=sender_email, subject=subject):
        from app.services.safe_case_classifier import receipt_kind as _scc_receipt_kind
        if not is_payment_closing_receipt(_scc_receipt_kind(text)):
            resolved_match = _find_resolved_case_for_reopen(
                client=client,
                account_id=account_id,
                workspace_id=workspace_id,
                thread_id=message.get("thread_id"),
                sender_email=sender_email,
                evidence_text=text,
                received_at=message.get("received_at"),
            )
            if resolved_match is not None:
                existing_case = resolved_match
                reopened_case = True

    created = existing_case is None or orphan
    # P4: un reintento del MISMO cobro fallido unido por clave de evento es
    # evidencia del caso abierto: no cuenta como recordatorio, no escala ni
    # genera otra notificación (81 rechazos no deben dar 81 avisos).
    repeat_charge = (
        not created
        and link_mechanism == "event_key"
        and bool(event_key)
        and ":payment_failed:" in str(event_key)
    )

    if existing_case is None:
        risk, priority, level = _risk_and_priority(
            text=text,
            is_unread=bool(message.get("is_unread")),
            reminder_count=1 if is_reminder else 0,
        )
        if is_code:
            # Código de verificación = "Cuando puedas"; nunca urgente.
            priority, level = "low", 1

        requester_email = (
            sender_email
            if direction == "inbound"
            else None
        )

        case: dict[str, Any] | None = None
        try:
            response = (
                client.table("intelligent_cases")
                .insert(
                    {
                        "workspace_id": workspace_id,
                        "account_id": account_id,
                        "primary_thread_id": message.get("thread_id"),
                    "title": subject,
                    "normalized_subject": normalized_subject,
                    "case_type": case_type,
                    "status": "new",
                    "priority": priority,
                    "risk_score": risk,
                    "confidence": 0.7000,
                    "summary": (
                        (
                            mask_codes(
                                (strip_css_noise(str(message.get("snippet") or "")) or body)[:500]
                            )
                            if is_code
                            else (strip_css_noise(str(message.get("snippet") or "")) or body)[:500]
                        )
                        or None
                    ),
                    "requested_action": _requested_action(text),
                    "requester_name": (
                        sender_name
                        if direction == "inbound"
                        else None
                    ),
                    "requester_email": requester_email,
                    "waiting_on": (
                        "internal"
                        if direction == "inbound"
                        else "external"
                    ),
                    "opened_at": received_at,
                    "last_activity_at": received_at,
                    "source_count": 1,
                    "reminder_count": 1 if is_reminder else 0,
                    "metadata": {
                        "created_by": "case_engine_v1",
                        "source_message_id": message_id,
                        "initial_message_direction": direction,
                        **({"event_key": event_key} if event_key else {}),
                        # L2/L5: cuenta afectada por el evento (destinatarios To/Cc).
                        **(
                            {"event_recipients": _event_recipient_list(message)}
                            if event_key and _event_recipient_list(message)
                            else {}
                        ),
                    },
                }
            )
                .execute()
            )
            case = _first_row(response)
        except Exception as error:
            if message.get("thread_id") and is_thread_case_unique_violation(error):
                logger.info(
                    "conc01_thread_insert_conflict message_id=%s thread_id=%s; reintentando vínculo",
                    message_id,
                    message.get("thread_id"),
                )
                if type(client).__name__ == "BufferedClient":
                    client.preloaded_case_lookup = None
                return _process_message_unlocked(
                    client=client,
                    workspace_id=workspace_id,
                    account_id=account_id,
                    message=message,
                    triage_category=triage_category,
                    escalate=escalate,
                )
            logger.warning(
                "process_message write failed stage=insert_case message_id=%s err=%s: %s",
                message_id,
                type(error).__name__,
                error,
            )
            raise

        if not case:
            logger.warning(
                "process_message write failed stage=insert_case_empty message_id=%s",
                message_id,
            )
            raise RuntimeError(
                "Supabase no confirmó la creación del caso."
            )

        create_case_event(
            client=client,
            workspace_id=workspace_id,
            case_id=str(case["id"]),
            message_id=message_id,
            event_type="case_created",
            level=max(level, 2),
            title="Nuevo caso detectado",
            description=subject,
            dedupe_key=f"case_created:{message_id}",
            metadata={
                "direction": direction,
                "case_type": case_type,
                "headers_present": correlation_headers_present(message),
            },
        )

    elif orphan:
        case = existing_case
    else:
        case = existing_case
        if str(case.get("workspace_id") or "") != str(workspace_id):
            logger.warning(
                "process_message rechazado: el caso %s no pertenece al workspace del mensaje %s",
                case.get("id"),
                message_id,
            )
            return "", "rejected"
        # L8: un acuse automático vinculado es SOLO evidencia: no cuenta como
        # recordatorio, no cambia riesgo, prioridad, waiting_on ni actividad.
        evidence_only = triage_category == "automated"
        # Un recibo/cancelación/acuse informativo vinculado tampoco escala
        # prioridad, riesgo ni recordatorios (sí cuenta como actividad).
        # Una nota propia vinculada (D4, escalate=False) tampoco escala.
        no_escalation = evidence_only or triage_category == "informational" or not escalate or repeat_charge
        if no_escalation:
            is_reminder = False
        reminder_count = int(
            case.get("reminder_count") or 0
        ) + (1 if is_reminder else 0)

        risk, priority, level = _risk_and_priority(
            text=text,
            is_unread=bool(message.get("is_unread")),
            reminder_count=reminder_count,
        )

        updates: dict[str, Any] = {
            "source_count": int(
                case.get("source_count") or 0
            ) + 1,
        }
        if not no_escalation:
            updates.update({
                "reminder_count": reminder_count,
                "risk_score": max(
                    int(case.get("risk_score") or 0),
                    risk,
                ),
                "priority": (
                    "low"
                    if is_code
                    else priority
                    if priority in ("high", "critical")
                    else case.get("priority") or priority
                ),
            })

        # 17. M3: recibo/confirmación de pago (paid / zero_balance) cierra el caso;
        # una cancelación NO cierra el caso. Un cobro fallido reabre un caso resuelto.
        from app.services.safe_case_classifier import receipt_kind as _scc_receipt_kind
        closing_receipt = (
            m3_matter_grouping_enabled()
            and is_payment_closing_receipt(_scc_receipt_kind(text))
            and not _paquete_d_payment_failed(text, sender=sender_email, subject=subject)
        )
        if reopened_case:
            updates["status"] = "in_progress"
            updates["waiting_on"] = "internal"
        elif closing_receipt:
            updates["status"] = "resolved"
            updates["resolved_at"] = _to_iso(None)
            updates["waiting_on"] = "none"
        elif triage_category in _INFORMATIVE_TRIAGE:
            pass
        elif direction == "outbound":
            updates["waiting_on"] = "external"
        elif direction == "inbound":
            updates["waiting_on"] = "internal"

        (
            client.table("intelligent_cases")
            .update(updates)
            .eq("id", case["id"])
            .execute()
        )

        # D3: last_activity_at es el MÁXIMO de la actividad válida del caso y
        # nunca retrocede. Actualización condicionada (compare-and-set) sobre
        # el valor leído: si otro trabajador la cambió entre la lectura y la
        # escritura, esta no se aplica (0 filas) y el valor nunca baja.
        new_activity = monotonic_activity(
            case.get("last_activity_at"),
            message.get("received_at"),
            counts=not evidence_only,
        )
        if new_activity is not None:
            activity_update = (
                client.table("intelligent_cases")
                .update({"last_activity_at": new_activity})
                .eq("id", case["id"])
            )
            if case.get("last_activity_at") is not None:
                activity_update = activity_update.eq("last_activity_at", case.get("last_activity_at"))
            activity_update.execute()

        if reopened_case:
            event_type = "case_reopened"
            event_title = "Caso reabierto por cobro rechazado"
            event_description = (
                "Se recibió un nuevo rechazo o cobro fallido del mismo asunto; el caso se reabre (M3)."
            )
            event_level = max(level, 2)
        elif closing_receipt:
            event_type = "payment_confirmed"
            event_title = "Pago confirmado — caso cerrado"
            event_description = (
                "Se recibió comprobante o confirmación de pago del mismo asunto; el caso se cierra (M3)."
            )
            event_level = 1
        elif is_reminder:
            event_type = "reminder_received"
            event_title = "Recordatorio recibido"
            event_description = (
                "El solicitante reiteró la solicitud. "
                "El caso continúa abierto."
            )
            event_level = max(level, 2)
        elif direction == "outbound":
            event_type = "outbound_message"
            event_title = "Respuesta o delegación enviada"
            event_description = (
                "Se detectó un mensaje enviado. "
                "Esto no cierra automáticamente el caso."
            )
            event_level = 1
        elif evidence_only:
            event_type = "external_reply"
            event_title = "Acuse automático vinculado"
            event_description = (
                "Acuse automático dentro del hilo del caso. No es una respuesta "
                "humana y no cambia el estado, la prioridad ni la actividad."
            )
            event_level = 1
        elif repeat_charge:
            event_type = "external_reply"
            event_title = "Nuevo intento de cobro fallido"
            event_description = (
                "Otro aviso del mismo cobro rechazado. Se agrega como evidencia "
                "sin nueva notificación ni cambio de prioridad."
            )
            event_level = 1
        elif not escalate:
            # D4: nota propia vinculada; evidencia sin escalar (revisión PR #222).
            event_type = "external_reply"
            event_title = "Nota propia vinculada"
            event_description = (
                "Mensaje de una dirección propia del usuario dentro del caso. "
                "No cambia el estado, la prioridad ni el riesgo."
            )
            event_level = 1
        else:
            event_type = "external_reply"
            event_title = "Nueva evidencia recibida"
            event_description = (
                "Se agregó una respuesta al caso."
            )
            event_level = level

        create_case_event(
            client=client,
            workspace_id=workspace_id,
            case_id=str(case["id"]),
            message_id=message_id,
            event_type=event_type,
            level=event_level,
            title=event_title,
            description=event_description,
            dedupe_key=f"{event_type}:{message_id}",
            metadata={
                "direction": direction,
                "is_reminder": is_reminder,
                "link_mechanism": link_mechanism,
                "headers_present": correlation_headers_present(message),
                **({"automated_ack": True} if evidence_only else {}),
            },
        )

    case_id = str(case["id"])

    try:
        (
            client.table("case_messages")
            .insert(
                {
                    "case_id": case_id,
                    "message_id": message_id,
                    "relation_type": "evidence",
                    "is_primary": created,
                    "linked_at": received_at,
                }
            )
            .execute()
        )
    except Exception as error:
        logger.warning(
            "process_message write failed stage=insert_case_message case_id=%s message_id=%s err=%s: %s",
            case_id,
            message_id,
            type(error).__name__,
            error,
        )
        raise

    seen_participant_emails: set[str] = set()
    if sender_email:
        norm_sender = sender_email.strip().lower()
        if norm_sender:
            seen_participant_emails.add(norm_sender)
            _upsert_participant(
                client=client,
                case_id=case_id,
                email=norm_sender,
                display_name=sender_name,
                participant_role=(
                    "requester"
                    if direction == "inbound"
                    else "sender"
                ),
                seen_at=received_at,
            )

    for recipient in recipient_emails:
        norm_recipient = recipient.strip().lower()
        if not norm_recipient or norm_recipient in seen_participant_emails:
            continue
        seen_participant_emails.add(norm_recipient)
        _upsert_participant(
            client=client,
            case_id=case_id,
            email=norm_recipient,
            display_name=None,
            participant_role="recipient",
            seen_at=received_at,
        )

    _update_learning(
        client=client,
        workspace_id=workspace_id,
        case_type=case_type,
        requester_email=sender_email,
        recipient_emails=recipient_emails,
    )

    (
        client.table("communication_messages")
        .update(
            {
                "normalized_subject": normalized_subject,
                "direction": direction,
                "correlation_key": (
                    f"thread:{message.get('thread_id')}"
                    if message.get("thread_id")
                    else f"subject:{normalized_subject}"
                ),
                "case_processed": True,
                "processed_at": _to_iso(None),
            }
        )
        .eq("id", message_id)
        .execute()
    )

    return case_id, "created" if created else "linked"


def process_pending_messages(
    *,
    limit: int = 200,
    account_id: str | None = None,
    workspace_id: str | None = None,
) -> dict[str, Any]:
    enabled = os.getenv(
        "HMS_CASE_ENGINE_ENABLED",
        "false",
    ).strip().lower() in {"1", "true", "yes", "on"}

    if not enabled:
        raise HTTPException(
            status_code=503,
            detail={
                "status": "maintenance",
                "message": (
                    "El clasificador de casos está temporalmente "
                    "detenido para evitar nuevos falsos positivos."
                ),
            },
        )

    if account_id is None:
        storage, account = _active_context()
        account_id = str(account["id"])
        workspace_id = str(account["workspace_id"])
    else:
        storage = OAuthStorage()
        account = storage.get_account(account_id)
        if not account:
            raise HTTPException(
                status_code=404,
                detail={
                    "status": "error",
                    "message": "La cuenta de procesamiento no existe.",
                },
            )
        account_workspace = str(account.get("workspace_id") or "")
        if workspace_id is not None and account_workspace != workspace_id:
            raise HTTPException(
                status_code=403,
                detail={
                    "status": "forbidden",
                    "message": "La cuenta no pertenece al workspace indicado.",
                },
            )
        workspace_id = account_workspace

    client = storage.client
    safe_limit = min(max(limit, 1), 500)

    response = (
        client.table("communication_messages")
        .select(
            "id,thread_id,account_id,external_message_id,sender,"
            "recipients,cc,bcc,subject,body_text,snippet,"
            "received_at,labels,is_unread,direction,case_processed"
        )
        .eq("account_id", account_id)
        .eq("case_processed", False)
        .order("received_at")
        .limit(safe_limit)
        .execute()
    )

    messages = _rows(response)
    processed = 0
    created_cases = 0
    linked_to_existing = 0
    errors = 0
    error_details: list[dict[str, str]] = []

    for message in messages:
        try:
            _, result = process_message(
                client=client,
                workspace_id=workspace_id,
                account_id=account_id,
                message=message,
            )

            processed += 1

            if result == "created":
                created_cases += 1
            else:
                linked_to_existing += 1

        except Exception as error:
            errors += 1

            if len(error_details) < 20:
                error_details.append(
                    {
                        "message_id": str(
                            message.get("id") or ""
                        ),
                        "error": str(error),
                    }
                )

    return {
        "status": "ok" if errors == 0 else "partial",
        "account_id": account_id,
        "requested_limit": safe_limit,
        "found": len(messages),
        "processed": processed,
        "created_cases": created_cases,
        "linked_to_existing": linked_to_existing,
        "errors": errors,
        "error_details": error_details,
    }
