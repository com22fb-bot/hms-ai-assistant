"""Importación guiada de Outlook / Hotmail / Microsoft 365 vía Graph."""

from __future__ import annotations

import contextvars

from app.services import exclusion_gate as gate
from app.services.body_storage import trim_noise_row
from app.services.ingest_order import newest_first_enabled, reorder_graph_refs
from app.services.rfc_headers import apply_standardized_rfc_fields, record_imported_contacts
from app.services.attachment_meta import (
    GRAPH_ATTACHMENT_SELECT,
    graph_attachment_metas,
    has_attachments as unified_has_attachments,
    persist_attachment_metadata,
)
from app.services.import_categories import skip_message
import logging
import re
from urllib.parse import quote
from datetime import datetime, timedelta, timezone
from typing import Any

from app.services.gmail_full_sync import _existing_message_ids
from app.services.yahoo_imap import classify_yahoo_folder
from app.services.yahoo_import import (
    NO_ENGINE_FOLDER_ROLES,
    _batch_existing_threads,
    import_all_folders_enabled,
    import_spam_trash_no_engine_enabled,
)
from app.services.gmail_import_inventory import (
    INITIAL_HISTORY_DAYS,
    LOCAL_TIMEZONE,
    HISTORY_EPOCH,
    history_start,
    is_unlimited_history,
)
from app.services.gmail_sync import (
    _format_sender,
    _get_or_create_thread,
    _parse_addresses,
    _to_iso,
    _utc_now,
)
from app.services.microsoft_oauth import (
    MicrosoftOAuthError,
    graph_get,
    refresh_microsoft_tokens,
)
from app.services.oauth_storage import OAuthStorage
from app.services.sender_identity import format_sender
from app.utils.html_text import html_to_text, strip_css_noise


logger = logging.getLogger(__name__)

MICROSOFT_GRAPH_BASE = "https://graph.microsoft.com/v1.0"
MICROSOFT_PAGE_SIZE = 25
MICROSOFT_SELECT = (
    "id,subject,from,toRecipients,ccRecipients,bccRecipients,"
    "receivedDateTime,isRead,body,bodyPreview,conversationId,"
    "internetMessageId,hasAttachments,internetMessageHeaders"
)
MICROSOFT_HEADER_SELECT = "id,subject,from"


def graph_reply_headers(payload: dict[str, Any] | None) -> tuple[str | None, list[str]]:
    """C1 (Paquete 2): In-Reply-To y References de Graph (internetMessageHeaders).

    Mismo formato que Gmail y Yahoo: In-Reply-To como texto (o None) y
    References como lista de ids separados por espacios. Graph no siempre trae
    las cabeceras (por ejemplo en algunos enviados); entonces queda None y [].
    Solo se leen cabeceras del mensaje ya pedido; no hay llamadas extra.
    """
    headers = (payload or {}).get("internetMessageHeaders")
    in_reply_to: str | None = None
    references: list[str] = []
    if not isinstance(headers, list):
        return None, []
    for header in headers:
        if not isinstance(header, dict):
            continue
        name = str(header.get("name") or "").strip().lower()
        value = str(header.get("value") or "").replace("\r", " ").replace("\n", " ").strip()
        if not value:
            continue
        if name == "in-reply-to" and in_reply_to is None:
            in_reply_to = value.split()[0][:998]
        elif name == "references" and not references:
            references = [item.strip() for item in value.split() if item.strip()]
    return in_reply_to, references


class MicrosoftImportError(RuntimeError):
    """Fallo al leer el buzón Outlook en Graph."""


def is_microsoft_provider(account: dict[str, Any] | None) -> bool:
    provider = str((account or {}).get("provider") or "").strip().lower()
    return provider in {"microsoft", "outlook", "hotmail"}


def encode_microsoft_ref(folder: str, message_id: str) -> str:
    return f"{folder}|{message_id}"


def decode_microsoft_ref(ref: str) -> tuple[str, str]:
    folder, separator, message_id = (ref or "").partition("|")
    if not separator or not folder or not message_id:
        raise MicrosoftImportError("Referencia de Outlook inválida.")
    return folder, message_id


def graph_address(entry: dict[str, Any] | None) -> str:
    """Dirección de Graph (``{"emailAddress": {"name", "address"}}``) en RFC 5322.

    H01: Graph ya entrega nombre y dirección por separado; se serializan con
    comillas cuando hace falta para que una coma o una dirección dentro del
    nombre visible no se reanalice como la dirección real.
    """
    payload = (entry or {}).get("emailAddress") or {}
    name = str(payload.get("name") or "").strip()
    address = str(payload.get("address") or "").strip()
    return format_sender(name, address)


def graph_address_list(entries: Any) -> str:
    if not isinstance(entries, list):
        return ""
    return ", ".join(
        item
        for item in (graph_address(entry) for entry in entries if isinstance(entry, dict))
        if item
    )


def _history_window(
    cutoff_at: datetime | None = None,
    history_days: int | None = None,
) -> tuple[datetime, datetime]:
    current = cutoff_at or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    current = current.astimezone(timezone.utc)
    start = history_start(current, history_days)
    return start, current


def _graph_since(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ensure_microsoft_access_token(account: dict[str, Any]) -> str:
    storage = OAuthStorage()
    stored = storage.get_credentials(str(account["id"])) or {}
    access = str(stored.get("access_token") or "")
    refresh = str(stored.get("refresh_token") or "")
    if not access and not refresh:
        raise MicrosoftImportError(
            "Vuelve a firmar en el sitio de Microsoft para autorizar el buzón."
        )
    expires_at = stored.get("expires_at")
    soon = False
    if expires_at:
        try:
            parsed = datetime.fromisoformat(str(expires_at).replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            soon = parsed <= datetime.now(timezone.utc) + timedelta(minutes=3)
        except ValueError:
            soon = False
    if access and not soon:
        return access
    if not refresh:
        if access:
            return access
        raise MicrosoftImportError(
            "Vuelve a firmar en el sitio de Microsoft para autorizar el buzón."
        )
    stored_token_uri = str(stored.get("token_uri") or "").strip()
    payload = refresh_microsoft_tokens(refresh, token_uri=stored_token_uri or None)
    new_access = str(payload.get("access_token") or "")
    new_refresh = str(payload.get("refresh_token") or "") or refresh
    expires_in = payload.get("expires_in")
    new_expires = None
    if expires_in:
        try:
            new_expires = datetime.now(timezone.utc) + timedelta(seconds=int(expires_in))
        except (TypeError, ValueError):
            new_expires = None
    raw_scope = str(payload.get("scope") or "")
    scopes = [part for part in raw_scope.replace(",", " ").split() if part]
    storage.save_credentials(
        account_id=str(account["id"]),
        access_token=new_access,
        refresh_token=new_refresh,
        expires_at=new_expires,
        token_uri=stored_token_uri
        or "https://login.microsoftonline.com/common/oauth2/v2.0/token",
        scopes=scopes or list(stored.get("scopes") or []),
        metadata=dict(stored.get("metadata") or {}),
    )
    return new_access


def _graph_get_with_refresh(
    account: dict[str, Any],
    url: str,
    *,
    params: dict[str, str] | None = None,
) -> dict[str, Any]:
    token = ensure_microsoft_access_token(account)
    try:
        return graph_get(token, url, params=params)
    except MicrosoftOAuthError as error:
        if "graph_http_401" not in str(error):
            raise MicrosoftImportError(str(error)) from error
        stored = OAuthStorage().get_credentials(str(account["id"])) or {}
        refresh = str(stored.get("refresh_token") or "")
        if not refresh:
            raise MicrosoftImportError(
                "Vuelve a firmar en el sitio de Microsoft para autorizar el buzón."
            ) from error
        payload = refresh_microsoft_tokens(refresh)
        new_access = str(payload.get("access_token") or "")
        OAuthStorage().save_credentials(
            account_id=str(account["id"]),
            access_token=new_access,
            refresh_token=str(payload.get("refresh_token") or "") or refresh,
            token_uri="https://login.microsoftonline.com/common/oauth2/v2.0/token",
            scopes=list(stored.get("scopes") or []),
            metadata=dict(stored.get("metadata") or {}),
        )
        try:
            return graph_get(new_access, url, params=params)
        except MicrosoftOAuthError as retry_error:
            raise MicrosoftImportError(str(retry_error)) from retry_error


# Fechas por id de Graph vistas al listar (solo para ordenar más recientes primero).
_GRAPH_DATES_VAR: contextvars.ContextVar[dict[str, Any]] = contextvars.ContextVar("graph_dates", default={})


def _graph_dates() -> dict[str, Any]:
    dates = _GRAPH_DATES_VAR.get()
    if not dates and newest_first_enabled():
        dates = {}
        _GRAPH_DATES_VAR.set(dates)
    return dates


def _list_folder_ids(
    account: dict[str, Any],
    folder: str,
    since: datetime,
) -> list[str]:
    ids: list[str] = []
    url = f"{MICROSOFT_GRAPH_BASE}/me/mailFolders/{folder}/messages"
    params = {
        "$select": "id,receivedDateTime" if newest_first_enabled() else "id",
        "$top": "100",
        "$filter": f"receivedDateTime ge {_graph_since(since)}",
        "$orderby": "receivedDateTime desc",
    }
    while url:
        payload = _graph_get_with_refresh(
            account,
            url,
            params=params if "mailFolders" in url and "$skiptoken" not in url.lower() else None,
        )
        params = None
        for row in payload.get("value") or []:
            if isinstance(row, dict) and row.get("id"):
                ids.append(str(row["id"]))
                if row.get("receivedDateTime"):
                    _graph_dates()[str(row["id"])] = row.get("receivedDateTime")
        url = str(payload.get("@odata.nextLink") or "")
    return ids


_GRAPH_WELL_KNOWN_ROLES: dict[str, str] = {
    "inbox": "inbox",
    "sentitems": "sent",
    "drafts": "draft",
    "junkemail": "spam",
    "deleteditems": "trash",
}


def _list_mail_folders(account: dict[str, Any]) -> list[tuple[str, str]]:
    """F1: lista todas las carpetas de Outlook/Graph en solo lectura."""
    folders: list[tuple[str, str]] = []
    url = f"{MICROSOFT_GRAPH_BASE}/me/mailFolders"
    params: dict[str, str] | None = {"$select": "id,displayName", "$top": "100"}
    while url:
        payload = _graph_get_with_refresh(account, url, params=params)
        params = None
        for row in payload.get("value") or []:
            if not isinstance(row, dict) or not row.get("id"):
                continue
            folder_id = str(row["id"])
            display = str(row.get("displayName") or folder_id)
            role = _GRAPH_WELL_KNOWN_ROLES.get(display.strip().lower()) or classify_yahoo_folder(display)
            folders.append((folder_id, role))
        url = str(payload.get("@odata.nextLink") or "")
    return folders


def microsoft_initial_snapshot(
    account: dict[str, Any],
    *,
    cutoff_at: datetime | None = None,
    history_days: int | None = None,
) -> dict[str, Any]:
    start, current = _history_window(cutoff_at, history_days)
    inbox_ids: list[str] = []
    sent_ids: list[str] = []
    other_refs: list[str] = []
    spam_ids: list[str] = []
    trash_ids: list[str] = []
    drafts = 0

    try:
        discovered = _list_mail_folders(account)
    except MicrosoftImportError:
        discovered = []

    if discovered:
        for folder_id, role in discovered:
            if role == "draft":
                try:
                    drafts += len(_list_folder_ids(account, folder_id, start))
                except MicrosoftImportError:
                    pass
                continue
            if role == "other" and not import_all_folders_enabled():
                continue
            if role in NO_ENGINE_FOLDER_ROLES and not import_spam_trash_no_engine_enabled():
                try:
                    ids = _list_folder_ids(account, folder_id, start)
                    if role == "spam":
                        spam_ids.extend(ids)
                    else:
                        trash_ids.extend(ids)
                except MicrosoftImportError:
                    pass
                continue
            try:
                ids = _list_folder_ids(account, folder_id, start)
            except MicrosoftImportError:
                continue
            if role == "inbox":
                inbox_ids.extend(ids)
            elif role == "sent":
                sent_ids.extend(ids)
            elif role == "spam":
                spam_ids.extend(ids)
            elif role == "trash":
                trash_ids.extend(ids)
            else:
                other_refs.extend(encode_microsoft_ref("other", item) for item in ids)
    else:
        inbox_ids = _list_folder_ids(account, "inbox", start)
        sent_ids = _list_folder_ids(account, "sentitems", start)
        try:
            drafts = len(_list_folder_ids(account, "drafts", start))
        except MicrosoftImportError:
            drafts = 0
        try:
            spam_ids = _list_folder_ids(account, "junkemail", start)
        except MicrosoftImportError:
            spam_ids = []
        try:
            trash_ids = _list_folder_ids(account, "deleteditems", start)
        except MicrosoftImportError:
            trash_ids = []

    spam = len(spam_ids)
    trash = len(trash_ids)

    unread = 0
    try:
        payload = _graph_get_with_refresh(
            account,
            f"{MICROSOFT_GRAPH_BASE}/me/mailFolders/inbox/messages",
            params={
                "$select": "id",
                "$top": "1",
                "$count": "true",
                "$filter": (
                    f"receivedDateTime ge {_graph_since(start)} and isRead eq false"
                ),
            },
        )
        unread = int(payload.get("@odata.count") or 0)
    except (MicrosoftImportError, TypeError, ValueError):
        unread = 0

    spam_trash_refs = (
        [encode_microsoft_ref("spam", item) for item in spam_ids]
        + [encode_microsoft_ref("trash", item) for item in trash_ids]
        if import_spam_trash_no_engine_enabled()
        else []
    )
    refs = (
        [encode_microsoft_ref("inbox", item) for item in inbox_ids]
        + [encode_microsoft_ref("sent", item) for item in sent_ids]
        + other_refs
        + spam_trash_refs
    )
    unique_eligible = list(dict.fromkeys(refs))
    unique_eligible = reorder_graph_refs(
        unique_eligible,
        {ref: _graph_dates().get(decode_microsoft_ref(ref)[1]) for ref in unique_eligible},
    )
    return {
        "query": (
            f"microsoft:since:{start.date().isoformat()} "
            f"until:{current.date().isoformat()}"
        ),
        "eligible_messages": len(unique_eligible),
        "microsoft_refs": unique_eligible,
        "snapshot_at_utc": current.isoformat(),
        "period_start_utc": start.isoformat(),
        "period_end_utc": current.isoformat(),
        "period_start_local": start.astimezone(LOCAL_TIMEZONE).isoformat(),
        "period_end_local": current.astimezone(LOCAL_TIMEZONE).isoformat(),
        "timezone": "America/Chihuahua",
        "history_days": -1 if is_unlimited_history(history_days) else int(history_days or INITIAL_HISTORY_DAYS),
        "breakdown": {
            "received": len(inbox_ids),
            "sent": len(sent_ids),
            "other_folders": len(other_refs),
            "spam_trash_no_engine": len(spam_trash_refs),
            "unread": unread,
        },
        "excluded": {
            "drafts": drafts,
            "spam": spam,
            "trash": trash,
        },
    }


def microsoft_inventory(
    account: dict[str, Any], history_days: int | None = None
) -> dict[str, Any]:
    snapshot = microsoft_initial_snapshot(account, history_days=history_days)
    snapshot.pop("microsoft_refs", None)
    breakdown = snapshot.pop("breakdown")
    excluded = snapshot.pop("excluded")
    email = str(account.get("email") or "").strip().lower()
    return {
        "status": "ok",
        "mode": "initial_six_month_inventory",
        "email": email,
        "provider": "microsoft",
        "provider_label": "Outlook",
        "profile_messages_total": (
            snapshot["eligible_messages"]
            + excluded["drafts"]
            + excluded["spam"]
            + excluded["trash"]
        ),
        "profile_threads_total": snapshot["eligible_messages"],
        **snapshot,
        "breakdown": [
            {"key": "received", "count": breakdown["received"]},
            {"key": "sent", "count": breakdown["sent"]},
            {"key": "unread", "count": breakdown["unread"]},
        ],
        "excluded": excluded,
        "notice": (
            "Donexto importará los mensajes elegibles de los últimos seis "
            "meses. Spam, Papelera y Borradores quedan excluidos. "
            "El buzón original no se modifica."
        ),
    }


def microsoft_incremental_refs(
    account: dict[str, Any],
    *,
    since: datetime,
) -> list[str]:
    try:
        discovered = _list_mail_folders(account)
    except MicrosoftImportError:
        discovered = []
    if discovered:
        normal: list[str] = []
        spam_trash: list[str] = []
        for folder_id, role in discovered:
            if role == "draft":
                continue
            if role == "other" and not import_all_folders_enabled():
                continue
            if role in NO_ENGINE_FOLDER_ROLES and not import_spam_trash_no_engine_enabled():
                continue
            try:
                ids = _list_folder_ids(account, folder_id, since)
            except MicrosoftImportError:
                continue
            target = spam_trash if role in NO_ENGINE_FOLDER_ROLES else normal
            ref_folder = role if role in {"inbox", "sent", "spam", "trash"} else "other"
            target.extend(encode_microsoft_ref(ref_folder, item) for item in ids)
        return list(dict.fromkeys(normal + spam_trash))

    inbox_ids = _list_folder_ids(account, "inbox", since)
    sent_ids = _list_folder_ids(account, "sentitems", since)
    refs = (
        [encode_microsoft_ref("inbox", item) for item in inbox_ids]
        + [encode_microsoft_ref("sent", item) for item in sent_ids]
    )
    if import_spam_trash_no_engine_enabled():
        for well_known, role in (("junkemail", "spam"), ("deleteditems", "trash")):
            try:
                refs.extend(encode_microsoft_ref(role, item) for item in _list_folder_ids(account, well_known, since))
            except MicrosoftImportError:
                continue
    incremental = list(dict.fromkeys(refs))
    incremental = reorder_graph_refs(
        incremental,
        {ref: _graph_dates().get(decode_microsoft_ref(ref)[1]) for ref in incremental},
    )
    return incremental


def _body_parts(payload: dict[str, Any]) -> tuple[str, str]:
    body = payload.get("body") or {}
    content = str(body.get("content") or "")
    content_type = str(body.get("contentType") or "").lower()
    preview = str(payload.get("bodyPreview") or "")
    if content_type == "html":
        # Drop <head>/<style>/<script> and CSS before deriving the text, so
        # snippets and case summaries never start with "table {width:640px}".
        text = html_to_text(content) or strip_css_noise(preview)
        return text, content
    text = strip_css_noise(re.sub(r"\s+", " ", content or preview).strip())
    return text, ""


def _graph_attachment_list(account: dict[str, Any], message_id: str) -> list[Any] | None:
    """Lista de adjuntos solo con metadatos ($select sin contentBytes); nunca su contenido.

    ``None`` si Graph no respondió: el mensaje se guarda con su ``hasAttachments``
    y el fallo se cuenta en ``attachment_metadata_errors`` (sin datos personales).
    """
    try:
        response = _graph_get_with_refresh(
            account,
            f"{MICROSOFT_GRAPH_BASE}/me/messages/{quote(message_id, safe='')}/attachments",
            params={"$select": GRAPH_ATTACHMENT_SELECT},
        )
    except Exception as error:
        logger.warning("graph attachment_list_failed error=%s", type(error).__name__)
        return None
    return graph_attachment_metas(response)


def _graph_gate_decision(
    account: dict[str, Any],
    message_id: str,
    exclude: list[str] | None,
    labels: list[str] | None = None,
) -> gate.GateDecision:
    try:
        head = _graph_get_with_refresh(
            account,
            f"{MICROSOFT_GRAPH_BASE}/me/messages/{message_id}",
            params={"$select": MICROSOFT_HEADER_SELECT},
        )
    except Exception:
        return gate.metadata_error(gate.REASON_REQUEST_FAILED)
    fields = gate.graph_fields(message_id, head)
    if isinstance(fields, gate.GateDecision):
        return fields
    sender_obj, subject = fields
    sender_raw = graph_address(sender_obj)
    return gate.decide(
        exclude,
        sender_raw=sender_raw,
        sender=_format_sender(sender_raw),
        subject=subject or "(Sin asunto)",
        labels=labels or (),
    )


def sync_microsoft_page(
    *,
    account: dict[str, Any],
    refs: list[str],
    offset: int,
    batch_size: int = MICROSOFT_PAGE_SIZE,
    exclude: list[str] | None = None,
) -> dict[str, Any]:
    account_id = str(account["id"])
    address = str(account.get("email") or "").strip().lower()
    safe_batch = min(max(int(batch_size), 1), 50)
    started_at = _utc_now()
    page_refs = refs[offset : offset + safe_batch]
    next_offset = offset + len(page_refs)
    has_more = next_offset < len(refs)

    storage = OAuthStorage()
    client_db = storage.client
    inserted = 0
    no_engine_inserted = 0
    skipped_excluded = 0
    duplicates = 0
    errors = 0
    inserted_message_ids: list[str] = []
    no_engine_message_ids: list[str] = []
    error_details: list[dict[str, str]] = []

    if not page_refs:
        completed_at = _utc_now()
        return {
            "status": "ok",
            "connected": True,
            "account_id": account_id,
            "email": address,
            "batch_size": safe_batch,
            "page_found": 0,
            "inserted": 0,
            "inserted_message_ids": [],
            "no_engine_inserted": 0,
            "no_engine_message_ids": [],
            "duplicates": 0,
            "errors": 0,
            "error_details": [],
            "next_page_token": None,
            "has_more": False,
            "started_at": _to_iso(started_at),
            "completed_at": _to_iso(completed_at),
        }

    external_ids = [
        f"microsoft:{folder}:{message_id}"
        for folder, message_id in (decode_microsoft_ref(ref) for ref in page_refs)
    ]
    existing_ids = _existing_message_ids(
        client=client_db,
        account_id=account_id,
        external_ids=external_ids,
    )
    duplicates = len(existing_ids)
    use_gate = gate.gate_active(exclude)
    gate_errors = 0
    attachment_metadata_errors = 0
    staged_items: list[tuple[str, str, bool, str, str, str, str, dict[str, Any], list[Any]]] = []
    noise_headers: dict[str, Any] = {}

    for ref in page_refs:
        folder, message_id = decode_microsoft_ref(ref)
        external_message_id = f"microsoft:{folder}:{message_id}"
        if external_message_id in existing_ids:
            continue
        if use_gate:
            # Compuerta P1 (igual con BRAIN_V1 encendido o apagado): id, asunto y
            # remitente primero; el cuerpo solo si el mensaje está permitido.
            # P5: el rol de carpeta (SENT) llega a la compuerta; un enviado nunca se descarta.
            decision = _graph_gate_decision(account, message_id, exclude, ["MICROSOFT", folder.upper()])
            if decision.excluded:
                skipped_excluded += 1
                continue
            if not decision.allowed:
                errors += 1
                gate_errors += 1
                error_details.append(gate.error_detail(ref, decision, key="ref"))
                continue
        try:
            payload = _graph_get_with_refresh(
                account,
                f"{MICROSOFT_GRAPH_BASE}/me/messages/{message_id}",
                params={"$select": MICROSOFT_SELECT},
            )
            subject = str(payload.get("subject") or "(Sin asunto)")
            from_raw = graph_address(payload.get("from") if isinstance(payload.get("from"), dict) else {})
            to_raw = graph_address_list(payload.get("toRecipients"))
            cc_raw = graph_address_list(payload.get("ccRecipients"))
            bcc_raw = graph_address_list(payload.get("bccRecipients"))
            received_raw = payload.get("receivedDateTime")
            received_at_iso = None
            if received_raw:
                try:
                    parsed = datetime.fromisoformat(
                        str(received_raw).replace("Z", "+00:00")
                    )
                    if parsed.tzinfo is None:
                        parsed = parsed.replace(tzinfo=timezone.utc)
                    received_at_iso = _to_iso(parsed.astimezone(timezone.utc))
                except ValueError:
                    received_at_iso = _to_iso(_utc_now())
            else:
                received_at_iso = _to_iso(_utc_now())
            sender = _format_sender(from_raw)
            if skip_message(exclude, sender, subject, ["MICROSOFT", folder.upper()]):
                skipped_excluded += 1
                continue
            recipients = _parse_addresses(to_raw)
            cc = _parse_addresses(cc_raw)
            bcc = _parse_addresses(bcc_raw)
            participant_values: list[str] = []
            if sender:
                participant_values.append(sender)
            for item in recipients + cc + bcc:
                formatted = item.get("email") or item.get("name")
                if formatted:
                    participant_values.append(formatted)
            participants = ", ".join(dict.fromkeys(participant_values))
            body_text, body_html = _body_parts(payload)
            snippet = re.sub(
                r"\s+",
                " ",
                (body_text or subject or "")[:280],
            ).strip()
            if not body_text:
                body_text = snippet
            listed = _graph_attachment_list(account, message_id) if payload.get("hasAttachments") else []
            if listed is None:
                attachment_metadata_errors += 1
            attachment_metas = listed or []
            has_attachments = (
                unified_has_attachments(attachment_metas)
                if listed is not None and payload.get("hasAttachments")
                else bool(payload.get("hasAttachments"))
            )
            labels = ["MICROSOFT", folder.upper()]
            folder_role = folder.lower() if folder.lower() in {"inbox", "sent", "spam", "trash", "other"} else classify_yahoo_folder(folder)
            no_engine = folder_role in NO_ENGINE_FOLDER_ROLES
            direction = "outbound" if folder_role == "sent" else "inbound"
            conversation = str(payload.get("conversationId") or external_message_id)[:500]
            reply_to, reply_references = graph_reply_headers(payload)
            noise_headers[external_message_id] = payload.get("internetMessageHeaders") or []
            staged_items.append((
                ref,
                external_message_id,
                no_engine,
                conversation,
                subject,
                participants,
                received_at_iso or _to_iso(_utc_now()) or "",
                {
                    "account_id": account_id,
                    "provider": "microsoft",
                    "external_message_id": external_message_id,
                    "sender": sender,
                    "recipients": recipients,
                    "cc": cc,
                    "bcc": bcc,
                    "subject": subject,
                    "body_text": body_text,
                    "body_html": body_html,
                    "received_at": received_at_iso,
                    "has_attachments": has_attachments,
                    "labels": labels,
                    "is_unread": not bool(payload.get("isRead")),
                    "snippet": snippet,
                    "direction": direction,
                    "internet_message_id": (
                        str(payload.get("internetMessageId") or "").strip()
                        or None
                    ),
                    "in_reply_to": reply_to,
                    "references_header": reply_references,
                    "case_processed": no_engine,
                    "ai_processed": False,
                },
                attachment_metas,
            ))
        except Exception as error:
            errors += 1
            error_details.append(
                {
                    "ref": ref,
                    "error": str(error)[:240],
                }
            )

    # F2: precarga de hilos en 1 consulta y escritura por lote con fallback fila por fila.
    pending_rows: list[tuple[str, str, bool, dict[str, Any], list[Any]]] = []
    if staged_items:
        thread_cache = _batch_existing_threads(
            client_db, account_id, [item[3] for item in staged_items]
        )
        for ref, external_message_id, no_engine, conversation, subject, participants, last_at, row, metas in staged_items:
            try:
                thread = thread_cache.get(conversation)
                if thread is None:
                    thread = _get_or_create_thread(
                        client=client_db,
                        account_id=account_id,
                        external_thread_id=conversation,
                        subject=subject,
                        participants=participants,
                        last_message_at=last_at,
                        provider="microsoft",
                    )
                    thread_cache[conversation] = thread
                row["thread_id"] = str(thread["id"])
                trim_noise_row(row, noise_headers.get(external_message_id))
                pending_rows.append((ref, external_message_id, no_engine, row, metas))
            except Exception as error:
                errors += 1
                error_details.append({"ref": ref, "error": str(error)[:240]})

    # 22. 9.5 (Paquete D): campos RFC estandarizados, solo con RFC_STANDARDIZED_COLUMNS_ENABLED.
    for _pd_item in pending_rows:
        apply_standardized_rfc_fields(_pd_item[3])
    if pending_rows:
        try:
            from app.services.import_upsert import MESSAGE_CONFLICT, insert_ignore_conflicts

            insert_response = insert_ignore_conflicts(
                client_db, "communication_messages", [item[3] for item in pending_rows], MESSAGE_CONFLICT
            )
            created = getattr(insert_response, "data", None) or []
            if not isinstance(created, list) or len(created) != len(pending_rows):
                raise RuntimeError("Supabase no confirmó el lote de mensajes Outlook.")
            inserted += len(created)
            for (_ref, _ext_id, no_engine, _row, metas), item in zip(pending_rows, created):
                msg_id = str(item["id"])
                if no_engine:
                    no_engine_inserted += 1
                    no_engine_message_ids.append(msg_id)
                else:
                    inserted_message_ids.append(msg_id)
                persist_attachment_metadata(client_db, msg_id, metas)
        except Exception:
            for ref, _ext_id, no_engine, row, metas in pending_rows:
                try:
                    from app.services.import_upsert import MESSAGE_CONFLICT, insert_ignore_conflicts

                    insert_response = insert_ignore_conflicts(client_db, "communication_messages", row, MESSAGE_CONFLICT)
                    created = getattr(insert_response, "data", None)
                    if created == []:
                        duplicates += 1
                        continue
                    created_row = (
                        created[0]
                        if isinstance(created, list) and created
                        else (created if isinstance(created, dict) else None)
                    )
                    if not created_row:
                        raise RuntimeError("Supabase no confirmó la creación del mensaje Outlook.")
                    inserted += 1
                    msg_id = str(created_row["id"])
                    if no_engine:
                        no_engine_inserted += 1
                        no_engine_message_ids.append(msg_id)
                    else:
                        inserted_message_ids.append(msg_id)
                    persist_attachment_metadata(client_db, msg_id, metas)
                except Exception as error:
                    errors += 1
                    error_details.append({"ref": ref, "error": str(error)[:240]})

    gate.log_gate_errors("microsoft", gate_errors)

    # 22. P2 F2 / P5 (Paquete D): registro de contactos conectado a la importacion,
    # detras de CONTACTS_V1_ENABLED + CONTACTS_IMPORT_HOOK_ENABLED (apagadas). Best-effort.
    _pd_new_ids = list(inserted_message_ids) + list(no_engine_message_ids)
    if _pd_new_ids:
        try:
            from app.services.rfc_headers import contacts_import_hook_enabled
            if contacts_import_hook_enabled():
                _pd_rows = getattr(
                    client_db.table("communication_messages").select("*").in_("id", _pd_new_ids).execute(), "data", None
                ) or []
                record_imported_contacts(
                    client_db,
                    workspace_id=account.get("workspace_id"),
                    account=account,
                    rows=_pd_rows if isinstance(_pd_rows, list) else [],
                )
        except Exception:
            pass
    completed_at = _utc_now()
    return {
        "status": "ok",
        "connected": True,
        "account_id": account_id,
        "email": address,
        "batch_size": safe_batch,
        "page_found": len(page_refs),
        "inserted": inserted,
        "inserted_message_ids": inserted_message_ids,
        "no_engine_inserted": no_engine_inserted,
        "no_engine_message_ids": no_engine_message_ids,
        "duplicates": duplicates,
        "skipped_excluded": skipped_excluded,
        "attachment_metadata_errors": attachment_metadata_errors,
        "errors": errors,
        "error_details": error_details,
        "next_page_token": str(next_offset) if has_more else None,
        "has_more": has_more,
        "started_at": _to_iso(started_at),
        "completed_at": _to_iso(completed_at),
    }
