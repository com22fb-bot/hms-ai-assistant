"""Escrituras idempotentes del proceso de importación (INSERT ... ON CONFLICT DO NOTHING)."""
from __future__ import annotations

from typing import Any

MESSAGE_CONFLICT = "account_id,external_message_id"
THREAD_CONFLICT = "account_id,external_thread_id"


def insert_ignore_conflicts(client: Any, table: str, payload: Any, on_conflict: str) -> Any:
    """Guarda filas nuevas sin cambiar las que ya existen (no reinicia correos ya clasificados)."""
    return (
        client.table(table)
        .upsert(payload, on_conflict=on_conflict, ignore_duplicates=True, default_to_null=False)
        .execute()
    )
