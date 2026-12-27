#!/usr/bin/env python3
"""Descarga/restauración de cuerpos pesados o antiguos a Cloudflare R2 (gzip).

Uso (manual, nunca programado):
  python backend/scripts/body_offload_r2.py offload --account-id UUID [--apply]
  python backend/scripts/body_offload_r2.py restore --account-id UUID [--apply]

Sin --apply solo simula (dry-run). Requiere BODY_OFFLOAD_R2_ENABLED=true y la
migración 20261227_001_body_storage_r2.sql aplicada. No imprime cuerpos.
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.services import body_storage as bs  # noqa: E402

COLUMNS = (
    "id,account_id,subject,snippet,body_text,body_html,received_at,case_processed,"
    "body_storage,body_r2_key,body_sha256"
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["offload", "restore"])
    parser.add_argument("--account-id", required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--limit", type=int, default=500)
    parser.add_argument("--min-bytes", type=int, default=int(os.getenv("BODY_OFFLOAD_MIN_BYTES", "16384")))
    parser.add_argument("--older-than-days", type=int, default=int(os.getenv("BODY_OFFLOAD_OLDER_THAN_DAYS", "90")))
    args = parser.parse_args()

    if not bs.offload_enabled():
        print("BODY_OFFLOAD_R2_ENABLED está apagado: no se hace nada.")
        return 2
    store = bs.get_store()
    if store is None:
        print("Sin destino configurado (R2_* o BODY_OFFLOAD_LOCAL_DIR).")
        return 2

    from app.services.oauth_storage import OAuthStorage

    client = OAuthStorage().client
    rows = (
        client.table("communication_messages")
        .select(COLUMNS)
        .eq("account_id", args.account_id)
        .order("received_at", desc=False)
        .limit(args.limit)
        .execute()
    ).data or []

    done = before = after = 0
    for row in rows:
        if args.action == "offload":
            if not bs.offload_candidate(row, min_bytes=args.min_bytes, older_than_days=args.older_than_days):
                continue
            try:
                result = bs.offload_message(client, row, store, dry_run=not args.apply)
            except Exception as error:
                print(f"omitido {row['id']}: {type(error).__name__}")
                continue
            before += result["before_bytes"]
            after += result["gz_bytes"] + len(str(row.get("snippet") or "").encode())
            done += 1
        else:
            if row.get("body_storage") != bs.BODY_STORAGE_R2:
                continue
            if args.apply and bs.restore_message(client, row, store):
                done += 1
            elif not args.apply:
                done += 1
    mode = "aplicado" if args.apply else "dry-run"
    print(f"{args.action} {mode}: {done} correos; bytes antes={before} después_estimado={after}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
