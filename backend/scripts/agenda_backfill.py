"""Relleno de la agenda (AGEN-01) para UNA cuenta. Se corre solo al publicar,
con la confirmación de Héctor.

- Por omisión es simulación (--dry-run): solo lee y muestra conteos por tipo,
  sin títulos ni datos personales.
- --apply exige AGENDA_EXTRACTION_ENABLED=true y escribe SOLO en agenda_items.
- Nunca escribe en communication_messages ni en intelligent_cases, nunca toca
  el buzón y nunca llama la recuperación antigua.

Uso:
  doppler run -p donexto -c prd -- python scripts/agenda_backfill.py --account-id <uuid> --workspace-id <uuid>
  doppler run -p donexto -c prd -- env AGENDA_EXTRACTION_ENABLED=true python scripts/agenda_backfill.py --account-id <uuid> --workspace-id <uuid> --apply
"""

from __future__ import annotations

import argparse
import collections
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.services import agenda_extraction as ag  # noqa: E402
from app.services.oauth_storage import OAuthStorage  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--account-id", required=True)
    parser.add_argument("--workspace-id", required=True)
    parser.add_argument("--limit", type=int, default=ag.SCAN_LIMIT)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)

    client = OAuthStorage().client
    items = ag.scan_messages(client, args.account_id, limit=args.limit)
    counts = collections.Counter((item["kind"], item["status"]) for item in items)
    print(f"Fechas encontradas: {len(items)}")
    for (kind, status), total in sorted(counts.items()):
        print(f"  {kind:12} {status:10} {total}")
    if not args.apply:
        print("Simulación: no se escribió nada.")
        return 0
    if not ag.enabled():
        print(f"{ag.ENV_FLAG} está apagado: no se escribe nada.")
        return 2
    account = {"id": args.account_id, "workspace_id": args.workspace_id}
    saved = ag._store(client, account, items)  # noqa: SLF001 - mismo módulo de agenda
    print("Guardado en agenda_items." if saved else "La tabla agenda_items no existe: aplica la migración primero.")
    return 0 if saved else 3


if __name__ == "__main__":
    raise SystemExit(main())
