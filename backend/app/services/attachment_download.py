"""Descarga de un adjunto bajo demanda (Pendiente 1, 2026-12-07).

La importación solo guarda metadatos. Los bytes se piden al proveedor
únicamente cuando el usuario lo solicita, se entregan en la respuesta y no se
guardan en el servidor. Controles, en este orden:

1. Identificador válido y existente (si no, 404 sin distinguir el motivo).
2. El adjunto pertenece a un mensaje de una cuenta del espacio de trabajo de
   la sesión (si no, 404: no se revela que exista).
3. Tipo permitido: ejecutables y scripts se rechazan (415) sin contactar al
   proveedor.
4. Tope de tamaño (25 MB) con el tamaño guardado, el informado por el
   proveedor y los bytes recibidos (413).
5. Lectura de solo lectura en el proveedor: IMAP con SELECT readonly y
   BODY.PEEK de una sola parte; Gmail attachments.get; Graph GET.
"""
from __future__ import annotations

import base64
import uuid
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import quote

from fastapi import HTTPException

from app.services.attachment_meta import (
    GRAPH_ATTACHMENT_SELECT,
    MAX_DOWNLOAD_BYTES,
    PLUS_MAX_DOWNLOAD_BYTES,
    AttachmentMeta,
    attachment_availability,
    gmail_attachment_metas,
    graph_attachment_metas,
    is_blocked,
    pick_attachment,
    plus_tier_attachments_enabled,
    resolve_attachment_limit,
    sanitize_filename,
)

IMAP_PROVIDERS = {"yahoo", "imap", "icloud", "gmail_imap", "aol"}
GRAPH_PROVIDERS = {"microsoft", "outlook", "hotmail"}


@dataclass(frozen=True)
class DownloadedAttachment:
    content: bytes
    filename: str
    mime_type: str


def _not_found() -> HTTPException:
    return HTTPException(status_code=404, detail={"status": "not_found", "message": "Adjunto no encontrado."})


def _too_large(
    *,
    max_bytes: int = MAX_DOWNLOAD_BYTES,
    size: int | None = None,
    plan_tier: str = "standard",
) -> HTTPException:
    mb = max(1, round(max_bytes / (1024 * 1024)))
    if (
        plus_tier_attachments_enabled()
        and plan_tier == "standard"
        and size is not None
        and MAX_DOWNLOAD_BYTES < size <= PLUS_MAX_DOWNLOAD_BYTES
    ):
        plus_mb = max(1, round(PLUS_MAX_DOWNLOAD_BYTES / (1024 * 1024)))
        return HTTPException(
            status_code=413,
            detail={
                "status": "plus_required",
                "message": f"Este adjunto supera el límite estándar de {mb} MB. Con Plan Plus puedes descargar hasta {plus_mb} MB.",
                "max_download_bytes": max_bytes,
                "plus_max_download_bytes": PLUS_MAX_DOWNLOAD_BYTES,
            },
        )
    return HTTPException(
        status_code=413,
        detail={
            "status": "too_large",
            "message": f"El adjunto supera el límite de {mb} MB para descarga.",
            "max_download_bytes": max_bytes,
        },
    )


def _first(response: Any) -> dict[str, Any] | None:
    data = getattr(response, "data", None)
    if isinstance(data, list):
        return data[0] if data and isinstance(data[0], dict) else None
    return data if isinstance(data, dict) else None


def _rows(response: Any) -> list[dict[str, Any]]:
    data = getattr(response, "data", None)
    return [row for row in data if isinstance(row, dict)] if isinstance(data, list) else []


def _valid_uuid(value: str) -> bool:
    try:
        return str(uuid.UUID(str(value))) == str(value).lower()
    except (ValueError, AttributeError, TypeError):
        return False


def owned_message(client: Any, workspace_id: str, message_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    if not _valid_uuid(message_id):
        raise _not_found()
    message = _first(client.table("communication_messages").select(
        "id,account_id,provider,external_message_id").eq("id", message_id).limit(1).execute())
    if not message:
        raise _not_found()
    account = _first(client.table("communication_accounts").select("*").eq(
        "id", str(message.get("account_id"))).limit(1).execute())
    if not account or str(account.get("workspace_id")) != str(workspace_id):
        raise _not_found()
    return message, account


def owned_attachment(client: Any, workspace_id: str, attachment_id: str) -> tuple[dict, dict, dict]:
    if not _valid_uuid(attachment_id):
        raise _not_found()
    row = _first(client.table("attachments").select("*").eq("id", attachment_id).limit(1).execute())
    if not row or not row.get("message_id"):
        raise _not_found()
    message, account = owned_message(client, workspace_id, str(row["message_id"]))
    return row, message, account


def list_message_attachments(
    client: Any,
    workspace_id: str,
    message_id: str,
    *,
    plan_tier: str = "standard",
) -> list[dict[str, Any]]:
    message, _account = owned_message(client, workspace_id, message_id)
    rows = _rows(client.table("attachments").select("id,filename,mime_type,size,created_at").eq(
        "message_id", str(message["id"])).execute())
    fields = ("id", "filename", "mime_type", "size", "created_at")
    return [
        {
            **{key: row.get(key) for key in fields},
            **attachment_availability(
                row.get("filename"),
                row.get("mime_type"),
                row.get("size"),
                plan_tier=plan_tier,
            ),
        }
        for row in rows
    ]


# ------------------------------------------------------------------ proveedores
def _imap_fetch(account: dict, message: dict, row: dict, siblings: list[dict]) -> bytes:
    from app.services import guided_import_job_service as guided
    from app.services import yahoo_import
    from app.services.imap_structure import (
        ATTACHMENT_STRUCTURE_SPEC,
        decode_part,
        fetch_structures,
        leaves,
        plan,
    )

    external = str(message.get("external_message_id") or "")
    prefix, _, rest = external.partition(":")
    folder, _, uid = rest.rpartition(":")
    if prefix not in IMAP_PROVIDERS or not folder or not uid.isdigit():
        raise _not_found()
    provider = str(account.get("provider") or "").lower()
    if provider in {"icloud", "gmail_imap", "aol"}:
        address, secret = guided._icloud_secret(account)
        oauth, mailbox_provider = False, guided._app_password_provider(account)
    else:
        address, secret, oauth = guided._yahoo_secret(account)
        mailbox_provider = "yahoo"
    address, secret = yahoo_import._prepare_imap_secret(address, secret, oauth=oauth, mailbox_provider=mailbox_provider)
    client = yahoo_import._open_mailbox_client(
        address, secret, timeout=yahoo_import.YAHOO_IMPORT_TIMEOUT, oauth=oauth, mailbox_provider=mailbox_provider
    )
    try:
        yahoo_import._select_folder(client, folder, mailbox_provider)  # SELECT readonly
        response = fetch_structures(client, [uid], ATTACHMENT_STRUCTURE_SPEC).get(uid)
        if response is None:
            raise _not_found()
        _plain, _html, metas = plan(response.get("BODYSTRUCTURE"))
        meta = pick_attachment(metas, row, siblings)
        if meta is None:
            raise _not_found()
        if isinstance(meta.size, int) and meta.size > (PLUS_MAX_DOWNLOAD_BYTES if plus_tier_attachments_enabled() else MAX_DOWNLOAD_BYTES):
            raise _too_large(max_bytes=PLUS_MAX_DOWNLOAD_BYTES if plus_tier_attachments_enabled() else MAX_DOWNLOAD_BYTES, size=meta.size)
        leaf = next((item for item in leaves(response.get("BODYSTRUCTURE")) if item.section == meta.part_ref), None)
        status, fetched = client.uid("FETCH", uid, f"(UID BODY.PEEK[{meta.part_ref}])")
        if status != "OK" or leaf is None:
            raise _not_found()
        from app.services.imap_structure import parse_fetch_responses

        for item in parse_fetch_responses(fetched):
            data = item.get(f"BODY[{meta.part_ref}]")
            if str(item.get("UID")) == uid and isinstance(data, bytes):
                return decode_part(bytes(data), leaf.encoding)
        raise _not_found()
    finally:
        try:
            client.logout()
        except Exception:
            pass


def _gmail_fetch(account: dict, message: dict, row: dict, siblings: list[dict]) -> bytes:
    from googleapiclient.discovery import build

    from app.api.auth import get_google_credentials_for_account

    credentials = get_google_credentials_for_account(
        str(account["id"]), expected_workspace_id=str(account.get("workspace_id"))
    )
    service = build("gmail", "v1", credentials=credentials, cache_discovery=False)
    external = str(message.get("external_message_id") or "")
    full = service.users().messages().get(userId="me", id=external, format="full", fields="payload").execute()
    metas: list[AttachmentMeta] = gmail_attachment_metas((full or {}).get("payload"))
    meta = pick_attachment(metas, row, siblings)
    if meta is None or not (meta.part_ref or meta.data):
        raise _not_found()
    if isinstance(meta.size, int) and meta.size > MAX_DOWNLOAD_BYTES:
        raise _too_large()
    if meta.part_ref:
        body = service.users().messages().attachments().get(userId="me", messageId=external, id=meta.part_ref).execute()
        data = str((body or {}).get("data") or "")
    else:
        data = meta.data  # parte pequeña que Gmail ya entregó en línea (sin attachmentId)
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def _graph_fetch(account: dict, message: dict, row: dict, siblings: list[dict]) -> bytes:
    from app.services import microsoft_import

    external = str(message.get("external_message_id") or "")
    parts = external.split(":", 2)
    if len(parts) != 3 or parts[0] != "microsoft" or not parts[2]:
        raise _not_found()
    base = f"{microsoft_import.MICROSOFT_GRAPH_BASE}/me/messages/{quote(parts[2], safe='')}/attachments"
    listing = microsoft_import._graph_get_with_refresh(account, base, params={"$select": GRAPH_ATTACHMENT_SELECT})
    meta = pick_attachment(graph_attachment_metas(listing), row, siblings)
    if meta is None or not meta.part_ref:
        raise _not_found()
    if isinstance(meta.size, int) and meta.size > MAX_DOWNLOAD_BYTES:
        raise _too_large()
    # Ids de Graph pueden traer «/», «+» o «=»: un solo segmento codificado.
    item = microsoft_import._graph_get_with_refresh(account, f"{base}/{quote(meta.part_ref, safe='')}")
    if str((item or {}).get("@odata.type") or "") != "#microsoft.graph.fileAttachment":
        raise HTTPException(status_code=415, detail={"status": "unsupported", "message": "Este adjunto no es un archivo descargable."})
    return base64.b64decode(str(item.get("contentBytes") or ""))


Fetcher = Callable[[dict, dict, dict, list[dict]], bytes]
FETCHERS: dict[str, Fetcher] = {"imap": _imap_fetch, "gmail": _gmail_fetch, "graph": _graph_fetch}


def _family(account: dict[str, Any]) -> str:
    provider = str(account.get("provider") or "").strip().lower()
    if provider == "google":
        return "gmail"
    if provider in IMAP_PROVIDERS:
        return "imap"
    if provider in GRAPH_PROVIDERS:
        return "graph"
    raise _not_found()


def download_attachment(
    client: Any,
    workspace_id: str,
    attachment_id: str,
    *,
    plan_tier: str = "standard",
) -> DownloadedAttachment:
    row, message, account = owned_attachment(client, workspace_id, attachment_id)
    if is_blocked(row.get("filename"), row.get("mime_type")):
        raise HTTPException(
            status_code=415,
            detail={"status": "blocked_type", "message": "Por seguridad no se descargan ejecutables ni scripts."},
        )
    max_bytes, effective_tier = resolve_attachment_limit(plan_tier)
    size = row.get("size")
    if isinstance(size, int) and size > max_bytes:
        raise _too_large(max_bytes=max_bytes, size=size, plan_tier=effective_tier)
    if str(account.get("status") or "") != "active":
        raise HTTPException(status_code=409, detail={"status": "mailbox_unavailable",
                                                     "message": "Vuelve a conectar el buzón para descargar adjuntos."})
    siblings = _rows(client.table("attachments").select("id,filename,mime_type,size,created_at").eq(
        "message_id", str(message["id"])).execute())
    fetcher = FETCHERS[_family(account)]
    try:
        content = fetcher(account, message, row, siblings)
    except HTTPException:
        raise
    except Exception as error:
        raise HTTPException(status_code=502, detail={"status": "provider_error",
                                                     "message": "El proveedor no entregó el adjunto."}) from error
    if len(content) > max_bytes:
        raise _too_large(max_bytes=max_bytes, size=len(content), plan_tier=effective_tier)
    return DownloadedAttachment(content=content, filename=sanitize_filename(row.get("filename")),
                                mime_type=str(row.get("mime_type") or ""))
