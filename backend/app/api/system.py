from __future__ import annotations

import os
from typing import Any

from fastapi import APIRouter, HTTPException

from app.core.config import settings
from app.database.supabase import get_supabase_client


router = APIRouter(
    tags=["System"],
)


def _require_admin_context() -> None:
    # Import tardío: admin_ops importa servicios que dependen de este módulo.
    from app.api.admin_ops import _require_admin

    _require_admin()


def _env_is_set(name: str) -> bool:
    return bool(os.getenv(name, "").strip())


def deployed_commit() -> str | None:
    """P6: SHA corto del despliegue (Railway inyecta RAILWAY_GIT_COMMIT_SHA).

    Permite comprobar con evidencia qué commit de main está en producción sin
    acceso al panel. Solo 7 caracteres hexadecimales; cualquier otro valor se
    omite (nunca se refleja texto arbitrario de una variable)."""
    raw = os.getenv("RAILWAY_GIT_COMMIT_SHA", "").strip().lower()
    short = raw[:7]
    if len(short) == 7 and all(ch in "0123456789abcdef" for ch in short):
        return short
    return None


@router.get("/health")
def health() -> dict[str, Any]:
    """Confirma disponibilidad y estado de contención."""
    return {
        "status": "ok",
        "service": "backend",
        "version": settings.app_version,
        "commit": deployed_commit(),
        "data_mutations_enabled": settings.data_mutations_enabled,
        "data_mode": (
            "read_write"
            if settings.data_mutations_enabled
            else "inventory_read_only"
        ),
    }


@router.get("/env-status")
def env_status() -> dict[str, Any]:
    """Indica si hay variables requeridas (solo booleanos; nunca secretos). Solo admin."""
    _require_admin_context()
    redirect = os.getenv("GOOGLE_REDIRECT_URI", "").strip().lower()
    origins = os.getenv("FRONTEND_ORIGINS", "").strip().lower()

    redirect_is_codespace = (
        "github.dev" in redirect or "githubpreview.dev" in redirect
    )
    redirect_is_railway = (
        "railway.app" in redirect and "/auth/google/callback" in redirect
    )
    # Branded callback through the app proxy: Google shows donexto.com on the
    # consent screen instead of the Railway hostname.
    redirect_is_donexto = redirect.startswith(
        ("https://app.donexto.com/", "https://www.donexto.com/", "https://donexto.com/")
    ) and redirect.endswith("/api/hms/auth/google/callback")
    frontend_is_donexto = "donexto.com" in origins
    oauth_ready_for_donexto = (
        _env_is_set("GOOGLE_CLIENT_ID")
        and _env_is_set("GOOGLE_CLIENT_SECRET")
        and (redirect_is_railway or redirect_is_donexto)
        and not redirect_is_codespace
        and frontend_is_donexto
    )

    return {
        "status": "ok",
        "version": settings.app_version,
        "product": "Donexto",
        "app_version_code": settings.app_version,
        "variables_present": {
            "GOOGLE_CLIENT_ID": _env_is_set("GOOGLE_CLIENT_ID"),
            "GOOGLE_CLIENT_SECRET": _env_is_set("GOOGLE_CLIENT_SECRET"),
            "GOOGLE_REDIRECT_URI": _env_is_set("GOOGLE_REDIRECT_URI"),
            "OAUTH_ENCRYPTION_KEY": _env_is_set("OAUTH_ENCRYPTION_KEY"),
            "SUPABASE_URL": _env_is_set("SUPABASE_URL"),
            "SUPABASE_SECRET_KEY": _env_is_set("SUPABASE_SECRET_KEY"),
            "FRONTEND_ORIGINS": _env_is_set("FRONTEND_ORIGINS"),
            "HMS_DATA_MUTATIONS_ENABLED": _env_is_set(
                "HMS_DATA_MUTATIONS_ENABLED"
            ),
            "YAHOO_CLIENT_ID": _env_is_set("YAHOO_CLIENT_ID"),
            "YAHOO_CLIENT_SECRET": _env_is_set("YAHOO_CLIENT_SECRET"),
            "YAHOO_REDIRECT_URI": _env_is_set("YAHOO_REDIRECT_URI"),
            "AZURE_CLIENT_ID": _env_is_set("AZURE_CLIENT_ID"),
            "AZURE_CLIENT_SECRET": _env_is_set("AZURE_CLIENT_SECRET"),
            "AZURE_REDIRECT_URI": _env_is_set("AZURE_REDIRECT_URI"),
            "STRIPE_SECRET_KEY": _env_is_set("STRIPE_SECRET_KEY"),
            "STRIPE_PRICE_NORMAL_MONTHLY": _env_is_set(
                "STRIPE_PRICE_NORMAL_MONTHLY"
            ),
            "SUPPORT_NOTIFY_EMAIL": _env_is_set("SUPPORT_NOTIFY_EMAIL"),
            "SUPPORT_SMTP_HOST": _env_is_set("SUPPORT_SMTP_HOST"),
            "SUPPORT_SMTP_PORT": _env_is_set("SUPPORT_SMTP_PORT"),
            "SUPPORT_SMTP_USER": _env_is_set("SUPPORT_SMTP_USER"),
            "SUPPORT_SMTP_PASSWORD": _env_is_set("SUPPORT_SMTP_PASSWORD"),
            "SUPPORT_SMTP_FROM": _env_is_set("SUPPORT_SMTP_FROM"),
        },
        "oauth_shape": {
            "frontend_mentions_donexto": frontend_is_donexto,
            "redirect_is_railway_callback": redirect_is_railway,
            "redirect_is_donexto_callback": redirect_is_donexto,
            "redirect_is_codespace": redirect_is_codespace,
            "encryption_key_present": _env_is_set("OAUTH_ENCRYPTION_KEY"),
            "ready_for_donexto_gmail": oauth_ready_for_donexto
            and _env_is_set("OAUTH_ENCRYPTION_KEY"),
        },
    }


@router.get("/database-health")
def database_health() -> dict[str, Any]:
    """Comprueba la conexión con Supabase y la tabla mail_accounts. Solo admin."""
    _require_admin_context()
    try:
        supabase = get_supabase_client()

        response = (
            supabase.table("mail_accounts")
            .select("*", count="exact")
            .limit(1)
            .execute()
        )

        record_count = (
            response.count
            if response.count is not None
            else 0
        )

        return {
            "status": "ok",
            "database": "connected",
            "table": "mail_accounts",
            "records": record_count,
        }

    except HTTPException:
        raise

    except Exception as error:
        raise HTTPException(
            status_code=500,
            detail={
                "status": "error",
                "database": "disconnected",
                "message": (
                    "No fue posible establecer conexión "
                    "con Supabase."
                ),
                "technical_detail": str(error),
            },
        ) from error


@router.get("/system/store-demo-status")
def store_demo_status() -> dict[str, Any]:
    """Estado del modo demo para revisores de Google Play / Apple App Store."""
    from app.services.store_demo import store_demo_enabled, store_demo_sample_cases

    enabled = store_demo_enabled()
    return {
        "status": "ok",
        "store_demo_enabled": enabled,
        "sample_cases": store_demo_sample_cases() if enabled else [],
    }
