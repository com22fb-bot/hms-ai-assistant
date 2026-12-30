from __future__ import annotations

from typing import Any, Literal

import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.api.auth import get_google_credentials_for_account
from app.security.identity import require_google_account
from app.services.gmail_import_inventory import (
    compare_inventory,
    inventory,
)
from app.services.guided_import_job_service import (
    get_guided_import_status,
    is_icloud_provider,
    _app_password_provider,
    start_guided_import,
)
from app.services.oauth_storage import oauth_storage
from app.services.icloud_imap import IcloudImapError, stored_icloud_uses_app_password
from app.services.yahoo_imap import YahooImapError, yahoo_imap_access
from app.services.yahoo_import import is_yahoo_provider
from app.services.microsoft_import import (
    MicrosoftImportError,
    is_microsoft_provider,
    microsoft_inventory,
)


logger = logging.getLogger(__name__)

# Códigos de Yahoo que significan «Yahoo rechazó la clave guardada»: solo el
# usuario puede arreglarlo (nueva contraseña de app), reintentar no sirve.
_YAHOO_CREDENTIAL_CODES = frozenset(
    {"app_password_required", "wrong_password", "oauth_rejected", "yahoo_credentials_missing"}
)

router = APIRouter(
    prefix="/gmail/import",
    tags=["Guided mail import"],
)


class ImportStartRequest(BaseModel):
    mode: Literal["initial", "incremental"] = "initial"
    # Personalizado: categorías que NO se descargan (social, promos, áreas…).
    exclude: list[str] = []


def _mailbox_account() -> dict[str, Any]:
    _, account = require_google_account()
    return account


def _google_credentials(account: dict[str, Any]) -> Any:
    return get_google_credentials_for_account(
        str(account["id"]),
        expected_workspace_id=str(account["workspace_id"]),
    )


def _yahoo_secret(account: dict[str, Any]) -> tuple[str, str, bool]:
    credentials = oauth_storage.get_credentials(str(account["id"]))
    try:
        return yahoo_imap_access(credentials, str(account.get("email") or ""))
    except YahooImapError as error:
        raise HTTPException(
            status_code=401,
            detail={
                "status": "yahoo_required",
                "code": error.code,
                "message": str(error),
            },
        ) from error


def _app_password_label(account: dict[str, Any]) -> str:
    return {"gmail_imap": "Gmail", "aol": "AOL Mail"}.get(_app_password_provider(account), "iCloud")


def _icloud_secret(account: dict[str, Any]) -> tuple[str, str]:
    credentials = oauth_storage.get_credentials(str(account["id"]))
    secret = str((credentials or {}).get("access_token") or "")
    email = str(account.get("email") or "")
    if not secret or not email or not stored_icloud_uses_app_password(credentials):
        raise HTTPException(
            status_code=401,
            detail={
                "status": "icloud_required",
                "code": "icloud_credentials_missing",
                "message": (
                    f"Vuelve a conectar {_app_password_label(account)}. "
                    "Donexto ya no tiene la contraseña de app."
                ),
            },
        )
    return email, secret


def _plan_history_days(account: dict[str, Any]) -> int:
    """Ventana del plan: mensual/prueba 90 días, anual 6 meses."""
    from app.database.supabase import get_supabase_client
    from app.services.account_lifecycle import history_days_for_mailbox

    # Bandera por buzón IMAP_UNLIMITED_HISTORY_EMAILS (-1); si no, ventana del plan.
    return history_days_for_mailbox(get_supabase_client(), account)


def _inventory_or_deferred(
    account: dict[str, Any],
    days: int,
    compute: Any,
    *credential_errors: type[BaseException],
) -> dict[str, Any]:
    """Conteo acotado: si tarda o falla de forma transitoria responde 200 diferido.

    Los errores de credenciales (reconectar el buzón) se siguen reportando.
    """
    from fastapi import HTTPException as _HTTPException

    from app.services.import_inventory_fast import (
        InventoryDeadlineExceeded,
        deferred_inventory,
        run_with_deadline,
    )

    try:
        result = run_with_deadline(compute)
    except _HTTPException:
        raise
    except credential_errors:
        raise
    except InventoryDeadlineExceeded:
        logger.warning("import inventory deferred account_provider=%s reason=timeout", account.get("provider"))
        return deferred_inventory(account, history_days=days, reason="timeout")
    except Exception as error:  # noqa: BLE001
        code = str(getattr(error, "code", "") or "")
        if code in _YAHOO_CREDENTIAL_CODES or code.endswith("credentials_missing"):
            raise HTTPException(
                status_code=400,
                detail={
                    "status": "inventory_credentials_failed",
                    "code": code,
                    "message": str(error),
                },
            ) from error
        logger.warning(
            "import inventory deferred account_provider=%s reason=%s",
            account.get("provider"), type(error).__name__,
        )
        return deferred_inventory(account, history_days=days, reason=type(error).__name__)
    if isinstance(result, dict):
        result.setdefault("inventory_deferred", False)
        result.setdefault("estimated_from_cache", False)
    return result


@router.get("/inventory")
def import_inventory() -> dict[str, Any]:
    from app.services.import_inventory_fast import yahoo_inventory_fast

    account = _mailbox_account()
    days = _plan_history_days(account)
    if is_icloud_provider(account):
        email, app_password = _icloud_secret(account)
        provider = _app_password_provider(account)
        return _inventory_or_deferred(
            account,
            days,
            lambda deadline: yahoo_inventory_fast(
                email,
                app_password,
                oauth=False,
                mailbox_provider=provider,
                history_days=days,
                deadline=deadline,
            ),
        )
    if is_yahoo_provider(account):
        email, app_password, oauth = _yahoo_secret(account)
        return _inventory_or_deferred(
            account,
            days,
            lambda deadline: yahoo_inventory_fast(
                email,
                app_password,
                oauth=oauth,
                history_days=days,
                deadline=deadline,
            ),
        )
    if is_microsoft_provider(account):
        return _inventory_or_deferred(
            account,
            days,
            lambda deadline: microsoft_inventory(account, history_days=days),
        )
    return _inventory_or_deferred(
        account,
        days,
        lambda deadline: inventory(_google_credentials(account), history_days=days),
    )


@router.get("/preview")
def import_preview() -> dict[str, Any]:
    """Vista previa por esferas/áreas y redes sociales + estado del plan."""
    from app.database.supabase import get_supabase_client
    from app.services.account_lifecycle import plan_status_for_workspace
    import logging

    from app.services.import_preview import (
        build_preview,
        cache_get,
        cache_key,
        cache_put,
        gmail_headers,
        imap_headers,
        microsoft_headers,
    )

    account = _mailbox_account()
    days = _plan_history_days(account)
    key = cache_key(str(account.get("workspace_id") or ""), str(account.get("id") or ""), days)
    cached = cache_get(key)
    if cached is not None:
        preview = dict(cached)
        preview["cached"] = True
        preview["plan"] = plan_status_for_workspace(
            get_supabase_client(), str(account.get("workspace_id") or "")
        )
        return preview
    stats: dict[str, Any] = {}
    try:
        if is_icloud_provider(account):
            email, app_password = _icloud_secret(account)
            headers = imap_headers(email, app_password, oauth=False, mailbox_provider=_app_password_provider(account), days=days)
        elif is_yahoo_provider(account):
            email, app_password, oauth = _yahoo_secret(account)
            headers = imap_headers(email, app_password, oauth=oauth, mailbox_provider="yahoo", days=days)
        elif is_microsoft_provider(account):
            headers = microsoft_headers(account, days)
        else:
            headers = gmail_headers(_google_credentials(account), days, stats=stats)
        preview = build_preview(headers, stats.get("total") or None)
        failed = int(stats.get("failed") or 0)
        preview["partial"] = bool(failed or stats.get("timed_out"))
        if not headers and (failed or stats.get("timed_out")):
            # Error ≠ «no hay correos»: nunca se muestra 0 por un fallo.
            preview["unavailable"] = True
        elif not preview["partial"]:
            cache_put(key, preview | {"history_days": days})
    except HTTPException:
        raise
    except Exception as error:
        # Sin remitentes, asuntos ni ids en el log: solo el tipo de error.
        logging.getLogger(__name__).warning("import preview failed: %s", type(error).__name__)
        preview = build_preview([])
        preview["unavailable"] = True
    preview["history_days"] = days
    preview["plan"] = plan_status_for_workspace(
        get_supabase_client(), str(account.get("workspace_id") or "")
    )
    return preview


@router.get("/status")
def import_status() -> dict[str, Any]:
    from app.schemas.status_values import public_import_status

    return public_import_status(get_guided_import_status(_mailbox_account()))


@router.post("/start")
def import_start(payload: ImportStartRequest) -> dict[str, Any]:
    account = _mailbox_account()
    credentials = None
    if (
        not is_yahoo_provider(account)
        and not is_microsoft_provider(account)
        and not is_icloud_provider(account)
    ):
        credentials = _google_credentials(account)

    try:
        job = start_guided_import(
            credentials=credentials,
            account=account,
            mode=payload.mode,
            exclude=payload.exclude,
        )
    except IcloudImapError as error:
        raise HTTPException(
            status_code=400,
            detail={
                "status": "icloud_import_failed",
                "code": error.code,
                "message": str(error),
            },
        ) from error
    except YahooImapError as error:
        code = str(getattr(error, "code", "") or "imap_failed")
        logger.warning("guided import start: Yahoo rechazó la lectura (code=%s)", code)
        credential = code in _YAHOO_CREDENTIAL_CODES
        raise HTTPException(
            status_code=400,
            detail={
                "status": "yahoo_required" if credential else "yahoo_import_failed",
                "code": code,
                "message": str(error),
            },
        ) from error
    except MicrosoftImportError as error:
        raise HTTPException(
            status_code=400,
            detail={
                "status": "microsoft_import_failed",
                "message": str(error),
            },
        ) from error
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "status": "invalid_guided_import",
                "message": str(exc),
            },
        ) from exc

    from app.services.guided_import_job_service import public_import_job

    return {
        "status": "ok",
        "job": public_import_job(job),
    }


@router.post("/cancel")
def import_cancel() -> dict[str, Any]:
    """Detener descarga: solo afecta la cuenta del usuario autenticado."""
    from app.services.guided_import_job_service import cancel_guided_import

    return cancel_guided_import(_mailbox_account())


@router.get("/compare")
def import_compare() -> dict[str, Any]:
    account = _mailbox_account()
    if (
        is_yahoo_provider(account)
        or is_microsoft_provider(account)
        or is_icloud_provider(account)
    ):
        raise HTTPException(
            status_code=409,
            detail={
                "status": "compare_gmail_only",
                "message": "La comparación de inventario aplica a Gmail.",
            },
        )
    return compare_inventory(
        _google_credentials(account),
        str(account["id"]),
        history_days=_plan_history_days(account),
    )


@router.post("/auto")
def import_auto() -> dict[str, Any]:
    """Correo automático (al abrir la app y cada N minutos).

    Reutiliza el inicio incremental de arriba (lectura, sin tocar buzones),
    respeta "ya hay un trabajo activo" y limita a 1 por cuenta por minuto.
    Detrás del interruptor AUTO_MAIL_REFRESH_ENABLED. No usa el programador
    automático antiguo.
    """
    from app.services import auto_mail_refresh
    from app.services import guided_import_job_service as jobs

    if not auto_mail_refresh.enabled():
        return {"status": "disabled"}
    account = _mailbox_account()

    def start() -> dict[str, Any]:
        try:
            return import_start(ImportStartRequest(mode="incremental"))["job"]
        except HTTPException as error:
            detail = error.detail if isinstance(error.detail, dict) else {}
            status = str(detail.get("status") or "")
            if error.status_code == 401 or status in {"yahoo_required", "needs_reauth"}:
                raise PermissionError(status or "needs_reauth") from error
            if error.status_code == 422:
                raise ValueError(str(detail.get("message") or "")) from error
            raise

    result = auto_mail_refresh.auto_refresh(
        account,
        start_incremental=start,
        active_job=jobs._active_guided_job,
        latest_job=lambda account_id: next(iter(jobs._guided_jobs(account_id)), None),
    )
    return jobs._clean_public(result)
