"""Tiendas (Google Play / Apple App Store): modo demo aislado para revisores.

Apagado por defecto (STORE_REVIEW_DEMO_ENABLED=false). Cuando se habilita en un
entorno de revisión para la cuenta configurada en STORE_REVIEW_DEMO_EMAIL
(default reviewer-demo@donexto.com), devuelve casos de muestra deterministas
sin tocar ni exponer ningún dato real de usuarios.
"""

from __future__ import annotations

import os
from typing import Any


def store_demo_enabled() -> bool:
    return os.getenv("STORE_REVIEW_DEMO_ENABLED", "false").strip().lower() in {
        "1", "true", "yes", "on",
    }


def store_demo_email() -> str:
    return os.getenv("STORE_REVIEW_DEMO_EMAIL", "reviewer-demo@donexto.com").strip().lower()


def is_store_demo_user(email: str | None) -> bool:
    if not store_demo_enabled():
        return False
    cleaned = (email or "").strip().lower()
    return bool(cleaned) and cleaned == store_demo_email()


def store_demo_sample_cases() -> list[dict[str, Any]]:
    """Casos ficticios aislados para validación de revisores de tiendas."""
    return [
        {
            "id": "demo-case-charge-001",
            "title": "Sample card charge — Cloud Storage ($14.99 USD)",
            "area": "cargos",
            "priority": "high",
            "status": "open",
            "sender_domain": "billing.example.com",
            "summary": "Demo recurring charge notice for App Store / Google Play review.",
            "is_demo": True,
        },
        {
            "id": "demo-case-order-002",
            "title": "Sample package delivery — Order #DX-2048",
            "area": "pedidos",
            "priority": "medium",
            "status": "open",
            "sender_domain": "shipping.example.com",
            "summary": "Demo shipment tracking update arriving tomorrow.",
            "is_demo": True,
        },
        {
            "id": "demo-case-security-003",
            "title": "Sample security alert — New sign-in detected",
            "area": "seguridad",
            "priority": "high",
            "status": "open",
            "sender_domain": "security.example.com",
            "summary": "Demo sign-in verification notice. No real mailbox data.",
            "is_demo": True,
        },
    ]
