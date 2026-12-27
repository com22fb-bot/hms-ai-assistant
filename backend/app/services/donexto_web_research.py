"""Consulta web para el perfil de ingeniería del Grokbot de Donexto.

Solo para modo ``engineering``/admin, detrás de
``DONEXTO_AI_WEB_RESEARCH_ENABLED`` (apagada por defecto). Nunca disponible
para usuarios finales ni mezclada con correos personales.

Guardia de privacidad: bloquea consultas con direcciones de correo, secretos,
tokens, contraseñas o texto que parezca un correo personal reenviado.

El proveedor de búsqueda es una interfaz inyectable (por ejemplo OpenAI
Responses ``web_search``); este módulo no hace llamadas de red por sí mismo.
"""

from __future__ import annotations

import os
import re
from typing import Any, Protocol

WEB_RESEARCH_FLAG = "DONEXTO_AI_WEB_RESEARCH_ENABLED"
WEB_RESEARCH_PROVIDER_ENV = "DONEXTO_AI_WEB_RESEARCH_PROVIDER"
_TRUE = {"1", "true", "yes", "on", "si", "sí"}

MAX_QUERY_CHARS = 400

_EMAIL_RE = re.compile(r"[A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,}", re.I)
_SECRET_RES = (
    re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"\b(?:xai|ghp|gho|github_pat)[-_][A-Za-z0-9_\-]{8,}", re.I),
    re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"),  # JWT
    re.compile(r"(?i)\b(password|contrase[nñ]a|passwd|secret|token|api[_ -]?key|bearer)\b\s*[:=]?\s*\S+"),
    re.compile(r"\b[A-Fa-f0-9]{32,}\b"),
    re.compile(r"(?i)postgres(?:ql)?://\S+"),
)
_MAIL_CONTENT_RES = (
    re.compile(r"(?im)^\s*(from|de|to|para|subject|asunto|cc)\s*:"),
    re.compile(r"(?i)\b(forwarded message|mensaje reenviado|original message|mensaje original)\b"),
)


class WebSearchProvider(Protocol):
    name: str

    def search(self, query: str) -> dict[str, Any]: ...


def web_research_enabled() -> bool:
    return os.getenv(WEB_RESEARCH_FLAG, "false").strip().lower() in _TRUE


def privacy_violations(query: str) -> list[str]:
    """Motivos por los que una consulta no puede salir a internet."""
    reasons: list[str] = []
    text = query or ""
    if _EMAIL_RE.search(text):
        reasons.append("email_address")
    if any(p.search(text) for p in _SECRET_RES):
        reasons.append("secret_or_token")
    if any(p.search(text) for p in _MAIL_CONTENT_RES):
        reasons.append("personal_mail_content")
    if len(text) > MAX_QUERY_CHARS:
        reasons.append("query_too_long")
    if not text.strip():
        reasons.append("empty_query")
    return reasons


def research(
    query: str,
    *,
    audience: str,
    is_admin: bool,
    provider: WebSearchProvider | None = None,
) -> dict[str, Any]:
    """Ejecuta una consulta web solo si pasan todas las guardas.

    Orden: perfil engineering + admin → bandera → privacidad → proveedor.
    El proveedor nunca se llama si alguna guarda falla.
    """
    if audience != "engineering" or not is_admin:
        return {"status": "forbidden", "reason": "engineering_admin_only"}
    if not web_research_enabled():
        return {"status": "disabled", "reason": f"{WEB_RESEARCH_FLAG}=false"}
    violations = privacy_violations(query)
    if violations:
        return {"status": "blocked", "reasons": violations}
    if provider is None:
        return {
            "status": "provider_not_configured",
            "provider": os.getenv(WEB_RESEARCH_PROVIDER_ENV, "").strip() or None,
        }
    result = provider.search(query.strip())
    return {"status": "ok", "provider": getattr(provider, "name", "custom"), "result": result}
