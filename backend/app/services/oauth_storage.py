"""
Persistencia segura de cuentas y credenciales OAuth.

HMS AI Assistant
Sprint 1

Este servicio centraliza:

- Estados temporales OAuth.
- Cuentas de comunicación.
- Credenciales cifradas.
- Recuperación de conexiones después de reiniciar FastAPI.
- Desconexión de cuentas.

Proveedores previstos:

- google
- microsoft
- whatsapp
- imap

WhatsApp Personal y WhatsApp Business comparten el proveedor
"whatsapp" y se diferencian mediante metadata.account_type.
"""

from __future__ import annotations

import base64
import hashlib
import importlib
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

import logging
import threading

from cryptography.fernet import Fernet, InvalidToken


SUPPORTED_PROVIDERS = {
    "google",
    "microsoft",
    "whatsapp",
    "imap",
    "yahoo",
    "icloud",
    "gmail_imap",
    "aol",
}

ACTIVE_ACCOUNT_STATUSES = {
    "active",
}


_logger = logging.getLogger(__name__)


def _rows_of(response: Any) -> list[dict[str, Any]]:
    data = getattr(response, "data", None)
    if isinstance(data, list):
        return [row for row in data if isinstance(row, dict)]
    if isinstance(data, dict):
        return [data]
    return []


class OAuthStorageError(RuntimeError):
    """Error general de persistencia OAuth."""


class OAuthConfigurationError(OAuthStorageError):
    """Configuración incompleta o inválida."""


class OAuthStateError(OAuthStorageError):
    """Estado OAuth inválido, expirado o inexistente."""


class OAuthCredentialError(OAuthStorageError):
    """Credenciales inexistentes, corruptas o imposibles de descifrar."""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _to_iso(value: datetime | None) -> str | None:
    if value is None:
        return None

    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)

    return value.astimezone(timezone.utc).isoformat()


def _parse_datetime(value: Any) -> datetime | None:
    if value is None or value == "":
        return None

    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        normalized = value.replace("Z", "+00:00")
        parsed = datetime.fromisoformat(normalized)
    else:
        raise OAuthStorageError(
            f"Formato de fecha no compatible: {type(value).__name__}"
        )

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)

    return parsed.astimezone(timezone.utc)


def _normalize_oauth_state_prefix(state_prefix: str | None) -> str:
    """Normaliza intent/tenant y conserva el login_hint en base64.

    El correo de Continuar viaja como urlsafe-base64 después del marcador
    ``h`` (``encode_login_hint_in_state_prefix``). Esa cadena distingue
    mayúsculas: bajar todo el prefijo con ``.lower()`` la corrompe y el
    callback no recupera el correo, aunque coincida con Microsoft o Yahoo.
    """
    raw = (state_prefix or "").strip()
    if not raw:
        return ""

    # Import perezoso: yahoo_oauth no debe arrastrar este módulo al cargarse.
    from app.services.yahoo_oauth import HINT_STATE_MARKER

    marker = HINT_STATE_MARKER.lower()
    parts = raw.split(".")
    normalized: list[str] = []
    index = 0
    while index < len(parts):
        segment = parts[index]
        if segment.lower() == marker and index + 1 < len(parts):
            normalized.append(marker)
            normalized.append(parts[index + 1])
            index += 2
            continue
        normalized.append(segment.lower())
        index += 1
    return ".".join(normalized)


def _normalize_provider(provider: str) -> str:
    normalized = provider.strip().lower()

    aliases = {
        "gmail": "google",
        "google_workspace": "google",
        "outlook": "microsoft",
        "hotmail": "microsoft",
        "microsoft365": "microsoft",
        "office365": "microsoft",
        "whatsapp_business": "whatsapp",
        "whatsapp_personal": "whatsapp",
        "yahoo_mail": "yahoo",
        "ymail": "yahoo",
        "apple": "icloud",
        "icloud_mail": "icloud",
        "aol_mail": "aol",
        "aol_imap": "aol",
    }

    normalized = aliases.get(normalized, normalized)

    if normalized not in SUPPORTED_PROVIDERS:
        raise OAuthStorageError(
            f"Proveedor no compatible: {provider}. "
            f"Permitidos: {sorted(SUPPORTED_PROVIDERS)}"
        )

    return normalized


def _get_supabase_client() -> Any:
    """
    Obtiene el cliente definido en app.database.supabase.

    Admite estos nombres para conservar compatibilidad con la
    implementación actual del proyecto:

    - supabase
    - supabase_client
    - client
    - get_supabase_client()
    """

    module = importlib.import_module("app.database.supabase")

    getter = getattr(module, "get_supabase_client", None)
    if callable(getter):
        client = getter()
        if client is not None:
            return client

    for attribute_name in (
        "supabase",
        "supabase_client",
        "client",
    ):
        client = getattr(module, attribute_name, None)
        if client is not None:
            return client

    raise OAuthConfigurationError(
        "No se encontró el cliente Supabase en "
        "app.database.supabase. Debe exportarse como "
        "'supabase', 'supabase_client', 'client' o mediante "
        "'get_supabase_client()'."
    )


def _get_encryption_secret() -> str:
    secret = os.getenv("OAUTH_ENCRYPTION_KEY", "").strip()

    if not secret:
        raise OAuthConfigurationError(
            "Falta OAUTH_ENCRYPTION_KEY en las variables del servidor "
            "(Railway Variables). Genera un secreto de 32+ caracteres y "
            "haz Redeploy."
        )

    if len(secret) < 32:
        raise OAuthConfigurationError(
            "OAUTH_ENCRYPTION_KEY debe tener al menos 32 caracteres."
        )

    return secret


def _derive_fernet(secret: str) -> Fernet:
    """Deriva una clave Fernet (sha256 + base64) de un secreto de 32+ caracteres."""
    digest = hashlib.sha256(secret.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


# --------------------------------------------------------------------------
# Llavero versionado (opcional). Sin variables nuevas el comportamiento es
# idéntico al histórico: se cifra con OAUTH_ENCRYPTION_KEY y sin prefijo.
#
#   OAUTH_ENCRYPTION_KEYRING   "k2:<secreto>,k3:<secreto>"  (ids [a-z0-9]{1,16})
#   OAUTH_ENCRYPTION_ACTIVE_KEY_ID  id con el que se cifra lo nuevo ("k2").
#
# Formato versionado: "<id>$<token fernet>". Sin prefijo = versión legado
# (OAUTH_ENCRYPTION_KEY). El descifrado acepta ambos (estilo MultiFernet).
# --------------------------------------------------------------------------

KEY_VERSION_SEPARATOR = "$"
LEGACY_KEY_ID = "legacy"
_KEY_ID_RE = __import__("re").compile(r"^[a-z0-9]{1,16}$")


def _parse_keyring() -> dict[str, str]:
    raw = os.getenv("OAUTH_ENCRYPTION_KEYRING", "").strip()
    ring: dict[str, str] = {}
    if not raw:
        return ring
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        key_id, sep, secret = item.partition(":")
        key_id = key_id.strip().lower()
        secret = secret.strip()
        if not sep or not _KEY_ID_RE.match(key_id) or key_id == LEGACY_KEY_ID:
            raise OAuthConfigurationError("OAUTH_ENCRYPTION_KEYRING tiene un id inválido.")
        if len(secret) < 32:
            raise OAuthConfigurationError(
                f"La llave {key_id} de OAUTH_ENCRYPTION_KEYRING debe tener 32+ caracteres."
            )
        if key_id in ring:
            raise OAuthConfigurationError(f"Id de llave duplicado: {key_id}.")
        ring[key_id] = secret
    return ring


def _active_key_id() -> str:
    ring = _parse_keyring()  # valida el llavero aunque la activa sea legado
    active = os.getenv("OAUTH_ENCRYPTION_ACTIVE_KEY_ID", "").strip().lower()
    if not active or active == LEGACY_KEY_ID:
        return LEGACY_KEY_ID
    if active not in ring:
        raise OAuthConfigurationError(
            "OAUTH_ENCRYPTION_ACTIVE_KEY_ID no existe en OAUTH_ENCRYPTION_KEYRING."
        )
    return active


def _fernet_for(key_id: str) -> Fernet:
    if key_id == LEGACY_KEY_ID:
        return _derive_fernet(_get_encryption_secret())
    ring = _parse_keyring()
    if key_id not in ring:
        raise OAuthCredentialError(f"Llave {key_id} no disponible para descifrar.")
    return _derive_fernet(ring[key_id])


def _build_fernet() -> Fernet:
    """Compatibilidad: Fernet de la llave legado (OAUTH_ENCRYPTION_KEY)."""
    return _fernet_for(LEGACY_KEY_ID)


def key_version_of(value: str | None) -> str | None:
    """Versión de llave de un valor cifrado, sin descifrarlo (para auditorías)."""
    if not value:
        return None
    head, sep, _ = value.partition(KEY_VERSION_SEPARATOR)
    if sep and _KEY_ID_RE.match(head):
        return head
    return LEGACY_KEY_ID


def _encrypt(value: str | None) -> str | None:
    if value is None or value == "":
        return None

    key_id = _active_key_id()
    token = _fernet_for(key_id).encrypt(value.encode("utf-8")).decode("utf-8")
    if key_id == LEGACY_KEY_ID:
        return token
    return f"{key_id}{KEY_VERSION_SEPARATOR}{token}"


def _decrypt(value: str | None) -> str | None:
    if value is None or value == "":
        return None

    key_id = key_version_of(value)
    token = value.split(KEY_VERSION_SEPARATOR, 1)[1] if key_id != LEGACY_KEY_ID else value
    try:
        decrypted = _fernet_for(key_id).decrypt(token.encode("utf-8"))
        return decrypted.decode("utf-8")
    except InvalidToken as exc:
        raise OAuthCredentialError(
            "No fue posible descifrar las credenciales. "
            "Verifica que OAUTH_ENCRYPTION_KEY no haya cambiado."
        ) from exc


def reencrypt_value(value: str | None) -> tuple[str | None, bool]:
    """Re-cifra con la llave activa. Devuelve (valor, cambió). Idempotente."""
    if not value:
        return value, False
    if key_version_of(value) == _active_key_id():
        return value, False
    return _encrypt(_decrypt(value)), True


def _state_hash(raw_state: str) -> str:
    return hashlib.sha256(raw_state.encode("utf-8")).hexdigest()


LIVE_ACCOUNT_STATUSES = ("active", "needs_reauth")


def _address_key(email: str | None, provider_account_id: str) -> str:
    """Igual que la columna generada communication_accounts.address_key."""
    base = (email or "").strip(" ") or provider_account_id
    return base.strip(" ").lower()


def _is_unique_violation(error: Exception) -> bool:
    code = str(getattr(error, "code", "") or "")
    text = str(error)
    return code == "23505" or "23505" in text or "duplicate key" in text


def _first_row(response: Any) -> dict[str, Any] | None:
    data = getattr(response, "data", None)

    if not data:
        return None

    if isinstance(data, list):
        return data[0] if data else None

    if isinstance(data, dict):
        return data

    return None


_shared_client_lock = threading.Lock()
_shared_client: Any = None
_shared_client_key: tuple[Any, ...] | None = None


def _shared_supabase_client() -> Any:
    """Reutiliza un cliente Supabase de servicio por proceso para OAuthStorage."""
    global _shared_client, _shared_client_key

    if os.getenv("OAUTH_STORAGE_REUSE_CLIENT", "true").strip().lower() in {"0", "false", "no", "off"}:
        return _get_supabase_client()

    module = importlib.import_module("app.database.supabase")
    getter = getattr(module, "get_supabase_client", None)
    # Las pruebas y adaptadores pueden sustituir la fábrica: respetar esa sustitución.
    if not (
        getattr(getter, "__module__", "") == "app.database.supabase"
        and getattr(getter, "__name__", "") == "get_supabase_client"
    ):
        return _get_supabase_client()

    db_settings = getattr(module, "settings", None)
    key = (
        os.getpid(),
        str(getattr(db_settings, "supabase_url", "") or ""),
        str(getattr(db_settings, "supabase_secret_key", "") or ""),
    )
    with _shared_client_lock:
        if _shared_client is None or _shared_client_key != key:
            created = _get_supabase_client()
            _shared_client = created
            _shared_client_key = key
        return _shared_client


class OAuthStorage:
    """Servicio de persistencia multicanal."""

    def __init__(self, client: Any | None = None) -> None:
        self.client = client or _shared_supabase_client()

    # ========================================================
    # WORKSPACES
    # ========================================================

    def get_or_create_default_workspace(self) -> dict[str, Any]:
        """
        Obtiene o crea el workspace inicial.

        Durante el Sprint 1 usamos un workspace predeterminado.
        Posteriormente se asociará al usuario autenticado.
        """

        slug = os.getenv(
            "DEFAULT_WORKSPACE_SLUG",
            "hms-ai-assistant",
        ).strip()

        name = os.getenv(
            "DEFAULT_WORKSPACE_NAME",
            "Donexto",
        ).strip()

        existing_response = (
            self.client.table("workspaces")
            .select("*")
            .eq("slug", slug)
            .limit(1)
            .execute()
        )

        existing = _first_row(existing_response)

        if existing:
            return existing

        created_response = (
            self.client.table("workspaces")
            .insert(
                {
                    "name": name,
                    "slug": slug,
                    "status": "active",
                }
            )
            .execute()
        )

        created = _first_row(created_response)

        if not created:
            # Protege contra una creación concurrente.
            retry_response = (
                self.client.table("workspaces")
                .select("*")
                .eq("slug", slug)
                .limit(1)
                .execute()
            )

            created = _first_row(retry_response)

        if not created:
            raise OAuthStorageError(
                "No fue posible obtener o crear el workspace predeterminado."
            )

        return created

    # ========================================================
    # ESTADOS OAUTH
    # ========================================================

    def create_oauth_state(
        self,
        provider: str,
        ttl_minutes: int = 10,
        profile_id: str | UUID | None = None,
        workspace_id: str | UUID | None = None,
        return_to: str | None = None,
        state_prefix: str | None = None,
    ) -> str:
        """
        Crea y persiste un estado OAuth.

        Retorna el valor original que debe enviarse al proveedor.
        En Supabase solo se almacena su hash SHA-256.
        `state_prefix` viaja en el token (p. ej. login/signup) porque
        return_to se sanitiza a solo el origen. Intent y tenant se
        normalizan a minúsculas; el segmento base64 del correo de
        Continuar conserva su caja.
        """

        normalized_provider = _normalize_provider(provider)

        if ttl_minutes < 1 or ttl_minutes > 60:
            raise OAuthStateError(
                "La vigencia del estado OAuth debe estar entre 1 y 60 minutos."
            )

        self.delete_expired_oauth_states()

        raw_state = secrets.token_urlsafe(48)
        prefix = _normalize_oauth_state_prefix(state_prefix)
        if prefix:
            raw_state = f"{prefix}.{raw_state}"
        hashed_state = _state_hash(raw_state)
        expires_at = _utc_now() + timedelta(minutes=ttl_minutes)

        payload: dict[str, Any] = {
            "state": hashed_state,
            "provider": normalized_provider,
            "expires_at": _to_iso(expires_at),
        }

        if profile_id is not None:
            payload["profile_id"] = str(profile_id)

        if workspace_id is not None:
            payload["workspace_id"] = str(workspace_id)

        if return_to:
            payload["return_to"] = return_to.strip()[:2000]

        response = (
            self.client.table("oauth_states")
            .insert(payload)
            .execute()
        )

        if not getattr(response, "data", None):
            raise OAuthStateError(
                "Supabase no confirmó la creación del estado OAuth."
            )

        return raw_state

    def load_oauth_state(
        self,
        raw_state: str,
        provider: str,
    ) -> dict[str, Any]:
        """Lee el estado sin borrarlo. Así un callback duplicado no lo quema antes del token."""
        if not raw_state:
            raise OAuthStateError("El estado OAuth está vacío.")

        normalized_provider = _normalize_provider(provider)
        hashed_state = _state_hash(raw_state)

        response = (
            self.client.table("oauth_states")
            .select("*")
            .eq("state", hashed_state)
            .eq("provider", normalized_provider)
            .limit(1)
            .execute()
        )
        row = _first_row(response)
        if not row:
            raise OAuthStateError(
                "El estado OAuth no existe, ya fue utilizado o no corresponde "
                "al proveedor."
            )

        expires_at = _parse_datetime(row.get("expires_at"))
        if expires_at is None or expires_at <= _utc_now():
            self.delete_oauth_state(raw_state)
            raise OAuthStateError("El estado OAuth expiró.")
        return row

    def delete_oauth_state(self, raw_state: str) -> None:
        if not raw_state:
            return
        hashed_state = _state_hash(raw_state)
        (
            self.client.table("oauth_states")
            .delete()
            .eq("state", hashed_state)
            .execute()
        )

    def consume_oauth_state(
        self,
        raw_state: str,
        provider: str,
    ) -> dict[str, Any]:
        """
        Valida y elimina un estado OAuth.

        Un estado solo puede utilizarse una vez.
        """

        if not raw_state:
            raise OAuthStateError("El estado OAuth está vacío.")

        normalized_provider = _normalize_provider(provider)
        hashed_state = _state_hash(raw_state)

        response = (
            self.client.table("oauth_states")
            .select("*")
            .eq("state", hashed_state)
            .eq("provider", normalized_provider)
            .limit(1)
            .execute()
        )

        row = _first_row(response)

        if not row:
            raise OAuthStateError(
                "El estado OAuth no existe, ya fue utilizado o no corresponde "
                "al proveedor."
            )

        expires_at = _parse_datetime(row.get("expires_at"))

        # Se elimina aunque haya expirado para impedir reutilización.
        (
            self.client.table("oauth_states")
            .delete()
            .eq("state", hashed_state)
            .execute()
        )

        if expires_at is None or expires_at <= _utc_now():
            raise OAuthStateError("El estado OAuth expiró.")

        return row

    def delete_expired_oauth_states(self) -> int:
        now_iso = _to_iso(_utc_now())

        response = (
            self.client.table("oauth_states")
            .delete()
            .lt("expires_at", now_iso)
            .execute()
        )

        data = getattr(response, "data", None)
        return len(data) if isinstance(data, list) else 0

    # ========================================================
    # CUENTAS
    # ========================================================

    def upsert_communication_account(
        self,
        provider: str,
        provider_account_id: str,
        email: str | None = None,
        phone: str | None = None,
        display_name: str | None = None,
        avatar_url: str | None = None,
        workspace_id: str | UUID | None = None,
        connected_by_profile_id: str | UUID | None = None,
        status: str = "active",
    ) -> dict[str, Any]:
        normalized_provider = _normalize_provider(provider)

        provider_account_id = provider_account_id.strip()

        if not provider_account_id:
            raise OAuthStorageError(
                "provider_account_id es obligatorio."
            )

        if workspace_id is None:
            raise OAuthStorageError(
                "workspace_id es obligatorio para guardar una cuenta OAuth."
            )

        payload = {
            "workspace_id": str(workspace_id),
            "provider": normalized_provider,
            "provider_account_id": provider_account_id,
            "email": email,
            "phone": phone,
            "display_name": display_name,
            "avatar_url": avatar_url,
            "status": status,
            "connected_by_profile_id": (
                str(connected_by_profile_id)
                if connected_by_profile_id is not None
                else None
            ),
        }

        # Un buzón (proveedor + dirección normalizada) tiene como máximo una
        # fila viva (índice único parcial ux_comm_accounts_live_address). Al
        # reconectar se reutiliza esa fila, aunque viva en otro workspace
        # (p. ej. el usuario se borró y volvió a registrarse): se mueve en
        # lugar de crear un duplicado. Si dos conexiones simultáneas chocan
        # con el índice, la perdedora relee y actualiza la fila ganadora.
        last_error: Exception | None = None
        for _attempt in range(3):
            existing = self._find_reusable_account(
                normalized_provider,
                provider_account_id,
                _address_key(email, provider_account_id),
                str(workspace_id),
            )
            try:
                if existing:
                    saved = _first_row(
                        self.client.table("communication_accounts")
                        .update(payload)
                        .eq("id", existing["id"])
                        .execute()
                    )
                    if not saved:
                        raise OAuthStorageError(
                            "Supabase no confirmó la actualización de la cuenta."
                        )
                    if str(existing.get("workspace_id")) != str(workspace_id):
                        _logger.info(
                            "upsert_communication_account movida provider=%s",
                            normalized_provider,
                        )
                else:
                    saved = _first_row(
                        self.client.table("communication_accounts")
                        .insert(payload)
                        .execute()
                    )
                    if not saved:
                        raise OAuthStorageError(
                            "Supabase no confirmó la creación de la cuenta."
                        )
            except OAuthStorageError:
                raise
            except Exception as error:  # noqa: BLE001
                if not _is_unique_violation(error):
                    raise
                last_error = error
                _logger.info(
                    "upsert_communication_account carrera provider=%s reintento",
                    normalized_provider,
                )
                continue

            if status == "active":
                self.retire_orphan_duplicates(
                    normalized_provider, provider_account_id, str(saved["id"])
                )
            return saved

        raise OAuthStorageError(
            "No fue posible guardar la cuenta por conexiones simultáneas."
        ) from last_error

    def _find_reusable_account(
        self,
        provider: str,
        provider_account_id: str,
        address_key: str,
        workspace_id: str,
    ) -> dict[str, Any] | None:
        """Fila a reutilizar: primero la viva (active/needs_reauth), luego la
        del mismo workspace, luego la más reciente."""
        rows: dict[str, dict[str, Any]] = {}
        for column, value in (
            ("provider_account_id", provider_account_id),
            ("address_key", address_key),
        ):
            for row in _rows_of(
                self.client.table("communication_accounts")
                .select("*")
                .eq("provider", provider)
                .eq(column, value)
                .execute()
            ):
                if row.get("id"):
                    rows[str(row["id"])] = row
        if not rows:
            return None

        def rank(row: dict[str, Any]) -> tuple[int, int]:
            live = str(row.get("status")) in LIVE_ACCOUNT_STATUSES
            same = str(row.get("workspace_id")) == workspace_id
            return (0 if live else 1, 0 if same else 1)

        best = min(rank(r) for r in rows.values())
        same_rank = [r for r in rows.values() if rank(r) == best]
        # dentro del mismo rango, la más reciente
        return max(
            same_rank,
            key=lambda r: str(r.get("updated_at") or r.get("created_at") or ""),
        )

    def _workspace_has_active_members(self, workspace_id: str) -> bool:
        rows = _rows_of(
            self.client.table("workspace_members")
            .select("profile_id")
            .eq("workspace_id", workspace_id)
            .eq("status", "active")
            .is_("deleted_at", "null")
            .limit(1)
            .execute()
        )
        return bool(rows)

    def retire_orphan_duplicates(
        self,
        provider: str,
        provider_account_id: str,
        keep_account_id: str,
    ) -> list[str]:
        """Marca como ``superseded`` las copias activas del mismo buzón.

        Solo toca filas cuyo workspace ya no tiene miembros activos (restos de
        usuarios borrados). Nunca reasigna ni lee datos de otro workspace con
        miembros: eso mezclaría buzones entre personas distintas. No borra nada
        (mensajes, casos y credenciales quedan para la consolidación revisada).
        Best effort: un fallo aquí no rompe la conexión del usuario.
        """
        retired: list[str] = []
        try:
            rows = _rows_of(
                self.client.table("communication_accounts")
                .select("id,workspace_id")
                .eq("provider", _normalize_provider(provider))
                .eq("provider_account_id", provider_account_id)
                .eq("status", "active")
                .neq("id", keep_account_id)
                .execute()
            )
            for row in rows:
                account_id = str(row.get("id") or "")
                workspace_id = str(row.get("workspace_id") or "")
                if not account_id or not workspace_id:
                    continue
                if self._workspace_has_active_members(workspace_id):
                    continue
                self.client.table("communication_accounts").update(
                    {"status": "superseded"}
                ).eq("id", account_id).eq("status", "active").execute()
                retired.append(account_id)
        except Exception as error:  # noqa: BLE001 - best effort, sin PII
            _logger.warning(
                "retire_orphan_duplicates fallo provider=%s error=%s",
                provider,
                type(error).__name__,
            )
        if retired:
            _logger.info(
                "retire_orphan_duplicates provider=%s retired=%d",
                provider,
                len(retired),
            )
        return retired

    def get_account(
        self,
        account_id: str | UUID,
    ) -> dict[str, Any] | None:
        response = (
            self.client.table("communication_accounts")
            .select("*")
            .eq("id", str(account_id))
            .limit(1)
            .execute()
        )

        return _first_row(response)

    def get_active_account(
        self,
        provider: str,
        email: str | None = None,
        phone: str | None = None,
        workspace_id: str | UUID | None = None,
    ) -> dict[str, Any] | None:
        normalized_provider = _normalize_provider(provider)

        if workspace_id is None:
            raise OAuthStorageError(
                "workspace_id es obligatorio para buscar una cuenta activa."
            )

        query = (
            self.client.table("communication_accounts")
            .select("*")
            .eq("provider", normalized_provider)
            .eq("status", "active")
        )

        if workspace_id is not None:
            query = query.eq("workspace_id", str(workspace_id))

        if email:
            query = query.eq("email", email)

        if phone:
            query = query.eq("phone", phone)

        response = (
            query.order("updated_at", desc=True)
            .limit(1)
            .execute()
        )

        return _first_row(response)

    def list_accounts(
        self,
        provider: str | None = None,
        include_disconnected: bool = False,
        workspace_id: str | UUID | None = None,
    ) -> list[dict[str, Any]]:
        query = self.client.table("communication_accounts").select("*")

        if provider:
            query = query.eq(
                "provider",
                _normalize_provider(provider),
            )

        if workspace_id is not None:
            query = query.eq("workspace_id", str(workspace_id))

        if not include_disconnected:
            query = query.eq("status", "active")

        response = (
            query.order("created_at", desc=False)
            .execute()
        )

        data = getattr(response, "data", None)

        return data if isinstance(data, list) else []

    # ========================================================
    # CREDENCIALES
    # ========================================================

    def save_credentials(
        self,
        account_id: str | UUID,
        access_token: str,
        refresh_token: str | None = None,
        expires_at: datetime | str | None = None,
        token_uri: str | None = None,
        scopes: list[str] | tuple[str, ...] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """
        Guarda credenciales cifradas.

        Nunca se envían tokens en texto legible a Supabase.
        """

        account = self.get_account(account_id)

        if not account:
            raise OAuthCredentialError(
                f"No existe la cuenta {account_id}."
            )

        if not access_token:
            raise OAuthCredentialError(
                "El access token es obligatorio."
            )

        parsed_expiration = (
            _parse_datetime(expires_at)
            if expires_at is not None
            else None
        )

        existing_response = (
            self.client.table("oauth_credentials")
            .select("*")
            .eq("account_id", str(account_id))
            .limit(1)
            .execute()
        )

        existing = _first_row(existing_response)

        # Algunos proveedores no devuelven refresh_token en cada renovación.
        # Si no llega uno nuevo, se conserva el ya almacenado.
        encrypted_refresh_token: str | None

        if refresh_token:
            encrypted_refresh_token = _encrypt(refresh_token)
        elif existing:
            encrypted_refresh_token = existing.get("refresh_token")
        else:
            encrypted_refresh_token = None

        payload = {
            "account_id": str(account_id),
            "access_token": _encrypt(access_token),
            "refresh_token": encrypted_refresh_token,
            "expires_at": _to_iso(parsed_expiration),
            "token_uri": token_uri,
            "scopes": list(scopes or []),
            "metadata": metadata or {},
        }

        if existing:
            response = (
                self.client.table("oauth_credentials")
                .update(payload)
                .eq("account_id", str(account_id))
                .execute()
            )
        else:
            response = (
                self.client.table("oauth_credentials")
                .insert(payload)
                .execute()
            )

        saved = _first_row(response)

        if not saved:
            raise OAuthCredentialError(
                "Supabase no confirmó el guardado de las credenciales."
            )

        # 9.16: copia cifrada en la bóveda para usuarios que regresan.
        # Mejor esfuerzo: nunca rompe la conexión del buzón.
        from app.services.mailbox_vault import vault_on_credentials_saved

        vault_on_credentials_saved(
            account=account,
            access_token=access_token,
            refresh_token=refresh_token,
            token_uri=token_uri,
            scopes=list(scopes or []),
            metadata=metadata,
            client=self.client,
        )

        # No devolvemos los valores cifrados.
        return {
            "id": saved.get("id"),
            "account_id": saved.get("account_id"),
            "expires_at": saved.get("expires_at"),
            "token_uri": saved.get("token_uri"),
            "scopes": saved.get("scopes") or [],
            "metadata": saved.get("metadata") or {},
            "has_access_token": bool(saved.get("access_token")),
            "has_refresh_token": bool(saved.get("refresh_token")),
            "created_at": saved.get("created_at"),
            "updated_at": saved.get("updated_at"),
        }

    def get_credentials(
        self,
        account_id: str | UUID,
    ) -> dict[str, Any] | None:
        response = (
            self.client.table("oauth_credentials")
            .select("*")
            .eq("account_id", str(account_id))
            .limit(1)
            .execute()
        )

        row = _first_row(response)

        if not row:
            return None

        return {
            "id": row.get("id"),
            "account_id": row.get("account_id"),
            "access_token": _decrypt(row.get("access_token")),
            "refresh_token": _decrypt(row.get("refresh_token")),
            "expires_at": _parse_datetime(row.get("expires_at")),
            "token_uri": row.get("token_uri"),
            "scopes": row.get("scopes") or [],
            "metadata": row.get("metadata") or {},
            "created_at": row.get("created_at"),
            "updated_at": row.get("updated_at"),
        }

    def get_active_credentials(
        self,
        provider: str,
        email: str | None = None,
        phone: str | None = None,
        workspace_id: str | UUID | None = None,
    ) -> dict[str, Any] | None:
        account = self.get_active_account(
            provider=provider,
            email=email,
            phone=phone,
            workspace_id=workspace_id,
        )

        if not account:
            return None

        credentials = self.get_credentials(account["id"])

        if not credentials:
            return None

        return {
            "account": account,
            "credentials": credentials,
        }

    def credentials_are_expired(
        self,
        credentials: dict[str, Any],
        safety_seconds: int = 60,
    ) -> bool:
        expires_at = credentials.get("expires_at")

        if expires_at is None:
            return False

        parsed_expiration = _parse_datetime(expires_at)

        if parsed_expiration is None:
            return False

        return parsed_expiration <= (
            _utc_now() + timedelta(seconds=safety_seconds)
        )

    # ========================================================
    # DESCONEXIÓN
    # ========================================================

    def disconnect_account(
        self,
        account_id: str | UUID,
        delete_credentials: bool = True,
    ) -> bool:
        account = self.get_account(account_id)

        if not account:
            return False

        if delete_credentials:
            (
                self.client.table("oauth_credentials")
                .delete()
                .eq("account_id", str(account_id))
                .execute()
            )

        response = (
            self.client.table("communication_accounts")
            .update({"status": "disconnected"})
            .eq("id", str(account_id))
            .execute()
        )

        return bool(getattr(response, "data", None))


oauth_storage = OAuthStorage()
