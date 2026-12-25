"""Bandera por buzón IMAP_UNLIMITED_HISTORY_EMAILS: historial sin límite.

Datos 100 % sintéticos (example.com). Sin la variable, o con otro correo,
se conserva la ventana normal (SINCE). Con el correo del buzón en la
variable, la vista previa y la descarga inicial usan ALL.
"""
import os
import unittest
from datetime import datetime, timezone
from unittest import mock

from app.api import guided_import
from app.services import account_lifecycle as lc
from app.services import guided_import_job_service as gijs
from app.services import import_preview as ip
from app.services import yahoo_import as yi

NOW = datetime(2026, 12, 25, 22, 0, tzinfo=timezone.utc)
FLAG = "IMAP_UNLIMITED_HISTORY_EMAILS"
BASE_ENV = {
    "ACCOUNT_CLEANUP_PROTECTED_EMAILS": "",
    "ADMIN_EMAILS": "",
    "PROTECTED_HISTORY_DAYS": "",
    "HISTORY_EXTENDED_EMAILS": "owner@example.com",
}


class _Q:
    def __init__(self, rows):
        self.rows = rows

    def select(self, *a, **k):
        return self

    def eq(self, *a, **k):
        return self

    def in_(self, *a, **k):
        return self

    def execute(self):
        return type("R", (), {"data": self.rows})()


class _Client:
    """Workspace sintético; el perfil owner@example.com se marca extendido (180 días)."""

    def __init__(self, profile="owner@example.com"):
        self.profile = profile

    def table(self, name):
        if name == "workspace_members":
            return _Q([{"profile_id": "p1"}])
        if name == "profiles":
            return _Q([{"id": "p1", "email": self.profile}])
        return _Q([])


def _env(**extra):
    env = dict(BASE_ENV)
    env.update(extra)
    return mock.patch.dict(os.environ, env)


class _Imap:
    def __init__(self):
        self.searches = []
        self.current = "INBOX"
        self.selects = []

    def list(self):
        return "OK", [
            rb'(\HasNoChildren \Inbox) "/" "INBOX"',
            rb'(\HasNoChildren \Sent) "/" "Sent"',
            rb'(\HasNoChildren) "/" "Archive"',
            rb'(\HasNoChildren \Drafts) "/" "Drafts"',
            rb'(\HasNoChildren \Junk) "/" "Bulk Mail"',
            rb'(\HasNoChildren \Trash) "/" "Trash"',
        ]

    def select(self, mailbox, readonly=False):
        self.current = mailbox.strip('"')
        self.selects.append((self.current, readonly))
        return "OK", [b"1"]

    def uid(self, cmd, _charset, *criteria):
        if cmd == "SEARCH":
            self.searches.append((self.current, tuple(criteria)))
            if "UNSEEN" in criteria:
                return "OK", [b"10"]
            return "OK", [b"10 11"]
        if cmd == "FETCH":
            return "OK", []
        return "OK", [b""]

    def logout(self):
        pass


class FlagParsingTests(unittest.TestCase):
    def test_default_empty_changes_nothing(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(FLAG, None)
            self.assertEqual(lc.unlimited_history_mailbox_emails(), set())
            account = {"email": "user@example.com", "workspace_id": "w"}
            with _env():
                self.assertEqual(lc.history_days_for_mailbox(_Client(), account), 180)

    def test_listed_mailbox_is_unlimited_case_insensitive(self):
        with _env(**{FLAG: " User@Example.com , second@example.com "}):
            self.assertEqual(lc.history_days_for_mailbox(_Client(), {"email": "USER@example.com", "workspace_id": "w"}), -1)
            self.assertEqual(lc.history_days_for_mailbox(_Client(), {"email": "second@example.com", "workspace_id": "w"}), -1)

    def test_other_mailbox_keeps_workspace_window(self):
        with _env(**{FLAG: "user@example.com"}):
            self.assertEqual(lc.history_days_for_mailbox(_Client(), {"email": "other@example.com", "workspace_id": "w"}), 180)
            self.assertEqual(
                lc.history_days_for_mailbox(_Client("nuevo@example.com"), {"email": "other@example.com", "workspace_id": "w"}),
                90,
            )
            # El perfil del workspace no activa la bandera: solo el correo del buzón.
            self.assertEqual(
                lc.history_days_for_mailbox(_Client("user@example.com"), {"email": "other@example.com", "workspace_id": "w"}),
                90,
            )

    def test_api_plan_history_days_uses_mailbox_flag(self):
        account = {"id": "a1", "workspace_id": "w", "provider": "yahoo", "email": "user@example.com"}
        other = dict(account, email="other@example.com")
        with _env(**{FLAG: "user@example.com"}), mock.patch("app.database.supabase.get_supabase_client", return_value=_Client()):
            self.assertEqual(guided_import._plan_history_days(account), -1)
            self.assertEqual(guided_import._plan_history_days(other), 180)
        with _env(**{FLAG: ""}), mock.patch("app.database.supabase.get_supabase_client", return_value=_Client()):
            self.assertEqual(guided_import._plan_history_days(account), 180)


class PreviewTests(unittest.TestCase):
    def _criteria(self, days):
        client = _Imap()
        with mock.patch.object(yi, "_open_mailbox_client", return_value=client), \
             mock.patch.object(yi, "_prepare_imap_secret", side_effect=lambda a, s, **k: (a, s)):
            ip.imap_headers("user@example.com", "secret", oauth=False, mailbox_provider="yahoo", days=days)
        return [c for _, c in client.searches]

    def test_preview_without_flag_keeps_since(self):
        criteria = self._criteria(180)
        self.assertTrue(criteria)
        self.assertEqual(criteria[0][0], "SINCE")
        self.assertNotIn(("ALL",), criteria)

    def test_preview_with_flag_uses_all(self):
        with _env(**{FLAG: "user@example.com"}):
            days = lc.history_days_for_mailbox(_Client(), {"email": "user@example.com", "workspace_id": "w"})
        self.assertEqual(days, -1)
        self.assertEqual(self._criteria(days), [("ALL",)])


class DownloadTests(unittest.TestCase):
    def _snapshot(self, days):
        client = _Imap()
        with mock.patch.object(yi, "_open_mailbox_client", return_value=client), \
             mock.patch.object(yi, "_prepare_imap_secret", side_effect=lambda a, s, **k: (a, s)):
            snap = yi.yahoo_initial_snapshot("user@example.com", "secret", cutoff_at=NOW, history_days=days)
        searches = [c for folder, c in client.searches if "UNSEEN" not in c]
        unseen = [c for _, c in client.searches if "UNSEEN" in c]
        return snap, searches, unseen, client

    def test_download_without_flag_keeps_since_180(self):
        with _env(**{FLAG: "other@example.com"}):
            days = lc.history_days_for_mailbox(_Client(), {"email": "user@example.com", "workspace_id": "w"})
        self.assertEqual(days, 180)
        snap, searches, unseen, _ = self._snapshot(days)
        self.assertTrue(searches)
        for criteria in searches:
            self.assertEqual(criteria[0], "SINCE")
        for criteria in unseen:
            self.assertEqual(criteria[0], "SINCE")
        self.assertEqual(snap["history_days"], 180)
        self.assertEqual((NOW - datetime.fromisoformat(snap["period_start_utc"])).days, 180)

    def test_download_with_flag_uses_all_without_date(self):
        with _env(**{FLAG: "user@example.com"}):
            days = lc.history_days_for_mailbox(_Client(), {"email": "USER@example.com", "workspace_id": "w"})
        self.assertEqual(days, -1)
        snap, searches, unseen, client = self._snapshot(days)
        self.assertTrue(searches)
        for criteria in searches:
            self.assertEqual(criteria, ("ALL",))
        for criteria in unseen:
            self.assertEqual(criteria, ("UNSEEN",))
        self.assertEqual(snap["history_days"], -1)
        # Todas las referencias encontradas quedan en el trabajo (sin tope de cantidad).
        self.assertTrue(snap["yahoo_refs"])
        # Solo lectura.
        self.assertTrue(all(ro is True for _, ro in client.selects))

    def test_inventory_reports_unlimited(self):
        client = _Imap()
        with mock.patch.object(yi, "_open_mailbox_client", return_value=client), \
             mock.patch.object(yi, "_prepare_imap_secret", side_effect=lambda a, s, **k: (a, s)):
            inv = yi.yahoo_inventory("user@example.com", "secret", history_days=-1)
        self.assertEqual(inv["history_days"], -1)


class JobStartTests(unittest.TestCase):
    def _start(self, email, flag):
        account = {"id": "a1", "workspace_id": "w", "provider": "yahoo", "email": email}
        captured = {}

        def fake_snapshot(*args, **kwargs):
            captured["history_days"] = kwargs.get("history_days")
            return {
                "query": "yahoo:test",
                "eligible_messages": 3,
                "history_days": kwargs.get("history_days"),
                "period_start_local": "",
                "period_end_local": "",
                "timezone": "America/Chihuahua",
                "yahoo_refs": ["INBOX\x1f1", "INBOX\x1f2", "INBOX\x1f3"],
            }

        storage = mock.MagicMock()
        storage.client.table.return_value.insert.return_value.execute.return_value.data = [{"id": "j1"}]
        with _env(**{FLAG: flag}), \
             mock.patch.object(gijs, "_active_guided_job", return_value=None), \
             mock.patch.object(gijs, "_completed_initial_job", return_value=None), \
             mock.patch.object(gijs, "_yahoo_secret", return_value=(email, "secret", False)), \
             mock.patch.object(gijs, "yahoo_initial_snapshot", side_effect=fake_snapshot), \
             mock.patch.object(gijs, "_storage", return_value=storage), \
             mock.patch.object(gijs, "_start_thread", return_value=True), \
             mock.patch.object(gijs, "get_supabase_client", return_value=_Client()):
            gijs.start_guided_import(account=account, mode="initial")
        payload = storage.client.table.return_value.insert.call_args.args[0]
        return captured["history_days"], payload

    def test_job_for_flagged_mailbox_is_unlimited_and_keeps_all_refs(self):
        days, payload = self._start("user@example.com", "user@example.com")
        self.assertEqual(days, -1)
        self.assertEqual(payload["metadata"]["history_days"], -1)
        self.assertEqual(len(payload["metadata"]["yahoo_refs"]), 3)

    def test_job_for_other_mailbox_keeps_180(self):
        days, payload = self._start("other@example.com", "user@example.com")
        self.assertEqual(days, 180)
        self.assertEqual(payload["metadata"]["history_days"], 180)

    def test_job_without_variable_keeps_180(self):
        days, _ = self._start("user@example.com", "")
        self.assertEqual(days, 180)


if __name__ == "__main__":
    unittest.main()


class AdminOnlyControlTests(unittest.TestCase):
    """La bandera solo se controla desde la variable de entorno del servidor."""

    def test_start_request_has_no_history_field_and_ignores_client_attempts(self):
        fields = set(guided_import.ImportStartRequest.model_fields)
        self.assertEqual(fields, {"mode", "exclude"})
        payload = guided_import.ImportStartRequest.model_validate(
            {"mode": "initial", "history_days": -1, "unlimited": True, FLAG: "user@example.com"}
        )
        dumped = payload.model_dump()
        self.assertNotIn("history_days", dumped)
        self.assertNotIn("unlimited", dumped)
        self.assertNotIn(FLAG, dumped)

    def test_preview_and_inventory_take_no_client_parameters(self):
        import inspect

        self.assertEqual(list(inspect.signature(guided_import.import_preview).parameters), [])
        self.assertEqual(list(inspect.signature(guided_import.import_inventory).parameters), [])

    def test_list_is_general_multiple_mailboxes_and_reversible(self):
        a = {"email": "uno@example.com", "workspace_id": "w"}
        b = {"email": "dos@example.com", "workspace_id": "w"}
        c = {"email": "tres@example.com", "workspace_id": "w"}
        with _env(**{FLAG: "uno@example.com,DOS@example.com"}):
            self.assertEqual(lc.history_days_for_mailbox(_Client(), a), -1)
            self.assertEqual(lc.history_days_for_mailbox(_Client(), b), -1)
            self.assertEqual(lc.history_days_for_mailbox(_Client(), c), 180)
        # Quitar un correo de la variable lo regresa a su ventana normal.
        with _env(**{FLAG: "uno@example.com"}):
            self.assertEqual(lc.history_days_for_mailbox(_Client(), b), 180)
        with _env(**{FLAG: ""}):
            self.assertEqual(lc.history_days_for_mailbox(_Client(), a), 180)
