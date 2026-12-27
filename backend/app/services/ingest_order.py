"""Orden de descarga: más recientes primero (Donexto).

APAGADO por defecto (INGEST_NEWEST_FIRST) hasta la confirmación de Héctor.

Hoy las referencias IMAP/Microsoft se concatenan por carpeta (todo INBOX, luego
Enviados, luego otras, luego spam/papelera), cada carpeta de más reciente a más
antigua. Con la bandera encendida se mezclan por fecha real (INTERNALDATE en
IMAP, receivedDateTime en Graph) para que la descarga avance de lo más reciente
a lo más antiguo en todo el buzón. Si no se puede obtener la fecha, se conserva
el orden anterior (fallback seguro). Gmail ya lista de más reciente a más antiguo.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Callable

NEWEST_FIRST_FLAG = "INGEST_NEWEST_FIRST"
_TRUE = {"1", "true", "yes", "on", "si", "sí"}


def newest_first_enabled() -> bool:
    return os.getenv(NEWEST_FIRST_FLAG, "").strip().lower() in _TRUE


def _ts(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, bytes):
        value = value.decode("ascii", errors="ignore")
    text = str(value).strip().strip('"')
    if not text:
        return None
    try:
        parsed = parsedate_to_datetime(text)
    except Exception:
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


def merge_newest_first(refs: list[str], dates: dict[str, float | None]) -> list[str]:
    """Orden estable por fecha descendente; sin fecha, al final conservando su orden."""
    indexed = list(enumerate(refs))
    dated = [(i, r) for i, r in indexed if dates.get(r) is not None]
    undated = [r for _i, r in indexed if dates.get(r) is None]
    dated.sort(key=lambda item: (-float(dates[item[1]] or 0.0), item[0]))
    return [r for _i, r in dated] + undated


def imap_internal_dates(client: Any, uids: list[str], chunk: int = 200) -> dict[str, float | None]:
    from app.services.imap_structure import parse_fetch_responses

    out: dict[str, float | None] = {}
    for start in range(0, len(uids), chunk):
        part = uids[start : start + chunk]
        status, fetched = client.uid("FETCH", ",".join(part), "(UID INTERNALDATE)")
        if status != "OK" or not fetched:
            continue
        for response in parse_fetch_responses(fetched):
            uid = response.get("UID")
            if isinstance(uid, bytes):
                uid = uid.decode("ascii", errors="ignore")
            if uid is None:
                continue
            out[str(uid)] = _ts(response.get("INTERNALDATE"))
    return out


def reorder_imap_refs(
    refs: list[str],
    fetch_dates: Callable[[str, list[str]], dict[str, float | None]],
    decode: Callable[[str], tuple[str, str]],
) -> list[str]:
    """Mezcla referencias IMAP de varias carpetas por INTERNALDATE. Fallback: orden original."""
    if not newest_first_enabled() or len(refs) < 2:
        return refs
    by_folder: dict[str, list[str]] = {}
    for ref in refs:
        folder, uid = decode(ref)
        by_folder.setdefault(folder, []).append(uid)
    if len(by_folder) < 2:
        return refs
    dates: dict[str, float | None] = {}
    try:
        for folder, uids in by_folder.items():
            got = fetch_dates(folder, uids)
            for ref in refs:
                f, uid = decode(ref)
                if f == folder:
                    dates[ref] = got.get(uid)
    except Exception:
        return refs
    if not any(v is not None for v in dates.values()):
        return refs
    return merge_newest_first(refs, dates)


def reorder_graph_refs(refs: list[str], dates_by_ref: dict[str, Any]) -> list[str]:
    if not newest_first_enabled() or len(refs) < 2:
        return refs
    dates = {ref: _ts(dates_by_ref.get(ref)) for ref in refs}
    if not any(v is not None for v in dates.values()):
        return refs
    return merge_newest_first(refs, dates)
