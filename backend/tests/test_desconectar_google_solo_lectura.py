"""Desconectar Google funciona con el modo solo lectura; el resto sigue bloqueado.

Decisión de Héctor (7-dic-2026): desbloquear SOLO /auth/google/disconnect.
"""
import os
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_SECRET_KEY", "test-secret-key-not-real")
os.environ.setdefault("OAUTH_ENCRYPTION_KEY", "test-oauth-encryption-key-32chars!!")

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.api import ai as ai_api
from app.api import auth as auth_api
from app.api import cases as cases_api
from app.api import gmail as gmail_api
from app.api import sync_jobs as sync_jobs_api
from app.middleware.authentication_context import AuthenticationContextMiddleware
from app.security import mutation_guard

GOOGLE_ACC = {"id": "acc-google-own", "provider": "google", "email": "yo@gmail.com", "workspace_id": "ws-own"}
YAHOO_ACC = {"id": "acc-yahoo-own", "provider": "yahoo", "email": "yo@yahoo.com", "workspace_id": "ws-own"}


def _app() -> FastAPI:
    app = FastAPI()
    app.include_router(auth_api.router)
    app.include_router(cases_api.router)
    app.include_router(ai_api.router)
    app.include_router(sync_jobs_api.router)
    app.include_router(gmail_api.create_gmail_router(lambda: None))
    return app


class DisconnectGoogleReadOnlyTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(_app())
        self.locked = mock.patch.object(
            mutation_guard, "settings", SimpleNamespace(data_mutations_enabled=False)
        )
        self.locked.start()

    def tearDown(self):
        self.locked.stop()

    def _post_disconnect(self, account):
        ctx = SimpleNamespace(google_account=account)
        with mock.patch.object(auth_api, "require_request_context", return_value=ctx), \
                mock.patch.object(auth_api.oauth_storage, "disconnect_account", return_value=True) as disc:
            resp = self.client.post("/auth/google/disconnect")
        return resp, disc

    def test_disconnect_google_works_in_read_only_mode(self):
        resp, disc = self._post_disconnect(dict(GOOGLE_ACC))
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertFalse(resp.json()["connected"])
        disc.assert_called_once_with(account_id="acc-google-own", delete_credentials=True)

    def test_other_provider_mailbox_is_not_disconnected(self):
        resp, disc = self._post_disconnect(dict(YAHOO_ACC))
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertTrue(resp.json()["connected"])
        disc.assert_not_called()

    def test_no_mailbox_is_noop(self):
        resp, disc = self._post_disconnect(None)
        self.assertEqual(resp.status_code, 200, resp.text)
        disc.assert_not_called()

    def test_without_identity_is_401_and_writes_nothing(self):
        with mock.patch.object(
            auth_api, "require_request_context",
            side_effect=HTTPException(status_code=401, detail="no session"),
        ), mock.patch.object(auth_api.oauth_storage, "disconnect_account") as disc:
            resp = self.client.post("/auth/google/disconnect")
        self.assertEqual(resp.status_code, 401)
        disc.assert_not_called()

    def test_route_requires_identity_middleware(self):
        for path in ("/auth/google/disconnect", "/auth/google/disconnect/"):
            req = SimpleNamespace(method="POST", url=SimpleNamespace(path=path))
            self.assertTrue(AuthenticationContextMiddleware._requires_identity(req), path)

    def test_other_guarded_routes_stay_locked(self):
        checks = [
            ("post", "/gmail/sync", None),
            ("post", "/gmail/sync-all", None),
            ("post", "/gmail/sync-jobs", None),
            ("post", "/gmail/sync-jobs/j1/resume", None),
            ("post", "/cases/process", None),
            ("patch", "/cases/11111111-1111-1111-1111-111111111111", {"status": "resolved"}),
            ("post", "/ai/analyze-pending", None),
        ]
        for method, path, body in checks:
            with self.subTest(path=f"{method} {path}"):
                resp = getattr(self.client, method)(path, **({"json": body} if body else {}))
                self.assertEqual(resp.status_code, 423, f"{path}: {resp.status_code} {resp.text}")
                self.assertEqual(resp.json()["detail"]["status"], "data_mutations_locked")


if __name__ == "__main__":
    unittest.main()
