"""Desconexión suelta de buzones retirada (Héctor, 7-dic-2026 9:39 p. m.).

- Backend: los endpoints sueltos de desconexión responden 410 siempre
  (aunque HMS_DATA_MUTATIONS_ENABLED=true) y no escriben nada.
- Frontend: no queda ningún control de desconexión de buzón en la interfaz.
"""
import os
import re
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_SECRET_KEY", "test-secret-key-not-real")
os.environ.setdefault("OAUTH_ENCRYPTION_KEY", "test-oauth-encryption-key-32chars!!")

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import auth as auth_api
from app.api import gmail_imap_mail as gmail_imap_api
from app.api import icloud_mail as icloud_api
from app.api import yahoo_mail as yahoo_api
from app.security import mutation_guard

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
DISCONNECT_PATHS = [
    "/auth/google/disconnect",
    "/auth/yahoo/disconnect",
    "/auth/gmail-imap/disconnect",
    "/auth/icloud/disconnect",
]


class BackendDisconnectRemovedTests(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        for module in (auth_api, yahoo_api, icloud_api, gmail_imap_api):
            app.include_router(module.router)
        self.client = TestClient(app)

    def test_all_standalone_disconnect_endpoints_return_410_regardless_of_flag(self):
        for flag in (False, True):
            for path in DISCONNECT_PATHS:
                with self.subTest(flag=flag, path=path):
                    storage = mock.MagicMock()
                    patches = [
                        mock.patch.object(mutation_guard, "settings", SimpleNamespace(data_mutations_enabled=flag)),
                    ]
                    for module in (auth_api, yahoo_api, icloud_api, gmail_imap_api):
                        if hasattr(module, "oauth_storage"):
                            patches.append(mock.patch.object(module, "oauth_storage", storage))
                    for p in patches:
                        p.start()
                    try:
                        resp = self.client.post(path)
                    finally:
                        for p in patches:
                            p.stop()
                    self.assertEqual(resp.status_code, 410, resp.text)
                    self.assertEqual(resp.json()["detail"]["status"], "mailbox_disconnect_removed")
                    storage.disconnect_account.assert_not_called()
                    storage.client.table.assert_not_called()


class FrontendNoDisconnectControlTests(unittest.TestCase):
    SOURCE_DIRS = ("app", "components", "hooks", "lib")
    # Texto visible de botón/acción de desconexión de buzón (no "cerrar sesión").
    BUTTON_PATTERNS = [
        re.compile(r"""disconnectGoogle\b"""),
        re.compile(r"""onDisconnect\b"""),
        re.compile(r"""/disconnect\b"""),
        re.compile(r""">\s*(Desconectar|Disconnect|Déconnecter|Disconnetti)\s*(Google|Yahoo|Gmail|iCloud|Outlook|buzón|mailbox)?\s*<"""),
    ]

    def _sources(self):
        for d in self.SOURCE_DIRS:
            root = FRONTEND / d
            if not root.exists():
                continue
            for path in root.rglob("*"):
                if path.suffix in {".ts", ".tsx"} and ".test." not in path.name and "node_modules" not in path.parts:
                    yield path

    def test_no_disconnect_control_in_ui_sources(self):
        offenders = []
        for path in self._sources():
            text = path.read_text(encoding="utf-8", errors="ignore")
            for pattern in self.BUTTON_PATTERNS:
                if pattern.search(text):
                    offenders.append(f"{path.relative_to(FRONTEND)} :: {pattern.pattern}")
        self.assertEqual(offenders, [], offenders)

    def test_removed_files_stay_removed(self):
        for rel in (
            "hooks/useConnection.ts",
            "components/dashboard/ConnectionCard.tsx",
            "lib/nucleo/googleDisconnect.ts",
        ):
            self.assertFalse((FRONTEND / rel).exists(), rel)

    def test_connect_mailbox_button_still_present(self):
        text = (FRONTEND / "components/nucleo/SettingsView.tsx").read_text(encoding="utf-8")
        self.assertIn('data-help-key="connect-mail"', text)


if __name__ == "__main__":
    unittest.main()
