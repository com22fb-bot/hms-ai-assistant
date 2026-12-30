from __future__ import annotations

from app.services.body_storage import trim_noise_row

from typing import Any

from fastapi import HTTPException
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from app.services import exclusion_gate as gate
from app.services.rfc_headers import apply_standardized_rfc_fields, record_imported_contacts
from app.services.attachment_meta import (
    gmail_attachment_metas,
    has_attachments as unified_has_attachments,
    persist_attachment_metadata,
)
from app.services.import_categories import skip_message
from app.services.import_exclusion_policy import ExclusionPolicyError, resolve_exclusions
from app.services.mail_direction import direction_from_labels
from app.services.gmail_sync import (
    _extract_bodies,
    _first_row,
    _format_sender,
    _get_header,
    _get_or_create_thread,
    _parse_addresses,
    _parse_received_at,
    _to_iso,
    _utc_now,
)
from app.security.identity import require_google_account
from app.services.oauth_storage import OAuthStorage
from app.utils.mail_clean import import_body


def _rows(response: Any) -> list[dict[str, Any]]:
    data = getattr(response, "data", None)

    if isinstance(data, list):
        return [
            item
            for item in data
            if isinstance(item, dict)
        ]

    if isinstance(data, dict):
        return [data]

    return []


def _message_direction(labels: list[str]) -> str:
    return direction_from_labels(labels)


def _references_list(raw_value: str) -> list[str]:
    return [
        item.strip()
        for item in raw_value.split()
        if item.strip()
    ]


def _existing_message_ids(
    *,
    client: Any,
    account_id: str,
    external_ids: list[str],
) -> set[str]:
    if not external_ids:
        return set()

    from app.services.supabase_retry import retry_supabase

    response = retry_supabase(
        lambda: client.table("communication_messages")
        .select("external_message_id")
        .eq("account_id", account_id)
        .in_("external_message_id", external_ids)
        .execute(),
        label="import_existing_messages",
    )

    return {
        str(row.get("external_message_id") or "")
        for row in _rows(response)
        if row.get("external_message_id")
    }


NO_ENGINE_GMAIL_LABELS = frozenset({"SPAM", "TRASH"})


def _batch_existing_threads_gmail(
    client: Any,
    account_id: str,
    external_thread_ids: list[str],
) -> dict[str, dict[str, Any]]:
    unique = list(dict.fromkeys(k for k in external_thread_ids if k))
    if not unique:
        return {}
    try:
        response = (
            client.table("communication_threads")
            .select("*")
            .eq("account_id", account_id)
            .in_("external_thread_id", unique)
            .execute()
        )
        return {
            str(row["external_thread_id"]): row
            for row in _rows(response)
            if row.get("external_thread_id") and row.get("id")
        }
    except Exception:
        return {}


def sync_gmail_page(
    *,
    credentials: Credentials,
    batch_size: int = 50,
    page_token: str | None = None,
    query: str | None = None,
    account_id: str | None = None,
    exclude: list[str] | None = None,
    include_spam_trash: bool = False,
    max_references: int | None = None,
) -> dict[str, Any]:
    """
    Sincroniza una página de Gmail.

    El proceso usa lotes pequeños y detección masiva de duplicados.
    El frontend continúa automáticamente mientras exista page token.

    ``exclude=None`` (rutas heredadas /gmail/sync-all, gmail_sync_jobs y su
    reanudación) hereda las exclusiones de la importación inicial guiada; una
    lista (aunque esté vacía) es la elección explícita de la importación guiada.
    Con exclusiones efectivas se piden primero metadatos y solo lo permitido se
    descarga completo (compuerta P1).
    """

    safe_batch_size = min(max(batch_size, 1), 100)
    storage = OAuthStorage()

    if account_id is None:
        _, account = require_google_account()
    else:
        account = storage.get_account(account_id)
        if not account:
            raise HTTPException(
                status_code=404,
                detail={
                    "status": "error",
                    "message": "La cuenta Google de sincronización no existe.",
                },
            )

    account_id = str(account["id"])
    client = storage.client
    try:
        effective_exclude = resolve_exclusions(client, account_id, exclude)
    except ExclusionPolicyError as error:
        raise HTTPException(status_code=503, detail=gate.policy_unavailable_detail()) from error
    use_gate = gate.gate_active(effective_exclude)
    gate_errors = 0
    started_at = _utc_now()

    inserted = 0
    no_engine_inserted = 0
    skipped_excluded = 0
    duplicates = 0
    errors = 0
    error_details: list[dict[str, str]] = []
    inserted_message_ids: list[str] = []
    no_engine_message_ids: list[str] = []

    try:
        gmail_service = build(
            "gmail",
            "v1",
            credentials=credentials,
            cache_discovery=False,
        )

        parameters: dict[str, Any] = {
            "userId": "me",
            "maxResults": safe_batch_size,
        }

        if page_token:
            parameters["pageToken"] = page_token

        if query and query.strip():
            parameters["q"] = query.strip()

        if include_spam_trash:
            parameters["includeSpamTrash"] = True

        list_response = (
            gmail_service.users()
            .messages()
            .list(**parameters)
            .execute()
        )

        references = [
            item
            for item in (list_response.get("messages") or [])
            if isinstance(item, dict)
            and item.get("id")
        ]
        # Tope de la importación inicial: Gmail lista de más reciente a más antiguo.
        # Solo se procesan las referencias que aún caben; el resto no se descarga.
        cap_cut = False
        if max_references is not None:
            limit = max(0, int(max_references))
            if len(references) > limit:
                references = references[:limit]
                cap_cut = True
            elif len(references) >= limit and list_response.get("nextPageToken"):
                cap_cut = True

        external_ids = [
            str(item["id"])
            for item in references
        ]

        existing_ids = _existing_message_ids(
            client=client,
            account_id=account_id,
            external_ids=external_ids,
        )

        duplicates = len(existing_ids)

        pending_references = [
            item
            for item in references
            if str(item["id"]) not in existing_ids
        ]

        next_page_token = list_response.get("nextPageToken")
        staged_items: list[tuple[str, bool, str, str, str, str, dict[str, Any], list[Any]]] = []

        for reference in pending_references:
            external_message_id = str(reference["id"])

            try:
                if use_gate:
                    # Compuerta P1: metadatos primero; lo excluido nunca pide cuerpo ni adjuntos.
                    decision = gate.gmail_decision(
                        gmail_service, external_message_id, effective_exclude, _format_sender
                    )
                    if decision.excluded:
                        skipped_excluded += 1
                        continue
                    if not decision.allowed:
                        errors += 1
                        gate_errors += 1
                        if len(error_details) < 20:
                            error_details.append(gate.error_detail(external_message_id, decision))
                        continue

                raw_message = (
                    gmail_service.users()
                    .messages()
                    .get(
                        userId="me",
                        id=external_message_id,
                        format="full",
                    )
                    .execute()
                )

                payload = raw_message.get("payload") or {}
                headers = payload.get("headers") or []

                external_thread_id = str(
                    raw_message.get("threadId")
                    or external_message_id
                )

                subject = (
                    _get_header(headers, "Subject")
                    or "(Sin asunto)"
                )

                sender_raw = _get_header(headers, "From")
                to_raw = _get_header(headers, "To")
                cc_raw = _get_header(headers, "Cc")
                bcc_raw = _get_header(headers, "Bcc")
                date_header = _get_header(headers, "Date")

                received_at = _parse_received_at(
                    raw_message=raw_message,
                    date_header=date_header,
                )
                received_at_iso = _to_iso(received_at)

                body_text, body_html, _legacy_has_attachments = (
                    _extract_bodies(payload)
                )
                # Solo metadatos (nunca attachments.get): regla única de adjunto.
                attachment_metas = gmail_attachment_metas(payload)
                has_attachments = unified_has_attachments(attachment_metas)

                snippet = str(
                    raw_message.get("snippet") or ""
                ).strip()

                # HTML-only mail: readable text from the HTML, clean snippet.
                body_text, snippet = import_body(
                    body_text, body_html, subject, snippet
                )

                labels = [
                    str(label)
                    for label in (
                        raw_message.get("labelIds") or []
                    )
                    if label
                ]

                recipients = _parse_addresses(to_raw)
                cc = _parse_addresses(cc_raw)
                bcc = _parse_addresses(bcc_raw)
                sender = _format_sender(sender_raw)
                if skip_message(effective_exclude, sender, subject, labels):
                    skipped_excluded += 1
                    continue

                participant_values: list[str] = []

                if sender:
                    participant_values.append(sender)

                for address in recipients + cc + bcc:
                    formatted = (
                        address.get("email")
                        or address.get("name")
                    )

                    if formatted:
                        participant_values.append(formatted)

                participants = ", ".join(
                    dict.fromkeys(participant_values)
                )

                no_engine = any(lbl.upper() in NO_ENGINE_GMAIL_LABELS for lbl in labels)
                message_payload = {
                    "account_id": account_id,
                    "provider": "google",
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
                    "is_unread": "UNREAD" in labels,
                    "snippet": snippet,
                    "direction": _message_direction(labels),
                    "internet_message_id": (
                        _get_header(
                            headers,
                            "Message-ID",
                        ).strip()
                        or None
                    ),
                    "in_reply_to": (
                        _get_header(
                            headers,
                            "In-Reply-To",
                        ).strip()
                        or None
                    ),
                    "references_header": _references_list(
                        _get_header(headers, "References")
                    ),
                    "case_processed": no_engine,
                    "ai_processed": False,
                }
                trim_noise_row(message_payload, headers)
                staged_items.append((
                    external_message_id,
                    no_engine,
                    external_thread_id,
                    subject,
                    participants,
                    received_at_iso or _to_iso(_utc_now()) or "",
                    message_payload,
                    attachment_metas,
                ))

            except Exception as error:
                error_text = str(error).lower()

                if (
                    "duplicate key" in error_text
                    or "unique constraint" in error_text
                    or "23505" in error_text
                ):
                    duplicates += 1
                    continue

                errors += 1

                if len(error_details) < 20:
                    error_details.append(
                        {
                            "message_id": external_message_id,
                            "error": str(error),
                        }
                    )

        # F2: precarga de hilos en 1 consulta y escritura por lote con fallback fila por fila.
        pending_rows: list[tuple[str, bool, dict[str, Any], list[Any]]] = []
        if staged_items:
            thread_cache = _batch_existing_threads_gmail(
                client, account_id, [item[2] for item in staged_items]
            )
            for external_message_id, no_engine, ext_thread_id, subject, participants, last_at, payload_row, metas in staged_items:
                try:
                    thread = thread_cache.get(ext_thread_id)
                    if thread is None:
                        thread = _get_or_create_thread(
                            client=client,
                            account_id=account_id,
                            external_thread_id=ext_thread_id,
                            subject=subject,
                            participants=participants,
                            last_message_at=last_at,
                        )
                        thread_cache[ext_thread_id] = thread
                    payload_row["thread_id"] = str(thread["id"])
                    pending_rows.append((external_message_id, no_engine, payload_row, metas))
                except Exception as error:
                    errors += 1
                    if len(error_details) < 20:
                        error_details.append({"message_id": external_message_id, "error": str(error)})

        # 22. 9.5 (Paquete D): campos RFC estandarizados, solo con RFC_STANDARDIZED_COLUMNS_ENABLED.
        for _pd_item in pending_rows:
            apply_standardized_rfc_fields(_pd_item[2])
        if pending_rows:
            try:
                from app.services.import_upsert import MESSAGE_CONFLICT, insert_ignore_conflicts

                insert_response = insert_ignore_conflicts(
                    client, "communication_messages", [item[2] for item in pending_rows], MESSAGE_CONFLICT
                )
                created = getattr(insert_response, "data", None) or []
                if not isinstance(created, list) or len(created) != len(pending_rows):
                    raise RuntimeError("Supabase no confirmó el lote de mensajes.")
                inserted += len(created)
                for (_ext_id, no_engine, _row, metas), item in zip(pending_rows, created):
                    msg_id = str(item["id"])
                    if no_engine:
                        no_engine_inserted += 1
                        no_engine_message_ids.append(msg_id)
                    else:
                        inserted_message_ids.append(msg_id)
                    persist_attachment_metadata(client, msg_id, metas)
            except Exception:
                for external_message_id, no_engine, payload_row, metas in pending_rows:
                    try:
                        from app.services.import_upsert import MESSAGE_CONFLICT, insert_ignore_conflicts

                        insert_response = insert_ignore_conflicts(client, "communication_messages", payload_row, MESSAGE_CONFLICT)
                        created_message = _first_row(insert_response)
                        if not created_message and getattr(insert_response, "data", None) == []:
                            duplicates += 1
                            continue
                        if not created_message:
                            raise RuntimeError("Supabase no confirmó la creación del mensaje.")
                        inserted += 1
                        msg_id = str(created_message["id"])
                        if no_engine:
                            no_engine_inserted += 1
                            no_engine_message_ids.append(msg_id)
                        else:
                            inserted_message_ids.append(msg_id)
                        persist_attachment_metadata(client, msg_id, metas)
                    except Exception as error:
                        error_text = str(error).lower()
                        if (
                            "duplicate key" in error_text
                            or "unique constraint" in error_text
                            or "23505" in error_text
                        ):
                            duplicates += 1
                            continue
                        errors += 1
                        if len(error_details) < 20:
                            error_details.append({"message_id": external_message_id, "error": str(error)})

        gate.log_gate_errors("google", gate_errors)

        # 22. P2 F2 / P5 (Paquete D): registro de contactos conectado a la importacion,
        # detras de CONTACTS_V1_ENABLED + CONTACTS_IMPORT_HOOK_ENABLED (apagadas). Best-effort.
        _pd_new_ids = list(inserted_message_ids) + list(no_engine_message_ids)
        if _pd_new_ids:
            try:
                from app.services.rfc_headers import contacts_import_hook_enabled
                if contacts_import_hook_enabled():
                    _pd_rows = getattr(
                        client.table("communication_messages").select("*").in_("id", _pd_new_ids).execute(), "data", None
                    ) or []
                    record_imported_contacts(
                        client,
                        workspace_id=account.get("workspace_id"),
                        account=account,
                        rows=_pd_rows if isinstance(_pd_rows, list) else [],
                    )
            except Exception:
                pass
        completed_at = _utc_now()

        if not next_page_token:
            (
                client.table("communication_accounts")
                .update(
                    {
                        "last_sync_at": _to_iso(
                            completed_at
                        )
                    }
                )
                .eq("id", account_id)
                .execute()
            )

        return {
            "status": "ok" if errors == 0 else "partial",
            "connected": True,
            "account_id": account_id,
            "email": account.get("email"),
            "batch_size": safe_batch_size,
            "page_found": len(references),
            "inserted": inserted,
            "inserted_message_ids": inserted_message_ids,
            "no_engine_inserted": no_engine_inserted,
            "no_engine_message_ids": no_engine_message_ids,
            "duplicates": duplicates,
            "skipped_excluded": skipped_excluded,
            "errors": errors,
            "error_details": error_details,
            "next_page_token": None if cap_cut else next_page_token,
            "has_more": bool(next_page_token) and not cap_cut,
            "cap_cut": cap_cut,
            "started_at": _to_iso(started_at),
            "completed_at": _to_iso(completed_at),
        }

    except HttpError as error:
        raise HTTPException(
            status_code=502,
            detail={
                "status": "error",
                "message": (
                    "Google Gmail rechazó la sincronización."
                ),
                "technical_detail": str(error),
            },
        ) from error
