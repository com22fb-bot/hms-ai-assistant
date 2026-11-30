"""Mundo sintético para la regresión del motor legacy (D1–D5, L1–L10; 30-nov-2026).

Solo datos FICTICIOS: dominios reservados *.example (RFC 2606) y direcciones de
prueba. Ningún correo real, ningún servicio real: FakeSupabase en memoria.
"""
from __future__ import annotations

import os
import random
from collections.abc import Iterable
from typing import Any

os.environ.setdefault("SUPABASE_URL", "http://127.0.0.1:9")
os.environ.setdefault("SUPABASE_SECRET_KEY", "dummy-unit-test")
os.environ["BRAIN_V1_ENABLED"] = "false"
os.environ["CONTACTS_V1_ENABLED"] = "false"

from tests.fake_supabase import FakeSupabase

W1, W2 = "00000000-0000-4000-8000-0000000000w1", "00000000-0000-4000-8000-0000000000w2"
A1, A2, B1 = "acc-u1-buzon-a", "acc-u1-buzon-b", "acc-u2-buzon-a"
OWN_A = "persona.uno@correo-a.example"
OWN_B = "persona.uno@correo-b.example"
OTHER_USER = "persona.dos@correo-a.example"
ACCOUNTS = {
    A1: {"id": A1, "workspace_id": W1, "email": OWN_A, "provider": "gmail", "status": "active"},
    A2: {"id": A2, "workspace_id": W1, "email": OWN_B, "provider": "yahoo", "status": "active"},
    B1: {"id": B1, "workspace_id": W2, "email": OTHER_USER, "provider": "gmail", "status": "active"},
}


def at(day: int, hour: int = 10, minute: int = 0, second: int = 0, month: int = 10) -> str:
    return f"2026-{month:02d}-{day:02d}T{hour:02d}:{minute:02d}:{second:02d}+00:00"


def msg(mid: str, account: str, sender: str, subject: str, body: str, received_at: Any, *,
        labels: Iterable[str] = ("INBOX",), thread: str | None = None, imid: str | None = None,
        irt: str | None = None, refs: Iterable[str] = (), to: Iterable[str] | None = None,
        cc: Iterable[str] = ()) -> dict[str, Any]:
    labels = list(labels)
    if to is None:
        to = [ACCOUNTS[account]["email"]]
    return {
        "id": mid, "account_id": account, "thread_id": thread if thread is not None else f"t-{mid}",
        "external_message_id": mid, "internet_message_id": imid or f"<{mid}@mail.example>",
        "sender": sender, "recipients": [{"email": x} for x in to], "cc": [{"email": x} for x in cc],
        "bcc": [], "subject": subject, "body_text": body, "snippet": body[:200],
        "received_at": received_at, "labels": labels, "is_unread": True,
        "direction": "outbound" if "SENT" in labels else "inbound", "case_processed": False,
        "in_reply_to": irt, "references_header": list(refs), "triage_category": None,
    }


def case_row(cid: str, *, account: str = A1, workspace: str = W1, thread: str | None = None,
             title: str = "Caso", status: str = "new", waiting_on: str = "internal",
             opened_at: str | None = None, last_activity_at: str | None = None,
             requester: str | None = None, event_key: str | None = None,
             event_recipients: list[str] | None = None, priority: str = "normal",
             risk: int = 40) -> dict[str, Any]:
    from app.services.case_engine import normalize_subject

    metadata: dict[str, Any] = {"created_by": "fixture"}
    if event_key:
        metadata["event_key"] = event_key
    if event_recipients:
        metadata["event_recipients"] = event_recipients
    return {
        "id": cid, "workspace_id": workspace, "account_id": account, "primary_thread_id": thread,
        "title": title, "normalized_subject": normalize_subject(title), "status": status,
        "waiting_on": waiting_on, "opened_at": opened_at or at(1), "last_activity_at": last_activity_at or opened_at or at(1),
        "requester_email": requester, "priority": priority, "risk_score": risk, "source_count": 1,
        "reminder_count": 0, "summary": "", "metadata": metadata,
    }


def world(messages: Iterable[dict[str, Any]] = (), cases: Iterable[dict[str, Any]] = (),
          links: Iterable[dict[str, Any]] = ()) -> FakeSupabase:
    return FakeSupabase({
        "communication_accounts": [dict(a) for a in ACCOUNTS.values()],
        "communication_messages": [dict(m) for m in messages],
        "intelligent_cases": [dict(c) for c in cases],
        "case_messages": [dict(link) for link in links],
        "case_events": [], "case_participants": [], "case_notifications": [],
        "organizational_patterns": [], "learning_patterns": [],
    })


def run_pending(db: FakeSupabase, account: str = A1, *, limit: int = 500,
                message_ids: list[str] | None = None) -> dict[str, Any]:
    """Pipeline real (classify_pending_messages → process_message → commit_fenced) sobre el fake."""
    import app.services.oauth_storage as oauth_storage
    from app.services.safe_case_classifier import classify_pending_messages

    class Storage:
        client = db

        def get_account(self, account_id: str) -> dict[str, Any] | None:
            return next((dict(a) for a in db.tables["communication_accounts"] if a["id"] == account_id), None)

    original = oauth_storage.OAuthStorage
    oauth_storage.OAuthStorage = lambda *a, **k: Storage()  # type: ignore[assignment]
    try:
        return classify_pending_messages(account_id=account, workspace_id=ACCOUNTS[account]["workspace_id"],
                                         limit=limit, message_ids=message_ids)
    finally:
        oauth_storage.OAuthStorage = original


def link_of(db: FakeSupabase, message_id: str) -> str | None:
    rows = [r for r in db.tables.get("case_messages", []) if r.get("message_id") == message_id]
    assert len(rows) <= 1, f"{message_id} vinculado {len(rows)} veces"
    return rows[0]["case_id"] if rows else None


def case_of(db: FakeSupabase, case_id: str | None) -> dict[str, Any] | None:
    return next((c for c in db.tables["intelligent_cases"] if c["id"] == case_id), None)


def triage_of(db: FakeSupabase, message_id: str) -> str | None:
    row = next(m for m in db.tables["communication_messages"] if m["id"] == message_id)
    return row.get("triage_category")


def partition(db: FakeSupabase) -> set[frozenset[str]]:
    """Agrupación de mensajes por caso, independiente de los ids generados."""
    groups: dict[str, set[str]] = {}
    for link in db.tables.get("case_messages", []):
        groups.setdefault(link["case_id"], set()).add(link["message_id"])
    return {frozenset(v) for v in groups.values()}


def shuffled(items: list[Any], seed: int) -> list[Any]:
    copy = list(items)
    random.Random(seed).shuffle(copy)
    return copy
