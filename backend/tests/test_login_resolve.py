import os
import unittest
from unittest.mock import patch

os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_SECRET_KEY", "test-secret-key-not-real")
os.environ.setdefault(
    "OAUTH_ENCRYPTION_KEY",
    "test-oauth-encryption-key-32chars!!",
)

from fastapi import HTTPException

from app.api.login_resolve import (
    LoginResolveRequest,
    WaitlistRequest,
    join_waitlist,
    resolve_login,
    resolve_mailbox_provider,
)
from app.middleware.authentication_context import AuthenticationContextMiddleware
from app.services.mail_domain import (
    classify_mail_domain,
    suggest_known_domain,
)


class _FakeRequest:
    def __init__(self, path: str, host: str = "127.0.0.1") -> None:
        self.method = "POST"
        self.url = type("U", (), {"path": path})()
        self.client = type("C", (), {"host": host})()
        self.headers = {}


_RESOLVE_REQUEST = _FakeRequest("/auth/login/resolve")


class LoginResolveTests(unittest.TestCase):
    def setUp(self) -> None:
        mx_patch = patch(
            "app.services.mail_domain.lookup_mx_hosts",
            return_value=[],
        )
        self.addCleanup(mx_patch.stop)
        mx_patch.start()

    def _resolve(self, email: str, host: str = "127.0.0.1") -> dict[str, object]:
        return resolve_login(
            LoginResolveRequest(email=email),
            _FakeRequest("/auth/login/resolve", host=host),
        )
    def test_resolve_is_public(self) -> None:
        request = _FakeRequest("/auth/login/resolve")
        self.assertFalse(
            AuthenticationContextMiddleware._requires_identity(request)
        )

    def test_provider_from_domain(self) -> None:
        self.assertEqual(resolve_mailbox_provider("a@gmail.com"), "gmail")
        self.assertEqual(
            resolve_mailbox_provider("hsalcidor@yahoo.com"), "yahoo"
        )
        self.assertEqual(
            resolve_mailbox_provider("creechihuahua@yahoo.com.mx"), "yahoo"
        )
        self.assertEqual(
            resolve_mailbox_provider("Alguien@Yahoo.Com.Mx"), "yahoo"
        )
        self.assertEqual(resolve_mailbox_provider("x@outlook.com"), "hotmail")
        self.assertEqual(
            resolve_mailbox_provider("x@outlook.com.mx"), "hotmail"
        )
        self.assertEqual(
            resolve_mailbox_provider("x@hotmail.com.mx"), "hotmail"
        )
        self.assertEqual(resolve_mailbox_provider("x@empresa.mx"), "other")

    def test_hotmil_is_typo_for_hotmail(self) -> None:
        self.assertEqual(suggest_known_domain("hotmil.com"), "hotmail.com")
        verdict = classify_mail_domain("donexto@hotmil.com")
        self.assertEqual(verdict.status, "typo")
        self.assertEqual(verdict.suggested_email, "donexto@hotmail.com")
        self.assertIn("hotmail.com", verdict.message)
        self.assertIn("Hotmail", verdict.message)

    def test_hotmail_cox_is_typo_not_a_mailbox(self) -> None:
        self.assertEqual(suggest_known_domain("hotmail.cox"), "hotmail.com")
        verdict = classify_mail_domain("donexto@hotmail.cox")
        self.assertEqual(verdict.status, "typo")
        self.assertEqual(verdict.suggested_email, "donexto@hotmail.com")

    def test_hotmailer_cox_is_typo_not_subscribe(self) -> None:
        self.assertEqual(suggest_known_domain("hotmailer.cox"), "hotmail.com")
        with patch(
            "app.api.login_resolve.auth_user_exists", return_value=False
        ):
            result = self._resolve("donexto@hotmailer.cox")
        self.assertEqual(result["next"], "fix_domain")
        self.assertEqual(result["suggested_email"], "donexto@hotmail.com")
        self.assertNotEqual(result["next"], "signup")

    def test_yahoo_com_mx_existing_goes_to_oauth(self) -> None:
        with patch(
            "app.api.login_resolve.auth_user_exists", return_value=True
        ):
            result = self._resolve("persona@yahoo.com.mx")
        self.assertEqual(result["next"], "yahoo_imap")
        self.assertEqual(result["provider"], "yahoo")
        self.assertTrue(result["read_available"])

    def test_yahoo_com_mx_unknown_opens_imap(self) -> None:
        with patch(
            "app.api.login_resolve.auth_user_exists", return_value=False
        ):
            result = self._resolve("nuevo@yahoo.com.mx")
        self.assertEqual(result["provider"], "yahoo")
        self.assertEqual(result["next"], "yahoo_imap")
        self.assertEqual(result["domain_status"], "active")
        self.assertNotIn("yahoo", result["pending_options"])
        self.assertNotIn("apple", result["pending_options"])
        self.assertIn("yahoo", result["active_options"])
        self.assertTrue(result["read_available"])

    def test_existing_yahoo_opens_imap(self) -> None:
        with patch(
            "app.api.login_resolve.auth_user_exists", return_value=True
        ):
            result = self._resolve("hsalcidor@yahoo.com")
        self.assertEqual(result["next"], "yahoo_imap")
        self.assertTrue(result["read_available"])

    def test_unknown_yahoo_opens_imap_not_oauth(self) -> None:
        with patch(
            "app.api.login_resolve.auth_user_exists", return_value=False
        ):
            result = self._resolve("melgibson@yahoo.com")
        self.assertEqual(result["next"], "yahoo_imap")
        self.assertEqual(result["provider"], "yahoo")
        self.assertTrue(result["read_available"])

    def test_unknown_gmail_opens_google_oauth(self) -> None:
        with patch(
            "app.api.login_resolve.auth_user_exists", return_value=False
        ):
            result = self._resolve("nuevo@gmail.com")
        self.assertEqual(result["next"], "google_oauth")
        self.assertEqual(result["domain_status"], "active")
        self.assertTrue(result["read_available"])

    def test_unknown_icloud_opens_imap_connect(self) -> None:
        with patch(
            "app.api.login_resolve.auth_user_exists", return_value=False
        ):
            result = self._resolve("nuevo@icloud.com")
        self.assertEqual(result["next"], "icloud_imap")
        self.assertEqual(result["provider"], "apple")
        self.assertEqual(result["domain_status"], "active")
        self.assertTrue(result["read_available"])

    def test_existing_icloud_stays_on_imap_connect(self) -> None:
        with patch(
            "app.api.login_resolve.auth_user_exists", return_value=True
        ):
            result = self._resolve("ya@me.com")
        self.assertEqual(result["next"], "icloud_imap")
        self.assertEqual(result["provider"], "apple")
        self.assertTrue(result["read_available"])

    def test_existing_gmail_still_goes_to_google(self) -> None:
        with patch(
            "app.api.login_resolve.auth_user_exists", return_value=True
        ):
            result = self._resolve("ya@gmail.com")
        self.assertEqual(result["next"], "google_oauth")

    def test_typo_hotmail_cox_asks_to_fix_domain(self) -> None:
        with patch(
            "app.api.login_resolve.auth_user_exists", return_value=False
        ):
            result = self._resolve("donexto@hotmail.cox")
        self.assertEqual(result["next"], "fix_domain")
        self.assertEqual(result["suggested_email"], "donexto@hotmail.com")
        self.assertFalse(result["notified_support"])

    def test_typo_hotmil_asks_to_fix_domain(self) -> None:
        with patch(
            "app.api.login_resolve.auth_user_exists", return_value=False
        ):
            result = self._resolve("donexto@hotmil.com")
        self.assertEqual(result["next"], "fix_domain")
        self.assertEqual(result["suggested_email"], "donexto@hotmail.com")
        self.assertFalse(result["notified_support"])
        self.assertIn("no coincide", result["message"])

    def test_missing_domain_does_not_notify(self) -> None:
        with (
            patch(
                "app.api.login_resolve.auth_user_exists", return_value=False
            ),
            patch(
                "app.services.mail_domain.domain_has_mail_records",
                return_value=False,
            ),
        ):
            result = self._resolve("alguien@sinservidor.test")
        self.assertEqual(result["next"], "fix_domain")
        self.assertEqual(result["domain_status"], "missing")
        self.assertFalse(result["notified_support"])
        self.assertIn("no está activo", result["message"])

    def test_existing_unknown_domain_notifies_support(self) -> None:
        with (
            patch(
                "app.api.login_resolve.auth_user_exists", return_value=False
            ),
            patch(
                "app.services.mail_domain.domain_has_mail_records",
                return_value=True,
            ),
            patch(
                "app.api.login_resolve.notify_unsupported_domain_async",
                return_value=True,
            ) as notify,
        ):
            result = self._resolve("ana@empresa.mx")
        self.assertEqual(result["next"], "unsupported_imap_domain")
        self.assertEqual(result["domain_status"], "unsupported")
        self.assertTrue(result["notified_support"])
        notify.assert_called_once()
        self.assertEqual(notify.call_args.args[1], "empresa.mx")
        self.assertIn("Microsoft 365", result["message"])

    def test_rejects_bad_email(self) -> None:
        with self.assertRaises(HTTPException) as caught:
            resolve_login(
                LoginResolveRequest(email="not-an-email"),
                _RESOLVE_REQUEST,
            )
        self.assertEqual(caught.exception.status_code, 400)

    def test_hotmail_named_is_live_azure(self) -> None:
        with patch(
            "app.api.login_resolve.auth_user_exists", return_value=False
        ):
            result = self._resolve("donexto@hotmail.com")
        self.assertEqual(result["next"], "signup")
        self.assertEqual(result["provider"], "hotmail")
        self.assertTrue(result["read_available"])
        self.assertEqual(
            result["active_options"],
            ["hotmail", "apple", "gmail", "yahoo", "aol"],
        )

    def test_outlook_live_msn_are_live_microsoft(self) -> None:
        with patch(
            "app.api.login_resolve.auth_user_exists", return_value=False
        ):
            for address in (
                "ana@outlook.com",
                "ana@live.com",
                "ana@msn.com",
            ):
                result = self._resolve(address)
                self.assertEqual(result["next"], "signup", address)
                self.assertEqual(result["provider"], "hotmail", address)
                self.assertTrue(result["read_available"], address)

    def test_m365_onmicrosoft_is_available(self) -> None:
        with patch(
            "app.api.login_resolve.auth_user_exists", return_value=False
        ):
            result = self._resolve("ana@contoso.onmicrosoft.com")
        self.assertEqual(result["provider"], "hotmail")
        self.assertEqual(result["next"], "signup")
        self.assertTrue(result["read_available"])

    def test_empresa_with_microsoft_mx_is_m365(self) -> None:
        with (
            patch(
                "app.api.login_resolve.auth_user_exists", return_value=False
            ),
            patch(
                "app.services.mail_domain.lookup_mx_hosts",
                return_value=["contoso.mail.protection.outlook.com"],
            ),
        ):
            result = self._resolve("ana@empresa.mx")
        self.assertEqual(result["provider"], "hotmail")
        self.assertEqual(result["next"], "signup")
        self.assertTrue(result["read_available"])

    def test_random_empresa_is_unsupported_imap_not_pretend_read(self) -> None:
        with (
            patch(
                "app.api.login_resolve.auth_user_exists", return_value=False
            ),
            patch(
                "app.services.mail_domain.domain_has_mail_records",
                return_value=True,
            ),
        ):
            result = self._resolve("ana@empresa.mx")
        self.assertEqual(result["next"], "unsupported_imap_domain")
        self.assertFalse(result["read_available"])
        self.assertIn("Microsoft 365", result["message"])

    def test_existing_gmail_tester_still_goes_to_google(self) -> None:
        with patch(
            "app.api.login_resolve.auth_user_exists", return_value=True
        ):
            result = self._resolve("hmcelinfo@gmail.com")
        self.assertEqual(result["next"], "google_oauth")
        self.assertTrue(result["read_available"])

    def test_existing_yahoo_tester_uses_app_password(self) -> None:
        with patch(
            "app.api.login_resolve.auth_user_exists", return_value=True
        ):
            result = self._resolve("hsalcidor@yahoo.com")
        self.assertEqual(result["next"], "yahoo_imap")
        self.assertTrue(result["read_available"])

    def test_response_omits_exists_flag(self) -> None:
        with patch(
            "app.api.login_resolve.auth_user_exists", return_value=True
        ):
            result = self._resolve("hsalcidor@yahoo.com")
        self.assertNotIn("exists", result)

    def test_rate_limits_repeated_resolve(self) -> None:
        with patch(
            "app.api.login_resolve.auth_user_exists", return_value=False
        ):
            for _ in range(30):
                self._resolve("probe@hotmail.com", host="10.0.0.99")
            with self.assertRaises(HTTPException) as caught:
                self._resolve("probe@hotmail.com", host="10.0.0.99")
        self.assertEqual(caught.exception.status_code, 429)

    def test_waitlist_is_public(self) -> None:
        request = _FakeRequest("/auth/login/waitlist")
        self.assertFalse(
            AuthenticationContextMiddleware._requires_identity(request)
        )

    def test_waitlist_persists_email_and_provider(self) -> None:
        stored = {
            "status": "ok",
            "already": False,
            "email": "nuevo@gmail.com",
            "provider": "gmail",
            "created_at": "2026-09-02T00:00:00+00:00",
        }
        with patch(
            "app.api.login_resolve.persist_waitlist", return_value=stored
        ) as persist:
            result = join_waitlist(
                WaitlistRequest(email="nuevo@gmail.com", provider="gmail")
            )
        persist.assert_called_once_with("nuevo@gmail.com", "gmail")
        self.assertEqual(result["provider"], "gmail")
        self.assertIn("avisamos", result["message"])


if __name__ == "__main__":
    unittest.main()

