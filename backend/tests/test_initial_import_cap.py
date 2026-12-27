"""Tope inicial de descarga y lectura ligera de /import/status.

Datos sintéticos. No toca buzones ni bases reales.
"""
from __future__ import annotations

import os
import unittest
from unittest import mock

from app.services import guided_import_job_service as gijs
from app.services import initial_import_cap as cap


def _env(**values):
    base = {
        "INITIAL_IMPORT_MAX_EMAILS": "",
        "IMAP_UNLIMITED_HISTORY_EMAILS": "",
    }
    base.update(values)
    return mock.patch.dict(os.environ, base, clear=False)


class CapConfigTests(unittest.TestCase):
    def test_default_is_12000(self):
        with _env(INITIAL_IMPORT_MAX_EMAILS=""):
            self.assertEqual(cap.configured_initial_import_max_emails(), 12000)

    def test_zero_disables(self):
        with _env(INITIAL_IMPORT_MAX_EMAILS="0"):
            self.assertEqual(cap.configured_initial_import_max_emails(), 0)

    def test_invalid_falls_back(self):
        with _env(INITIAL_IMPORT_MAX_EMAILS="abc"):
            self.assertEqual(cap.configured_initial_import_max_emails(), 12000)


class RefCapTests(unittest.TestCase):
    def test_exact_cut_keeps_newest_prefix(self):
        refs = [f"INBOX\x1f{i}" for i in range(20, 0, -1)]
        account = {"email": "cliente@example.com"}
        with _env(INITIAL_IMPORT_MAX_EMAILS="12"):
            kept, info = cap.apply_initial_ref_cap(refs, account)
        self.assertEqual(len(kept), 12)
        self.assertEqual(kept, refs[:12])
        self.assertTrue(info["cap_reached"])
        self.assertEqual(info["max_emails_cap"], 12)
        self.assertEqual(info["initial_available"], 20)

    def test_under_cap_is_unchanged(self):
        refs = ["a", "b", "c"]
        with _env(INITIAL_IMPORT_MAX_EMAILS="12"):
            kept, info = cap.apply_initial_ref_cap(refs, {"email": "cliente@example.com"})
        self.assertEqual(kept, refs)
        self.assertFalse(info["cap_reached"])

    def test_unlimited_mailbox_keeps_all_refs(self):
        refs = [f"r{i}" for i in range(30)]
        account = {"email": "Dueño@Example.com"}
        with _env(INITIAL_IMPORT_MAX_EMAILS="12", IMAP_UNLIMITED_HISTORY_EMAILS="dueno@example.com,dueño@example.com"):
            kept, info = cap.apply_initial_ref_cap(refs, account)
        self.assertEqual(kept, refs)
        self.assertFalse(info["cap_reached"])
        self.assertIsNone(info["max_emails_cap"])

    def test_incremental_job_has_no_gmail_budget(self):
        job = {
            "mode": "incremental",
            "messages_found": 0,
            "metadata": {"guided_import": True, "guided_mode": "incremental"},
        }
        with _env(INITIAL_IMPORT_MAX_EMAILS="12"):
            self.assertIsNone(cap.gmail_page_budget(job, {"email": "cliente@example.com"}))

    def test_initial_gmail_budget_stops_at_cap(self):
        job = {
            "mode": "historical",
            "messages_found": 10,
            "metadata": {"guided_import": True, "guided_mode": "initial"},
        }
        with _env(INITIAL_IMPORT_MAX_EMAILS="12"):
            self.assertEqual(cap.gmail_page_budget(job, {"email": "cliente@example.com"}), 2)
        job["messages_found"] = 12
        with _env(INITIAL_IMPORT_MAX_EMAILS="12"):
            self.assertEqual(cap.gmail_page_budget(job, {"email": "cliente@example.com"}), 0)

    def test_unlimited_initial_gmail_has_no_budget(self):
        job = {
            "mode": "historical",
            "messages_found": 50,
            "metadata": {"guided_import": True, "guided_mode": "initial"},
        }
        with _env(INITIAL_IMPORT_MAX_EMAILS="12", IMAP_UNLIMITED_HISTORY_EMAILS="libre@example.com"):
            self.assertIsNone(cap.gmail_page_budget(job, {"email": "libre@example.com"}))


class StartCapTests(unittest.TestCase):
    def _start(self, email, refs, env):
        account = {"id": "a1", "workspace_id": "w", "provider": "yahoo", "email": email}
        storage = mock.MagicMock()
        storage.client.table.return_value.insert.return_value.execute.return_value.data = [{"id": "j1"}]

        def fake_snapshot(*args, **kwargs):
            return {
                "query": "yahoo:test",
                "eligible_messages": len(refs),
                "history_days": kwargs.get("history_days"),
                "period_start_local": "",
                "period_end_local": "",
                "timezone": "America/Chihuahua",
                "yahoo_refs": list(refs),
            }

        with _env(**env), \
             mock.patch.object(gijs, "_active_guided_job", return_value=None), \
             mock.patch.object(gijs, "_completed_initial_job", return_value=None), \
             mock.patch.object(gijs, "_yahoo_secret", return_value=(email, "secret", False)), \
             mock.patch.object(gijs, "yahoo_initial_snapshot", side_effect=fake_snapshot), \
             mock.patch.object(gijs, "_storage", return_value=storage), \
             mock.patch.object(gijs, "_start_thread", return_value=True), \
             mock.patch.object(gijs, "get_supabase_client", return_value=mock.MagicMock()), \
             mock.patch.object(gijs, "history_days_for_mailbox", return_value=180):
            gijs.start_guided_import(account=account, mode="initial")
        return storage.client.table.return_value.insert.call_args.args[0]

    def test_initial_yahoo_cuts_exactly_at_cap(self):
        refs = [f"INBOX\x1f{i}" for i in range(25, 0, -1)]
        payload = self._start("cliente@example.com", refs, {"INITIAL_IMPORT_MAX_EMAILS": "12"})
        self.assertEqual(len(payload["metadata"]["yahoo_refs"]), 12)
        self.assertEqual(payload["metadata"]["yahoo_refs"], refs[:12])
        self.assertEqual(payload["unique_estimate"], 12)
        self.assertTrue(payload["metadata"]["cap_reached"])
        self.assertEqual(payload["metadata"]["max_emails_cap"], 12)

    def test_unlimited_mailbox_is_not_capped(self):
        refs = [f"INBOX\x1f{i}" for i in range(25, 0, -1)]
        payload = self._start(
            "libre@example.com",
            refs,
            {"INITIAL_IMPORT_MAX_EMAILS": "12", "IMAP_UNLIMITED_HISTORY_EMAILS": "libre@example.com"},
        )
        self.assertEqual(len(payload["metadata"]["yahoo_refs"]), 25)
        self.assertFalse(payload["metadata"]["cap_reached"])
        self.assertEqual(payload["unique_estimate"], 25)

    def test_incremental_new_mail_is_not_capped(self):
        account = {"id": "a1", "workspace_id": "w", "provider": "yahoo", "email": "cliente@example.com"}
        refs = [f"INBOX\x1f{i}" for i in range(20)]
        storage = mock.MagicMock()
        storage.client.table.return_value.insert.return_value.execute.return_value.data = [{"id": "j2"}]
        completed = {
            "id": "init",
            "mode": "historical",
            "status": "completed",
            "metadata": {"guided_import": True, "guided_mode": "initial", "cap_reached": True, "max_emails_cap": 12},
        }
        with _env(INITIAL_IMPORT_MAX_EMAILS="12"), \
             mock.patch.object(gijs, "_active_guided_job", return_value=None), \
             mock.patch.object(gijs, "_completed_initial_job", return_value=completed), \
             mock.patch.object(gijs, "_find_resumable_job", return_value=None), \
             mock.patch.object(gijs, "_yahoo_secret", return_value=("cliente@example.com", "secret", False)), \
             mock.patch.object(gijs, "yahoo_incremental_refs", return_value=refs), \
             mock.patch.object(gijs, "_storage", return_value=storage), \
             mock.patch.object(gijs, "_start_thread", return_value=True), \
             mock.patch.object(gijs, "exclusions_from_job", return_value=[]):
            gijs.start_guided_import(account=account, mode="incremental")
        payload = storage.client.table.return_value.insert.call_args.args[0]
        self.assertEqual(payload["mode"], "incremental")
        self.assertEqual(len(payload["metadata"]["yahoo_refs"]), 20)
        self.assertNotIn("cap_reached", payload["metadata"])


class StatusContractTests(unittest.TestCase):
    def _status(self, snapshot, fallback_jobs=None, fallback_initial=None):
        account = {
            "id": "a1",
            "workspace_id": "w",
            "provider": "yahoo",
            "email": "cliente@example.com",
        }
        storage = mock.MagicMock()
        storage.client.table.return_value.select.return_value.eq.return_value.gte.return_value.order.return_value.limit.return_value.execute.return_value.data = []
        with mock.patch.object(gijs, "_light_status_snapshot", return_value=snapshot), \
             mock.patch.object(gijs, "_guided_jobs", return_value=fallback_jobs or []), \
             mock.patch.object(gijs, "_completed_initial_job", return_value=fallback_initial), \
             mock.patch.object(gijs, "_resume_if_needed", return_value=None), \
             mock.patch.object(gijs, "_storage", return_value=storage), \
             mock.patch.object(gijs, "_enabled", return_value=True):
            return gijs.get_guided_import_status(account)

    def test_status_exposes_cap_and_keeps_contract(self):
        initial = {
            "id": "j1",
            "status": "completed",
            "mode": "historical",
            "created_at": "2026-12-26T00:00:00+00:00",
            "unique_estimate": 12,
            "messages_inserted": 12,
            "messages_found": 12,
            "cases_processed": 12,
            "duplicates": 0,
            "created_cases": 1,
            "linked_cases": 0,
            "errors": 0,
            "metadata": {
                "guided_import": True,
                "guided_mode": "initial",
                "cap_reached": True,
                "max_emails_cap": 12000,
                "yahoo_refs": [],
            },
        }
        result = self._status({"jobs": [initial], "completed_historical": [initial]})
        for key in (
            "status", "phase", "needs_initial_import", "initial_import_complete",
            "active", "latest", "progress", "message", "cap_reached", "max_emails_cap",
        ):
            self.assertIn(key, result)
        self.assertTrue(result["cap_reached"])
        self.assertEqual(result["max_emails_cap"], 12000)
        self.assertTrue(result["initial_import_complete"])
        self.assertNotIn("yahoo_refs", (result.get("latest") or {}).get("metadata") or {})

    def test_light_snapshot_does_not_need_full_metadata_read(self):
        calls = {"full": 0}

        def boom(*_a, **_k):
            calls["full"] += 1
            raise AssertionError("no debe leer select *")

        initial = {
            "id": "j1",
            "status": "completed",
            "mode": "historical",
            "created_at": "2026-12-26T00:00:00+00:00",
            "metadata": {"guided_import": True, "guided_mode": "initial", "cap_reached": False},
        }
        account = {"id": "a1", "workspace_id": "w", "provider": "yahoo", "email": "cliente@example.com"}
        storage = mock.MagicMock()
        storage.client.table.return_value.select.return_value.eq.return_value.gte.return_value.order.return_value.limit.return_value.execute.return_value.data = []
        with mock.patch.object(gijs, "_light_status_snapshot", return_value={"jobs": [initial], "completed_historical": [initial]}), \
             mock.patch.object(gijs, "_guided_jobs", side_effect=boom), \
             mock.patch.object(gijs, "_completed_initial_job", side_effect=boom), \
             mock.patch.object(gijs, "_resume_if_needed", return_value=None), \
             mock.patch.object(gijs, "_storage", return_value=storage):
            result = gijs.get_guided_import_status(account)
        self.assertEqual(calls["full"], 0)
        self.assertEqual(result["status"], "ok")
        self.assertFalse(result["cap_reached"])


if __name__ == "__main__":
    unittest.main()
