"""9.16 Bóveda cifrada de buzones para usuarios que regresan.

Problema que resuelve: cuando una cuenta se borra (limpieza por suscripción
vencida, borrado desde /admin) y el usuario vuelve, Yahoo ya no deja crear
otra contraseña de aplicación en muchas cuentas gratuitas. La bóveda guarda,
cifrada, la credencial del buzón para que el usuario que regresa, tras
confirmar su identidad con un código de 6 dígitos, recupere su conexión.

Reglas:
- Correo normalizado (strip + NFKC + minúsculas). Búsqueda por HMAC-SHA-256
  con una llave propia (VAULT_HMAC_KEY si existe; si no, derivada con HKDF de
  OAUTH_ENCRYPTION_KEY con otra etiqueta). Nunca se usa la llave cruda.
- Correo y credencial cifrados con AES-256-GCM (llave derivada con HKDF de
  OAUTH_ENCRYPTION_KEY, etiqueta distinta). Formato: versión(1) + nonce(12) +
  texto cifrado. El AAD ata cada valor a su fila (HMAC) y a su propósito.
- Nunca se registran correos, credenciales ni textos cifrados en los logs, y
  nunca se devuelve la credencial en una respuesta HTTP ni en un error.
- Pausar, cancelar o vencer la suscripción CONSERVA la fila. Solo
  ``purge_vault_record`` (usuario confirma «Eliminar cuenta») la borra, y deja
  un registro anónimo ``vault_purged`` en account_deletion_audit.
- Todo es de mejor esfuerzo para la conexión normal del buzón: si la tabla no
  existe (migración pendiente) o falta la llave, conectar el buzón sigue
  funcionando igual que hoy.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

logger = logging.getLogger(__name__)

VAULT_TABLE = "mailbox_account_vault"
AUDIT_TABLE = "account_deletion_audit"

CIPHER_VERSION = 1
CREDENTIAL_VERSION = 1
NONCE_BYTES = 12

VAULT_PROVIDERS = ("yahoo", "google", "microsoft", "other")
SUBSCRIPTION_STATUSES = ("active", "paused", "cancelled", "expired")

# Proveedor de communication_accounts -> proveedor de la bóveda.
_PROVIDER_MAP = {
    "yahoo": "yahoo",
    "google": "google",
    "gmail": "google",
    "gmail_imap": "google",
    "microsoft": "microsoft",
    "outlook": "microsoft",
    "icloud": "other",
    "aol": "other",
    "imap": "other",
}

# Campos de metadata que sí se guardan (nada que identifique al usuario).
_SAFE_METADATA_KEYS = ("protocol", "auth", "host", "port", "readonly")

_HKDF_SALT = b"donexto-mailbox-vault-916"
_ENC_INFO = b"donexto-vault-916-aes256gcm-v1"
_HMAC_INFO = b"donexto-vault-916-email-hmac-v1"

# Resultados estables para el frontend (nunca detalles del proveedor).
RESULT_REACTIVATED = "reactivated"
RESULT_RECONNECTION_REQUIRED = "reconnection_required"
RESULT_NO_HISTORY = "no_history"


class VaultUnavailable(RuntimeError):
    """Falta la llave o la bóveda está apagada."""


class VaultError(RuntimeError):
    """Error genérico de la bóveda. Nunca lleva datos sensibles."""


# ---------------------------------------------------------------------------
# Interruptor y llaves
# ---------------------------------------------------------------------------


def vault_enabled() -> bool:
    """MAILBOX_VAULT_ENABLED=false apaga la bóveda sin desplegar."""
    raw = os.getenv("MAILBOX_VAULT_ENABLED", "true").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def _base_secret() -> bytes:
    base = os.getenv("OAUTH_ENCRYPTION_KEY", "").strip()
    if len(base) < 32:
        raise VaultUnavailable("vault_key_missing")
    return base.encode("utf-8")


def _hkdf(material: bytes, info: bytes) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=_HKDF_SALT, info=info).derive(material)


def encryption_key() -> bytes:
    """Llave AES-256 derivada (nunca la llave cruda)."""
    return _hkdf(_base_secret(), _ENC_INFO)


def hmac_key() -> bytes:
    """Llave HMAC: VAULT_HMAC_KEY (32+) o derivada con otra etiqueta HKDF."""
    dedicated = os.getenv("VAULT_HMAC_KEY", "").strip()
    if len(dedicated) >= 32:
        return _hkdf(dedicated.encode("utf-8"), _HMAC_INFO)
    return _hkdf(_base_secret(), _HMAC_INFO)


def keys_ready() -> bool:
    if not vault_enabled():
        return False
    try:
        encryption_key()
        hmac_key()
    except VaultUnavailable:
        return False
    return True


# ---------------------------------------------------------------------------
# Normalización, HMAC y cifrado
# ---------------------------------------------------------------------------


def normalize_email(email: str | None) -> str:
    return unicodedata.normalize("NFKC", email or "").strip().lower()


def email_lookup_hmac(email: str) -> bytes:
    clean = normalize_email(email)
    return hmac.new(hmac_key(), b"email|" + clean.encode("utf-8"), hashlib.sha256).digest()


def hmac_matches(a: bytes, b: bytes) -> bool:
    return hmac.compare_digest(bytes(a), bytes(b))


def _aad(purpose: str, lookup: bytes, provider: str = "") -> bytes:
    return b"vault916|" + purpose.encode() + b"|" + bytes(lookup) + b"|" + provider.encode()


def encrypt_bytes(plaintext: bytes, aad: bytes, *, key: bytes | None = None) -> bytes:
    nonce = secrets.token_bytes(NONCE_BYTES)
    sealed = AESGCM(key or encryption_key()).encrypt(nonce, plaintext, aad)
    return bytes([CIPHER_VERSION]) + nonce + sealed


def decrypt_bytes(blob: bytes, aad: bytes, *, key: bytes | None = None) -> bytes:
    data = bytes(blob)
    if len(data) < 1 + NONCE_BYTES + 16 or data[0] != CIPHER_VERSION:
        raise VaultError("vault_cipher_invalid")
    try:
        return AESGCM(key or encryption_key()).decrypt(data[1 : 1 + NONCE_BYTES], data[1 + NONCE_BYTES :], aad)
    except InvalidTag:
        raise VaultError("vault_cipher_invalid") from None


def to_pg_bytea(value: bytes) -> str:
    """PostgREST recibe bytea como texto hex con prefijo x (formato hex de Postgres)."""
    return "\\x" + bytes(value).hex()


def from_pg_bytea(value: Any) -> bytes:
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value)
    text = str(value or "")
    if text.startswith("\\x"):
        return bytes.fromhex(text[2:])
    raise VaultError("vault_bytea_invalid")


def vault_provider(provider: str | None) -> str:
    return _PROVIDER_MAP.get((provider or "").strip().lower(), "other")


def build_credential_payload(
    *,
    source_provider: str,
    access_token: str,
    refresh_token: str | None = None,
    token_uri: str | None = None,
    scopes: list[str] | tuple[str, ...] | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    meta = {k: (metadata or {}).get(k) for k in _SAFE_METADATA_KEYS if k in (metadata or {})}
    kind = "app_password" if meta.get("auth") == "app_password" else "oauth"
    return {
        "v": CREDENTIAL_VERSION,
        "kind": kind,
        "source_provider": (source_provider or "").strip().lower(),
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_uri": token_uri,
        "scopes": list(scopes or []),
        "metadata": meta,
    }


# ---------------------------------------------------------------------------
# Almacenamiento
# ---------------------------------------------------------------------------


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _rows(response: Any) -> list[dict[str, Any]]:
    data = getattr(response, "data", None)
    if isinstance(data, list):
        return [row for row in data if isinstance(row, dict)]
    if isinstance(data, dict):
        return [data]
    return []


def _default_client() -> Any:
    from app.database.supabase import get_supabase_client

    return get_supabase_client()


def _is_unique_violation(error: Exception) -> bool:
    text = str(error)
    return "23505" in text or "duplicate key" in text.lower()


@dataclass(frozen=True)
class VaultRecord:
    """Fila de la bóveda sin descifrar. ``__repr__`` no muestra nada sensible."""

    id: str
    provider: str
    lookup: bytes
    email_ciphertext: bytes
    credential_ciphertext: bytes
    credential_version: int
    first_registered_at: str | None
    last_subscription_status: str
    reactivated_at: str | None

    def __repr__(self) -> str:  # nunca textos cifrados ni correo
        return f"VaultRecord(id={self.id!r}, provider={self.provider!r}, status={self.last_subscription_status!r})"

    def email(self) -> str:
        return decrypt_bytes(self.email_ciphertext, _aad("email", self.lookup)).decode("utf-8")

    def credential(self) -> dict[str, Any]:
        raw = decrypt_bytes(self.credential_ciphertext, _aad("credential", self.lookup, self.provider))
        return json.loads(raw.decode("utf-8"))


_SELECT = (
    "id,provider,email_lookup_hmac,email_ciphertext,credential_ciphertext,"
    "credential_version,first_registered_at,last_subscription_status,reactivated_at"
)


def _record_from_row(row: dict[str, Any]) -> VaultRecord:
    return VaultRecord(
        id=str(row.get("id")),
        provider=str(row.get("provider") or "other"),
        lookup=from_pg_bytea(row.get("email_lookup_hmac")),
        email_ciphertext=from_pg_bytea(row.get("email_ciphertext")),
        credential_ciphertext=from_pg_bytea(row.get("credential_ciphertext")),
        credential_version=int(row.get("credential_version") or 1),
        first_registered_at=row.get("first_registered_at"),
        last_subscription_status=str(row.get("last_subscription_status") or "active"),
        reactivated_at=row.get("reactivated_at"),
    )


def _ensure_ready() -> None:
    if not vault_enabled():
        raise VaultUnavailable("vault_disabled")
    encryption_key()
    hmac_key()


def find_vault_record(email: str, *, client: Any | None = None) -> VaultRecord | None:
    """Busca por HMAC del correo normalizado. Compara el HMAC en tiempo constante."""
    _ensure_ready()
    clean = normalize_email(email)
    if "@" not in clean:
        return None
    lookup = email_lookup_hmac(clean)
    db = client or _default_client()
    rows = _rows(db.table(VAULT_TABLE).select(_SELECT).eq("email_lookup_hmac", to_pg_bytea(lookup)).limit(1).execute())
    for row in rows:
        record = _record_from_row(row)
        if hmac_matches(record.lookup, lookup):
            return record
    return None


def _find_by_id(record_id: str, db: Any) -> VaultRecord | None:
    rows = _rows(db.table(VAULT_TABLE).select(_SELECT).eq("id", str(record_id)).limit(1).execute())
    return _record_from_row(rows[0]) if rows else None


def _resolve(email_or_id: str, db: Any) -> VaultRecord | None:
    value = (email_or_id or "").strip()
    if "@" in value:
        return find_vault_record(value, client=db)
    return _find_by_id(value, db) if value else None


def upsert_vault_record(
    email: str,
    provider: str,
    credential: dict[str, Any] | str,
    status: str = "active",
    *,
    client: Any | None = None,
    now: datetime | None = None,
) -> str:
    """Crea o actualiza la fila. Conserva ``first_registered_at`` en las actualizaciones.

    ``credential`` puede ser el payload de ``build_credential_payload`` o una
    contraseña de aplicación suelta. Devuelve solo el id de la fila.
    """
    _ensure_ready()
    clean = normalize_email(email)
    if "@" not in clean:
        raise VaultError("vault_invalid_email")
    if status not in SUBSCRIPTION_STATUSES:
        raise VaultError("vault_invalid_status")
    if isinstance(credential, str):
        credential = build_credential_payload(
            source_provider=provider,
            access_token=credential,
            metadata={"auth": "app_password"},
        )
    if not credential.get("access_token"):
        raise VaultError("vault_empty_credential")
    target_provider = provider if provider in VAULT_PROVIDERS else vault_provider(provider)
    lookup = email_lookup_hmac(clean)
    moment = now or _now()
    db = client or _default_client()
    secret_values = {
        "email_ciphertext": to_pg_bytea(encrypt_bytes(clean.encode("utf-8"), _aad("email", lookup))),
        "credential_ciphertext": to_pg_bytea(
            encrypt_bytes(
                json.dumps(credential, separators=(",", ":")).encode("utf-8"),
                _aad("credential", lookup, target_provider),
            )
        ),
        "credential_version": CREDENTIAL_VERSION,
        "provider": target_provider,
        "last_subscription_status": status,
        "last_subscription_at": _iso(moment),
    }
    for _attempt in range(2):
        existing = find_vault_record(clean, client=db)
        if existing:
            # Sin first_registered_at: la primera fecha de registro nunca cambia.
            db.table(VAULT_TABLE).update(secret_values).eq("id", existing.id).execute()
            return existing.id
        row_id = _new_id()
        try:
            db.table(VAULT_TABLE).insert(
                {"id": row_id, "email_lookup_hmac": to_pg_bytea(lookup), **secret_values}
            ).execute()
            return row_id
        except Exception as error:
            if not _is_unique_violation(error):
                raise VaultError("vault_write_failed") from None
            # Otra conexión ganó la carrera: se relee y se actualiza.
    raise VaultError("vault_write_failed")


def _new_id() -> str:
    import uuid

    return str(uuid.uuid4())


def update_subscription_status(
    email_or_id: str,
    status: str,
    *,
    client: Any | None = None,
    now: datetime | None = None,
) -> bool:
    """Registra el estado de la suscripción. NUNCA borra la fila (pausa/cancelación/vencimiento)."""
    _ensure_ready()
    if status not in SUBSCRIPTION_STATUSES:
        raise VaultError("vault_invalid_status")
    db = client or _default_client()
    record = _resolve(email_or_id, db)
    if record is None:
        return False
    db.table(VAULT_TABLE).update(
        {"last_subscription_status": status, "last_subscription_at": _iso(now or _now())}
    ).eq("id", record.id).execute()
    return True


def purge_vault_record(email_or_id: str, *, client: Any | None = None) -> dict[str, Any]:
    """Borra la fila (usuario confirmó «Eliminar cuenta») y deja un registro anónimo.

    Idempotente: si ya no existe, no hace nada y responde ``already_absent``.
    """
    _ensure_ready()
    db = client or _default_client()
    record = _resolve(email_or_id, db)
    if record is None:
        return {"status": "already_absent", "purged": False}
    db.table(VAULT_TABLE).delete().eq("id", record.id).execute()
    try:
        # returning="minimal": service_role solo tiene INSERT (no SELECT) en la auditoría.
        db.table(AUDIT_TABLE).insert(
            {"action": "vault_purged", "provider": record.provider}, returning="minimal"
        ).execute()
    except Exception:
        logger.warning("vault_purge_audit_failed")
    logger.info("vault_purged provider=%s", record.provider)
    return {"status": "purged", "purged": True}


# ---------------------------------------------------------------------------
# Reactivación
# ---------------------------------------------------------------------------


def _default_verifier(source_provider: str, email: str, secret: str) -> str:
    """LOGIN IMAP real con la contraseña de app. Devuelve la dirección verificada."""
    if source_provider == "yahoo":
        from app.services.yahoo_imap import verify_yahoo_app_login

        return verify_yahoo_app_login(email, secret)
    if source_provider == "gmail_imap":
        from app.services.gmail_imap import verify_gmail_imap_login

        return verify_gmail_imap_login(email, secret)
    if source_provider == "icloud":
        from app.services.icloud_imap import verify_icloud_login

        return verify_icloud_login(email, secret)
    if source_provider == "aol":
        from app.services.aol_imap import verify_aol_login

        return verify_aol_login(email, secret)
    raise VaultError("vault_provider_not_supported")


def _default_restorer(*, user_id: str, workspace_id: str, email: str, credential: dict[str, Any]) -> None:
    """Vuelve a guardar el buzón con la credencial (igual que al conectarlo)."""
    from app.services.oauth_storage import OAuthStorage

    storage = OAuthStorage()
    source = credential.get("source_provider") or "yahoo"
    account = storage.upsert_communication_account(
        provider=source,
        provider_account_id=email,
        email=email,
        display_name=email,
        workspace_id=workspace_id,
        connected_by_profile_id=user_id,
        status="active",
    )
    metadata = dict(credential.get("metadata") or {})
    metadata.update({"connected_by_profile_id": user_id, "workspace_id": workspace_id, "restored_from": "vault_916"})
    storage.save_credentials(
        account_id=account["id"],
        access_token=credential["access_token"],
        refresh_token=credential.get("refresh_token"),
        token_uri=credential.get("token_uri"),
        scopes=credential.get("scopes") or [],
        metadata=metadata,
    )


def reactivate_mailbox(
    email_or_id: str,
    *,
    user_id: str,
    workspace_id: str,
    client: Any | None = None,
    verifier: Callable[[str, str, str], str] | None = None,
    restorer: Callable[..., None] | None = None,
    now: datetime | None = None,
) -> dict[str, str]:
    """Descifra en memoria, verifica con el proveedor y restaura el buzón.

    Nunca devuelve la credencial. Si el proveedor la rechaza, responde
    ``reconnection_required`` sin detalles.
    """
    _ensure_ready()
    db = client or _default_client()
    record = _resolve(email_or_id, db)
    if record is None:
        return {"status": RESULT_NO_HISTORY}
    verify = verifier or _default_verifier
    restore = restorer or _default_restorer
    try:
        email = record.email()
        credential = record.credential()
    except Exception:
        logger.warning("vault_reactivate_decrypt_failed provider=%s", record.provider)
        return {"status": RESULT_RECONNECTION_REQUIRED}
    try:
        if credential.get("kind") != "app_password":
            # Los tokens OAuth se reconectan con el botón normal del proveedor.
            return {"status": RESULT_RECONNECTION_REQUIRED}
        secret = str(credential.get("access_token") or "")
        verified = normalize_email(verify(str(credential.get("source_provider") or ""), email, secret))
        if not verified or not hmac.compare_digest(verified.encode(), normalize_email(email).encode()):
            return {"status": RESULT_RECONNECTION_REQUIRED}
        restore(user_id=user_id, workspace_id=workspace_id, email=normalize_email(email), credential=credential)
    except Exception as error:
        # Solo el tipo de error, nunca su mensaje (podría llevar datos del proveedor).
        logger.info("vault_reactivate_rejected provider=%s kind=%s", record.provider, type(error).__name__)
        return {"status": RESULT_RECONNECTION_REQUIRED}
    finally:
        credential = {}
        secret = ""
    moment = _iso(now or _now())
    db.table(VAULT_TABLE).update(
        {"reactivated_at": moment, "last_subscription_status": "active", "last_subscription_at": moment}
    ).eq("id", record.id).execute()
    logger.info("vault_reactivated provider=%s", record.provider)
    return {"status": RESULT_REACTIVATED}


# ---------------------------------------------------------------------------
# Enganche con la conexión normal del buzón (mejor esfuerzo)
# ---------------------------------------------------------------------------


def vault_on_credentials_saved(
    *,
    account: dict[str, Any] | None,
    access_token: str | None,
    refresh_token: str | None,
    token_uri: str | None,
    scopes: list[str] | tuple[str, ...] | None,
    metadata: dict[str, Any] | None,
    client: Any | None = None,
) -> None:
    """Llamado tras guardar credenciales de un buzón. Nunca lanza errores."""
    try:
        if not account or not access_token or not keys_ready():
            return
        email = normalize_email(account.get("email") or account.get("provider_account_id"))
        if "@" not in email:
            return
        source = str(account.get("provider") or "")
        payload = build_credential_payload(
            source_provider=source,
            access_token=access_token,
            refresh_token=refresh_token,
            token_uri=token_uri,
            scopes=scopes,
            metadata=metadata,
        )
        if payload["kind"] == "oauth" and not refresh_token:
            # Renovación horaria de un token OAuth (sin refresh_token nuevo):
            # no se toca la bóveda para no perder el refresh_token guardado.
            return
        upsert_vault_record(email, vault_provider(source), payload, "active", client=client)
    except Exception as error:
        # Migración pendiente o fallo de red: el buzón ya quedó guardado.
        logger.warning("vault_upsert_skipped kind=%s", type(error).__name__)


def mark_status_best_effort(email: str | None, status: str, *, client: Any | None = None) -> None:
    """Para la limpieza y el borrado desde /admin: marca el estado, nunca borra."""
    try:
        if email and keys_ready():
            update_subscription_status(email, status, client=client)
    except Exception as error:
        logger.warning("vault_status_skipped kind=%s", type(error).__name__)
