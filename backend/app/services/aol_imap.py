"""AOL Mail por IMAP, solo lectura, con contraseña de aplicación.

AOL (familia Yahoo) no entrega a Donexto un alcance OAuth de correo. El acceso
autorizado es una contraseña de aplicación generada en
https://login.aol.com/account/security, distinta de la contraseña de la cuenta.

Host: imap.aol.com:993 SSL.
Usuario: el correo completo. Dominios de AOL Mail (AOL Help):
aol.com, aim.com, verizon.net, netscape.net, netscape.com, cs.com,
compuserve.com, aol.co.uk y aol.ca.
Los dominios de Yahoo (yahoo.*, ymail.com, rocketmail.com) siguen en el
conector de Yahoo (imap.mail.yahoo.com).
"""

from __future__ import annotations

import imaplib
import re
import socket
from typing import Any

from app.services.icloud_imap import IcloudImapError
from app.services.imap_mail import (
    ImapMailError,
    address_matches,
    examine_mailbox,
    list_inbox_messages,
    normalize_imap_address,
    open_imap_client,
    scrub_secret,
)
from app.services.imap_provider import AOL_IMAP


class AolImapError(IcloudImapError):
    """Fallo claro al conectar o leer AOL Mail.

    Hereda de ``IcloudImapError`` para que el pipeline de contraseña de app
    (importación guiada, sync) lo trate igual que iCloud y Gmail IMAP.
    """


_APP_PASSWORD = re.compile(r"^[A-Za-z0-9]{16}$")

AOL_DOMAINS_TEXT = (
    "@aol.com, @aim.com, @verizon.net, @netscape.net, @netscape.com, "
    "@cs.com, @compuserve.com, @aol.co.uk o @aol.ca"
)

_MSG_WRONG = (
    "AOL no aceptó esa contraseña de aplicación. "
    "Revísala o genera otra en login.aol.com/account/security."
)
_MSG_APP = (
    "AOL no acepta la contraseña normal de tu cuenta. "
    "Donexto solo usa una contraseña de aplicación de 16 caracteres. "
    "Genérala en login.aol.com/account/security > Generar contraseña de aplicación."
)
_MSG_ADDRESS = f"Indica el correo completo de AOL Mail ({AOL_DOMAINS_TEXT})."
_MSG_NETWORK = (
    "No hubo respuesta de AOL (imap.aol.com:993). "
    "Revisa la red e inténtalo de nuevo."
)


def normalize_aol_address(address: str) -> str:
    return normalize_imap_address(address)


def normalize_aol_app_password(raw: str) -> str:
    """AOL muestra la contraseña de aplicación en grupos; se envían los 16
    caracteres sin espacios. Otras claves se respetan tal cual."""
    cleaned = (raw or "").strip().replace("\u00a0", " ")
    compact = re.sub(r"[\s-]+", "", cleaned)
    if _APP_PASSWORD.fullmatch(compact):
        return compact
    return cleaned


def looks_like_aol_app_password(raw: str) -> bool:
    compact = re.sub(r"[\s-]+", "", (raw or "").strip())
    return bool(_APP_PASSWORD.fullmatch(compact))


def is_aol_address(address: str) -> bool:
    return address_matches(AOL_IMAP, address)


def classify_aol_auth_error(error_text: str, submitted: str) -> AolImapError:
    """Traduce el rechazo de AOL a un error que el usuario puede seguir."""
    text = scrub_secret(error_text or "", submitted).lower()
    if any(
        token in text
        for token in (
            "invalid",
            "authenticationfailed",
            "authentication failed",
            "auth failed",
            "login failed",
            "authenticate",
            "credentials",
            "password",
        )
    ):
        if looks_like_aol_app_password(submitted):
            return AolImapError(_MSG_WRONG, code="wrong_password")
        return AolImapError(_MSG_APP, code="app_password_required")
    return AolImapError(
        scrub_secret(
            f"AOL IMAP no pudo autenticar. {error_text}".strip(),
            submitted,
        ),
        code="imap_failed",
    )


def _validate_pair(address: str, app_password: str) -> tuple[str, str]:
    address = normalize_aol_address(address)
    app_password = normalize_aol_app_password(app_password)
    if not address or "@" not in address or not is_aol_address(address):
        raise AolImapError(_MSG_ADDRESS, code="invalid_address")
    if len(app_password) < 8:
        raise AolImapError(_MSG_APP, code="app_password_required")
    return address, app_password


def open_aol_client(
    address: str,
    app_password: str,
    *,
    timeout: int = 45,
) -> imaplib.IMAP4_SSL:
    address, app_password = _validate_pair(address, app_password)
    try:
        return open_imap_client(
            AOL_IMAP,
            address,
            app_password,
            timeout=timeout,
            oauth=False,
        )
    except AolImapError:
        raise
    except ImapMailError as error:
        if error.code == "network":
            raise AolImapError(_MSG_NETWORK, code="network") from error
        raise classify_aol_auth_error(str(error), app_password) from error
    except imaplib.IMAP4.error as error:
        raise classify_aol_auth_error(str(error), app_password) from error
    except (TimeoutError, socket.timeout, OSError) as error:
        raise AolImapError(_MSG_NETWORK, code="network") from error


def verify_aol_login(address: str, app_password: str) -> str:
    """LOGIN real y EXAMINE del INBOX (solo lectura). Devuelve el correo normalizado."""
    address, app_password = _validate_pair(address, app_password)
    try:
        client = open_aol_client(address, app_password)
        try:
            examine_mailbox(client, "INBOX")
        finally:
            try:
                client.logout()
            except Exception:
                pass
    except AolImapError:
        raise
    except ImapMailError as error:
        raise AolImapError(scrub_secret(str(error), app_password), code=error.code) from error
    except Exception as error:
        raise AolImapError(
            scrub_secret(f"Error al conectar con AOL: {error}", app_password),
            code="imap_failed",
        ) from error
    return address


def list_aol_messages(
    address: str,
    app_password: str,
    *,
    max_results: int = 20,
) -> list[dict[str, Any]]:
    address, app_password = _validate_pair(address, app_password)
    try:
        return list_inbox_messages(
            AOL_IMAP,
            address,
            app_password,
            max_results=max_results,
            oauth=False,
            labels=["AOL", "INBOX"],
        )
    except AolImapError:
        raise
    except imaplib.IMAP4.error as error:
        raise classify_aol_auth_error(str(error), app_password) from error
    except ImapMailError as error:
        if error.code == "network":
            raise AolImapError(_MSG_NETWORK, code="network") from error
        if error.code in {"auth_failed", "oauth_rejected"}:
            raise classify_aol_auth_error(str(error), app_password) from error
        raise AolImapError(
            scrub_secret(str(error), app_password),
            code=error.code,
        ) from error
    except Exception as error:
        raise AolImapError(
            scrub_secret(
                f"No fue posible leer correos de AOL: {error}",
                app_password,
            ),
            code="imap_failed",
        ) from error
