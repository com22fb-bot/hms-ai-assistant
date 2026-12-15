"""Entrar a Donexto con un código de 6 dígitos enviado por correo.

Solo para cuentas que YA existen y ya tienen un buzón conectado (activo).
Entrar a la app y conectar el buzón son cosas separadas: este flujo abre la
misma sesión Supabase que abre hoy la conexión del buzón
(``_mint_session_from_link``), pero no lee, no reconecta y no toca la llave
del buzón guardada (``communication_accounts`` / ``oauth_credentials``).

Reglas:
- Código de 6 dígitos, caduca en 10 minutos, máximo 5 intentos, un solo uso.
- Máximo 3 envíos cada 15 minutos por correo y por IP (se cuentan también
  las solicitudes de correos sin cuenta, para no revelar cuáles existen).
- En la base solo se guardan hashes HMAC (correo, IP y código). El código y
  el correo nunca se escriben en los logs.
- Los códigos de acceso son datos de autenticación, no datos de correo: no
  dependen de ``HMS_DATA_MUTATIONS_ENABLED`` (igual que ``oauth_states``).
"""

from __future__ import annotations

import hashlib
import hmac
import html
import logging
import os
import re
import secrets
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol

logger = logging.getLogger(__name__)

TABLE = "login_email_codes"
CODE_TTL = timedelta(minutes=10)
MAX_ATTEMPTS = 5
SEND_WINDOW = timedelta(minutes=15)
MAX_SENDS_PER_WINDOW = 3
RETENTION = timedelta(days=2)

_KEY_LABEL = b"donexto-login-email-code-v1"

GENERIC_SENT_MESSAGE = (
    "Si este correo tiene una cuenta Donexto con buzón conectado, te enviamos "
    "un código de 6 dígitos. Revisa tu bandeja de entrada y la de spam."
)
BAD_CODE_MESSAGE = "El código no es correcto o ya caducó. Revísalo o pide uno nuevo."
TOO_MANY_ATTEMPTS_MESSAGE = "Demasiados intentos con este código. Pide un código nuevo."
RATE_LIMITED_MESSAGE = "Ya pediste varios códigos. Espera unos minutos y vuelve a intentarlo."


class LoginCodeError(RuntimeError):
    """Fallo esperado del flujo; ``code`` es estable para el frontend."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class LoginCodeUnavailable(RuntimeError):
    """La tabla o la llave no están listas: el flujo queda apagado."""


# ---------------------------------------------------------------------------
# Llave y hashes
# ---------------------------------------------------------------------------


def _hash_key() -> bytes:
    """LOGIN_CODE_SECRET si existe; si no, derivada de OAUTH_ENCRYPTION_KEY.

    No hace falta un secreto nuevo para publicar. Si se rota la llave, los
    códigos pendientes dejan de valer (caducan en 10 minutos de todos modos).
    """
    dedicated = os.getenv("LOGIN_CODE_SECRET", "").strip()
    if len(dedicated) >= 32:
        return hmac.new(dedicated.encode("utf-8"), _KEY_LABEL, hashlib.sha256).digest()
    base = os.getenv("OAUTH_ENCRYPTION_KEY", "").strip()
    if len(base) >= 32:
        return hmac.new(base.encode("utf-8"), _KEY_LABEL, hashlib.sha256).digest()
    raise LoginCodeUnavailable("login_code_secret_missing")


def _digest(kind: str, value: str) -> str:
    material = f"{kind}|{value}".encode("utf-8")
    return hmac.new(_hash_key(), material, hashlib.sha256).hexdigest()


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def email_hash(email: str) -> str:
    return _digest("email", normalize_email(email))


def ip_hash(ip: str) -> str:
    return _digest("ip", (ip or "unknown").strip()[:80])


def code_hash(row_id: str, email: str, code: str) -> str:
    return _digest("code", f"{row_id}|{normalize_email(email)}|{code}")


def new_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def clean_code(raw: str) -> str:
    return re.sub(r"\D", "", raw or "")


def log_ref(value_hash: str) -> str:
    """Referencia corta para logs (nunca el correo)."""
    return value_hash[:10]


# ---------------------------------------------------------------------------
# Almacenamiento
# ---------------------------------------------------------------------------


class LoginCodeStore(Protocol):
    def count_since(self, column: str, value: str, since: datetime) -> int: ...

    def insert(self, row: dict[str, Any]) -> None: ...

    def supersede_pending(self, email_hash_value: str) -> None: ...

    def latest_pending(self, email_hash_value: str) -> dict[str, Any] | None: ...

    def update(self, row_id: str, values: dict[str, Any], *, only_if_status: str | None = None) -> bool: ...

    def purge_before(self, before: datetime) -> None: ...


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def parse_ts(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = str(value or "").strip().replace("Z", "+00:00")
    parsed = datetime.fromisoformat(text)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


class SupabaseLoginCodeStore:
    """Tabla ``public.login_email_codes`` (RLS activo, solo service role)."""

    def __init__(self, client: Any) -> None:
        self.client = client

    def _table(self) -> Any:
        return self.client.table(TABLE)

    def count_since(self, column: str, value: str, since: datetime) -> int:
        response = (
            self._table()
            .select("id", count="exact")
            .eq(column, value)
            .gte("created_at", _iso(since))
            .execute()
        )
        count = getattr(response, "count", None)
        if count is None:
            data = getattr(response, "data", None) or []
            return len(data)
        return int(count)

    def insert(self, row: dict[str, Any]) -> None:
        self._table().insert(row).execute()

    def supersede_pending(self, email_hash_value: str) -> None:
        (
            self._table()
            .update({"status": "superseded"})
            .eq("email_hash", email_hash_value)
            .eq("status", "pending")
            .execute()
        )

    def latest_pending(self, email_hash_value: str) -> dict[str, Any] | None:
        response = (
            self._table()
            .select("id,email_hash,code_hash,expires_at,attempts,status,created_at")
            .eq("email_hash", email_hash_value)
            .eq("status", "pending")
            .order("created_at", desc=True)
            .limit(1)
            .execute()
        )
        data = getattr(response, "data", None) or []
        return data[0] if data and isinstance(data[0], dict) else None

    def update(self, row_id: str, values: dict[str, Any], *, only_if_status: str | None = None) -> bool:
        query = self._table().update(values).eq("id", row_id)
        if only_if_status:
            query = query.eq("status", only_if_status)
        response = query.execute()
        data = getattr(response, "data", None)
        if data is None:
            return True
        return bool(data)

    def purge_before(self, before: datetime) -> None:
        self._table().delete().lt("created_at", _iso(before)).execute()


_ready_cache: dict[str, float] = {}
_READY_TTL_SECONDS = 300.0


def default_store() -> LoginCodeStore:
    from app.database.supabase import get_supabase_client

    return SupabaseLoginCodeStore(get_supabase_client())


def feature_enabled() -> bool:
    """Interruptor: LOGIN_EMAIL_CODE_ENABLED=false apaga el flujo sin desplegar."""
    raw = os.getenv("LOGIN_EMAIL_CODE_ENABLED", "true").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def store_ready(store: LoginCodeStore | None = None) -> bool:
    """True si la llave existe y la tabla responde (caché de 5 minutos)."""
    if not feature_enabled():
        return False
    try:
        _hash_key()
    except LoginCodeUnavailable:
        return False
    now = time.monotonic()
    cached = _ready_cache.get("ok")
    if cached and now - cached < _READY_TTL_SECONDS:
        return True
    try:
        (store or default_store()).count_since(
            "email_hash", "probe", datetime.now(timezone.utc)
        )
    except Exception:
        logger.warning("login_code_store_unavailable (¿falta la migración?)")
        return False
    _ready_cache["ok"] = now
    return True


# ---------------------------------------------------------------------------
# Elegibilidad: cuenta existente + buzón conectado
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class EligibleAccount:
    user_id: str
    email: str


def find_eligible_account(email: str, client: Any | None = None) -> EligibleAccount | None:
    """Cuenta Donexto existente con al menos un buzón activo. Solo lectura."""
    from app.database.supabase import get_supabase_client
    from app.security.identity import MAILBOX_PROVIDERS
    from app.services.yahoo_session import _find_user_by_email

    clean = normalize_email(email)
    if "@" not in clean:
        return None
    db = client or get_supabase_client()
    user = _find_user_by_email(db, clean)
    user_id = str(user.get("id") or "").strip()
    if not user_id:
        return None

    members = (
        db.table("workspace_members")
        .select("workspace_id")
        .eq("profile_id", user_id)
        .eq("status", "active")
        .execute()
    )
    workspace_ids = [
        str(row.get("workspace_id"))
        for row in (getattr(members, "data", None) or [])
        if isinstance(row, dict) and row.get("workspace_id")
    ]
    if not workspace_ids:
        return None
    accounts = (
        db.table("communication_accounts")
        .select("id")
        .in_("workspace_id", workspace_ids)
        .in_("provider", MAILBOX_PROVIDERS)
        .eq("status", "active")
        .limit(1)
        .execute()
    )
    if not (getattr(accounts, "data", None) or []):
        return None
    return EligibleAccount(user_id=user_id, email=clean)


def email_code_available(email: str) -> bool:
    """Para /auth/login/resolve: ofrecer «Enviarme un código» o no."""
    try:
        if not store_ready():
            return False
        return find_eligible_account(email) is not None
    except Exception:
        logger.warning("login_code_eligibility_failed", exc_info=True)
        return False


# ---------------------------------------------------------------------------
# Correo
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _CodeTemplate:
    subject: str
    lead: str
    expires: str
    note: str


_TEMPLATES: dict[str, _CodeTemplate] = {
    "es": _CodeTemplate(
        subject="Tu código para entrar a Donexto",
        lead="Escribe este código en la pantalla de Donexto para entrar:",
        expires="Vale 10 minutos y sirve una sola vez.",
        note=(
            "Si no lo pediste tú, ignora este correo: sin el código nadie puede "
            "entrar. Este código no conecta ni cambia tu buzón."
        ),
    ),
    "en": _CodeTemplate(
        subject="Your Donexto sign-in code",
        lead="Type this code on the Donexto screen to sign in:",
        expires="It is valid for 10 minutes and works only once.",
        note=(
            "If you did not request it, ignore this email: nobody can sign in "
            "without the code. This code does not connect or change your mailbox."
        ),
    ),
    "fr": _CodeTemplate(
        subject="Votre code de connexion Donexto",
        lead="Saisissez ce code sur l'écran Donexto pour vous connecter :",
        expires="Il est valable 10 minutes et ne sert qu'une fois.",
        note=(
            "Si vous ne l'avez pas demandé, ignorez cet e-mail : personne ne peut "
            "se connecter sans le code. Ce code ne connecte ni ne modifie votre boîte."
        ),
    ),
    "it": _CodeTemplate(
        subject="Il tuo codice di accesso a Donexto",
        lead="Scrivi questo codice nella schermata di Donexto per entrare:",
        expires="Vale 10 minuti e si usa una sola volta.",
        note=(
            "Se non l'hai richiesto, ignora questa email: senza il codice nessuno "
            "può entrare. Questo codice non collega né modifica la tua casella."
        ),
    ),
    "pt": _CodeTemplate(
        subject="Seu código para entrar no Donexto",
        lead="Digite este código na tela do Donexto para entrar:",
        expires="Vale por 10 minutos e funciona uma só vez.",
        note=(
            "Se você não pediu, ignore este e-mail: ninguém entra sem o código. "
            "Este código não conecta nem altera sua caixa de correio."
        ),
    ),
}


def code_email(code: str, language: str | None) -> tuple[str, str, str]:
    """(asunto, texto, html). El código no va en el asunto."""
    from app.services.donexto_verification_email import normalize_language

    template = _TEMPLATES[normalize_language(language)]
    text = (
        f"{template.lead}\n\n    {code}\n\n{template.expires}\n\n{template.note}\n\n"
        "Donexto · https://app.donexto.com\n"
    )
    safe = {key: html.escape(value) for key, value in template.__dict__.items()}
    body_html = (
        "<!DOCTYPE html><html><head><meta charset=\"utf-8\">"
        f"<title>{safe['subject']}</title></head>"
        '<body style="margin:0;padding:24px;background:#f4f1ea;font-family:Arial,Helvetica,sans-serif;">'
        '<table role="presentation" width="100%" style="max-width:560px;margin:0 auto;'
        'background:#ffffff;border:1px solid #e6e1d6;border-radius:16px;">'
        '<tr><td style="padding:28px 32px 0;">'
        '<p style="margin:0;font-size:13px;letter-spacing:0.14em;text-transform:uppercase;'
        'color:#0b6e66;font-weight:bold;">Donexto</p>'
        f'<h1 style="margin:12px 0 0;font-size:22px;color:#102027;">{safe["subject"]}</h1>'
        f'<p style="margin:16px 0 0;font-size:16px;color:#24343a;">{safe["lead"]}</p>'
        "</td></tr>"
        '<tr><td align="center" style="padding:24px 32px;">'
        '<p style="margin:0;font-size:36px;letter-spacing:0.3em;font-weight:bold;'
        f'color:#0b6e66;font-family:Consolas,Menlo,monospace;">{html.escape(code)}</p>'
        f'<p style="margin:12px 0 0;font-size:14px;color:#24343a;">{safe["expires"]}</p>'
        "</td></tr>"
        f'<tr><td style="padding:0 32px 28px;font-size:13px;color:#5c6b70;">{safe["note"]}</td></tr>'
        "</table></body></html>"
    )
    return template.subject, text, body_html


def deliver_code(email: str, code: str, language: str | None) -> bool:
    """Envía con el mismo transporte que el correo de verificación (SMTP o Resend)."""
    from app.services.support_notify import send_transactional_email

    subject, text, body_html = code_email(code, language)
    return send_transactional_email(email, subject, text, html=body_html)


# ---------------------------------------------------------------------------
# Flujo
# ---------------------------------------------------------------------------


def _now() -> datetime:
    return datetime.now(timezone.utc)


def request_code(
    email: str,
    ip: str,
    *,
    language: str | None = None,
    store: LoginCodeStore | None = None,
    eligibility=find_eligible_account,
    sender=deliver_code,
    now: datetime | None = None,
) -> dict[str, str]:
    """Respuesta siempre genérica; solo cuentas elegibles reciben correo."""
    clean = normalize_email(email)
    db = store or default_store()
    moment = now or _now()
    if not store_ready(db):
        raise LoginCodeUnavailable("login_code_unavailable")

    e_hash = email_hash(clean)
    i_hash = ip_hash(ip)
    since = moment - SEND_WINDOW
    if (
        db.count_since("email_hash", e_hash, since) >= MAX_SENDS_PER_WINDOW
        or db.count_since("ip_hash", i_hash, since) >= MAX_SENDS_PER_WINDOW
    ):
        logger.info("login_code_rate_limited ref=%s", log_ref(e_hash))
        raise LoginCodeError("rate_limited", RATE_LIMITED_MESSAGE)

    try:
        db.purge_before(moment - RETENTION)
    except Exception:
        logger.debug("login_code_purge_failed", exc_info=True)

    row_id = str(uuid.uuid4())
    base_row = {
        "id": row_id,
        "email_hash": e_hash,
        "ip_hash": i_hash,
        "created_at": _iso(moment),
        "expires_at": _iso(moment + CODE_TTL),
        "attempts": 0,
    }

    account = None
    if "@" in clean:
        try:
            account = eligibility(clean)
        except Exception:
            logger.warning("login_code_eligibility_failed ref=%s", log_ref(e_hash), exc_info=True)
            account = None

    if account is None:
        # Se registra igual para que el límite de envíos no revele nada.
        db.insert({**base_row, "status": "ignored", "code_hash": None})
        logger.info("login_code_request ref=%s result=generic", log_ref(e_hash))
        return {"status": "sent", "message": GENERIC_SENT_MESSAGE}

    code = new_code()
    db.supersede_pending(e_hash)
    db.insert({**base_row, "status": "pending", "code_hash": code_hash(row_id, clean, code)})
    try:
        delivered = sender(clean, code, language)
    except Exception:
        delivered = False
        logger.error("login_code_delivery_failed ref=%s", log_ref(e_hash))
    if not delivered:
        db.update(row_id, {"status": "failed"}, only_if_status="pending")
        logger.error("login_code_delivery_failed ref=%s transport=none_or_error", log_ref(e_hash))
    else:
        logger.info("login_code_request ref=%s result=sent", log_ref(e_hash))
    return {"status": "sent", "message": GENERIC_SENT_MESSAGE}


def verify_code(
    email: str,
    code: str,
    *,
    store: LoginCodeStore | None = None,
    eligibility=find_eligible_account,
    now: datetime | None = None,
) -> EligibleAccount:
    """Valida el código y lo consume. No abre sesión (eso lo hace el endpoint)."""
    clean = normalize_email(email)
    digits = clean_code(code)
    db = store or default_store()
    moment = now or _now()
    if not store_ready(db):
        raise LoginCodeUnavailable("login_code_unavailable")
    if "@" not in clean or len(digits) != 6:
        raise LoginCodeError("bad_code", BAD_CODE_MESSAGE)

    e_hash = email_hash(clean)
    row = db.latest_pending(e_hash)
    if not row:
        raise LoginCodeError("bad_code", BAD_CODE_MESSAGE)
    row_id = str(row.get("id"))
    if parse_ts(row.get("expires_at")) <= moment:
        db.update(row_id, {"status": "expired"}, only_if_status="pending")
        raise LoginCodeError("expired", BAD_CODE_MESSAGE)
    attempts = int(row.get("attempts") or 0)
    if attempts >= MAX_ATTEMPTS:
        db.update(row_id, {"status": "locked"}, only_if_status="pending")
        raise LoginCodeError("too_many_attempts", TOO_MANY_ATTEMPTS_MESSAGE)

    expected = str(row.get("code_hash") or "")
    given = code_hash(row_id, clean, digits)
    if not expected or not hmac.compare_digest(expected, given):
        attempts += 1
        values: dict[str, Any] = {"attempts": attempts}
        if attempts >= MAX_ATTEMPTS:
            values["status"] = "locked"
        db.update(row_id, values, only_if_status="pending")
        logger.info("login_code_verify ref=%s result=bad attempts=%d", log_ref(e_hash), attempts)
        if attempts >= MAX_ATTEMPTS:
            raise LoginCodeError("too_many_attempts", TOO_MANY_ATTEMPTS_MESSAGE)
        raise LoginCodeError("bad_code", BAD_CODE_MESSAGE)

    # Un solo uso: solo gana quien cambia pending -> used.
    if not db.update(
        row_id,
        {"status": "used", "consumed_at": _iso(moment), "attempts": attempts + 1},
        only_if_status="pending",
    ):
        raise LoginCodeError("bad_code", BAD_CODE_MESSAGE)

    account = eligibility(clean)
    if account is None:
        # La cuenta perdió el buzón entre el envío y la validación.
        raise LoginCodeError("bad_code", BAD_CODE_MESSAGE)
    logger.info("login_code_verify ref=%s result=ok", log_ref(e_hash))
    return account
