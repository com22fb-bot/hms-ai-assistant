"""Paquete D (Bloque 3, puntos 16-23): mejoras reversibles del motor legacy.

Cada capacidad se controla con su propia bandera de entorno para rollback
inmediato sin tocar BRAIN_V1 (que sigue apagado por defecto) ni activar push:
- MOTOR_K3_SENT_FIRST_ENABLED        (16. K3: Enviados primero y cruce)
- MOTOR_M3_MATTER_GROUPING_ENABLED   (17. M3: Mismo asunto y cierre por recibo)
- MOTOR_POST_SYNC_ORDER_ENABLED      (18. Orden post-bajada y rescate controlado de spam)
- MOTOR_K6_TRUSTED_SENDERS_ENABLED   (19. K6 + 9.6/9.7: Remitentes confiables)
- MOTOR_K4_ONE_ALERT_PER_CASE_ENABLED(20. K4: Un aviso por asunto salvo cambio material)
- MOTOR_FAMILIES_ENABLED             (21. Motor por familias: seguridad, pagos, eventos, renovaciones)
- MOTOR_K5_AI_ASSIST_ENABLED         (23. K5: IA asistida sin avisar sola + cancelar enseña)
"""
from __future__ import annotations

import hashlib
import os
import re
from datetime import datetime, timezone
from typing import Any, Iterable

from app.services.mail_direction import direction_from_labels, is_self_delivered, normalize_address, own_address_set
from app.services.payment_signals import payment_failed
from app.services.rfc_headers import extract_rfc_reply_ids, normalize_rfc_message_id

_FALSE_VALUES = {"0", "false", "no", "off"}


def _flag_enabled(env_name: str, default: bool = True) -> bool:
    raw = os.getenv(env_name)
    if raw is None:
        return default
    return raw.strip().lower() not in _FALSE_VALUES


def k3_sent_first_enabled() -> bool:
    return _flag_enabled("MOTOR_K3_SENT_FIRST_ENABLED", True)


def m3_matter_grouping_enabled() -> bool:
    return _flag_enabled("MOTOR_M3_MATTER_GROUPING_ENABLED", True)


def post_sync_order_enabled() -> bool:
    return _flag_enabled("MOTOR_POST_SYNC_ORDER_ENABLED", True)


def k6_trusted_senders_enabled() -> bool:
    return _flag_enabled("MOTOR_K6_TRUSTED_SENDERS_ENABLED", True)


def k4_one_alert_per_case_enabled() -> bool:
    return _flag_enabled("MOTOR_K4_ONE_ALERT_PER_CASE_ENABLED", True)


def families_enabled() -> bool:
    return _flag_enabled("MOTOR_FAMILIES_ENABLED", True)


def k5_ai_assist_enabled() -> bool:
    return _flag_enabled("MOTOR_K5_AI_ASSIST_ENABLED", True)


# ---------------------------------------------------------------------------
# 16. K3: Enviados primero y cruce con el resto de carpetas
# ---------------------------------------------------------------------------

_OUTBOUND_REQUEST_TERMS = (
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
    "please let me know",
    "could you",
    "can you",
    "puedes enviar",
    "podrías enviar",
    "podrias enviar",
    "puedes confirmar",
    "podrías confirmar",
    "podrias confirmar",
    "quedo en espera",
    "quedamos en espera",
    "en espera de",
    "pendiente de tu",
    "pendiente de su",
    "pendiente de respuesta",
    "awaiting your",
    "waiting for your",
    "necesito que",
    "necesitamos que",
    "requiero que",
    "requerimos que",
    "me confirmas",
    "nos confirmas",
    "me puedes",
    "seguimiento",
    "recordatorio",
    "follow up",
    "follow-up",
    "pendiente pago",
    "pago pendiente",
    "factura pendiente",
)

_OUTBOUND_INFORMATIVE_ONLY_RE = re.compile(
    r"^\s*(?:gracias|muchas gracias|ok|okay|enterado|enterada|recibido|recibida|"
    r"listo|perfecto|de acuerdo|confirmado|saludos|thanks|thank you|got it|noted)\b",
    re.IGNORECASE,
)


def k3_clean_text_enabled() -> bool:
    return _flag_enabled("MOTOR_K3_CLEAN_TEXT_ENABLED", True)


_K3_URL_RE = re.compile(
    r"""(?ix)
    (?:
        <\s*(?:https?://|www\.)[^>\s]+\s*>
      | (?:https?://|ftp://|www\.)[^\s<>"']+
      | \b(?:mailto:)[^\s<>"']+
    )
    """
)
_K3_BARE_QUERY_URL_RE = re.compile(
    r"(?i)\b(?:[a-z0-9-]+\.)+(?:com|mx|org|net|edu|gob|gov|io|es|ar)(?:/[^\s<>]*)?\?[^\s<>]*"
)

_K3_QUOTE_START_RE = re.compile(
    r"""(?ix)
    ^\s*(?:
        -{2,}\s*(?:original\s+message|mensaje\s+original|forwarded\s+message|mensaje\s+reenviado)\s*-{2,}
      | _{5,}\s*$
      | (?:el|le)\s+.{0,300}?\b(?:escribi[oó]|escribio|a\s+écrit)\s*:\s*$
      | on\s+.{0,300}?\bwrote\s*:\s*$
      | .{0,200}\b(?:escribi[oó]|wrote)\s*:\s*$
      | (?:de|from)\s*:\s*.+
    )
    """
)

_K3_FOOTER_RE = re.compile(
    r"""(?ix)
    (?:
        (?:obt[eé]n|descarga|prueba|actualiza(?:te)?\s+a|usa|get|download|try|upgrade\s+to)
        [^\n]{0,100}
        (?:internet\s+explorer|yahoo!?|nuevo\s+correo|new\s+yahoo|hotmail|outlook)
      | (?:internet\s+explorer\s*\d*)
      | (?:yahoo!?\s*(?:m[eé]xico|correo|mail)?\s*[:\-–—]?\s*(?:el\s+)?(?:mejor|nuevo|m[aá]s))
      | (?:enviado\s+desde|sent\s+from|get\s+outlook\s+for|obtener\s+outlook)
        [^\n]{0,60}
        (?:yahoo|iphone|ipad|android|outlook|hotmail|samsung|móvil|movil|mail)
      | (?:¿?\s*(?:quieres|buscas|necesitas)\s+[^\n]{0,80}\byahoo!?)
      | (?:yahoo!?\s*m[eé]xico)
      | (?:el\s+nuevo\s+yahoo|the\s+new\s+yahoo)
    )
    """
)

_K3_ACK_RE = re.compile(
    r"""(?ix)
    ^\s*
    (?:(?:hola|buen(?:os|as)?\s+(?:d[ií]as|tardes|noches)|estimado(?:s|a|as)?|hello|hi)
       [^\n,.:]{0,40}[,.:]?\s*)?
    (?:
        s[ií][\s,]+(?:lo\s+|la\s+|los\s+|las\s+)?(?:recib[ií]|recibimos|recibi[oó])
      | (?:ya\s+)?(?:lo\s+|la\s+|los\s+|las\s+)?(?:recib[ií]|recibimos)
      | recibid[oa]s?
      | se\s+(?:anexa|anexan|adjunta|adjuntan|env[ií]a|env[ií]an|comparte|comparten)
      | (?:les\s+|te\s+)?(?:anexo|adjunto|env[ií]o|comparto)
      | (?:va|van)\s+(?:anex[oa]s?|adjunt[oa]s?)
      | (?:received|attached|please\s+find\s+attached|find\s+attached)
    )
    \b
    """
)

_K3_EXPLICIT_REQUEST_RE = re.compile(
    r"""(?ix)
    (?:
        \?|¿
      | \bpor\s+favor\b
      | \bfavor\s+de\b
      | \bplease\b
      | \b(?:puedes|podr[ií]as|pueden|podr[ií]an|could\s+you|can\s+you)\b
      | \b(?:necesito|necesitamos|requiero|requerimos|solicito|solicitamos)\b
      | \b(?:conf[ií]rm(?:a|e|en|ar|as)|confirm(?:a|ar)?|me\s+confirmas|nos\s+confirmas)\b
      | \b(?:revis(?:a|e|en|ar)|rev[ií]salo|rev[ií]sela)\b
      | \b(?:env[ií]a|env[ií]ame|env[ií]en|m[aá]ndame|m[aá]ndenme)\b
      | \b(?:quedo|quedamos|estoy|estamos)\s+(?:en\s+espera|pendiente|atento|atenta|atentos)\b
      | \b(?:en\s+espera\s+de|pendiente\s+de\s+(?:tu|su)|pendiente\s+de\s+respuesta)\b
      | \b(?:av[ií]same|av[ií]senme|inf[oó]rmame|resp[oó]ndeme|let\s+me\s+know)\b
      | \b(?:urgente|a\s+la\s+brevedad)\b
    )
    """
)


def clean_outbound_k3_text(text: str, *, body: bool = True) -> str:
    """Quita URLs, pies publicitarios y citas antes de decidir si un enviado pide algo."""
    value = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    value = value.replace("&gt;", ">")
    value = _K3_URL_RE.sub(" ", value)
    value = _K3_BARE_QUERY_URL_RE.sub(" ", value)
    if not body:
        return value.strip()

    lines = value.split("\n")
    kept: list[str] = []
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith(">"):
            continue

        # Encabezado de cita partido en dos líneas:
        # "El lun, 3 may 2010, Persona" / "escribió:"
        joined = stripped + " " + (lines[i + 1].strip() if i + 1 < len(lines) else "")
        if re.match(r"(?i)^(?:el|on)\s+", stripped) and re.search(
            r"(?i)(?:escribi[oó]|wrote)\s*:\s*$", joined
        ):
            break

        quote = _K3_QUOTE_START_RE.match(line)
        if quote:
            # "De:" / "From:" solo inicia una cita si le siguen otros encabezados.
            if re.match(r"(?i)^(?:de|from)\s*:", stripped):
                following = "\n".join(lines[i + 1 : i + 5])
                if not re.search(
                    r"(?im)^\s*(?:enviado|sent|para|to|asunto|subject|fecha|date|cc)\s*:",
                    following,
                ):
                    kept.append(line)
                    continue
            if re.fullmatch(r"_{5,}", stripped):
                following = "\n".join(lines[i + 1 : i + 4])
                if not re.search(r"(?im)^\s*(?:de|from|mensaje original|original message)\s*:", following):
                    kept.append(line)
                    continue
            break

        footer = _K3_FOOTER_RE.search(line)
        if footer:
            # Conserva el texto del usuario si el pie quedó en la misma línea.
            prefix = line[: footer.start()].rstrip(" \t-–—|[(¿")
            # Si el pie empieza con una pregunta publicitaria, elimina esa oración.
            if prefix:
                kept.append(prefix)
            # Los pies suelen ocupar una o dos líneas al final; se descarta esta línea.
            continue
        kept.append(line)
    return "\n".join(kept).strip()


def _k3_is_simple_acknowledgement(body: str) -> bool:
    text = (body or "").strip()
    if not text or len(text) > 500:
        return False
    if not _K3_ACK_RE.search(text):
        return False
    return not _K3_EXPLICIT_REQUEST_RE.search(text)


def outbound_requests_action(subject: str, body: str) -> bool:
    """Indica si un correo enviado pide algo o queda en espera de respuesta."""
    if k3_clean_text_enabled():
        subj = clean_outbound_k3_text(subject or "", body=False)
        clean_body = clean_outbound_k3_text(body or "", body=True)
        body = clean_body
        if _k3_is_simple_acknowledgement(clean_body):
            # El asunto puede conservar un tema de seguimiento heredado del hilo.
            # Solo una pregunta explícita en el asunto mantiene la solicitud.
            return "?" in subj or "¿" in subj
    else:
        subj = (subject or "").strip()
    txt = f"{subj}\n{(body or '')[:1600]}".lower()
    if any(term in txt for term in _OUTBOUND_REQUEST_TERMS):
        return True
    if "?" in subj or "¿" in subj:
        return True
    if ("?" in txt or "¿" in txt) and not _OUTBOUND_INFORMATIVE_ONLY_RE.match((body or "").strip()):
        return True
    return False


def outbound_only_to_own_addresses(
    message: dict[str, Any],
    own_addresses: set[str] | None,
) -> bool:
    """Verdadero si todos los destinatarios del enviado son buzones propios del usuario."""
    own = own_address_set(own_addresses)
    if not own:
        return False
    recipients: list[str] = []
    for field in ("recipients", "cc", "bcc"):
        recipients.extend(_extract_emails_from_field(message.get(field)))
    return bool(recipients) and all(addr in own for addr in recipients)


def classify_outbound_k3(
    message: dict[str, Any],
    *,
    existing_case: dict[str, Any] | None,
    has_later_reply: bool = False,
    own_addresses: set[str] | None = None,
) -> tuple[str, int, str, bool]:
    """K3: un enviado abre caso solo si pide algo y sigue en espera."""
    if existing_case is not None:
        return ("waiting_external", 75, "Respuesta enviada dentro de un caso existente.", True)
    if outbound_only_to_own_addresses(message, own_addresses):
        return (
            "informational",
            15,
            "Mensaje enviado entre buzones propios del usuario; no crea caso (K3).",
            False,
        )
    if not k3_sent_first_enabled():
        return ("informational", 15, "Mensaje enviado sin un caso abierto previo.", False)
    if has_later_reply:
        return (
            "informational",
            15,
            "Mensaje enviado ya contestado o cerrado en el hilo (K3).",
            False,
        )
    subject = str(message.get("subject") or "")
    body = str(message.get("body_text") or message.get("snippet") or "")
    if outbound_requests_action(subject, body):
        return (
            "waiting_external",
            70,
            "Mensaje enviado que solicita algo y sigue en espera de respuesta (K3).",
            True,
        )
    return (
        "informational",
        15,
        "Mensaje enviado sin un caso abierto previo.",
        False,
    )


def build_outbound_reply_index(
    messages: Iterable[dict[str, Any]],
) -> tuple[dict[str, list[str]], set[str]]:
    """Indexa mensajes entrantes por thread_id y por reply_ids para cruzar Enviados."""
    inbound_by_thread: dict[str, list[str]] = {}
    replied_msg_ids: set[str] = set()
    for msg in messages:
        labels = {str(x).upper() for x in (msg.get("labels") or [])}
        direction = direction_from_labels(msg.get("labels"), msg.get("direction"))
        if direction != "inbound":
            continue
        tid = str(msg.get("thread_id") or "").strip()
        ts = str(msg.get("received_at") or "")
        if tid:
            inbound_by_thread.setdefault(tid, []).append(ts)
        for rid in extract_rfc_reply_ids(msg):
            replied_msg_ids.add(rid)
    return inbound_by_thread, replied_msg_ids


def outbound_has_later_reply(
    message: dict[str, Any],
    *,
    inbound_by_thread: dict[str, list[str]],
    replied_msg_ids: set[str],
) -> bool:
    """Verdadero si ya existe una respuesta entrante posterior al enviado."""
    mid = normalize_rfc_message_id(
        message.get("rfc_message_id") or message.get("internet_message_id")
    )
    if mid and mid in replied_msg_ids:
        return True
    tid = str(message.get("thread_id") or "").strip()
    sent_ts = str(message.get("received_at") or "")
    if tid and tid in inbound_by_thread:
        for in_ts in inbound_by_thread[tid]:
            if in_ts and sent_ts and in_ts > sent_ts:
                return True
    return False


# ---------------------------------------------------------------------------
# 17. M3: Agrupación del mismo asunto aunque cambie el título + cierre/reapertura
# ---------------------------------------------------------------------------

# Montos con símbolo de moneda; admite "$159", "$ 9,194.67", "MXN 1,498.00".
_AMOUNT_EXTRACT_RE = re.compile(
    r"(?:\$|\bmxn\s*|\busd\s*)\s*(\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)",
    re.IGNORECASE,
)
# Referencias explícitas: folio, referencia, terminación, clave de rastreo, ****1234.
_REF_TOKEN_RE = re.compile(
    r"(?:\b(?:folio|referencias?|reference|ref|terminaci[oó]n|terminada\s+en|clave\s+de\s+rastreo|"
    r"n[uú]mero\s+de\s+(?:referencia|servicio|cuenta|pedido|orden)|no\.?\s*de\s+referencia|"
    r"pedido|orden|order|cuenta|contrato|p[oó]liza|servicio)\b\s*[:#.nº°]*\s*"
    r"|(?:\*{2,}|x{2,}|•{2,})\s*)"
    r"([a-z]{0,6}-?\d[a-z0-9-]{2,})",
    re.IGNORECASE,
)
_ESTABLISHMENT_RE = re.compile(
    r"(?:establecimiento|comercio|merchant|cargo\s+de|pago\s+a|payment\s+to)\s*[:\-]?\s*"
    r"([a-z0-9][a-z0-9 .&'_-]{2,40})",
    re.IGNORECASE,
)

_BRAND_ALIASES: dict[str, str] = {
    "bazdigital": "bancoazteca",
    "bancoazteca": "bancoazteca",
    "azteca": "bancoazteca",
    "bancomer": "bbva",
    "bbva": "bbva",
    "citibanamex": "banamex",
    "banamex": "banamex",
    "santander": "santander",
    "cleverbridge": "cleverbridge",
    "stripe": "stripe",
    "paypal": "paypal",
    "telcel": "telcel",
    "telmex": "telmex",
    "cfe": "cfe",
    "netflix": "netflix",
    "spotify": "spotify",
    "amazon": "amazon",
    "mercadolibre": "mercadolibre",
    "mercadopago": "mercadopago",
}

_PAYMENT_FAMILY_RE = re.compile(
    r"\b(?:pago|cargo|cobro|factura|invoice|recibo|comprobante|tarjeta|payment|"
    r"declinad[oa]|rechazad[oa]|liquidado|pagad[oa]|saldad[oa]|abono|mensualidad|"
    r"suscripci[oó]n|subscription|billing|saldo)\b",
    re.IGNORECASE,
)


def _norm_amount(raw: str) -> str:
    value = raw.replace(",", "")
    try:
        return f"{float(value):.2f}"
    except ValueError:
        return value


def extract_matter_amounts(text: str | None) -> set[str]:
    if not text:
        return set()
    return {_norm_amount(m.group(1)) for m in _AMOUNT_EXTRACT_RE.finditer(text)}


def extract_matter_refs(text: str | None) -> set[str]:
    """Solo identificadores explícitos (folio/referencia/terminación/clave), no cualquier número."""
    if not text:
        return set()
    return {m.group(1).lower().strip("-") for m in _REF_TOKEN_RE.finditer(text)}


def extract_matter_establishments(text: str | None) -> set[str]:
    if not text:
        return set()
    out: set[str] = set()
    for m in _ESTABLISHMENT_RE.finditer(text):
        value = " ".join(m.group(1).lower().split())
        value = re.split(r"[.;,]", value)[0]
        value = re.split(r"\s+(?:was|were|is|fue|ha|has|por|for|el|la|the|tu|su|tarjeta|monto)\b", value)[0]
        value = re.sub(r"\s+\d[\d\s-]*$", "", value).strip(" .-")
        if len(value) >= 3:
            out.add(value)
    return out


def extract_matter_brand(email: str | None, text: str | None = None) -> str:
    """Normaliza marca/institución para agrupar correos del mismo asunto (ej. Banco Azteca).

    Seguridad M3: ya NO se usa para autorizar agrupación, cierre ni reapertura
    (ver ``extract_sender_domain_brand``); se conserva solo por compatibilidad.
    """
    addr = normalize_address(email)
    domain = addr.split("@", 1)[1] if "@" in addr else ""
    parts = [p for p in domain.split(".") if p]
    candidates: list[str] = []
    if len(parts) >= 2:
        if len(parts) >= 3 and parts[-2] in {"com", "org", "net", "gob", "edu"}:
            candidates.append(parts[-3])
        candidates.append(parts[-2])
    for cand in candidates:
        low = cand.lower()
        if low in _BRAND_ALIASES:
            return _BRAND_ALIASES[low]
    body = (text or "").lower()
    if "banco azteca" in body or "bazdigital" in body or "baz digital" in body:
        return "bancoazteca"
    for alias, canonical in _BRAND_ALIASES.items():
        if len(alias) >= 5 and alias in body:
            return canonical
    return candidates[0].lower() if candidates else ""


# Seguridad M3: proveedores de correo gratuito/genérico. Dos cuentas distintas de
# estos dominios nunca cuentan como "misma marca" aunque compartan dominio.
_GENERIC_MAIL_DOMAINS = frozenset({
    "gmail.com", "googlemail.com",
    "yahoo.com", "yahoo.com.mx", "yahoo.es", "yahoo.fr", "yahoo.co.uk", "yahoo.ca",
    "yahoo.com.ar", "yahoo.com.br", "ymail.com", "rocketmail.com",
    "outlook.com", "outlook.es", "outlook.com.mx", "hotmail.com", "hotmail.es",
    "hotmail.com.mx", "live.com", "live.com.mx", "msn.com",
    "icloud.com", "me.com", "mac.com", "aol.com",
    "proton.me", "protonmail.com", "pm.me",
    "gmx.com", "gmx.net", "mail.com", "zoho.com", "yandex.com", "tutanota.com", "tuta.io",
    "prodigy.net.mx",
})
_GENERIC_MAIL_LABELS = frozenset({
    "gmail", "googlemail", "yahoo", "ymail", "outlook", "hotmail", "live", "msn",
    "icloud", "aol", "protonmail", "proton", "gmx",
})


def _sender_domain(email: str | None) -> str:
    addr = normalize_address(email)
    if "@" not in addr:
        return ""
    return addr.rsplit("@", 1)[1].strip(".").lower()


def is_generic_mail_domain(domain: str | None) -> bool:
    """True si el dominio es de un proveedor de correo gratuito/genérico."""
    dom = str(domain or "").strip(".").lower()
    if not dom:
        return True
    for generic in _GENERIC_MAIL_DOMAINS:
        if dom == generic or dom.endswith("." + generic):
            return True
    labels = [p for p in dom.split(".") if p]
    if not labels:
        return True
    # yahoo.<tld> / hotmail.<tld> etc. y subdominios de ellos.
    if len(labels) >= 2 and labels[-2] in _GENERIC_MAIL_LABELS:
        return True
    if len(labels) >= 3 and labels[-3] in _GENERIC_MAIL_LABELS and labels[-2] in {"com", "co"}:
        return True
    return False


# Seguridad M3 (revisión del PR #260): sufijos públicos de segundo nivel, para no
# tomar "co"/"gov"/"com" como si fueran la marca (p. ej. banco.co.uk vs tienda.co.uk).
_SECOND_LEVEL_SUFFIXES = frozenset({
    "com", "org", "net", "gob", "gov", "edu", "co", "ac", "gob", "mil", "gob",
    "ne", "or", "go", "nom", "gen", "ltd", "plc", "me",
})


def _registrable_domain(domain: str) -> tuple[str, str]:
    """Devuelve (dominio registrable, etiqueta de marca) de un dominio de correo."""
    parts = [p for p in domain.split(".") if p]
    if len(parts) < 2:
        return "", ""
    if len(parts) >= 3 and len(parts[-1]) == 2 and parts[-2] in _SECOND_LEVEL_SUFFIXES:
        return ".".join(parts[-3:]), parts[-3].lower()
    return ".".join(parts[-2:]), parts[-2].lower()


# Seguridad M3 (revisión del PR #260): dominios oficiales conocidos por marca.
# Una marca solo se reconoce desde estos dominios registrables (o desde los
# dominios sintéticos reservados *.example que usan las pruebas), nunca desde un
# dominio parecido en otro TLD (paypal.xyz, azteca.com, ...).
_OFFICIAL_BRAND_DOMAINS: dict[str, str] = {
    "bancoazteca.com": "bancoazteca",
    "bancoazteca.com.mx": "bancoazteca",
    "bazdigital.com": "bancoazteca",
    "bazdigital.com.mx": "bancoazteca",
    "bancoazteca.example": "bancoazteca",
    "bazdigital.example": "bancoazteca",
    "bbva.com": "bbva",
    "bbva.mx": "bbva",
    "bbva.com.mx": "bbva",
    "bancomer.com": "bbva",
    "bancomer.com.mx": "bbva",
    "bbva.example": "bbva",
    "banamex.com": "banamex",
    "banamex.com.mx": "banamex",
    "citibanamex.com": "banamex",
    "citibanamex.com.mx": "banamex",
    "banamex.example": "banamex",
    "santander.com": "santander",
    "santander.com.mx": "santander",
    "santander.example": "santander",
    "cleverbridge.com": "cleverbridge",
    "cleverbridge.example": "cleverbridge",
    "stripe.com": "stripe",
    "stripe.example": "stripe",
    "paypal.com": "paypal",
    "paypal.com.mx": "paypal",
    "paypal.example": "paypal",
    "telcel.com": "telcel",
    "telcel.example": "telcel",
    "telmex.com": "telmex",
    "telmex.com.mx": "telmex",
    "telmex.example": "telmex",
    "cfe.mx": "cfe",
    "cfe.gob.mx": "cfe",
    "cfe.com.mx": "cfe",
    "cfe.example": "cfe",
    "netflix.com": "netflix",
    "netflix.example": "netflix",
    "spotify.com": "spotify",
    "spotify.example": "spotify",
    "amazon.com": "amazon",
    "amazon.com.mx": "amazon",
    "amazon.ca": "amazon",
    "amazon.co.uk": "amazon",
    "amazon.example": "amazon",
    "mercadolibre.com": "mercadolibre",
    "mercadolibre.com.mx": "mercadolibre",
    "mercadolibre.example": "mercadolibre",
    "mercadopago.com": "mercadopago",
    "mercadopago.com.mx": "mercadopago",
    "mercadopago.example": "mercadopago",
}


def extract_sender_domain_brand(email: str | None) -> str:
    """Marca canónica tomada EXCLUSIVAMENTE del dominio del remitente.

    Seguridad M3: nunca usa el asunto ni el cuerpo del correo. Devuelve la marca
    solo si el dominio registrable del remitente está en la lista de dominios
    oficiales conocidos de esa marca; en cualquier otro caso devuelve "".

    Así, dos remitentes distintos solo pueden corroborar por marca si ambos
    vienen de dominios oficiales de la misma institución. Dominios compartidos
    o multi-inquilino (*.onmicrosoft.com, *.uk.com, sendgrid.net), proveedores
    de correo gratuito no listados (mail.ru, yandex.ru) o dominios parecidos en
    otro TLD (paypal.xyz) nunca cuentan como marca: ahí solo corrobora el mismo
    remitente exacto.
    """
    domain = _sender_domain(email)
    if not domain or is_generic_mail_domain(domain):
        return ""
    registrable, _label = _registrable_domain(domain)
    if not registrable:
        return ""
    return _OFFICIAL_BRAND_DOMAINS.get(registrable, "")


def is_payment_closing_receipt(receipt: str | None) -> bool:
    """M3: solo comprobante de pago o saldo cero cierra el caso (cancelación NO cierra)."""
    return receipt in {"paid", "zero_balance"}


def matter_corroborates_case(
    case: dict[str, Any],
    *,
    sender_email: str | None,
    evidence_text: str,
    received_at: datetime | None,
    case_activity_at: datetime | None,
) -> bool:
    """Determina si un correo con título distinto pertenece al mismo asunto real (M3)."""
    if not m3_matter_grouping_enabled():
        return False
    case_text = f"{case.get('title') or ''} {case.get('summary') or ''} {case.get('requested_action') or ''}"
    # Seguridad M3: la marca que autoriza agrupar/cerrar/reabrir sale SOLO del
    # dominio real del remitente (y del requester del caso). Una marca mencionada
    # en el asunto o el cuerpo por un remitente ajeno nunca corrobora el caso.
    msg_brand = extract_sender_domain_brand(sender_email)
    case_brand = extract_sender_domain_brand(case.get("requester_email"))
    same_sender = (
        bool(sender_email)
        and bool(case.get("requester_email"))
        and normalize_address(sender_email) == normalize_address(case.get("requester_email"))
    )
    same_brand = bool(msg_brand) and msg_brand == case_brand
    if not (same_sender or same_brand):
        return False

    days_apart: float | None = None
    if received_at and case_activity_at:
        days_apart = abs((received_at - case_activity_at).total_seconds()) / 86400.0
        if days_apart > 30:
            return False

    msg_refs = extract_matter_refs(evidence_text)
    case_refs = extract_matter_refs(case_text)
    msg_amounts = extract_matter_amounts(evidence_text)
    case_amounts = extract_matter_amounts(case_text)
    msg_shops = extract_matter_establishments(evidence_text)
    case_shops = extract_matter_establishments(case_text)

    # Identificadores explícitos en conflicto (otro folio, otra tarjeta): NO es el mismo asunto.
    if msg_refs and case_refs and not (msg_refs & case_refs):
        return False
    # Establecimientos distintos (dos comercios cobrados por el mismo banco/procesador): NO.
    if msg_shops and case_shops and not (msg_shops & case_shops):
        return False

    shared_ref = bool(msg_refs & case_refs)
    shared_amount = bool(msg_amounts & case_amounts)
    shared_shop = bool(msg_shops & case_shops)

    # 1. Referencia/folio/terminación compartida.
    if shared_ref:
        return True
    # 2. Mismo monto exacto (y sin conflicto de referencia/comercio).
    if shared_amount:
        return True
    # 3. Mismo comercio/establecimiento, ambos de pago y dentro de 14 días,
    #    siempre que no haya montos distintos.
    if (
        shared_shop
        and not (msg_amounts and case_amounts)
        and (days_apart is None or days_apart <= 14)
        and _PAYMENT_FAMILY_RE.search(evidence_text or "")
        and _PAYMENT_FAMILY_RE.search(case_text or "")
    ):
        return True
    # Sin identificador, monto ni comercio común no hay evidencia suficiente:
    # la misma marca/remitente por sí sola nunca agrupa (E15, P4).
    return False


# ---------------------------------------------------------------------------
# 19. K6 + 9.6 / 9.7: Remitentes confiables (enviados + marcados por usuario)
# ---------------------------------------------------------------------------

_AUTO_SKIP_RE = re.compile(
    r"(?:no-?reply|noreply|donotreply|do-not-reply|mailer-daemon|bounce|postmaster)",
    re.IGNORECASE,
)


def _extract_emails_from_field(value: Any) -> list[str]:
    out: list[str] = []
    if isinstance(value, str):
        for part in re.split(r"[,;]", value):
            norm = normalize_address(part)
            if norm and "@" in norm:
                out.append(norm)
    elif isinstance(value, (list, tuple, set)):
        for item in value:
            if isinstance(item, dict):
                norm = normalize_address(item.get("email") or item.get("address"))
            else:
                norm = normalize_address(item)
            if norm and "@" in norm:
                out.append(norm)
    return out


def collect_sent_recipients(
    messages: Iterable[dict[str, Any]],
    own_addresses: set[str] | None = None,
) -> set[str]:
    """K6: destinatarios de Enviados se consideran remitentes confiables por defecto."""
    own = own_address_set(own_addresses)
    trusted: set[str] = set()
    for msg in messages:
        labels = {str(x).upper() for x in (msg.get("labels") or [])}
        direction = direction_from_labels(msg.get("labels"), msg.get("direction"))
        if direction != "outbound" or is_self_delivered(labels):
            continue
        for field in ("recipients", "cc"):
            for email in _extract_emails_from_field(msg.get(field)):
                if email in own or _AUTO_SKIP_RE.search(email):
                    continue
                trusted.add(email)
    return trusted


def load_sent_recipients_from_db(
    client: Any,
    account_id: str,
    own_addresses: set[str] | None = None,
    limit: int = 300,
) -> set[str]:
    """Carga destinatarios recientes de Enviados del buzón (falla seguro si la tabla no soporta)."""
    if not k6_trusted_senders_enabled():
        return set()
    try:
        resp = (
            client.table("communication_messages")
            .select("direction,labels,recipients,cc")
            .eq("account_id", account_id)
            .eq("direction", "outbound")
            .limit(limit)
            .execute()
        )
        rows = resp.data if isinstance(getattr(resp, "data", None), list) else []
        return collect_sent_recipients(rows, own_addresses=own_addresses)
    except Exception:
        return set()


def load_explicit_trusted_senders(
    client: Any,
    *,
    account_id: str,
    workspace_id: str,
) -> set[str]:
    """9.6 / 9.7: direcciones marcadas explícitamente como confiables/especiales."""
    if not k6_trusted_senders_enabled():
        return set()
    explicit: set[str] = set()

    # 1. donexto_alert_rules (kind='sender', enabled=True)
    try:
        resp = (
            client.table("donexto_alert_rules")
            .select("kind,value,enabled,workspace_id")
            .eq("workspace_id", workspace_id)
            .eq("enabled", True)
            .execute()
        )
        rows = resp.data if isinstance(getattr(resp, "data", None), list) else []
        for row in rows:
            if str(row.get("kind") or "").lower() == "sender":
                val = normalize_address(row.get("value"))
                if val:
                    explicit.add(val)
    except Exception:
        pass

    # 2. message_watch_rules (is_active=True, sender_email)
    try:
        resp = (
            client.table("message_watch_rules")
            .select("sender_email,is_active,workspace_id")
            .eq("workspace_id", workspace_id)
            .eq("is_active", True)
            .execute()
        )
        rows = resp.data if isinstance(getattr(resp, "data", None), list) else []
        for row in rows:
            val = normalize_address(row.get("sender_email"))
            if val:
                explicit.add(val)
    except Exception:
        pass

    return explicit


def matches_trusted_sender(sender: str | None, trusted_set: set[str] | None) -> bool:
    """Coincide por correo exacto o dominio (@dominio.com / dominio.com)."""
    if not trusted_set:
        return False
    norm = normalize_address(sender)
    if not norm:
        return False
    if norm in trusted_set:
        return True
    if "@" in norm:
        domain = norm.split("@", 1)[1]
        if domain in trusted_set or f"@{domain}" in trusted_set:
            return True
    return False


# ---------------------------------------------------------------------------
# 18. Orden post-bajada y rescate controlado de No deseados (compatible F1)
# ---------------------------------------------------------------------------

def should_rescue_spam_message(
    message: dict[str, Any],
    *,
    existing_case: dict[str, Any] | None,
    explicit_trusted: set[str] | None = None,
    auto_trusted: set[str] | None = None,
    known_case_senders: set[str] | None = None,
) -> bool:
    """Rescate controlado y reversible de correos en No deseados que son un asunto real."""
    if not post_sync_order_enabled():
        return False
    labels = {str(x).upper() for x in (message.get("labels") or [])}
    if "DRAFT" in labels:
        return False
    if "SPAM" not in labels and "JUNK" not in labels:
        return False
    if existing_case is not None:
        return True
    sender = str(message.get("sender") or "")
    if matches_trusted_sender(sender, explicit_trusted) or matches_trusted_sender(sender, auto_trusted):
        return True
    if matches_trusted_sender(sender, known_case_senders):
        return True
    subject = str(message.get("subject") or "")
    body = str(message.get("body_text") or message.get("snippet") or "")
    short_text = f"{subject}\n{body[:1600]}".lower()
    if payment_failed(short_text, sender=sender, subject=subject):
        return True
    return False


def order_post_sync_messages(
    messages: list[dict[str, Any]],
    *,
    known_case_threads: set[str] | None = None,
    known_case_senders: set[str] | None = None,
    explicit_trusted: set[str] | None = None,
    auto_trusted: set[str] | None = None,
    chronological_key_fn: Any,
) -> list[dict[str, Any]]:
    """Ordena el lote post-bajada:
    0) Enviados iniciadores (K3) — que no responden a un entrante en el mismo lote.
    1) No deseados rescatados que corresponden a un asunto real o remitente confiable/ligado.
    2) Basura/papelera ligada a un hilo o caso existente.
    3) Resto en orden cronológico determinista (respeta relaciones padre -> respuesta).
    """
    if not (k3_sent_first_enabled() or post_sync_order_enabled()):
        return sorted(messages, key=chronological_key_fn)

    known_threads = known_case_threads or set()
    known_senders = known_case_senders or set()
    exp_trusted = explicit_trusted or set()
    aut_trusted = auto_trusted or set()

    # Identificar mensajes entrantes en el mismo lote para no adelantar respuestas
    # salientes a su padre entrante (preserva determinismo L10).
    inbound_mids: set[str] = set()
    inbound_earliest_by_thread: dict[str, str] = {}
    for msg in messages:
        labels = {str(x).upper() for x in (msg.get("labels") or [])}
        direction = direction_from_labels(msg.get("labels"), msg.get("direction"))
        if direction == "inbound":
            mid = normalize_rfc_message_id(msg.get("rfc_message_id") or msg.get("internet_message_id"))
            if mid:
                inbound_mids.add(mid)
            tid = str(msg.get("thread_id") or "").strip()
            ts = str(msg.get("received_at") or "")
            if tid and (tid not in inbound_earliest_by_thread or ts < inbound_earliest_by_thread[tid]):
                inbound_earliest_by_thread[tid] = ts

    def _bucket(msg: dict[str, Any]) -> int:
        labels = {str(x).upper() for x in (msg.get("labels") or [])}
        direction = direction_from_labels(msg.get("labels"), msg.get("direction"))
        self_del = is_self_delivered(labels)
        tid = str(msg.get("thread_id") or "").strip()
        ts = str(msg.get("received_at") or "")
        reply_ids = set(extract_rfc_reply_ids(msg))

        # Bucket 0: Enviados iniciadores (K3)
        if k3_sent_first_enabled() and direction == "outbound" and not self_del:
            replies_to_batch_inbound = bool(reply_ids & inbound_mids) or (
                bool(tid) and tid in inbound_earliest_by_thread and ts >= inbound_earliest_by_thread[tid]
            )
            if not replies_to_batch_inbound:
                return 0

        if post_sync_order_enabled():
            is_spam = "SPAM" in labels or "JUNK" in labels
            is_trash = "TRASH" in labels
            linked_thread = bool(tid and tid in known_threads)
            if is_spam:
                if linked_thread or should_rescue_spam_message(
                    msg,
                    existing_case={"id": "linked"} if linked_thread else None,
                    explicit_trusted=exp_trusted,
                    auto_trusted=aut_trusted,
                    known_case_senders=known_senders,
                ):
                    return 1
                return 3
            if is_trash and linked_thread:
                return 2

        return 3

    return sorted(messages, key=lambda m: (_bucket(m), chronological_key_fn(m)))


# ---------------------------------------------------------------------------
# 20. K4: Un aviso por asunto (deduplicación por huella material)
# ---------------------------------------------------------------------------

def case_material_fingerprint(case: dict[str, Any]) -> str:
    """Huella estable del estado material de un caso para K4."""
    status = str(case.get("status") or "new").strip().lower()
    action = " ".join(str(case.get("requested_action") or "").strip().lower().split())[:160]
    due = str(case.get("due_at") or case.get("due_date") or "").strip()[:19]
    waiting = str(case.get("waiting_on") or "").strip().lower()
    amounts = sorted(
        extract_matter_amounts(
            f"{case.get('title') or ''} {case.get('summary') or ''} {case.get('requested_action') or ''}"
        )
    )
    payload = f"{status}|{action}|{due}|{waiting}|{','.join(amounts)}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def case_alert_dedupe_key(case_id: str, fingerprint: str) -> str:
    return f"case-alert:{case_id}:{fingerprint}"


# ---------------------------------------------------------------------------
# 21. Motor por familias (seguridad, facturas/pagos, eventos, renovaciones)
# ---------------------------------------------------------------------------

_RENEWAL_ACTION_RE = re.compile(
    r"\b(?:se\s+renovar[aá]\s+(?:el|en|pronto|autom[aá]ticamente\s+el)|"
    r"renovaci[oó]n\s+(?:pr[oó]xima|pendiente)|"
    r"renueva\s+antes\s+del?|tu\s+(?:suscripci[oó]n|p[oó]liza|dominio|membres[ií]a|licencia)\s+"
    r"(?:vence|expira|caduca|se\s+renovar[aá])|"
    r"will\s+auto-?renew\s+(?:on|in)|renew\s+before|expiring\s+soon|"
    r"domain\s+expir\w*|policy\s+renewal|subscription\s+renewal|vencimiento\s+de\s+p[oó]liza)\b",
    re.IGNORECASE,
)

# Paquete G: evita que promociones deportivas/comerciales con letra chica de
# "auto-renewal" abran falsos casos de renovación.
_RENEWAL_PROMO_GUARD_RE = re.compile(
    r"(?:\b(?:black\s+friday|cyber\s+monday|less\s+of\s+the\s+price|"
    r"rebajas|descuento|oferta\s+especial|promo(?:ci[oó]n)?|watch\s+it\s+live|"
    r"get\s+\w+pass\s+for\s+just|special\s+offer|limited\s+time\s+offer)\b|"
    r"\b\d{1,2}%\s*off\b|click\.my\.)",
    re.IGNORECASE,
)
_RENEWAL_DONE_RE = re.compile(
    r"\b(?:renovaci[oó]n\s+(?:exitosa|completada|confirmada)|has\s+been\s+renewed|"
    r"successfully\s+renewed|se\s+renov[oó]\s+correctamente)\b",
    re.IGNORECASE,
)

_EVENT_ACTION_RE = re.compile(
    r"\b(?:cita\s+(?:programada|m[eé]dica|pendiente)|"
    r"confirmar\s+asistencia|rsvp|recordatorio\s+de\s+cita|"
    r"consulta\s+m[eé]dica\s+(?:programada|confirmada)|"
    r"cambio\s+de\s+(?:vuelo|itinerario|horario)|flight\s+(?:change|delayed|cancelled)|"
    r"check-?in\s+(?:abierto|disponible|is\s+open)|citatorio|audiencia\s+programada|"
    r"entrevista\s+(?:confirmada|programada)|appointment\s+(?:confirmed|reminder))\b",
    re.IGNORECASE,
)

_BILLING_DUE_RE = re.compile(
    r"\b(?:factura\s+(?:vencida|pendiente|por\s+pagar)|invoice\s+(?:overdue|due|past\s+due)|"
    r"fecha\s+l[ií]mite\s+de\s+pago|payment\s+due\s+(?:on|by)|"
    r"pagar\s+antes\s+del?|último\s+d[ií]a\s+de\s+pago|ultimo\s+dia\s+de\s+pago|"
    r"monto\s+a\s+pagar|total\s+a\s+pagar|adeudo\s+vencido|aviso\s+de\s+cobro)\b",
    re.IGNORECASE,
)


def classify_motor_family(
    *,
    short_text: str,
    labels: set[str],
    receipt: str | None = None,
    sender: str = "",
) -> tuple[str, str, int, str, bool] | None:
    """Evalúa las 4 familias del motor legacy (punto 21).

    Devuelve (family, category, score, reason, actionable) o None.
    Respeta promociones y recibos ya liquidados (incluido recibo genérico L9).
    """
    if not families_enabled():
        return None
    if "CATEGORY_PROMOTIONS" in labels or "CATEGORY_SOCIAL" in labels:
        return None
    if receipt in {"paid", "zero_balance", "refund", "cancelled", "receipt"}:
        return None

    # Familia 1: Facturas / Pagos con vencimiento o adeudo
    if _BILLING_DUE_RE.search(short_text):
        return (
            "billing_payments",
            "action_required",
            82,
            "Familia facturas/pagos: factura o pago con vencimiento pendiente.",
            True,
        )

    # Familia 2: Renovaciones (póliza, suscripción, dominio, licencia)
    if _RENEWAL_DONE_RE.search(short_text):
        return (
            "renewals",
            "notice",
            65,
            "Familia renovaciones: renovación ya completada (aviso informativo).",
            False,
        )
    if _RENEWAL_ACTION_RE.search(short_text) and not _RENEWAL_PROMO_GUARD_RE.search(short_text):
        return (
            "renewals",
            "action_required",
            80,
            "Familia renovaciones: renovación o vencimiento próximo que requiere atención.",
            True,
        )

    # Familia 3: Eventos / Citas / Viajes con acción o asistencia
    if _EVENT_ACTION_RE.search(short_text):
        return (
            "events",
            "action_required",
            78,
            "Familia eventos: cita, evento o cambio de itinerario que requiere atención.",
            True,
        )

    return None


# ---------------------------------------------------------------------------
# 23. K5: IA asistida sin avisar sola + cancelar/descartar enseña
# ---------------------------------------------------------------------------

_AI_CANDIDATE_SIGNAL_RE = re.compile(
    r"\b(?:factura|invoice|cotizaci[oó]n|contrato|presupuesto|cita|reuni[oó]n|"
    r"pago|cobro|renovaci[oó]n|tr[aá]mite|solicitud|urgente|vencimiento|"
    r"confirmar|pendiente|revisar|aclaraci[oó]n|documento|env[ií]o|pedido)\b",
    re.IGNORECASE,
)


def _norm_subject_for_learning(subject: str | None) -> str:
    value = re.sub(r"^(?:(?:re|fw|fwd|rv)\s*:\s*)+", "", str(subject or "").strip(), flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", value).strip().lower()[:180]


def record_user_dismiss_feedback(
    client: Any,
    *,
    workspace_id: str,
    account_id: str | None = None,
    case_id: str | None = None,
    message_id: str | None = None,
    sender_email: str | None = None,
    subject: str | None = None,
    feedback_type: str = "dismiss",
    reason: str | None = None,
) -> dict[str, Any]:
    """K5: guarda señal reversible de aprendizaje cuando el usuario cancela/descarta."""
    sender_norm = normalize_address(sender_email) or None
    domain = sender_norm.split("@", 1)[1] if sender_norm and "@" in sender_norm else None
    norm_subj = _norm_subject_for_learning(subject) or None
    ftype = feedback_type if feedback_type in {"dismiss", "cancel", "reject_suggestion"} else "dismiss"
    now_iso = datetime.now(timezone.utc).isoformat()
    payload = {
        "workspace_id": workspace_id,
        "account_id": account_id,
        "case_id": case_id,
        "message_id": message_id,
        "feedback_type": ftype,
        "sender_email": sender_norm,
        "sender_domain": domain,
        "normalized_subject": norm_subj,
        "reason": (reason or "Descartado o cancelado por el usuario (K5)")[:300],
        "is_active": True,
        "metadata": {"source": "k5_user_feedback", "reversible": True},
        "created_at": now_iso,
        "updated_at": now_iso,
    }
    try:
        resp = client.table("motor_learning_feedback").insert(payload).execute()
        rows = resp.data if isinstance(getattr(resp, "data", None), list) else []
        if rows and isinstance(rows[0], dict):
            return rows[0]
    except Exception:
        pass
    return payload


def revert_learning_feedback(client: Any, *, feedback_id: str, workspace_id: str) -> bool:
    """Revierte una señal de aprendizaje K5 sin borrar historial."""
    now_iso = datetime.now(timezone.utc).isoformat()
    try:
        (
            client.table("motor_learning_feedback")
            .update({"is_active": False, "reverted_at": now_iso, "updated_at": now_iso})
            .eq("id", feedback_id)
            .eq("workspace_id", workspace_id)
            .execute()
        )
        return True
    except Exception:
        return False


def is_suppressed_by_user_learning(
    client: Any | None,
    *,
    workspace_id: str | None,
    sender_email: str | None,
    subject: str | None,
) -> bool:
    """Comprueba si el usuario ya enseñó a descartar este remitente/asunto."""
    if client is None or not workspace_id:
        return False
    sender_norm = normalize_address(sender_email)
    norm_subj = _norm_subject_for_learning(subject)
    if not sender_norm and not norm_subj:
        return False
    try:
        resp = (
            client.table("motor_learning_feedback")
            .select("sender_email,normalized_subject,is_active")
            .eq("workspace_id", workspace_id)
            .eq("is_active", True)
            .execute()
        )
        rows = resp.data if isinstance(getattr(resp, "data", None), list) else []
    except Exception:
        return False

    sender_dismiss_count = 0
    for row in rows:
        row_sender = normalize_address(row.get("sender_email"))
        row_subj = str(row.get("normalized_subject") or "").strip().lower()
        if sender_norm and row_sender == sender_norm:
            if norm_subj and row_subj and row_subj == norm_subj:
                return True
            sender_dismiss_count += 1
    return sender_dismiss_count >= 2


def propose_ai_candidate(
    message: dict[str, Any],
    *,
    client: Any | None = None,
    workspace_id: str | None = None,
) -> dict[str, Any] | None:
    """K5: propone candidato asistido por IA para correos no reconocidos SIN avisar ni push.

    Garantía absoluta: notify=False y send_push=False siempre.
    """
    if not k5_ai_assist_enabled():
        return None
    sender = str(message.get("sender") or "")
    subject = str(message.get("subject") or "")
    body = str(message.get("body_text") or message.get("snippet") or "")
    text = f"{subject}\n{body[:1200]}"
    if is_suppressed_by_user_learning(
        client,
        workspace_id=workspace_id,
        sender_email=sender,
        subject=subject,
    ):
        return None
    matches = _AI_CANDIDATE_SIGNAL_RE.findall(text)
    analysis: dict[str, Any] = {}
    try:
        # Analizador local (mock, sin red ni costo). Nunca llama a proveedores externos.
        from app.services.ai_analyzer import analyze_message_with_mock

        analysis = analyze_message_with_mock(message) or {}
    except Exception:
        analysis = {}
    ai_requires_reply = bool(analysis.get("requires_reply"))
    ai_priority = str(analysis.get("priority") or "").lower()
    if not matches and not (ai_requires_reply and ai_priority in {"high", "urgent", "medium"}):
        return None
    unique_signals = sorted({m.lower() for m in matches})[:5]
    if ai_requires_reply:
        unique_signals = (unique_signals + ["analisis_local:requiere_respuesta"])[:6]
    confidence = min(0.85, 0.45 + 0.1 * len(unique_signals))
    return {
        "status": "proposed",
        "message_id": message.get("id"),
        "sender_email": normalize_address(sender) or None,
        "suggested_title": subject[:160] or "Posible asunto detectado",
        "signals": unique_signals,
        "confidence": round(confidence, 2),
        "notify": False,
        "send_push": False,
        "reason": "Sugerencia asistida (K5): requiere confirmación del usuario; sin aviso ni push.",
        "analysis_category": analysis.get("category"),
        "analysis_priority": analysis.get("priority"),
    }


def k4_alert_keys_for_messages(client: Any, message_ids: list[str]) -> dict[str, str]:
    """K4: clave de deduplicación por caso + huella material del caso.

    Mensajes del mismo caso con el mismo estado material comparten clave (un solo
    aviso). Si el caso cambia (estado, acción, vencimiento, espera o monto) la
    huella cambia y se permite un aviso nuevo. Mensajes sin caso conservan la
    clave por mensaje. Ante cualquier error no cambia nada (falla seguro).
    No activa push: solo decide la clave de deduplicación.
    """
    if not k4_one_alert_per_case_enabled() or not message_ids:
        return {}
    try:
        links = client.table("case_messages").select("case_id,message_id").in_("message_id", list(message_ids)).execute()
        link_rows = links.data if isinstance(getattr(links, "data", None), list) else []
        case_by_msg = {
            str(r["message_id"]): str(r["case_id"])
            for r in link_rows
            if isinstance(r, dict) and r.get("message_id") and r.get("case_id")
        }
        if not case_by_msg:
            return {}
        cases = client.table("intelligent_cases").select("*").in_("id", sorted(set(case_by_msg.values()))).execute()
        case_rows = cases.data if isinstance(getattr(cases, "data", None), list) else []
        fp = {str(c["id"]): case_material_fingerprint(c) for c in case_rows if isinstance(c, dict) and c.get("id")}
        return {
            mid: case_alert_dedupe_key(cid, fp[cid])
            for mid, cid in case_by_msg.items()
            if cid in fp
        }
    except Exception:
        return {}
