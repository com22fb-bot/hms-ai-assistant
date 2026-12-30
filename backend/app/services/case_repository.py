from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException

from app.services.event_engine import create_case_event
from app.security.identity import require_google_account
from app.services.oauth_storage import OAuthStorage
from app.services.insight_attach import attach_case_insights
from app.services.mail_insights import safe_insight
from app.schemas.status_values import CASE_CLOSED, CASE_OPEN, CASE_STATUSES, public_message


_OPEN_STATUSES = list(CASE_OPEN)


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


def _first_row(response: Any) -> dict[str, Any] | None:
    rows = _rows(response)
    return rows[0] if rows else None


def _context() -> tuple[OAuthStorage, dict[str, Any]]:
    _, account = require_google_account()
    return OAuthStorage(), account


def _response_count(response: Any) -> int:
    value = getattr(response, "count", None)

    if value is None:
        return len(_rows(response))

    try:
        return int(value)
    except (TypeError, ValueError):
        return len(_rows(response))


def _apply_case_filters(
    query: Any,
    *,
    account_id: str,
    status: str | None = None,
    priority: str | None = None,
    search: str | None = None,
) -> Any:
    query = query.eq("account_id", account_id)

    if status == "open":
        query = _open_case_query(query)
    elif status == "done":
        query = query.in_("status", list(CASE_CLOSED))
    elif status == "unknown":
        query = _unknown_status_query(query)
    elif status:
        query = query.eq("status", status)

    if priority:
        query = query.eq("priority", priority)

    if search and search.strip():
        query = query.ilike(
            "title",
            f"%{search.strip()}%",
        )

    return query


def _open_case_query(query: Any) -> Any:
    # Unknown future states remain visible to the user instead of disappearing.
    return query.or_("status.is.null,status.not.in.(" + ",".join(CASE_CLOSED) + ")")


def _unknown_status_query(query: Any) -> Any:
    return query.or_("status.is.null,status.not.in.(" + ",".join(sorted(CASE_STATUSES)) + ")")


def list_cases(
    *,
    limit: int = 50,
    offset: int = 0,
    status: str | None = None,
    priority: str | None = None,
    search: str | None = None,
) -> dict[str, Any]:
    storage, account = _context()
    account_id = str(account["id"])
    safe_limit = min(max(limit, 1), 200)
    safe_offset = max(offset, 0)

    count_query = _apply_case_filters(
        storage.client.table("intelligent_cases").select(
            "id",
            count="exact",
        ),
        account_id=account_id,
        status=status,
        priority=priority,
        search=search,
    )
    total = _response_count(count_query.limit(1).execute())

    data_query = _apply_case_filters(
        storage.client.table("intelligent_cases").select("*"),
        account_id=account_id,
        status=status,
        priority=priority,
        search=search,
    )
    cases = _rows(
        data_query
        .order("risk_score", desc=True)
        .order("last_activity_at", desc=True)
        .range(safe_offset, safe_offset + safe_limit - 1)
        .execute()
    )

    return {
        "status": "ok",
        "total": total,
        "limit": safe_limit,
        "offset": safe_offset,
        "cases": attach_case_insights(storage.client, account_id, cases),
    }


def get_case(case_id: str) -> dict[str, Any]:
    storage, account = _context()
    client = storage.client

    case = _first_row(
        (
            client.table("intelligent_cases")
            .select("*")
            .eq("account_id", str(account["id"]))
            .eq("id", case_id)
            .limit(1)
            .execute()
        )
    )

    if not case:
        raise HTTPException(
            status_code=404,
            detail={
                "status": "error",
                "message": "Caso no encontrado.",
            },
        )

    participants = _rows(
        (
            client.table("case_participants")
            .select("*")
            .eq("case_id", case_id)
            .order("message_count", desc=True)
            .execute()
        )
    )

    links = _rows(
        (
            client.table("case_messages")
            .select("message_id,relation_type,is_primary,linked_at")
            .eq("case_id", case_id)
            .order("linked_at")
            .execute()
        )
    )

    messages: list[dict[str, Any]] = []

    for link in links:
        base_columns = (
            "id,sender,recipients,subject,snippet,body_text,body_html,"
            "received_at,labels,is_unread,direction,triage_category"
        )

        def _load(columns: str) -> dict[str, Any] | None:
            return _first_row(
                (
                    client.table("communication_messages")
                    .select(columns)
                    .eq("id", str(link["message_id"]))
                    .limit(1)
                    .execute()
                )
            )

        from app.services.body_storage import offload_enabled

        if offload_enabled():
            try:
                message = _load(base_columns + ",body_storage,body_r2_key,body_sha256")
            except Exception:
                message = _load(base_columns)  # migración aún no aplicada
        else:
            message = _load(base_columns)

        if message:
            from app.services.body_storage import hydrate_bodies

            hydrate_bodies([message])
            # Insight from the full body; the heavy HTML is not returned.
            insight = safe_insight(message)
            message = {key: value for key, value in message.items() if key != "body_html"}
            messages.append(
                {
                    **message,
                    "insight": insight,
                    "relation_type": link.get("relation_type"),
                    "is_primary": link.get("is_primary"),
                    "linked_at": link.get("linked_at"),
                }
            )

    events = _rows(
        (
            client.table("case_events")
            .select("*")
            .eq("case_id", case_id)
            .order("created_at", desc=True)
            .execute()
        )
    )

    primary = next((m for m in messages if m.get("is_primary")), messages[0] if messages else None)
    return {
        **case,
        "insight": (primary or {}).get("insight"),
        "participants": participants,
        "messages": [public_message(message) for message in messages],
        "events": events,
    }


def update_case(
    *,
    case_id: str,
    changes: dict[str, Any],
) -> dict[str, Any]:
    storage, account = _context()
    client = storage.client

    current = _first_row(
        (
            client.table("intelligent_cases")
            .select("*")
            .eq("account_id", str(account["id"]))
            .eq("id", case_id)
            .limit(1)
            .execute()
        )
    )

    if not current:
        raise HTTPException(
            status_code=404,
            detail={
                "status": "error",
                "message": "Caso no encontrado.",
            },
        )

    payload = {
        key: value
        for key, value in changes.items()
        if value is not None
    }

    new_status = payload.get("status")

    if new_status == "resolved":
        payload["resolved_at"] = datetime.now(
            timezone.utc
        ).isoformat()
        payload["waiting_on"] = "none"

    if new_status == "closed":
        payload["closed_at"] = datetime.now(
            timezone.utc
        ).isoformat()
        payload["waiting_on"] = "none"

    updated = _first_row(
        (
            client.table("intelligent_cases")
            .update(payload)
            .eq("id", case_id)
            .execute()
        )
    )

    create_case_event(
        client=client,
        workspace_id=str(account["workspace_id"]),
        case_id=case_id,
        event_type="case_updated",
        level=2 if new_status in ("resolved", "closed") else 1,
        title=(
            "Caso resuelto"
            if new_status == "resolved"
            else "Caso actualizado"
        ),
        description=(
            f"Cambios aplicados: {', '.join(sorted(payload))}"
        ),
        actor_type="user",
        dedupe_key=None,
        metadata={
            "previous_status": current.get("status"),
            "changes": payload,
        },
    )

    return updated or {
        **current,
        **payload,
    }


def _count_cases(
    *,
    client: Any,
    account_id: str,
    statuses: list[str] | None = None,
    priority: str | None = None,
    waiting_on: str | None = None,
    due_before: str | None = None,
    resolved_from: str | None = None,
    resolved_before: str | None = None,
    open_only: bool = False,
    unknown_only: bool = False,
) -> int:
    query = (
        client.table("intelligent_cases")
        .select("id", count="exact")
        .eq("account_id", account_id)
    )

    if open_only:
        query = _open_case_query(query)
    elif unknown_only:
        query = _unknown_status_query(query)
    elif statuses:
        query = query.in_("status", statuses)
    if priority:
        query = query.eq("priority", priority)
    if waiting_on:
        query = query.eq("waiting_on", waiting_on)
    if due_before:
        query = query.lt("due_at", due_before)
    if resolved_from:
        query = query.gte("resolved_at", resolved_from)
    if resolved_before:
        query = query.lt("resolved_at", resolved_before)

    return _response_count(query.limit(1).execute())


def _run_parallel(jobs: dict[str, Any]) -> dict[str, Any]:
    """Ejecuta funciones independientes en paralelo; propaga el primer error."""
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=min(len(jobs), 9)) as pool:
        futures = {name: pool.submit(job) for name, job in jobs.items()}
        return {name: future.result() for name, future in futures.items()}


def dashboard() -> dict[str, Any]:
    storage, account = _context()
    client = storage.client
    account_id = str(account["id"])
    workspace_id = str(account["workspace_id"])
    now = datetime.now(timezone.utc)
    today_start = datetime(
        year=now.year,
        month=now.month,
        day=now.day,
        tzinfo=timezone.utc,
    )
    tomorrow_start = today_start + timedelta(days=1)

    # Las 9 consultas son independientes: se lanzan juntas en vez de una tras
    # otra (el tiempo total es el de la más lenta, no la suma).
    jobs: dict[str, Any] = {
        "total_open": lambda: _count_cases(
            client=client, account_id=account_id, open_only=True
        ),
        "critical": lambda: _count_cases(
            client=client,
            account_id=account_id,
            open_only=True,
            priority="critical",
        ),
        "waiting_internal": lambda: _count_cases(
            client=client,
            account_id=account_id,
            open_only=True,
            waiting_on="internal",
        ),
        "waiting_external": lambda: _count_cases(
            client=client,
            account_id=account_id,
            open_only=True,
            waiting_on="external",
        ),
        "overdue": lambda: _count_cases(
            client=client,
            account_id=account_id,
            open_only=True,
            due_before=now.isoformat(),
        ),
        "resolved_today": lambda: _count_cases(
            client=client,
            account_id=account_id,
            resolved_from=today_start.isoformat(),
            resolved_before=tomorrow_start.isoformat(),
        ),
        "unread_notifications": lambda: _response_count(
            (
                client.table("case_notifications")
                .select("id", count="exact")
                .eq("workspace_id", workspace_id)
                .is_("read_at", "null")
                .limit(1)
                .execute()
            )
        ),
        "_attention": lambda: _rows(
            (
                _open_case_query(
                    client.table("intelligent_cases")
                    .select("*")
                    .eq("account_id", account_id)
                )
                .order("risk_score", desc=True)
                .order("last_activity_at", desc=True)
                .limit(200)
                .execute()
            )
        ),
        "_events": lambda: _rows(
            (
                client.table("case_events")
                .select("*")
                .eq("workspace_id", workspace_id)
                .order("created_at", desc=True)
                .limit(200)
                .execute()
            )
        ),
    }
    for extra_status in ("scheduled", "needs_review", "no_action"):
        jobs[extra_status] = lambda extra_status=extra_status: _count_cases(
            client=client, account_id=account_id, statuses=[extra_status]
        )
    jobs["unknown"] = lambda: _count_cases(client=client, account_id=account_id, unknown_only=True)

    from app.services.supabase_retry import retry_supabase

    def _retrying(name, query):
        return lambda: retry_supabase(query, label="cases_dashboard_" + name.lstrip("_"))

    results = _run_parallel({name: _retrying(name, query) for name, query in jobs.items()})
    attention = results.pop("_attention")
    events = results.pop("_events")
    metrics = {
        key: results[key]
        for key in (
            "total_open",
            "critical",
            "waiting_internal",
            "waiting_external",
            "overdue",
            "resolved_today",
            "unread_notifications",
            "scheduled",
            "needs_review",
            "no_action",
            "unknown",
        )
    }

    return {
        "status": "ok",
        "metrics": metrics,
        "attention": attention,
        "recent_events": events,
    }


def list_notifications(
    *,
    unread_only: bool = True,
    limit: int = 50,
) -> dict[str, Any]:
    storage, account = _context()
    safe_limit = min(max(limit, 1), 200)

    query = (
        storage.client.table("case_notifications")
        .select("*")
        .eq("workspace_id", str(account["workspace_id"]))
        .order("created_at", desc=True)
        .limit(safe_limit)
    )

    if unread_only:
        query = query.is_("read_at", "null")

    notifications = _rows(query.execute())

    return {
        "status": "ok",
        "total": len(notifications),
        "notifications": notifications,
    }
