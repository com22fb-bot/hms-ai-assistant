"""Repara remitentes de Yahoo guardados completamente entre comillas (DON-105).

Uso, desde backend/:
  python -m scripts.backfill_quoted_senders --account-id UUID
  python -m scripts.backfill_quoted_senders --account-id UUID --apply --backup /ruta/nueva.json

La conexión sale de SUPABASE_DB_URL. Por defecto solo simula. Solo cambia
communication_messages.sender y communication_threads.participants en Donexto;
no toca buzones ni usa IA. Los resúmenes se recalculan al leer.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import uuid
from pathlib import Path
from typing import Any

from app.services.sender_identity import _parse_wrapped, _wrapped_candidate, canonical_sender, parse_sender


def repaired_sender(value: object) -> str:
    """Devuelve el remitente canónico o la cadena original si no aplica."""
    original = value if isinstance(value, str) else ""
    if not original or not _wrapped_candidate(original):
        return original
    identity = _parse_wrapped(original)
    if not identity.trusted:
        return original
    repaired = canonical_sender(original)
    check = parse_sender(repaired)
    if not check.trusted or check.email != identity.email or check.display_name != identity.display_name:
        return original
    return repaired


def repair_participants(participants: str | None, replacements: dict[str, str]) -> str | None:
    """Sustituye únicamente participantes completos, conservando los demás."""
    if participants is None:
        return participants
    result = participants
    for old, new in replacements.items():
        pattern = r"(^|,\s*)" + re.escape(old) + r"(?=$|,\s*)"
        result = re.sub(pattern, lambda match: match.group(1) + new, result)
    return result


def plan_changes(messages: list[dict[str, Any]], threads: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    message_changes = []
    by_thread: dict[str, dict[str, str]] = {}
    for row in messages:
        if row.get("provider") != "yahoo":
            continue
        old = row.get("sender")
        new = repaired_sender(old)
        if isinstance(old, str) and new != old:
            message_changes.append({"id": str(row["id"]), "old": old, "new": new})
            if row.get("thread_id"):
                by_thread.setdefault(str(row["thread_id"]), {})[old] = new

    thread_changes = []
    for thread in threads:
        replacements = by_thread.get(str(thread["id"]))
        if not replacements:
            continue
        old = thread.get("participants")
        new = repair_participants(old, replacements)
        if new != old:
            thread_changes.append({"id": str(thread["id"]), "old": old, "new": new})
    return {"communication_messages": message_changes, "communication_threads": thread_changes}


def write_backup(path: str, account_id: str, plan: dict[str, Any]) -> None:
    target = Path(path)
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump({"account_id": account_id, "changes": plan}, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())


def run(conn: Any, account_id: str, apply: bool = False, backup: str | None = None, max_messages: int = 16) -> dict[str, Any]:
    account_id = str(uuid.UUID(account_id))
    if apply and not backup:
        raise ValueError("--apply requiere --backup")
    with conn.transaction():
        with conn.cursor() as cur:
            if not apply:
                cur.execute("SET TRANSACTION READ ONLY")
            cur.execute("SET LOCAL lock_timeout = '5s'")
            cur.execute("SET LOCAL statement_timeout = '30s'")
            cur.execute("SELECT provider FROM public.communication_accounts WHERE id = %s", (account_id,))
            account = cur.fetchone()
            if not account or account[0] != "yahoo":
                raise ValueError("La cuenta no existe o no es de Yahoo")

            cur.execute(
                """SELECT id, thread_id, provider, sender
                   FROM public.communication_messages
                   WHERE account_id = %s AND provider = 'yahoo'
                     AND left(sender, 1) = chr(34) AND right(sender, 1) = chr(34)
                     AND position('<' in sender) > 0
                   ORDER BY id""",
                (account_id,),
            )
            messages = [
                {"id": str(r[0]), "thread_id": str(r[1]) if r[1] else None, "provider": r[2], "sender": r[3]}
                for r in cur.fetchall()
            ]
            messages = [m for m in messages if repaired_sender(m["sender"]) != m["sender"]]
            if len(messages) > max_messages:
                raise RuntimeError(f"Hay {len(messages)} mensajes; el límite es {max_messages}")
            thread_ids = sorted({m["thread_id"] for m in messages if m["thread_id"]})

            if apply and messages:
                cur.execute(
                    "SELECT id FROM public.communication_threads WHERE account_id = %s AND id = ANY(%s::uuid[]) ORDER BY id FOR UPDATE",
                    (account_id, thread_ids),
                )
                cur.fetchall()
                cur.execute(
                    """SELECT id, thread_id, sender FROM public.communication_messages
                       WHERE account_id = %s AND provider = 'yahoo' AND id = ANY(%s::uuid[])
                       ORDER BY id FOR UPDATE""",
                    (account_id, [m["id"] for m in messages]),
                )
                locked = {str(r[0]): (str(r[1]) if r[1] else None, r[2]) for r in cur.fetchall()}
                for m in messages:
                    if locked.get(m["id"]) != (m["thread_id"], m["sender"]):
                        raise RuntimeError("Un mensaje cambió durante la reparación; no se aplicó nada")

            cur.execute(
                "SELECT id, participants FROM public.communication_threads WHERE account_id = %s AND provider = 'yahoo' AND id = ANY(%s::uuid[])",
                (account_id, thread_ids),
            )
            threads = [{"id": str(r[0]), "participants": r[1]} for r in cur.fetchall()]
            plan = plan_changes(messages, threads)
            counts = {key: len(value) for key, value in plan.items()}
            if apply and (plan["communication_messages"] or plan["communication_threads"]):
                write_backup(str(backup), account_id, plan)
                cur.execute(
                    """UPDATE public.communication_messages AS m
                       SET sender = c.new
                       FROM jsonb_to_recordset(%s::jsonb) AS c(id uuid, old text, new text)
                       WHERE m.id = c.id AND m.account_id = %s AND m.provider = 'yahoo' AND m.sender = c.old""",
                    (json.dumps(plan["communication_messages"]), account_id),
                )
                if cur.rowcount != counts["communication_messages"]:
                    raise RuntimeError("Cambio concurrente en mensajes; se revierte la transacción")
                cur.execute(
                    """UPDATE public.communication_threads AS t
                       SET participants = c.new
                       FROM jsonb_to_recordset(%s::jsonb) AS c(id uuid, old text, new text)
                       WHERE t.id = c.id AND t.account_id = %s AND t.provider = 'yahoo' AND t.participants = c.old""",
                    (json.dumps(plan["communication_threads"]), account_id),
                )
                if cur.rowcount != counts["communication_threads"]:
                    raise RuntimeError("Cambio concurrente en conversaciones; se revierte la transacción")
    return {"applied": apply, **counts}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--account-id", required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--backup")
    parser.add_argument("--max-messages", type=int, default=16)
    args = parser.parse_args()
    dsn = os.environ.get("SUPABASE_DB_URL")
    if not dsn:
        parser.error("Falta SUPABASE_DB_URL")
    import psycopg

    with psycopg.connect(dsn, autocommit=True) as conn:
        result = run(conn, args.account_id, apply=args.apply, backup=args.backup, max_messages=args.max_messages)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
