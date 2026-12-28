"""Agenda (AGEN-01): fechas de los correos ya guardados, solo lectura.

Saca de los correos y casos YA almacenados las fechas que le sirven al
usuario: vencimientos de pago, entregas, renovaciones, fin de pruebas
gratis, citas, reservaciones y eventos, incluidos cambios y cancelaciones.

Reglas:
- Solo lee communication_messages e intelligent_cases. Nunca escribe en
  ellas, nunca toca el buzón original y nunca llama la recuperación antigua.
- Reutiliza las funciones PURAS de brain_v1/dates.py (extract_dates). No
  activa BRAIN_V1 ni cambia el motor de clasificación.
- Interruptor AGENDA_EXTRACTION_ENABLED (apagado por omisión). Apagado: la
  agenda solo muestra las fechas que los casos ya traen (due_at/event_at) y
  lo que ya esté guardado en agenda_items; no se lee ningún correo nuevo.
- Encendido: lee como máximo los últimos SCAN_LIMIT correos de la cuenta y
  guarda el resultado en agenda_items (idempotente, upsert por llave única).
  Si la tabla no existe todavía, calcula en memoria y no guarda nada.
- Todas las fechas salen con zona horaria (America/Mexico_City).
"""

from __future__ import annotations

import os
import re
import time as _time
from datetime import datetime, timedelta, timezone
from typing import Any

from app.services.brain_v1.dates import MX, extract_dates
from app.services.brain_v1.protected import fold

ENV_FLAG = "AGENDA_EXTRACTION_ENABLED"
DASHBOARD_FLAG = "NEW_DASHBOARD_ENABLED"
TABLE = "agenda_items"
SCAN_LIMIT = 200
REFRESH_EVERY_SECONDS = 600
TZ_NAME = "America/Mexico_City"

KINDS = ("due", "delivery", "renewal", "trial_end", "appointment", "reservation", "event")
STATUSES = ("active", "changed", "cancelled")

_TRUE = {"1", "true", "yes", "on"}


def enabled() -> bool:
    return os.getenv(ENV_FLAG, "false").strip().lower() in _TRUE


def new_dashboard_enabled() -> bool:
    # Encendido por omisión: apagarlo (false) regresa el tablero anterior.
    return os.getenv(DASHBOARD_FLAG, "true").strip().lower() not in {"0", "false", "no", "off"}


# Orden = prioridad: la primera señal que aparece decide el tipo.
_KIND_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("trial_end", re.compile(r"(prueba gratis|periodo de prueba|free trial|trial (ends|period|expires)|tu prueba (termina|vence))")),
    ("renewal", re.compile(r"(renovacion|se renueva|renovara|renueva|auto-?renew|renews|renewal|proximo cobro|proximo cargo|next (charge|billing|payment date))")),
    ("delivery", re.compile(r"(entrega estimada|llega(ra)? el|fecha de entrega|en camino|out for delivery|estimated delivery|arriving|arrives|delivery date|tu paquete|your package|enviado|shipped)")),
    ("reservation", re.compile(r"(reservacion|reserva\b|tu reserva|booking|reservation|check-?in|itinerario|itinerary|vuelo|flight|hotel)")),
    ("appointment", re.compile(r"(cita|consulta medica|appointment|reunion|meeting|junta)")),
    ("event", re.compile(r"(evento|event|webinar|concierto|concert|festival|ceremonia|graduacion|funcion)")),
    ("due", re.compile(r"(vence|vencimiento|fecha limite|limite de pago|pago minimo|a mas tardar|payment due|due date|\bdue\b|pagar antes|paga antes)")),
]
_CANCEL = re.compile(r"(cancelad[oa]|se cancelo|cancelacion|cancelled|canceled|cancellation)")
_CHANGE = re.compile(r"(reprogramad[oa]|cambio de (fecha|hora)|nueva fecha|nuevo horario|rescheduled|has been moved|new date|new time)")

# Tipo de agenda → "kind" que entiende extract_dates.
_DATES_KIND = {
    "appointment": "appointment",
    "reservation": "booking",
    "event": "event",
    "renewal": "renewal",
    "trial_end": "renewal",
}
_EVENT_KINDS = {"appointment", "reservation", "event"}
# Las frases de entrega no son señales de dates.py; se traducen a "entrega"
# (señal de vencimiento que dates.py sí conoce) solo para leer la fecha.
_DELIVERY_CUE = re.compile(
    r"(estimated delivery|delivery date|expected delivery|arriving|arrives|llegara|llega|fecha estimada)",
    re.I,
)


def detect_kind(subject: str | None, body: str | None) -> str | None:
    text = fold(" ".join(part for part in (subject, (body or "")[:1500]) if part))
    for kind, pattern in _KIND_RULES:
        if pattern.search(text):
            return kind
    return None


def detect_status(subject: str | None, body: str | None) -> str:
    text = fold(" ".join(part for part in (subject, (body or "")[:1500]) if part))
    if _CANCEL.search(text):
        return "cancelled"
    if _CHANGE.search(text):
        return "changed"
    return "active"


def _title(subject: str | None) -> str:
    clean = re.sub(r"^\s*((re|rv|fw|fwd)\s*:\s*)+", "", (subject or "").strip(), flags=re.I)
    clean = re.sub(r"\s+", " ", clean)
    return clean[:140] or "Sin asunto"


def extract_agenda(subject: str | None, body: str | None, received_at: Any) -> list[dict[str, Any]]:
    """Fechas de un correo. Función pura: sin red y sin base de datos."""
    kind = detect_kind(subject, body)
    if not kind:
        return []
    status = detect_status(subject, body)
    title = _title(subject)
    dates_kind = _DATES_KIND.get(kind)
    if status == "cancelled" and kind in _EVENT_KINDS:
        dates_kind = "appointment_cancel"
    if kind == "delivery":
        subject = _DELIVERY_CUE.sub("entrega", subject or "")
        body = _DELIVERY_CUE.sub("entrega", body or "")
    result = extract_dates(subject, body, received_at, kind=dates_kind)
    if kind in _EVENT_KINDS:
        starts, time_known = result.event_at, result.event_time_known
        if not starts and result.due_at:
            starts, time_known = result.due_at, False
    else:
        starts, time_known = result.due_at, False
        if not starts and result.event_at:
            starts, time_known = result.event_at, result.event_time_known
    if not starts:
        return []
    return [
        {
            "kind": kind,
            "status": status,
            "starts_at": starts,
            "time_known": bool(time_known),
            "tz": TZ_NAME,
                "title": title,
        }
    ]


def _parse(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def items_from_case(case: dict[str, Any]) -> list[dict[str, Any]]:
    """Fechas que el caso ya trae (due_at / event_at). Sin leer correo."""
    out: list[dict[str, Any]] = []
    for column, kind in (("due_at", "due"), ("event_at", "event")):
        when = _parse(case.get(column))
        if not when:
            continue
        out.append(
            {
                "kind": kind,
                "status": "active",
                "starts_at": when.astimezone(MX).isoformat(),
                "time_known": column == "event_at",
                "tz": TZ_NAME,
                "title": _title(case.get("title")),
                "source_type": "case",
                "source_id": str(case.get("id")),
            }
        )
    return out


def _rows(response: Any) -> list[dict[str, Any]]:
    data = getattr(response, "data", None)
    if isinstance(data, list):
        return [row for row in data if isinstance(row, dict)]
    if isinstance(data, dict):
        return [data]
    return []


def _missing_table(error: BaseException) -> bool:
    text = str(error).lower()
    return any(token in text for token in ("pgrst205", "42p01", "does not exist", "schema cache", "could not find"))


def scan_messages(client: Any, account_id: str, *, limit: int = SCAN_LIMIT) -> list[dict[str, Any]]:
    """Lee (solo SELECT) los últimos correos recibidos y devuelve sus fechas."""
    from app.services.supabase_retry import retry_supabase

    rows = _rows(
        retry_supabase(
            lambda: client.table("communication_messages")
            .select("id,subject,snippet,body_text,received_at,direction")
            .eq("account_id", account_id)
            .eq("direction", "inbound")
            .order("received_at", desc=True)
            .limit(min(max(limit, 1), SCAN_LIMIT))
            .execute(),
            label="agenda_scan",
        )
    )
    found: list[dict[str, Any]] = []
    for row in rows:
        body = row.get("body_text") or row.get("snippet") or ""
        for item in extract_agenda(row.get("subject"), body, row.get("received_at")):
            found.append({**item, "source_type": "message", "source_id": str(row.get("id"))})
    return found


def _store(client: Any, account: dict[str, Any], items: list[dict[str, Any]]) -> bool:
    if not items:
        return True
    payload = [
        {
            "workspace_id": account.get("workspace_id"),
            "account_id": str(account["id"]),
            "source_type": item["source_type"],
            "source_id": item["source_id"],
            "kind": item["kind"],
            "status": item["status"],
            "starts_at": item["starts_at"],
            "time_known": item["time_known"],
            "tz": item["tz"],
            "title": item["title"],
        }
        for item in items
    ]
    try:
        client.table(TABLE).upsert(payload, on_conflict="account_id,source_type,source_id,kind").execute()
        return True
    except Exception as error:  # noqa: BLE001 - tabla pendiente de migración
        if _missing_table(error):
            return False
        raise


def _stored(client: Any, account_id: str, since: datetime, until: datetime) -> list[dict[str, Any]] | None:
    try:
        from app.services.supabase_retry import retry_supabase

        return _rows(
            retry_supabase(
                lambda: client.table(TABLE)
                .select("source_type,source_id,kind,status,starts_at,time_known,tz,title")
                .eq("account_id", account_id)
                .gte("starts_at", since.isoformat())
                .lte("starts_at", until.isoformat())
                .order("starts_at")
                .limit(300)
                .execute(),
                label="agenda_stored",
            )
        )
    except Exception as error:  # noqa: BLE001
        if _missing_table(error):
            return None
        raise


_last_scan: dict[str, float] = {}


def reset_scan_memory() -> None:
    _last_scan.clear()


def _due_for_scan(account_id: str, now: float) -> bool:
    last = _last_scan.get(account_id)
    return last is None or now - last >= REFRESH_EVERY_SECONDS


def merge_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Una línea por (origen, tipo); una cancelación o cambio gana sobre la fecha vieja."""
    best: dict[tuple[str, str, str], dict[str, Any]] = {}
    for item in items:
        key = (str(item.get("source_type")), str(item.get("source_id")), str(item.get("kind")))
        best[key] = item
    # El mismo título con fecha cancelada marca como cancelada la cita original.
    cancelled = {fold(i["title"]) for i in best.values() if i.get("status") == "cancelled"}
    merged = []
    for item in best.values():
        if item.get("status") == "active" and fold(item["title"]) in cancelled and item.get("kind") in _EVENT_KINDS:
            item = {**item, "status": "cancelled"}
        merged.append(item)
    merged.sort(key=lambda i: str(i.get("starts_at")))
    return merged


def build_agenda(
    client: Any,
    account: dict[str, Any],
    *,
    days_back: int = 7,
    days_ahead: int = 60,
    now: datetime | None = None,
    clock: float | None = None,
) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    since = now - timedelta(days=max(0, min(days_back, 31)))
    until = now + timedelta(days=max(1, min(days_ahead, 180)))
    account_id = str(account["id"])

    from app.services.supabase_retry import retry_supabase

    cases = _rows(
        retry_supabase(
            lambda: client.table("intelligent_cases")
            .select("id,title,due_at,event_at")
            .eq("account_id", account_id)
            .limit(200)
            .execute(),
            label="agenda_cases",
        )
    )
    items: list[dict[str, Any]] = []
    for case in cases:
        items.extend(items_from_case(case))

    extraction = enabled()
    stored = _stored(client, account_id, since, until)
    if extraction:
        tick = clock if clock is not None else _time.monotonic()
        if stored is None or _due_for_scan(account_id, tick):
            scanned = scan_messages(client, account_id)
            _last_scan[account_id] = tick
            saved = stored is not None and _store(client, account, scanned)
            if saved:
                stored = _stored(client, account_id, since, until)
            else:
                stored = (stored or []) + scanned
    items.extend(stored or [])

    window = []
    for item in merge_items(items):
        when = _parse(item.get("starts_at"))
        if when and since <= when <= until:
            window.append({**item, "starts_at": when.astimezone(MX).isoformat()})
    return {"status": "ok", "extraction": extraction, "tz": TZ_NAME, "items": window}
