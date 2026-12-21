"""Estandarizacion de cabeceras RFC 5322 (Paquete D — punto 22 / 9.5).

Normaliza Message-ID, In-Reply-To y References de forma identica entre Gmail,
Yahoo, Outlook/Microsoft e IMAP, manteniendo las columnas legacy
(internet_message_id, in_reply_to, references_header) junto con las columnas
estandarizadas (rfc_message_id, rfc_in_reply_to, rfc_references).
"""
from __future__ import annotations

import os
import re
from typing import Any

_MAX_RFC_ID_LEN = 998
_MAX_REFERENCES = 50
_ANGLE_ID_RE = re.compile(r"<[^<>\s]+>")


def normalize_rfc_message_id(value: Any) -> str | None:
    """Devuelve un Message-ID RFC 5322 canonico en minusculas o None."""
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    match = _ANGLE_ID_RE.search(raw)
    token = match.group(0) if match else raw.split()[0]
    cleaned = token.strip().lower()[:_MAX_RFC_ID_LEN]
    if not cleaned:
        return None
    if not cleaned.startswith("<"):
        cleaned = f"<{cleaned}"
    if not cleaned.endswith(">"):
        cleaned = f"{cleaned}>"
    if len(cleaned) <= 2:
        return None
    return cleaned[:_MAX_RFC_ID_LEN]


def normalize_rfc_references(value: Any) -> list[str]:
    """Devuelve lista deduplicada de References RFC 5322 canonicos."""
    if value is None:
        return []
    tokens: list[str] = []
    if isinstance(value, str):
        found = _ANGLE_ID_RE.findall(value)
        tokens = found if found else value.split()
    elif isinstance(value, (list, tuple, set)):
        for item in value:
            if item is None:
                continue
            text = str(item).strip()
            if not text:
                continue
            found = _ANGLE_ID_RE.findall(text)
            tokens.extend(found if found else text.split())
    else:
        return []

    seen: set[str] = set()
    out: list[str] = []
    for token in tokens:
        norm = normalize_rfc_message_id(token)
        if not norm or norm in seen:
            continue
        seen.add(norm)
        out.append(norm)
        if len(out) >= _MAX_REFERENCES:
            break
    return out


def standardized_rfc_fields(
    *,
    internet_message_id: Any = None,
    in_reply_to: Any = None,
    references: Any = None,
) -> dict[str, Any]:
    """Genera el conjunto completo de campos RFC legacy + estandarizados."""
    norm_mid = normalize_rfc_message_id(internet_message_id)
    norm_irt = normalize_rfc_message_id(in_reply_to)
    norm_refs = normalize_rfc_references(references)
    raw_mid = str(internet_message_id).strip()[:_MAX_RFC_ID_LEN] if internet_message_id else None
    raw_irt = str(in_reply_to).strip().split()[0][:_MAX_RFC_ID_LEN] if in_reply_to and str(in_reply_to).strip() else None
    fields: dict[str, Any] = {
        "internet_message_id": norm_mid or raw_mid,
        "in_reply_to": norm_irt or raw_irt,
        "references_header": norm_refs,
    }
    if os.getenv("RFC_STANDARDIZED_COLUMNS_ENABLED", "false").strip().lower() not in {"0", "false", "no", "off"}:
        fields["rfc_message_id"] = norm_mid
        fields["rfc_in_reply_to"] = norm_irt
        fields["rfc_references"] = norm_refs
    return fields


def extract_rfc_reply_ids(message: dict[str, Any]) -> list[str]:
    """Extrae todos los IDs de respuesta (In-Reply-To + References) normalizados."""
    ids: list[str] = []
    seen: set[str] = set()
    for raw in (message.get("rfc_in_reply_to"), message.get("in_reply_to")):
        norm = normalize_rfc_message_id(raw)
        if norm and norm not in seen:
            seen.add(norm)
            ids.append(norm)
    for raw_list in (message.get("rfc_references"), message.get("references_header")):
        for norm in normalize_rfc_references(raw_list):
            if norm not in seen:
                seen.add(norm)
                ids.append(norm)
    return ids


def rfc_standardized_columns_enabled() -> bool:
    """Bandera RFC_STANDARDIZED_COLUMNS_ENABLED (apagada por defecto).

    Las columnas rfc_* solo existen tras aplicar la migracion
    20261218_002_paquete_d_rfc_and_k5_learning; por eso la escritura queda
    apagada hasta que la migracion este aplicada (reversible por variable).
    """
    return os.getenv("RFC_STANDARDIZED_COLUMNS_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"}


def apply_standardized_rfc_fields(row: dict[str, Any]) -> dict[str, Any]:
    """Agrega rfc_message_id / rfc_in_reply_to / rfc_references a una fila a insertar.

    No modifica las columnas legacy. Con la bandera apagada devuelve la fila intacta.
    """
    if not rfc_standardized_columns_enabled():
        return row
    fields = standardized_rfc_fields(
        internet_message_id=row.get("internet_message_id"),
        in_reply_to=row.get("in_reply_to"),
        references=row.get("references_header"),
    )
    for key in ("rfc_message_id", "rfc_in_reply_to", "rfc_references"):
        if key in fields:
            row[key] = fields[key]
    return row


def contacts_import_hook_enabled() -> bool:
    """Registro de contactos en la importacion: exige CONTACTS_V1_ENABLED y
    CONTACTS_IMPORT_HOOK_ENABLED (ambas apagadas por defecto; reversible)."""
    truthy = {"1", "true", "yes", "on"}
    return (
        os.getenv("CONTACTS_V1_ENABLED", "false").strip().lower() in truthy
        and os.getenv("CONTACTS_IMPORT_HOOK_ENABLED", "false").strip().lower() in truthy
    )


def record_imported_contacts(
    client: Any,
    *,
    workspace_id: str | None,
    account: dict[str, Any] | None,
    rows: list[dict[str, Any]],
) -> int:
    """Conecta el registro de contactos (CONTACTS_V1, ya en main apagado) a la importacion.

    Best-effort: nunca rompe ni detiene la importacion. Devuelve cuantos mensajes registro.
    """
    if not contacts_import_hook_enabled() or not workspace_id or not account or not rows:
        return 0
    recorded = 0
    try:
        from app.services.contact_registry_service import ContactRegistryService

        service = ContactRegistryService(client)
        for row in rows:
            if not isinstance(row, dict) or not row.get("id"):
                continue
            try:
                service.record_message(str(workspace_id), row, account)
                recorded += 1
            except Exception:
                continue
    except Exception:
        return recorded
    return recorded
