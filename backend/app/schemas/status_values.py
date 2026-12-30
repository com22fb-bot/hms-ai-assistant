"""Tolerant read-only normalization of stored status values.

Only response payloads are copied and normalized; stored data is never changed.
"""
from __future__ import annotations

import logging
from typing import Any, Collection

logger = logging.getLogger(__name__)

CASE_OPEN = ("new", "analyzing", "in_progress", "delegated", "waiting_internal",
             "waiting_external", "scheduled", "needs_review")
CASE_CLOSED = ("resolved", "closed", "archived", "no_action")
CASE_STATUSES = frozenset(CASE_OPEN + CASE_CLOSED)
CASE_PRIORITIES = frozenset({"low", "normal", "high", "critical"})
CASE_WAITING_ON = frozenset({"internal", "external", "none"})
JOB_STATUSES = frozenset({"queued", "running", "paused", "interrupted", "completed", "failed", "cancelled"})
JOB_MODES = frozenset({"historical", "incremental", "custom"})
RECLASSIFICATION_STATUSES = frozenset({"running", "completed", "failed", "cancelled"})
TRIAGE_CATEGORIES = frozenset({"unreviewed", "action_required", "waiting_external", "review", "notice",
                               "informational", "automated", "promotional", "social", "classifying", "retry_pending"})
MESSAGE_DIRECTIONS = frozenset({"inbound", "outbound", "draft", "system"})
AGENDA_STATUSES = frozenset({"active", "changed", "cancelled"})


def response_value(value: Any, allowed: Collection[str], field: str) -> str:
    if isinstance(value, str) and value in allowed:
        return value
    # Do not log the raw value: it may contain unexpected or private content.
    logger.warning("unknown response value field=%s type=%s; using fallback=unknown", field, type(value).__name__)
    return "unknown"


def normalize_row(row: Any, fields: dict[str, Collection[str]], prefix: str) -> Any:
    if not isinstance(row, dict):
        return row
    out = row
    for name, allowed in fields.items():
        if name not in row:
            continue
        value = row[name]
        if isinstance(value, str) and value in allowed:
            continue
        if out is row:
            out = dict(row)
        out[name] = response_value(value, allowed, f"{prefix}.{name}")
    return out


def public_case(row: Any) -> Any:
    return normalize_row(row, {"status": CASE_STATUSES, "priority": CASE_PRIORITIES,
                               "waiting_on": CASE_WAITING_ON}, "case")


def public_message(row: Any) -> Any:
    if not isinstance(row, dict):
        return row
    out = normalize_row(row, {"direction": MESSAGE_DIRECTIONS, "triage_category": TRIAGE_CATEGORIES}, "message")
    if isinstance(row.get("related_cases"), list):
        related = [public_case(c) for c in row["related_cases"]]
        if out is row:
            out = dict(row)
        out["related_cases"] = related
    return out


def public_job(row: Any) -> Any:
    return normalize_row(row, {"status": JOB_STATUSES, "mode": JOB_MODES}, "job")


def public_messages(payload: Any) -> Any:
    if not isinstance(payload, dict):
        return payload
    out = dict(payload)
    for key in ("messages", "conversations"):
        if isinstance(payload.get(key), list):
            out[key] = [public_message(row) for row in payload[key]]
    return out


def public_import_status(payload: Any) -> Any:
    if not isinstance(payload, dict):
        return payload
    out = dict(payload)
    if payload.get("job_status") is not None:
        out["job_status"] = response_value(payload["job_status"], JOB_STATUSES, "import.job_status")
    for key in ("job", "active", "latest"):
        if isinstance(payload.get(key), dict):
            out[key] = public_job(payload[key])
    if isinstance(payload.get("recent_cases"), list):
        out["recent_cases"] = [public_case(c) for c in payload["recent_cases"]]
    return out
