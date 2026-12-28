"""DON-95: conteo de historial acotado y reintentos ante microcortes de Supabase."""
from __future__ import annotations

import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import httpx

from app.api import guided_import as gi
from app.services import import_inventory_fast as fast


class _StatusImap:
    def __init__(self, delay: float = 0.0):
        self.delay = delay
        self.status_calls: list[str] = []
        self.searches: list[tuple] = []
        self.fetches = 0

    def list(self):
        return "OK", [
            rb'(\HasNoChildren \Inbox) "/" "INBOX"',
            rb'(\HasNoChildren \Sent) "/" "Sent"',
            rb'(\HasNoChildren) "/" "Archive"',
            rb'(\HasNoChildren \Drafts) "/" "Drafts"',
            rb'(\HasNoChildren \Junk) "/" "Bulk Mail"',
            rb'(\HasNoChildren \Trash) "/" "Trash"',
        ]

    def status(self, mailbox, names):
        if self.delay:
            time.sleep(self.delay)
        name = mailbox.strip('"')
        self.status_calls.append(name)
        counts = {"INBOX": (19000, 120), "Sent": (600, 0), "Archive": (75, 3), "Drafts": (4, 0), "Bulk Mail": (30, 30), "Trash": (10, 1)}
        total, unseen = counts[name]
        return "OK", [f'"{name}" (MESSAGES {total} UNSEEN {unseen})'.encode()]

    def select(self, mailbox, readonly=False):
        return "OK", [b"1"]

    def uid(self, cmd, _charset, *criteria):
        if cmd == "SEARCH":
            self.searches.append(tuple(criteria))
            return "OK", [b"1 2"]
        self.fetches += 1
        return "OK", []

    def logout(self):
        pass

    def shutdown(self):
        pass


def _patches(client):
    return (
        mock.patch.object(fast, "_open_mailbox_client", return_value=client),
        mock.patch.object(fast, "_prepare_imap_secret", side_effect=lambda a, s, **k: (a, s)),
    )


class FastInventoryTests(unittest.TestCase):
    def test_unlimited_history_counts_with_status_without_uid_lists_or_dates(self):
        client = _StatusImap()
        p1, p2 = _patches(client)
        with p1, p2, mock.patch.dict("os.environ", {"INGEST_NEWEST_FIRST": "true"}):
            inv = fast.yahoo_inventory_fast("user@example.com", "secret", history_days=-1)
        self.assertEqual(inv["history_days"], -1)
        # inbox 19000 + sent 600 + archive 75 + spam 30 + trash 10
        self.assertEqual(inv["eligible_messages"], 19715)
        self.assertEqual(inv["excluded"], {"drafts": 4, "spam": 30, "trash": 10})
        self.assertEqual(inv["breakdown"][2], {"key": "unread", "count": 120})
        self.assertEqual(len(client.status_calls), 6)
        self.assertEqual(client.searches, [])
        self.assertEqual(client.fetches, 0)
        self.assertFalse(inv["inventory_deferred"])

    def test_status_unsupported_falls_back_to_search(self):
        client = _StatusImap()
        client.status = mock.Mock(side_effect=Exception("STATUS not supported"))
        p1, p2 = _patches(client)
        with p1, p2:
            inv = fast.yahoo_inventory_fast("user@example.com", "secret", history_days=-1)
        self.assertTrue(client.searches)
        self.assertEqual(inv["eligible_messages"], 2 * 5)


ACCOUNT = {"id": "acc-1", "workspace_id": "w-1", "provider": "yahoo", "email": "grande@example.com"}


class _EstimateQuery:
    def __init__(self, rows):
        self.rows = rows

    def __getattr__(self, _name):
        return lambda *a, **k: self

    def execute(self):
        return SimpleNamespace(data=self.rows)


class InventoryRouteTests(unittest.TestCase):
    def _route(self, fast_side_effect, rows):
        storage = SimpleNamespace(client=SimpleNamespace(table=lambda _n: _EstimateQuery(rows)))
        stack = [
            mock.patch.object(gi, "_mailbox_account", return_value=ACCOUNT),
            mock.patch.object(gi, "_plan_history_days", return_value=-1),
            mock.patch.object(gi, "is_icloud_provider", return_value=False),
            mock.patch.object(gi, "is_yahoo_provider", return_value=True),
            mock.patch.object(gi, "_yahoo_secret", return_value=("grande@example.com", "secret", False)),
            mock.patch.object(fast, "yahoo_inventory_fast", side_effect=fast_side_effect),
            mock.patch("app.services.guided_import_job_service._storage", return_value=storage),
            mock.patch("app.services.supabase_retry.time.sleep", lambda _s: None),
        ]
        for item in stack:
            item.start()
            self.addCleanup(item.stop)

    def test_slow_remote_count_returns_200_deferred_with_cached_estimate(self):
        release = threading.Event()
        self.addCleanup(release.set)

        def slow(*_a, **_k):
            # No usa time.sleep: otras pruebas anulan time.sleep globalmente.
            release.wait(5)
            return {"status": "ok"}

        self._route(slow, [{"unique_estimate": 0}, {"unique_estimate": 19675}])
        with mock.patch.dict("os.environ", {"IMPORT_INVENTORY_DEADLINE_SECONDS": "2"}):
            started = time.monotonic()
            result = gi.import_inventory()
            elapsed = time.monotonic() - started
        self.assertLess(elapsed, 2.8)
        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["inventory_deferred"])
        self.assertTrue(result["estimated_from_cache"])
        self.assertEqual(result["eligible_messages"], 19675)
        self.assertEqual(result["deferred_reason"], "timeout")
        self.assertEqual(result["history_days"], -1)

    def test_transient_remote_failure_returns_deferred_not_500(self):
        self._route(OSError("connection reset"), [])
        result = gi.import_inventory()
        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["inventory_deferred"])
        self.assertFalse(result["estimated_from_cache"])
        self.assertEqual(result["eligible_messages"], 0)

    def test_credential_failure_is_still_reported(self):
        from fastapi import HTTPException
        from app.services.yahoo_imap import YahooImapError

        self._route(YahooImapError("clave rechazada", code="wrong_password"), [])
        with self.assertRaises(HTTPException) as ctx:
            gi.import_inventory()
        self.assertEqual(ctx.exception.status_code, 400)

    def test_fast_success_passes_through(self):
        self._route(lambda *a, **k: {"status": "ok", "eligible_messages": 42}, [])
        result = gi.import_inventory()
        self.assertEqual(result["eligible_messages"], 42)
        self.assertFalse(result["inventory_deferred"])


class _Flaky:
    """Falla una vez con RemoteProtocolError y luego responde."""

    def __init__(self, data):
        self.data = data
        self.calls = 0

    def __getattr__(self, _name):
        return lambda *a, **k: self

    def execute(self):
        self.calls += 1
        if self.calls == 1:
            raise httpx.RemoteProtocolError("Server disconnected")
        return SimpleNamespace(data=self.data)


class SupabaseRetryReadTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch("app.services.supabase_retry.time.sleep", lambda _s: None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_sync_jobs_active_retries_remote_protocol_error(self):
        from app.services import gmail_sync_job_service as svc

        flaky = _Flaky([{"id": "job-1", "status": "running"}])
        storage = SimpleNamespace(client=SimpleNamespace(table=lambda _n: flaky))
        with mock.patch.object(svc, "_active_account", return_value=(storage, {"id": "acc-1"})):
            job = svc.get_active_sync_job()
        self.assertEqual(job["id"], "job-1")
        self.assertEqual(flaky.calls, 2)

    def test_messages_threads_retries_remote_protocol_error(self):
        from app.services import message_repository as repo

        flaky = _Flaky([{"id": "m1", "latest_message_id": "m1", "total_count": 1}])
        storage = SimpleNamespace(client=SimpleNamespace(rpc=lambda *a, **k: flaky))
        context = SimpleNamespace(user=SimpleNamespace(id="p1"))
        with mock.patch.object(repo, "_context", return_value=(storage, context, {"id": "acc-1"})), \
             mock.patch.object(repo, "attach_thread_insights", side_effect=lambda _c, _a, rows: rows):
            result = repo.list_stored_threads(limit=80)
        self.assertEqual(result["total"], 1)
        self.assertEqual(flaky.calls, 2)

    def test_agenda_retries_remote_protocol_error(self):
        from app.services import agenda_extraction as agenda

        flaky = _Flaky([])
        client = SimpleNamespace(table=lambda _n: flaky)
        with mock.patch.object(agenda, "_stored", return_value=[]), \
             mock.patch.object(agenda, "enabled", return_value=False):
            result = agenda.build_agenda(client, {"id": "acc-1"})
        self.assertEqual(result.get("status", "ok"), "ok")
        self.assertEqual(flaky.calls, 2)

    def test_identity_reads_retry_remote_protocol_error(self):
        from app.security import identity

        flaky = _Flaky([{"id": "acc-1", "provider": "yahoo"}])
        with mock.patch.object(identity, "get_supabase_client", return_value=SimpleNamespace(table=lambda _n: flaky)):
            row = identity._active_mailbox("w-1")
        self.assertEqual(row["id"], "acc-1")
        self.assertEqual(flaky.calls, 2)

    def test_non_transient_error_is_not_retried(self):
        from app.services import gmail_sync_job_service as svc

        class Bad(_Flaky):
            def execute(self):
                self.calls += 1
                raise ValueError("bad query")

        bad = Bad([])
        storage = SimpleNamespace(client=SimpleNamespace(table=lambda _n: bad))
        with mock.patch.object(svc, "_active_account", return_value=(storage, {"id": "acc-1"})):
            with self.assertRaises(ValueError):
                svc.get_active_sync_job()
        self.assertEqual(bad.calls, 1)


if __name__ == "__main__":
    unittest.main()
