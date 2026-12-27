"""Grokbot de Donexto: metadatos y perfiles de la base de conocimiento.

Solo administración (sesión válida + correo en ADMIN_EMAILS). No llama a
modelos, no escribe en la base y no cambia banderas.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.api.admin_ops import _require_admin
from app.services import donexto_admin_console_contract as admin_console
from app.services import donexto_model_registry as registry
from app.services import donexto_web_research as web_research
from app.services.donexto_classification_contract import (
    build_classification_context,
    classification_context_enabled,
)
from app.services.donexto_knowledge import (
    engineering_knowledge_text,
    knowledge_metadata,
    user_knowledge_text,
)

router = APIRouter(prefix="/admin/knowledge", tags=["Admin knowledge"])

_REGISTRY = registry.ModelRegistry()


class ResearchRequest(BaseModel):
    query: str = Field(default="", max_length=2000)
    audience: str = Field(default="engineering", max_length=32)


@router.get("/metadata")
def metadata() -> dict[str, Any]:
    _require_admin()
    return {
        **knowledge_metadata(),
        "flags": {
            "classification_context_enabled": classification_context_enabled(),
            "web_research_enabled": web_research.web_research_enabled(),
            "auto_upgrade_model_enabled": registry.auto_upgrade_enabled(),
            "admin_console_contracts_enabled": admin_console.admin_console_contracts_enabled(),
        },
        "admin_console_contract_version": admin_console.CONTRACT_VERSION,
        "model_registry": _REGISTRY.status(),
    }


@router.get("/{audience}")
def knowledge(audience: str) -> dict[str, Any]:
    _require_admin()
    if audience == "user":
        text = user_knowledge_text()
    elif audience == "engineering":
        text = engineering_knowledge_text()
    else:
        raise HTTPException(status_code=404, detail={"status": "unknown_audience"})
    return {**knowledge_metadata(), "audience": audience, "text": text}


@router.get("/classification/context")
def classification_context() -> dict[str, Any]:
    _require_admin()
    return build_classification_context()


@router.post("/research")
def research(payload: ResearchRequest) -> dict[str, Any]:
    _require_admin()
    # Sin proveedor conectado: nunca sale a internet desde esta ruta todavía.
    return web_research.research(
        payload.query, audience=payload.audience, is_admin=True, provider=None
    )
