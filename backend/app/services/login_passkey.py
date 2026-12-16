"""Entrar a Donexto con huella o cara (passkey / WebAuthn) y sesión persistente.

Dos interruptores, sin desplegar código (variables de Railway):

- LOGIN_PASSKEY_ENABLED (por defecto true): ofrecer y aceptar passkeys.
  Aunque esté encendido, si la tabla no existe (falta la migración
  20261215_002_login_passkeys) el flujo queda apagado solo.
- LOGIN_PERSISTENT_INSTALLED_ENABLED (por defecto true): la app instalada
  (y la web) conserva la sesión ante fallas de red y al cerrar sesión solo
  cierra la de ese equipo. Lo lee el frontend en /auth/login/features.

Reglas:
- La passkey se registra solo con una sesión Donexto válida (ya verificada).
- La passkey abre la misma sesión Supabase que abre el código por correo
  (_mint_session_from_link); no lee, no reconecta y no toca el buzón.
- Retos (challenges) de un solo uso, caducan en 5 minutos; en la base solo se
  guarda el SHA-256 del reto.
- En la base solo se guarda la llave pública de la passkey (nunca datos
  biométricos: la huella o la cara nunca salen del teléfono).
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol

logger = logging.getLogger(__name__)

CREDENTIALS_TABLE = "login_passkeys"
CHALLENGES_TABLE = "login_passkey_challenges"
CHALLENGE_TTL = timedelta(minutes=5)
CHALLENGE_RETENTION = timedelta(days=1)
MAX_PASSKEYS_PER_USER = 10
RP_NAME = "Donexto"
DEFAULT_RP_ID = "app.donexto.com"
DEFAULT_ORIGINS = ("https://app.donexto.com",)

PURPOSE_REGISTER = "register"
PURPOSE_LOGIN = "login"

LOGIN_FAILED_MESSAGE = (
    "No pudimos entrar con tu huella o cara. Inténtalo otra vez o entra con un código por correo."
)
REGISTER_FAILED_MESSAGE = "No se pudo activar la huella o cara. Inténtalo otra vez más tarde."


class PasskeyError(RuntimeError):
    """Fallo esperado; code es estable para el frontend."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class PasskeyUnavailable(RuntimeError):
    """Interruptor apagado o tabla ausente."""


# ---------------------------------------------------------------------------
# Interruptores y configuración
# ---------------------------------------------------------------------------


def _flag(name: str, default: str = "true") -> bool:
    raw = os.getenv(name, default).strip().lower()
    return raw not in {"0", "false", "no", "off"}


def passkey_enabled() -> bool:
    """LOGIN_PASSKEY_ENABLED=false apaga huella/cara sin desplegar."""
    return _flag("LOGIN_PASSKEY_ENABLED")


def persistent_installed_enabled() -> bool:
    """LOGIN_PERSISTENT_INSTALLED_ENABLED=false vuelve al cierre de sesión anterior."""
    return _flag("LOGIN_PERSISTENT_INSTALLED_ENABLED")


def rp_id() -> str:
    return (os.getenv("LOGIN_PASSKEY_RP_ID") or DEFAULT_RP_ID).strip().lower()


def expected_origins() -> list[str]:
    raw = os.getenv("LOGIN_PASSKEY_ORIGINS", "").strip()
    if not raw:
        return list(DEFAULT_ORIGINS)
    return [item.strip().rstrip("/") for item in raw.split(",") if item.strip()]


# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64url_decode(value: str) -> bytes:
    text = (value or "").strip()
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def challenge_hash(challenge: bytes) -> str:
    return hashlib.sha256(challenge).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def parse_ts(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = str(value or "").strip().replace("Z", "+00:00")
    parsed = datetime.fromisoformat(text)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def client_challenge(credential: dict[str, Any]) -> bytes:
    """El reto que firmó el autenticador (dentro de clientDataJSON)."""
    response = credential.get("response") if isinstance(credential, dict) else None
    raw = (response or {}).get("clientDataJSON") if isinstance(response, dict) else None
    if not isinstance(raw, str) or not raw:
        raise PasskeyError("bad_credential", LOGIN_FAILED_MESSAGE)
    try:
        client_data = json.loads(b64url_decode(raw))
        return b64url_decode(str(client_data.get("challenge") or ""))
    except Exception:
        raise PasskeyError("bad_credential", LOGIN_FAILED_MESSAGE) from None


def user_handle_bytes(user_id: str) -> bytes:
    return uuid.UUID(str(user_id)).bytes


# ---------------------------------------------------------------------------
# Almacenamiento
# ---------------------------------------------------------------------------


class PasskeyStore(Protocol):
    def insert_challenge(self, row: dict[str, Any]) -> None: ...

    def get_challenge(self, row_id: str) -> dict[str, Any] | None: ...

    def consume_challenge(self, row_id: str, used_at: datetime) -> bool: ...

    def purge_challenges(self, before: datetime) -> None: ...

    def list_credentials(self, user_id: str) -> list[dict[str, Any]]: ...

    def get_credential(self, credential_id: str) -> dict[str, Any] | None: ...

    def insert_credential(self, row: dict[str, Any]) -> None: ...

    def update_credential(self, row_id: str, values: dict[str, Any]) -> None: ...


class SupabasePasskeyStore:
    """Tablas login_passkeys y login_passkey_challenges (solo service role)."""

    def __init__(self, client: Any) -> None:
        self.client = client

    def _t(self, name: str) -> Any:
        return self.client.table(name)

    def insert_challenge(self, row: dict[str, Any]) -> None:
        self._t(CHALLENGES_TABLE).insert(row).execute()

    def get_challenge(self, row_id: str) -> dict[str, Any] | None:
        response = (
            self._t(CHALLENGES_TABLE)
            .select("id,purpose,user_id,challenge_hash,expires_at,used_at")
            .eq("id", row_id)
            .limit(1)
            .execute()
        )
        data = getattr(response, "data", None) or []
        return data[0] if data and isinstance(data[0], dict) else None

    def consume_challenge(self, row_id: str, used_at: datetime) -> bool:
        response = (
            self._t(CHALLENGES_TABLE)
            .update({"used_at": _iso(used_at)})
            .eq("id", row_id)
            .is_("used_at", "null")
            .execute()
        )
        data = getattr(response, "data", None)
        if data is None:
            return True
        return bool(data)

    def purge_challenges(self, before: datetime) -> None:
        self._t(CHALLENGES_TABLE).delete().lt("created_at", _iso(before)).execute()

    def list_credentials(self, user_id: str) -> list[dict[str, Any]]:
        response = (
            self._t(CREDENTIALS_TABLE)
            .select("id,credential_id,transports,created_at,last_used_at")
            .eq("user_id", user_id)
            .is_("revoked_at", "null")
            .execute()
        )
        return [row for row in (getattr(response, "data", None) or []) if isinstance(row, dict)]

    def get_credential(self, credential_id: str) -> dict[str, Any] | None:
        response = (
            self._t(CREDENTIALS_TABLE)
            .select("id,user_id,credential_id,public_key,sign_count,revoked_at")
            .eq("credential_id", credential_id)
            .is_("revoked_at", "null")
            .limit(1)
            .execute()
        )
        data = getattr(response, "data", None) or []
        return data[0] if data and isinstance(data[0], dict) else None

    def insert_credential(self, row: dict[str, Any]) -> None:
        self._t(CREDENTIALS_TABLE).insert(row).execute()

    def update_credential(self, row_id: str, values: dict[str, Any]) -> None:
        self._t(CREDENTIALS_TABLE).update(values).eq("id", row_id).execute()


def default_store() -> PasskeyStore:
    from app.database.supabase import get_supabase_client

    return SupabasePasskeyStore(get_supabase_client())


_ready_cache: dict[str, float] = {}
_READY_TTL_SECONDS = 300.0


def store_ready(store: PasskeyStore | None = None) -> bool:
    """True si el interruptor está encendido y la tabla responde (caché 5 min)."""
    if not passkey_enabled():
        return False
    now = time.monotonic()
    cached = _ready_cache.get("ok")
    if cached and now - cached < _READY_TTL_SECONDS:
        return True
    try:
        (store or default_store()).get_credential("probe")
    except Exception:
        logger.warning("login_passkey_store_unavailable (¿falta la migración?)")
        return False
    _ready_cache["ok"] = now
    return True


def features(store: PasskeyStore | None = None) -> dict[str, bool]:
    """Lo que el frontend debe ofrecer. Nunca falla."""
    try:
        passkey = store_ready(store)
    except Exception:
        passkey = False
    return {
        "persistent_installed": persistent_installed_enabled(),
        "passkey": passkey,
    }


# ---------------------------------------------------------------------------
# Retos
# ---------------------------------------------------------------------------


def _new_challenge(
    db: PasskeyStore, purpose: str, user_id: str | None, moment: datetime
) -> tuple[str, bytes]:
    try:
        db.purge_challenges(moment - CHALLENGE_RETENTION)
    except Exception:
        logger.debug("login_passkey_purge_failed", exc_info=True)
    challenge = os.urandom(32)
    row_id = str(uuid.uuid4())
    db.insert_challenge(
        {
            "id": row_id,
            "purpose": purpose,
            "user_id": user_id,
            "challenge_hash": challenge_hash(challenge),
            "created_at": _iso(moment),
            "expires_at": _iso(moment + CHALLENGE_TTL),
        }
    )
    return row_id, challenge


def _take_challenge(
    db: PasskeyStore,
    challenge_id: str,
    purpose: str,
    credential: dict[str, Any],
    moment: datetime,
    *,
    user_id: str | None = None,
    message: str = LOGIN_FAILED_MESSAGE,
) -> bytes:
    """Valida y consume el reto (un solo uso). Devuelve el reto esperado."""
    try:
        uuid.UUID(str(challenge_id))
    except (ValueError, TypeError):
        raise PasskeyError("bad_challenge", message) from None
    row = db.get_challenge(str(challenge_id))
    if not row or row.get("purpose") != purpose or row.get("used_at"):
        raise PasskeyError("bad_challenge", message)
    if user_id is not None and str(row.get("user_id") or "") != str(user_id):
        raise PasskeyError("bad_challenge", message)
    if parse_ts(row.get("expires_at")) <= moment:
        raise PasskeyError("expired", message)
    challenge = client_challenge(credential)
    if challenge_hash(challenge) != str(row.get("challenge_hash") or ""):
        raise PasskeyError("bad_challenge", message)
    if not db.consume_challenge(str(challenge_id), moment):
        raise PasskeyError("bad_challenge", message)
    return challenge


# ---------------------------------------------------------------------------
# Registro (con sesión)
# ---------------------------------------------------------------------------


def status_for(user_id: str, store: PasskeyStore | None = None) -> dict[str, Any]:
    if not store_ready(store):
        return {"enabled": False, "has_passkey": False, "count": 0}
    db = store or default_store()
    count = len(db.list_credentials(user_id))
    return {"enabled": True, "has_passkey": count > 0, "count": count}


def registration_options(
    user_id: str,
    email: str,
    *,
    store: PasskeyStore | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    from webauthn import generate_registration_options, options_to_json
    from webauthn.helpers.structs import (
        AuthenticatorSelectionCriteria,
        PublicKeyCredentialDescriptor,
        ResidentKeyRequirement,
        UserVerificationRequirement,
    )

    if not store_ready(store):
        raise PasskeyUnavailable("login_passkey_unavailable")
    db = store or default_store()
    moment = now or _now()
    existing = db.list_credentials(user_id)
    if len(existing) >= MAX_PASSKEYS_PER_USER:
        raise PasskeyError("too_many_passkeys", "Ya tienes el máximo de huellas o caras activadas.")
    challenge_id, challenge = _new_challenge(db, PURPOSE_REGISTER, user_id, moment)
    options = generate_registration_options(
        rp_id=rp_id(),
        rp_name=RP_NAME,
        user_id=user_handle_bytes(user_id),
        user_name=email,
        user_display_name=email,
        challenge=challenge,
        timeout=120000,
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED,
            user_verification=UserVerificationRequirement.REQUIRED,
        ),
        exclude_credentials=[
            PublicKeyCredentialDescriptor(id=b64url_decode(str(row.get("credential_id") or "")))
            for row in existing
            if row.get("credential_id")
        ],
    )
    return {"challenge_id": challenge_id, "options": json.loads(options_to_json(options))}


def register(
    user_id: str,
    challenge_id: str,
    credential: dict[str, Any],
    *,
    label: str | None = None,
    store: PasskeyStore | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    from webauthn import verify_registration_response

    if not store_ready(store):
        raise PasskeyUnavailable("login_passkey_unavailable")
    db = store or default_store()
    moment = now or _now()
    challenge = _take_challenge(
        db,
        challenge_id,
        PURPOSE_REGISTER,
        credential,
        moment,
        user_id=user_id,
        message=REGISTER_FAILED_MESSAGE,
    )
    try:
        verified = verify_registration_response(
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=rp_id(),
            expected_origin=expected_origins(),
            require_user_verification=True,
        )
    except Exception as error:
        logger.info("login_passkey_register result=rejected reason=%s", type(error).__name__)
        raise PasskeyError("bad_credential", REGISTER_FAILED_MESSAGE) from None

    credential_id = b64url(verified.credential_id)
    if db.get_credential(credential_id):
        raise PasskeyError("already_registered", "Esta huella o cara ya estaba activada.")
    response = credential.get("response") if isinstance(credential, dict) else {}
    transports = response.get("transports") if isinstance(response, dict) else None
    db.insert_credential(
        {
            "id": str(uuid.uuid4()),
            "user_id": user_id,
            "credential_id": credential_id,
            "public_key": b64url(verified.credential_public_key),
            "sign_count": int(verified.sign_count or 0),
            "transports": [str(t)[:20] for t in transports][:8] if isinstance(transports, list) else [],
            "device_type": str(getattr(verified.credential_device_type, "value", "") or "")[:40] or None,
            "backed_up": bool(verified.credential_backed_up),
            "label": (label or "").strip()[:60] or None,
            "created_at": _iso(moment),
        }
    )
    logger.info("login_passkey_register result=ok")
    return {"status": "ok", "has_passkey": True}


# ---------------------------------------------------------------------------
# Entrar (sin sesión)
# ---------------------------------------------------------------------------


def login_options(*, store: PasskeyStore | None = None, now: datetime | None = None) -> dict[str, Any]:
    """Passkey descubrible: no pide correo, el teléfono ofrece la cuenta."""
    from webauthn import generate_authentication_options, options_to_json
    from webauthn.helpers.structs import UserVerificationRequirement

    if not store_ready(store):
        raise PasskeyUnavailable("login_passkey_unavailable")
    db = store or default_store()
    moment = now or _now()
    challenge_id, challenge = _new_challenge(db, PURPOSE_LOGIN, None, moment)
    options = generate_authentication_options(
        rp_id=rp_id(),
        challenge=challenge,
        timeout=120000,
        user_verification=UserVerificationRequirement.REQUIRED,
    )
    return {"challenge_id": challenge_id, "options": json.loads(options_to_json(options))}


@dataclass(frozen=True)
class PasskeyAccount:
    user_id: str


def authenticate(
    challenge_id: str,
    credential: dict[str, Any],
    *,
    store: PasskeyStore | None = None,
    now: datetime | None = None,
) -> PasskeyAccount:
    from webauthn import verify_authentication_response

    if not store_ready(store):
        raise PasskeyUnavailable("login_passkey_unavailable")
    db = store or default_store()
    moment = now or _now()
    credential_id = str((credential or {}).get("id") or (credential or {}).get("rawId") or "").strip()
    if not credential_id or len(credential_id) > 1400:
        raise PasskeyError("bad_credential", LOGIN_FAILED_MESSAGE)
    challenge = _take_challenge(db, challenge_id, PURPOSE_LOGIN, credential, moment)
    row = db.get_credential(credential_id)
    if not row:
        logger.info("login_passkey_login result=unknown_credential")
        raise PasskeyError("unknown_passkey", LOGIN_FAILED_MESSAGE)
    response = credential.get("response") if isinstance(credential, dict) else {}
    handle = response.get("userHandle") if isinstance(response, dict) else None
    if handle:
        try:
            same_user = b64url_decode(str(handle)) == user_handle_bytes(str(row.get("user_id")))
        except Exception:
            same_user = False
        if not same_user:
            raise PasskeyError("bad_credential", LOGIN_FAILED_MESSAGE)
    try:
        verified = verify_authentication_response(
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=rp_id(),
            expected_origin=expected_origins(),
            credential_public_key=b64url_decode(str(row.get("public_key") or "")),
            credential_current_sign_count=int(row.get("sign_count") or 0),
            require_user_verification=True,
        )
    except Exception as error:
        logger.info("login_passkey_login result=rejected reason=%s", type(error).__name__)
        raise PasskeyError("bad_credential", LOGIN_FAILED_MESSAGE) from None
    db.update_credential(
        str(row.get("id")),
        {"sign_count": int(verified.new_sign_count or 0), "last_used_at": _iso(moment)},
    )
    logger.info("login_passkey_login result=ok")
    return PasskeyAccount(user_id=str(row.get("user_id")))


def email_for_user(user_id: str, client: Any | None = None) -> str | None:
    """Correo de la cuenta en Supabase Auth (solo lectura)."""
    from app.database.supabase import get_supabase_client

    db = client or get_supabase_client()
    response = db.auth.admin.get_user_by_id(user_id)
    user = getattr(response, "user", None) or response
    email = getattr(user, "email", None)
    if email is None and isinstance(user, dict):
        email = user.get("email")
    clean = str(email or "").strip().lower()
    return clean if "@" in clean else None
