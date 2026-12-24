"""Arranque comercial (dir): soporte Canadá (CA) y correos europeos para usuarios en EE. UU./Canadá.

Normaliza:
- País/región (US, CA, MX, EU/GB) y dominios europeos sin excluir jamás correos
  europeos recibidos por usuarios en EE. UU. o Canadá.
- Monedas CAD, EUR, GBP, USD y MXN, incluyendo separadores europeos (1.234,56)
  y norteamericanos (1,234.56).
- Fechas en formatos ISO, US (MM/DD/YYYY), canadienses/europeos (DD/MM/YYYY,
  DD.MM.YYYY) y meses en inglés, español, francés y alemán.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any

SUPPORTED_COUNTRIES = frozenset({"US", "CA", "MX"})

EUROPEAN_TLDS: dict[str, str] = {
    "eu": "EU", "uk": "GB", "de": "DE", "fr": "FR", "es": "ES",
    "it": "IT", "nl": "NL", "be": "BE", "pt": "PT", "ie": "IE",
    "at": "AT", "ch": "CH", "se": "SE", "dk": "DK", "no": "NO",
    "fi": "FI", "pl": "PL", "cz": "CZ", "gr": "GR", "lu": "LU",
}

CANADIAN_TLDS = frozenset({"ca"})

_CURRENCY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("CAD", re.compile(r"(?:CA\$|C\$|\bCAD\b)\s*([0-9][0-9.,\s]*[0-9]|[0-9])", re.IGNORECASE)),
    ("CAD", re.compile(r"([0-9][0-9.,\s]*[0-9]|[0-9])\s*(?:CAD|CA\$)\b", re.IGNORECASE)),
    ("MXN", re.compile(r"(?:MX\$|\bMXN\b)\s*([0-9][0-9.,\s]*[0-9]|[0-9])", re.IGNORECASE)),
    ("MXN", re.compile(r"([0-9][0-9.,\s]*[0-9]|[0-9])\s*(?:MXN|MX\$)\b", re.IGNORECASE)),
    ("EUR", re.compile(r"(?:€|\bEUR\b)\s*([0-9][0-9.,\s]*[0-9]|[0-9])", re.IGNORECASE)),
    ("EUR", re.compile(r"([0-9][0-9.,\s]*[0-9]|[0-9])\s*(?:€|\bEUR\b)", re.IGNORECASE)),
    ("GBP", re.compile(r"(?:£|\bGBP\b)\s*([0-9][0-9.,\s]*[0-9]|[0-9])", re.IGNORECASE)),
    ("GBP", re.compile(r"([0-9][0-9.,\s]*[0-9]|[0-9])\s*(?:£|\bGBP\b)", re.IGNORECASE)),
    ("USD", re.compile(r"(?:US\$|\bUSD\b|\$)\s*([0-9][0-9.,\s]*[0-9]|[0-9])", re.IGNORECASE)),
    ("USD", re.compile(r"([0-9][0-9.,\s]*[0-9]|[0-9])\s*(?:USD|US\$)\b", re.IGNORECASE)),
)

_MONTHS: dict[str, int] = {
    "jan": 1, "january": 1, "ene": 1, "enero": 1, "janv": 1, "janvier": 1, "januar": 1,
    "feb": 2, "february": 2, "febrero": 2, "fev": 2, "févr": 2, "fevrier": 2, "février": 2, "februar": 2,
    "mar": 3, "march": 3, "marzo": 3, "mars": 3, "märz": 3, "maerz": 3,
    "apr": 4, "april": 4, "abr": 4, "abril": 4, "avr": 4, "avril": 4,
    "may": 5, "mayo": 5, "mai": 5,
    "jun": 6, "june": 6, "junio": 6, "juin": 6, "juni": 6,
    "jul": 7, "july": 7, "julio": 7, "juil": 7, "juillet": 7, "juli": 7,
    "aug": 8, "august": 8, "ago": 8, "agosto": 8, "aout": 8, "août": 8,
    "sep": 9, "sept": 9, "september": 9, "septiembre": 9, "septembre": 9,
    "oct": 10, "october": 10, "octubre": 10, "octobre": 10, "okt": 10, "oktober": 10,
    "nov": 11, "november": 11, "noviembre": 11, "novembre": 11,
    "dec": 12, "december": 12, "dic": 12, "diciembre": 12, "decembre": 12, "déc": 12, "décembre": 12, "dez": 12, "dezember": 12,
}

_ISO_DATE_RE = re.compile(r"\b(20\d{2})-(0?[1-9]|1[0-2])-(0?[1-9]|[12]\d|3[01])\b")
_DOT_DATE_RE = re.compile(r"\b(0?[1-9]|[12]\d|3[01])\.(0?[1-9]|1[0-2])\.(20\d{2})\b")
_SLASH_DATE_RE = re.compile(r"\b(0?[1-9]|[12]\d|3[01])/(0?[1-9]|[12]\d|3[01])/(20\d{2})\b")
_TEXT_DMY_RE = re.compile(r"\b(0?[1-9]|[12]\d|3[01])\.?\s+(?:de\s+)?([a-zA-ZáéíóúüäöñÁÉÍÓÚÜÄÖÑ]{3,10})\.?\s+(?:de\s+)?(20\d{2})\b")


@dataclass(frozen=True)
class NormalizedMoney:
    currency: str
    amount: float
    raw: str


@dataclass(frozen=True)
class SenderRegionInfo:
    domain: str
    region: str
    country: str
    is_european: bool
    is_canadian: bool
    allowed_for_north_america: bool = True


def normalize_country_code(raw: str | None) -> str:
    code = (raw or "").strip().upper()
    aliases = {
        "USA": "US", "UNITED STATES": "US",
        "CAN": "CA", "CANADA": "CA",
        "MEX": "MX", "MEXICO": "MX", "MÉXICO": "MX",
        "UK": "GB",
    }
    code = aliases.get(code, code)
    if code in SUPPORTED_COUNTRIES or code in set(EUROPEAN_TLDS.values()):
        return code
    return "US"


def parse_localized_amount(raw_number: str) -> float | None:
    cleaned = raw_number.strip().replace("\u00a0", "").replace(" ", "")
    if not cleaned:
        return None
    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        parts = cleaned.split(",")
        if len(parts) == 2 and len(parts[1]) in {1, 2}:
            cleaned = f"{parts[0]}.{parts[1]}"
        else:
            cleaned = cleaned.replace(",", "")
    try:
        return round(float(cleaned), 2)
    except ValueError:
        return None


def extract_normalized_money(text: str, *, default_country: str = "US") -> list[NormalizedMoney]:
    """Extrae montos y monedas (CAD, EUR, GBP, USD, MXN) respetando formato regional."""
    if not text:
        return []
    found: list[NormalizedMoney] = []
    seen: set[tuple[str, float]] = set()
    country = normalize_country_code(default_country)

    for currency, pattern in _CURRENCY_PATTERNS:
        for match in pattern.finditer(text):
            raw = match.group(0).strip()
            amount = parse_localized_amount(match.group(1))
            if amount is None:
                continue
            resolved_currency = currency
            if currency == "USD" and raw.startswith("$") and country == "CA":
                resolved_currency = "CAD"
            key = (resolved_currency, amount)
            if key not in seen:
                seen.add(key)
                found.append(NormalizedMoney(currency=resolved_currency, amount=amount, raw=raw))
    return found


def parse_localized_date(text: str, *, prefer_dmy: bool = False) -> date | None:
    """Normaliza fechas ISO, europeas (DD.MM.YYYY / DD/MM/YYYY), CA y US."""
    if not text:
        return None

    m = _ISO_DATE_RE.search(text)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            pass

    m = _DOT_DATE_RE.search(text)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            pass

    m = _TEXT_DMY_RE.search(text)
    if m:
        month = _MONTHS.get(m.group(2).lower())
        if month:
            try:
                return date(int(m.group(3)), month, int(m.group(1)))
            except ValueError:
                pass

    m = _SLASH_DATE_RE.search(text)
    if m:
        a, b, yr = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if a > 12:
            day, month = a, b
        elif b > 12:
            month, day = a, b
        elif prefer_dmy:
            day, month = a, b
        else:
            month, day = a, b
        try:
            return date(yr, month, day)
        except ValueError:
            pass

    return None


def classify_sender_region(domain_or_email: str) -> SenderRegionInfo:
    """Clasifica el país/región del remitente sin excluir correos europeos en EE. UU./CA."""
    raw = (domain_or_email or "").strip().lower()
    # Paquete F2: los importadores guardan "Nombre <correo>"; tomar solo el correo.
    if "<" in raw and ">" in raw:
        start = raw.rfind("<") + 1
        end = raw.find(">", start)
        if end > start:
            raw = raw[start:end].strip()
    raw = raw.strip("<>\"' ")
    domain = raw.split("@", 1)[1] if "@" in raw else raw
    domain = domain.strip(".> ")
    tld = domain.rsplit(".", 1)[-1] if "." in domain else ""

    if tld in CANADIAN_TLDS:
        return SenderRegionInfo(
            domain=domain,
            region="CA",
            country="CA",
            is_european=False,
            is_canadian=True,
            allowed_for_north_america=True,
        )
    if tld in EUROPEAN_TLDS:
        return SenderRegionInfo(
            domain=domain,
            region="EU",
            country=EUROPEAN_TLDS[tld],
            is_european=True,
            is_canadian=False,
            allowed_for_north_america=True,
        )
    if tld == "mx":
        return SenderRegionInfo(
            domain=domain,
            region="MX",
            country="MX",
            is_european=False,
            is_canadian=False,
            allowed_for_north_america=True,
        )
    return SenderRegionInfo(
        domain=domain,
        region="US",
        country="US",
        is_european=False,
        is_canadian=False,
        allowed_for_north_america=True,
    )


def should_allow_cross_border_mail(*, user_country: str, sender_domain: str) -> bool:
    """Garantiza que usuarios en EE. UU. o Canadá reciban correos europeos sin exclusión."""
    _ = normalize_country_code(user_country)
    info = classify_sender_region(sender_domain)
    return info.allowed_for_north_america


# ---------------------------------------------------------------------
# Paquete F2: conexion al flujo real (importacion y clasificacion).
# Solo describe el correo (region, monedas, fechas, cruce de frontera).
# Nunca decide exclusiones ni cambia categorias: R1 y EVAL-01 intactos.
# ---------------------------------------------------------------------

_NORTH_AMERICA = frozenset({"US", "CA"})
_EUROPE_COUNTRIES = frozenset(EUROPEAN_TLDS.values()) | {"EU"}


def country_from_locale(locale: str | None, timezone_name: str | None = None) -> str:
    """Pais del usuario a partir de profiles.locale (es-MX, en-CA, en-US, fr-CA...)."""
    raw = (locale or "").strip().replace("_", "-")
    if "-" in raw:
        region = raw.rsplit("-", 1)[-1].upper()
        if region in SUPPORTED_COUNTRIES or region in _EUROPE_COUNTRIES:
            return normalize_country_code(region)
    tz = (timezone_name or "").strip()
    if tz in {"America/Toronto", "America/Vancouver", "America/Edmonton", "America/Winnipeg",
              "America/Halifax", "America/St_Johns", "America/Montreal", "America/Regina"}:
        return "CA"
    if tz in {"America/Mexico_City", "America/Monterrey", "America/Tijuana", "America/Cancun",
              "America/Chihuahua", "America/Hermosillo", "America/Mazatlan", "America/Merida"}:
        return "MX"
    if tz.startswith("Europe/"):
        return "EU"
    return "US"


def describe_mail_region(
    *,
    sender: str | None,
    subject: str | None = None,
    body_text: str | None = None,
    user_country: str | None = "US",
) -> dict[str, Any]:
    """Describe region del remitente, montos/monedas y fechas localizadas de un correo."""
    country = normalize_country_code(user_country)
    info = classify_sender_region(sender or "")
    text = f"{subject or ''}\n{body_text or ''}"
    money = extract_normalized_money(text, default_country=country)
    prefer_dmy = info.is_european or info.is_canadian or country in {"CA", "MX"} or info.region == "MX"
    parsed_date = parse_localized_date(text, prefer_dmy=prefer_dmy)
    allowed = should_allow_cross_border_mail(user_country=country, sender_domain=info.domain)
    return {
        "user_country": country,
        "sender_region": info.region,
        "sender_country": info.country,
        "is_european_sender": info.is_european,
        "is_canadian_sender": info.is_canadian,
        "cross_border": bool(info.is_european and country in _NORTH_AMERICA),
        "cross_border_allowed": bool(allowed),
        "currencies": sorted({item.currency for item in money}),
        "amounts": [
            {"currency": item.currency, "amount": item.amount}
            for item in money[:10]
        ],
        "localized_date": parsed_date.isoformat() if parsed_date else None,
    }


def summarize_mail_regions(
    messages: list[dict[str, Any]],
    *,
    user_country: str | None = "US",
) -> dict[str, Any]:
    """Resumen regional de un lote (sin datos personales: solo conteos y codigos)."""
    by_region: dict[str, int] = {}
    by_currency: dict[str, int] = {}
    cross_border = 0
    cross_border_blocked = 0
    dated = 0
    described = 0
    for message in messages or []:
        if not isinstance(message, dict):
            continue
        try:
            info = describe_mail_region(
                sender=str(message.get("sender") or ""),
                subject=str(message.get("subject") or ""),
                body_text=str(message.get("body_text") or message.get("snippet") or ""),
                user_country=user_country,
            )
        except Exception:
            continue
        described += 1
        by_region[info["sender_region"]] = by_region.get(info["sender_region"], 0) + 1
        for currency in info["currencies"]:
            by_currency[currency] = by_currency.get(currency, 0) + 1
        if info["cross_border"]:
            cross_border += 1
            if not info["cross_border_allowed"]:
                cross_border_blocked += 1
        if info["localized_date"]:
            dated += 1
    return {
        "user_country": normalize_country_code(user_country),
        "described": described,
        "by_sender_region": by_region,
        "by_currency": by_currency,
        "cross_border_european": cross_border,
        "cross_border_blocked": cross_border_blocked,
        "with_localized_date": dated,
    }
