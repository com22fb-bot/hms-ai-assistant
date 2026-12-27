"""AOL Mail por IMAP con contraseña de aplicación: dominios, solo lectura, cifrado."""

from __future__ import annotations

import imaplib
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_SECRET_KEY", "test-secret-key-not-real")
os.environ.setdefault("OAUTH_ENCRYPTION_KEY", "test-oauth-encryption-key-32chars!!")

from fastapi import HTTPException

from app.api.aol_mail import AolConnectRequest, aol_connect
from app.api.login_resolve import next_for_existing
from app.security.identity import MAILBOX_PROVIDERS
from app.services.aol_imap import (
    AolImapError,
    classify_aol_auth_error,
    is_aol_address,
    list_aol_messages,
    normalize_aol_app_password,
    verify_aol_login,
)
from app.services.attachment_download import IMAP_PROVIDERS
from app.services.guided_import_job_service import _app_password_provider, is_icloud_provider
from app.services.icloud_imap import IcloudImapError
from app.services.imap_provider import AOL_IMAP, APP_PASSWORD_IMAP_PROVIDERS, YAHOO_IMAP
from app.services.mail_domain import classify_mail_domain
from app.services.mailbox_vault import vault_provider
from app.services.oauth_storage import OAuthStorage, _decrypt, _normalize_provider
from app.services.yahoo_import import (
    _open_mailbox_client,
    _prepare_imap_secret,
    _provider_label,
)


APP_PASSWORD = "abcd efgh ijkl mnop"
APP_PASSWORD_COMPACT = "abcdefghijklmnop"
ADDRESS = "hector@aol.com"

AOL_DOMAINS = (
    "aol.com",
    "aim.com",
    "verizon.net",
    "netscape.net",
    "netscape.com",
    "cs.com",
    "compuserve.com",
    "aol.co.uk",
    "aol.ca",
)
FOREIGN_DOMAINS = (
    "yahoo.com",
    "yahoo.com.mx",
    "ymail.com",
    "rocketmail.com",
    "gmail.com",
    "icloud.com",
    "hotmail.com",
    "notaol.com",
    "aol.com.mx",
    "aol.de",
)


class _Resp:
    def __init__(self, data: object) -> None:
        self.data = data


class _Store:
    def __init__(self) -> None:
        self.accounts: list[dict] = []
        self.creds: list[dict] = []


class _Query:
    def __init__(self, store: _Store, table: str) -> None:
        self.store = store
        self.table = table
        self.op = "select"
        self.payload: dict | None = None
        self.eqs: dict[str, object] = {}

    def select(self, *_a: object, **_k: object) -> "_Query":
        self.op = "select"
        return self

    def insert(self, payload: dict) -> "_Query":
        self.op = "insert"
        self.payload = dict(payload)
        return self

    def update(self, payload: dict) -> "_Query":
        self.op = "update"
        self.payload = dict(payload)
        return self

    def delete(self) -> "_Query":
        self.op = "delete"
        return self

    def eq(self, key: str, value: object) -> "_Query":
        self.eqs[key] = value
        return self

    def neq(self, *_a: object, **_k: object) -> "_Query":
        return self

    def limit(self, _n: int) -> "_Query":
        return self

    def order(self, *_a: object, **_k: object) -> "_Query":
        return self

    def execute(self) -> _Resp:
        rows_attr = "accounts" if self.table == "communication_accounts" else "creds"
        if self.table not in {"communication_accounts", "oauth_credentials"}:
            return _Resp([])
        rows: list[dict] = getattr(self.store, rows_attr)
        key = "id" if self.table == "communication_accounts" else "account_id"
        if self.op == "select":
            found = [r for r in rows if all(r.get(k) == v for k, v in self.eqs.items())]
            return _Resp(found[:1])
        if self.op == "insert" and self.payload is not None:
            row = {key: f"{self.table}-1", **self.payload}
            rows.append(row)
            return _Resp([row])
        if self.op == "update" and self.payload is not None:
            hit = []
            for r in rows:
                if not self.eqs or all(r.get(k) == v for k, v in self.eqs.items()):
                    r.update(self.payload)
                    hit.append(r)
            return _Resp(hit)
        return _Resp([])


class _Client:
    def __init__(self) -> None:
        self.store = _Store()

    def table(self, name: str) -> _Query:
        return _Query(self.store, name)


class _Imap:
    def __init__(self, login_error: bytes | None = None) -> None:
        self.login_error = login_error
        self.readonly: bool | None = None
        self.user: str | None = None
        self.password: str | None = None
        self.fetches: list[str] = []
        self.store_called = False
        self.logged_out = False

    def login(self, user: str, password: str) -> tuple[str, list[bytes]]:
        self.user = user
        self.password = password
        if self.login_error is not None:
            raise imaplib.IMAP4.error(self.login_error)
        return "OK", [b"logged-in"]

    def select(self, mailbox: str = "INBOX", readonly: bool = False):
        self.readonly = readonly
        return "OK", [b"2"]

    def search(self, _charset: object, *_criteria: object):
        return "OK", [b"10 11"]

    def fetch(self, _num: object, spec: object):
        self.fetches.append(str(spec))
        raw = (
            b"Subject: Recibo de pago\r\n"
            b"From: Banco <avisos@example.com>\r\n"
            b"To: hector@aol.com\r\n"
            b"Date: Thu, 01 Oct 2026 15:00:00 +0000\r\n"
            b"\r\n"
        )
        return "OK", [(b"11 (FLAGS () BODY[HEADER]", raw), b")"]

    def store(self, *_a: object, **_k: object) -> None:
        self.store_called = True
        raise AssertionError("AOL no debe modificar flags")

    def uid(self, command: str, *args: object):
        if command.upper() == "STORE":
            self.store_called = True
            raise AssertionError("AOL no debe modificar flags")
        if command.upper() == "FETCH":
            spec = str(args[-1] if args else "")
            self.fetches.append(spec)
            if "BODY.PEEK" not in spec:
                raise AssertionError(spec)
        return "OK", [b""]

    def logout(self) -> tuple[str, list[bytes]]:
        self.logged_out = True
        return "BYE", [b""]


class _Request:
    def __init__(self, host: str = "203.0.113.10") -> None:
        self.headers: dict[str, str] = {}
        self.client = type("C", (), {"host": host})()


class AolImapTests(unittest.TestCase):
    def test_config_is_aol_ssl_with_all_aol_domains(self) -> None:
        self.assertEqual(AOL_IMAP.provider_id, "aol")
        self.assertEqual(AOL_IMAP.label, "AOL Mail")
        self.assertEqual((AOL_IMAP.host, AOL_IMAP.port), ("imap.aol.com", 993))
        self.assertEqual(AOL_IMAP.auth_mode, "password")
        self.assertEqual(tuple(AOL_IMAP.domains), AOL_DOMAINS)
        self.assertIn("aol", APP_PASSWORD_IMAP_PROVIDERS)
        self.assertIn("aol", MAILBOX_PROVIDERS)
        self.assertIn("aol", IMAP_PROVIDERS)
        # Los dominios de Yahoo siguen en el conector de Yahoo.
        for domain in ("yahoo.com", "ymail.com", "rocketmail.com"):
            self.assertNotIn(domain, AOL_IMAP.domains)
        self.assertEqual(YAHOO_IMAP.host, "imap.mail.yahoo.com")

    def test_accepts_every_aol_domain(self) -> None:
        for domain in AOL_DOMAINS:
            with self.subTest(domain=domain):
                self.assertTrue(is_aol_address(f"Persona@{domain.upper()}"))
                verdict = classify_mail_domain(
                    f"persona@{domain}", probe=lambda _d: True, mx_probe=lambda _d: []
                )
                self.assertEqual((verdict.provider, verdict.status), ("aol", "active"))
        self.assertEqual(next_for_existing("aol"), "aol_imap")

    def test_rejects_foreign_domains(self) -> None:
        for domain in FOREIGN_DOMAINS:
            with self.subTest(domain=domain):
                self.assertFalse(is_aol_address(f"persona@{domain}"))
                with self.assertRaises(AolImapError) as caught:
                    verify_aol_login(f"persona@{domain}", APP_PASSWORD)
                self.assertEqual(caught.exception.code, "invalid_address")
        for yahoo in ("yahoo.com", "ymail.com", "rocketmail.com"):
            verdict = classify_mail_domain(
                f"persona@{yahoo}", probe=lambda _d: True, mx_probe=lambda _d: []
            )
            self.assertEqual(verdict.provider, "yahoo")

    def test_normalize_app_password(self) -> None:
        self.assertEqual(normalize_aol_app_password(" abcd efgh ijkl mnop "), APP_PASSWORD_COMPACT)
        self.assertEqual(normalize_aol_app_password("abcd\u00a0efgh\u00a0ijkl\u00a0mnop"), APP_PASSWORD_COMPACT)
        # Una clave que no tiene 16 caracteres se respeta tal cual.
        self.assertEqual(normalize_aol_app_password(" Mi Clave Larga! "), "Mi Clave Larga!")

    def test_same_pipeline_as_icloud(self) -> None:
        account = {"provider": "aol"}
        self.assertTrue(is_icloud_provider(account))
        self.assertEqual(_app_password_provider(account), "aol")
        self.assertEqual(_provider_label("aol"), "AOL Mail")
        self.assertTrue(issubclass(AolImapError, IcloudImapError))
        self.assertEqual(_normalize_provider("aol"), "aol")
        self.assertEqual(_normalize_provider("aol_imap"), "aol")
        self.assertEqual(vault_provider("aol"), "other")
        self.assertEqual(
            _prepare_imap_secret(ADDRESS, APP_PASSWORD, oauth=False, mailbox_provider="aol"),
            (ADDRESS, APP_PASSWORD_COMPACT),
        )

    def test_verify_uses_examine_readonly(self) -> None:
        fake = _Imap()
        with patch("app.services.imap_mail.imaplib.IMAP4_SSL", return_value=fake) as ssl:
            verified = verify_aol_login(" Hector@AOL.com ", APP_PASSWORD)
        self.assertEqual(verified, ADDRESS)
        self.assertEqual(ssl.call_args.args[:2], ("imap.aol.com", 993))
        self.assertEqual(fake.user, ADDRESS)
        self.assertEqual(fake.password, APP_PASSWORD_COMPACT)
        self.assertTrue(fake.readonly)
        self.assertFalse(fake.store_called)
        self.assertTrue(fake.logged_out)

    def test_import_client_opens_aol_host(self) -> None:
        fake = _Imap()
        with patch("app.services.imap_mail.imaplib.IMAP4_SSL", return_value=fake) as ssl:
            _open_mailbox_client(ADDRESS, APP_PASSWORD_COMPACT, timeout=5, oauth=False, mailbox_provider="aol")
        self.assertEqual(ssl.call_args.args[:2], ("imap.aol.com", 993))

    def test_list_messages_reads_with_peek(self) -> None:
        fake = _Imap()
        with patch("app.services.imap_mail.imaplib.IMAP4_SSL", return_value=fake):
            messages = list_aol_messages(ADDRESS, APP_PASSWORD, max_results=5)
        self.assertTrue(fake.readonly)
        self.assertFalse(fake.store_called)
        self.assertTrue(fake.fetches)
        self.assertTrue(all("BODY.PEEK" in spec for spec in fake.fetches), fake.fetches)
        self.assertEqual(len(messages), 2)
        self.assertIn("AOL", messages[0].get("labels") or messages[0].get("label_ids") or ["AOL"])

    def test_connect_validates_then_encrypts(self) -> None:
        fake = _Imap()
        client = _Client()
        storage = OAuthStorage(client=client)
        with (
            patch("app.services.imap_mail.imaplib.IMAP4_SSL", return_value=fake) as ssl,
            patch("app.api.aol_mail.allow_request", return_value=True),
            patch("app.api.aol_mail.oauth_storage", storage),
            patch(
                "app.api.aol_mail.mint_yahoo_session_or_http",
                return_value={
                    "user_id": "user-1",
                    "workspace_id": "ws-1",
                    "access_token": "s",
                    "refresh_token": "r",
                },
            ),
        ):
            result = aol_connect(
                AolConnectRequest(email="Hector@Verizon.net", app_password=APP_PASSWORD),
                _Request(),  # type: ignore[arg-type]
            )
        self.assertEqual(ssl.call_args.args[:2], ("imap.aol.com", 993))
        self.assertTrue(result.connected)
        self.assertEqual(result.provider, "aol")
        self.assertEqual(result.email, "hector@verizon.net")
        self.assertTrue(fake.readonly)
        self.assertEqual(client.store.accounts[0]["provider"], "aol")
        stored = str(client.store.creds[0]["access_token"])
        self.assertNotIn(APP_PASSWORD_COMPACT, stored)
        self.assertEqual(_decrypt(stored), APP_PASSWORD_COMPACT)
        self.assertEqual(client.store.creds[0]["metadata"]["host"], "imap.aol.com")
        self.assertEqual(client.store.creds[0]["scopes"], ["imap", "readonly"])

    def test_connect_rejects_foreign_domain_without_login(self) -> None:
        client = _Client()
        with (
            patch("app.services.imap_mail.imaplib.IMAP4_SSL") as ssl,
            patch("app.api.aol_mail.allow_request", return_value=True),
            patch("app.api.aol_mail.oauth_storage", OAuthStorage(client=client)),
        ):
            with self.assertRaises(HTTPException) as caught:
                aol_connect(
                    AolConnectRequest(email="persona@yahoo.com", app_password=APP_PASSWORD),
                    _Request(),  # type: ignore[arg-type]
                )
        self.assertEqual(caught.exception.status_code, 400)
        self.assertEqual(caught.exception.detail["code"], "invalid_address")
        ssl.assert_not_called()
        self.assertEqual(client.store.creds, [])

    def test_wrong_password_not_saved(self) -> None:
        fake = _Imap(login_error=b"[AUTHENTICATIONFAILED] Invalid credentials (Failure)")
        client = _Client()
        with (
            patch("app.services.imap_mail.imaplib.IMAP4_SSL", return_value=fake),
            patch("app.api.aol_mail.allow_request", return_value=True),
            patch("app.api.aol_mail.oauth_storage", OAuthStorage(client=client)),
        ):
            with self.assertRaises(HTTPException) as caught:
                aol_connect(
                    AolConnectRequest(email=ADDRESS, app_password=APP_PASSWORD),
                    _Request(),  # type: ignore[arg-type]
                )
        self.assertEqual(caught.exception.detail["code"], "wrong_password")
        self.assertNotIn(APP_PASSWORD_COMPACT, str(caught.exception.detail))
        self.assertEqual(client.store.creds, [])

    def test_normal_password_asks_for_app_password(self) -> None:
        error = classify_aol_auth_error("[AUTHENTICATIONFAILED] Invalid credentials", "MiClaveNormal!")
        self.assertEqual(error.code, "app_password_required")
        self.assertIn("login.aol.com/account/security", str(error))
        self.assertNotIn("MiClaveNormal!", str(error))


if __name__ == "__main__":
    unittest.main()
