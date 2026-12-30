from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.schemas.status_values import CASE_PRIORITIES, CASE_STATUSES, CASE_WAITING_ON, response_value


CaseStatus = Literal[
    "new",
    "analyzing",
    "in_progress",
    "delegated",
    "waiting_internal",
    "waiting_external",
    "resolved",
    "closed",
    "archived",
    "scheduled",
    "no_action",
    "needs_review",
]

CaseStatusResponse = Literal[CaseStatus, "unknown"]
CasePriorityResponse = Literal["low", "normal", "high", "critical", "unknown"]

CasePriority = Literal[
    "low",
    "normal",
    "high",
    "critical",
]

WaitingOnResponse = Literal["internal", "external", "none", "unknown"]

WaitingOn = Literal[
    "internal",
    "external",
    "none",
]


class CaseEventResponse(BaseModel):
    id: UUID
    case_id: UUID
    message_id: UUID | None = None
    event_type: str
    level: int = Field(ge=0, le=4)
    title: str
    description: str | None = None
    actor_type: str
    actor_identifier: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class CaseListItem(BaseModel):
    id: UUID
    title: str
    case_type: str
    status: CaseStatusResponse
    priority: CasePriorityResponse
    risk_score: int = Field(ge=0, le=100)
    confidence: float
    summary: str | None = None
    requested_action: str | None = None
    requester_name: str | None = None
    requester_email: str | None = None
    current_owner_email: str | None = None
    waiting_on: WaitingOnResponse
    opened_at: datetime
    last_activity_at: datetime
    due_at: datetime | None = None
    event_at: datetime | None = None
    resolved_at: datetime | None = None
    source_count: int
    reminder_count: int
    # Rule-based reading of the primary email (mail_insights, computed on read).
    insight: dict[str, Any] | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


    @field_validator("status", mode="before")
    @classmethod
    def _tolerant_status(cls, value: Any) -> str:
        return response_value(value, CASE_STATUSES, "case.status")

    @field_validator("priority", mode="before")
    @classmethod
    def _tolerant_priority(cls, value: Any) -> str:
        return response_value(value, CASE_PRIORITIES, "case.priority")

    @field_validator("waiting_on", mode="before")
    @classmethod
    def _tolerant_waiting_on(cls, value: Any) -> str:
        return response_value(value, CASE_WAITING_ON, "case.waiting_on")

    @field_validator("event_at", mode="before")
    @classmethod
    def _tolerant_event_at(cls, value: Any) -> Any:
        if value is None or isinstance(value, datetime):
            return value
        try:
            return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            logging.getLogger(__name__).warning("invalid response value field=case.event_at; ignoring")
            return None


class CaseDetail(CaseListItem):
    workspace_id: UUID
    account_id: UUID | None = None
    primary_thread_id: UUID | None = None
    normalized_subject: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime
    participants: list[dict[str, Any]] = Field(default_factory=list)
    messages: list[dict[str, Any]] = Field(default_factory=list)
    events: list[CaseEventResponse] = Field(default_factory=list)


class CaseListResponse(BaseModel):
    status: str = "ok"
    total: int
    limit: int
    offset: int
    cases: list[CaseListItem]


class CaseDashboardMetrics(BaseModel):
    total_open: int = 0
    critical: int = 0
    waiting_internal: int = 0
    waiting_external: int = 0
    overdue: int = 0
    resolved_today: int = 0
    unread_notifications: int = 0
    scheduled: int = 0
    needs_review: int = 0
    no_action: int = 0
    unknown: int = 0


class CaseDashboardResponse(BaseModel):
    status: str = "ok"
    metrics: CaseDashboardMetrics
    attention: list[CaseListItem] = Field(default_factory=list)
    recent_events: list[CaseEventResponse] = Field(default_factory=list)


class CaseProcessResponse(BaseModel):
    status: str
    account_id: UUID
    requested_limit: int
    found: int
    processed: int
    created_cases: int
    linked_to_existing: int
    errors: int
    error_details: list[dict[str, str]] = Field(default_factory=list)


class CaseUpdateRequest(BaseModel):
    status: CaseStatus | None = None
    priority: CasePriority | None = None
    current_owner_email: str | None = None
    waiting_on: WaitingOn | None = None
    due_at: datetime | None = None
    summary: str | None = None
    requested_action: str | None = None


class NotificationListResponse(BaseModel):
    status: str = "ok"
    total: int
    notifications: list[dict[str, Any]] = Field(default_factory=list)
