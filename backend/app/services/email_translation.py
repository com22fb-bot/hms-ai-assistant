"""Traducción bajo demanda de correos (26. 9.9, Paquete E).

Regla principal:
- Detecta el idioma del correo de forma determinista y sin llamadas externas.
- Solo traduce cuando el idioma detectado difiere del idioma preferido del usuario.
- Nunca modifica el mensaje guardado en BD (estrictamente solo lectura).
- Bandera reversible: EMAIL_TRANSLATION_ENABLED (por defecto true).
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Callable

import httpx
from fastapi import HTTPException

from app.services.message_repository import get_stored_message

SUPPORTED_LANGUAGES = frozenset({"es", "en", "fr", "pt", "it", "de"})
LANGUAGE_NAMES: dict[str, str] = {
    "es": "Spanish",
    "en": "English",
    "fr": "French",
    "pt": "Portuguese",
    "it": "Italian",
    "de": "German",
}
_WORD_RE = re.compile(r"[a-zA-Záéíóúüñçàèìòùâêîôûãõäöß]+", re.UNICODE)

# Palabras de alta frecuencia por idioma (sin ambigüedad) para detección local rápida.
_STOPWORDS: dict[str, frozenset[str]] = {
    "es": frozenset({
        "el", "la", "los", "las", "de", "del", "que", "por", "para", "con", "una", "uno",
        "tu", "tus", "su", "sus", "hola", "gracias", "pedido", "pago", "factura", "cuenta",
        "correo", "envio", "envío", "entrega", "confirmacion", "confirmación", "fecha",
        "esta", "este", "estos", "favor", "puede", "puedes", "hemos", "recibido", "hola",
    }),
    "en": frozenset({
        "the", "and", "your", "you", "for", "with", "that", "this", "from", "have", "has",
        "been", "will", "please", "thank", "thanks", "order", "payment", "invoice", "account",
        "delivery", "shipped", "hello", "dear", "confirm", "receipt", "statement", "hello",
        "here", "click", "below", "update", "security",
    }),
    "fr": frozenset({
        "le", "la", "les", "des", "une", "vous", "votre", "pour", "avec", "dans", "nous",
        "merci", "bonjour", "commande", "facture", "paiement", "compte", "livraison",
        "est", "sont", "cette", "veuillez", "cher", "chere",
    }),
    "pt": frozenset({
        "você", "voce", "seu", "sua", "seus", "suas", "para", "com", "uma", "obrigado",
        "olá", "ola", "pedido", "pagamento", "fatura", "conta", "entrega", "nao", "não",
        "foi", "está", "esta", "enviado", "confirmacao", "confirmação",
    }),
    "it": frozenset({
        "il", "gli", "della", "delle", "degli", "per", "con", "una", "grazie", "ciao",
        "gentile", "ordine", "pagamento", "fattura", "spedizione", "consegna", "tuo", "tua",
        "abbiamo", "ricevuto", "questo", "questa",
    }),
    "de": frozenset({
        "der", "die", "das", "und", "für", "fur", "mit", "ihre", "ihr", "sie", "bitte",
        "danke", "hallo", "bestellung", "zahlung", "rechnung", "konto", "lieferung",
        "wurde", "haben", "vielen", "dank",
    }),
}

_DIACRITIC_HINTS: dict[str, tuple[str, ...]] = {
    "es": ("ñ", "¿", "¡"),
    "pt": ("ã", "õ", "ç"),
    "de": ("ß", "ä", "ö", "ü"),
    "fr": ("œ", "ê", "û", "î", "ç"),
}


def email_translation_enabled() -> bool:
    """Bandera reversible para traducción bajo demanda."""
    raw = os.getenv("EMAIL_TRANSLATION_ENABLED", "true").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def normalize_language(code: str | None) -> str:
    raw = str(code or "").strip().lower().replace("_", "-")
    primary = raw.split("-", 1)[0]
    return primary if primary in SUPPORTED_LANGUAGES else "es"


def detect_email_language(text: str | None) -> tuple[str, float]:
    """Detecta el idioma dominante de un correo sin llamadas externas."""
    raw = str(text or "").strip()
    if not raw:
        return "unknown", 0.0
    lowered = raw.lower()
    tokens = _WORD_RE.findall(lowered)
    if not tokens:
        return "unknown", 0.0

    scores: dict[str, float] = {lang: 0.0 for lang in SUPPORTED_LANGUAGES}
    for token in tokens[:400]:
        for lang, words in _STOPWORDS.items():
            if token in words:
                scores[lang] += 1.0
    for lang, chars in _DIACRITIC_HINTS.items():
        for ch in chars:
            if ch in lowered:
                scores[lang] += 2.0

    ranked = sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))
    best_lang, best_score = ranked[0]
    second_score = ranked[1][1] if len(ranked) > 1 else 0.0
    if best_score < 2.0:
        return "unknown", 0.0
    confidence = round(min(1.0, best_score / max(best_score + second_score, 1.0)), 2)
    return best_lang, confidence


def needs_translation(detected_language: str, target_language: str) -> bool:
    """Solo traduce cuando el idioma detectado difiere del idioma preferido del usuario."""
    target = normalize_language(target_language)
    detected = str(detected_language or "").strip().lower()
    if detected == target:
        return False
    return True


def _openai_translate(
    subject: str,
    body_text: str,
    *,
    source_language: str,
    target_language: str,
) -> tuple[str, str]:
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise HTTPException(
            status_code=503,
            detail={
                "status": "translation_unavailable",
                "message": "El servicio de traducción no está configurado en este momento.",
            },
        )
    model = os.getenv("OPENAI_TRANSLATION_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini"
    target_name = LANGUAGE_NAMES.get(target_language, target_language)
    source_hint = LANGUAGE_NAMES.get(source_language, "the original language")
    trimmed_subject = subject[:500]
    trimmed_body = body_text[:8000]

    prompt = (
        f"Translate the following email from {source_hint} to {target_name}. "
        "Preserve all numbers, amounts, dates, tracking codes, names and URLs exactly. "
        'Return ONLY valid JSON with keys "subject" and "body_text".'
    )
    payload = {
        "model": model,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": prompt},
            {
                "role": "user",
                "content": json.dumps(
                    {"subject": trimmed_subject, "body_text": trimmed_body},
                    ensure_ascii=False,
                ),
            },
        ],
    }
    try:
        response = httpx.post(
            "https://api.openai.com/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=25.0,
        )
        response.raise_for_status()
        data = response.json()
        content = data["choices"][0]["message"]["content"]
        parsed = json.loads(content)
        return (
            str(parsed.get("subject") or trimmed_subject),
            str(parsed.get("body_text") or trimmed_body),
        )
    except HTTPException:
        raise
    except Exception as error:
        raise HTTPException(
            status_code=502,
            detail={
                "status": "translation_failed",
                "message": "No se pudo traducir el correo en este momento. Intenta de nuevo.",
            },
        ) from error


TranslatorFn = Callable[[str, str, str, str], tuple[str, str]]


def translate_stored_message(
    *,
    message_id: str,
    target_language: str,
    loader: Callable[[str], dict[str, Any]] | None = None,
    translator: TranslatorFn | None = None,
) -> dict[str, Any]:
    """Traduce un correo guardado solo si está en un idioma distinto al del usuario."""
    if not email_translation_enabled():
        raise HTTPException(
            status_code=503,
            detail={
                "status": "translation_disabled",
                "message": "La traducción está desactivada temporalmente.",
            },
        )

    target = normalize_language(target_language)
    load_fn = loader or get_stored_message
    payload = load_fn(message_id)
    message = payload.get("message") if isinstance(payload, dict) and isinstance(payload.get("message"), dict) else payload
    if not isinstance(message, dict):
        raise HTTPException(
            status_code=404,
            detail={"status": "not_found", "message": "Correo no encontrado."},
        )

    subject = str(message.get("subject") or "").strip()
    body_text = str(message.get("body_text") or message.get("snippet") or "").strip()
    sample = f"{subject}\n{body_text}".strip()
    detected, confidence = detect_email_language(sample)

    if not sample:
        return {
            "status": "ok",
            "message_id": message_id,
            "translated": False,
            "skipped_reason": "empty_content",
            "source_language": "unknown",
            "target_language": target,
            "confidence": 0.0,
            "subject": subject,
            "body_text": body_text,
        }

    if not needs_translation(detected, target):
        return {
            "status": "ok",
            "message_id": message_id,
            "translated": False,
            "skipped_reason": "same_language",
            "source_language": detected,
            "target_language": target,
            "confidence": confidence,
            "subject": subject,
            "body_text": body_text,
        }

    if translator is not None:
        tr_subject, tr_body = translator(subject, body_text, detected, target)
    else:
        tr_subject, tr_body = _openai_translate(
            subject,
            body_text,
            source_language=detected,
            target_language=target,
        )

    return {
        "status": "ok",
        "message_id": message_id,
        "translated": True,
        "skipped_reason": None,
        "source_language": detected,
        "target_language": target,
        "confidence": confidence,
        "subject": tr_subject,
        "body_text": tr_body,
    }
