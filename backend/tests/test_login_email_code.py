"""Entrar con código de 6 dígitos por correo (cuentas con buzón conectado)."""

import logging
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_SECRET_KEY", "test-secret-key-not-real")
os.environ.setdefault("OAUTH_ENCRYPTION_KEY", "test-oauth-encryption-key-32chars!!")

from fastapi import HTTPException

from app.api import login_resolve
from app.api.login_resolve import (
    LoginCodeRequest,
    LoginCodeVerifyRequest,
    request_login_code,
    verify_login_code,
)
from app.middleware.authentication_context import AuthenticationContextMiddleware
from app.services import login_email_code as lec
from app.services.login_email_code import (
    EligibleAccount,
    LoginCodeError,
    SupabaseLoginCodeStore,
    parse_ts,
)

T0 = datetime(2026, 12, 8, 21, 0, tzinfo=timezone.utc)
EMAIL = "hector@yahoo.com"


class MemoryStore:
    def __init__(self) -> None:
        self.rows: list[dict] = []
        self.ready_calls = 0

    def count_since(self, column, value, since):
        return sum(1 for r in self.rows if r[column] == value and parse_ts(r["created_at"]) >= since)

    def insert(self, row):
        self.rows.append(dict(row))

    def supersede_pending(self, e_hash):
        for r in self.rows:
            if r["email_hash"] == e_hash and r["status"] == "pending":
                r["status"] = "superseded"

    def latest_pending(self, e_hash):
        rows = [r for r in self.rows if r["email_hash"] == e_hash and r["status"] == "pending"]
        return dict(sorted(rows, key=lambda r: r["created_at"])[-1]) if rows else None

    def update(self, row_id, values, *, only_if_status=None):
        for r in self.rows:
            if r["id"] == row_id and (only_if_status is None or r["status"] == only_if_status):
                r.update(values)
                return True
        return False

    def purge_before(self, before):
        self.rows = [r for r in self.rows if parse_ts(r["created_at"]) >= before]


class Sender:
    def __init__(self, ok=True):
        self.sent: list[tuple[str, str, str | None]] = []
        self.ok = ok

    def __call__(self, email, code, language):
        self.sent.append((email, code, language))
        return self.ok


def eligible(email):
    return EligibleAccount(user_id="00000000-0000-4000-8000-000000000001", email=email) if email == EMAIL else None


class LoginEmailCodeTests(unittest.TestCase):
    def setUp(self) -> None:
        lec._ready_cache.clear()
        self.store = MemoryStore()
        self.sender = Sender()

    def _request(self, email=EMAIL, ip="1.2.3.4", now=T0):
        return lec.request_code(email, ip, language="es", store=self.store, eligibility=eligible, sender=self.sender, now=now)

    def _verify(self, code, email=EMAIL, now=T0 + timedelta(minutes=1)):
        return lec.verify_code(email, code, store=self.store, eligibility=eligible, now=now)

    def test_correct_code_opens_once(self) -> None:
        self._request()
        code = self.sender.sent[-1][1]
        self.assertRegex(code, r"^\d{6}$")
        account = self._verify(code)
        self.assertEqual(account.email, EMAIL)
        with self.assertRaises(LoginCodeError) as again:
            self._verify(code)
        self.assertEqual(again.exception.code, "bad_code")

    def test_code_with_spaces_is_accepted(self) -> None:
        self._request()
        code = self.sender.sent[-1][1]
        self.assertEqual(self._verify(f" {code[:3]} {code[3:]} ").email, EMAIL)

    def test_expired_code(self) -> None:
        self._request()
        code = self.sender.sent[-1][1]
        with self.assertRaises(LoginCodeError) as ctx:
            self._verify(code, now=T0 + timedelta(minutes=10, seconds=1))
        self.assertEqual(ctx.exception.code, "expired")
        self.assertEqual(self.store.rows[0]["status"], "expired")

    def test_valid_just_before_ten_minutes(self) -> None:
        self._request()
        code = self.sender.sent[-1][1]
        self.assertEqual(self._verify(code, now=T0 + timedelta(minutes=9, seconds=59)).email, EMAIL)

    def test_five_wrong_attempts_lock_code(self) -> None:
        self._request()
        code = self.sender.sent[-1][1]
        wrong = "000000" if code != "000000" else "111111"
        for _ in range(4):
            with self.assertRaises(LoginCodeError) as ctx:
                self._verify(wrong)
            self.assertEqual(ctx.exception.code, "bad_code")
        with self.assertRaises(LoginCodeError) as ctx:
            self._verify(wrong)
        self.assertEqual(ctx.exception.code, "too_many_attempts")
        self.assertEqual(self.store.rows[0]["status"], "locked")
        with self.assertRaises(LoginCodeError):
            self._verify(code)  # ni el código correcto sirve tras el bloqueo

    def test_send_limit_per_email(self) -> None:
        for i in range(3):
            self._request(ip=f"10.0.0.{i}", now=T0 + timedelta(minutes=i))
        with self.assertRaises(LoginCodeError) as ctx:
            self._request(ip="10.0.0.9", now=T0 + timedelta(minutes=5))
        self.assertEqual(ctx.exception.code, "rate_limited")
        self.assertEqual(len(self.sender.sent), 3)
        # pasada la ventana de 15 minutos vuelve a dejar
        self._request(ip="10.0.0.9", now=T0 + timedelta(minutes=16))
        self.assertEqual(len(self.sender.sent), 4)

    def test_send_limit_per_ip_counts_unknown_emails(self) -> None:
        for i in range(3):
            self._request(email=f"nadie{i}@yahoo.com")
        with self.assertRaises(LoginCodeError) as ctx:
            self._request()
        self.assertEqual(ctx.exception.code, "rate_limited")
        self.assertEqual(self.sender.sent, [])

    def test_unknown_email_gets_same_generic_answer_and_no_mail(self) -> None:
        known = self._request()
        unknown = self._request(email="nadie@yahoo.com", ip="5.6.7.8")
        self.assertEqual(known, unknown)
        self.assertEqual(known["status"], "sent")
        self.assertEqual(len(self.sender.sent), 1)
        ignored = [r for r in self.store.rows if r["status"] == "ignored"]
        self.assertEqual(len(ignored), 1)
        self.assertIsNone(ignored[0]["code_hash"])
        with self.assertRaises(LoginCodeError):
            self._verify("123456", email="nadie@yahoo.com")

    def test_new_code_supersedes_previous(self) -> None:
        self._request()
        first = self.sender.sent[-1][1]
        self._request(now=T0 + timedelta(minutes=1))
        second = self.sender.sent[-1][1]
        if first != second:
            with self.assertRaises(LoginCodeError):
                self._verify(first, now=T0 + timedelta(minutes=2))
        self.assertEqual(self._verify(second, now=T0 + timedelta(minutes=2)).email, EMAIL)

    def test_only_hashes_stored_and_nothing_logged(self) -> None:
        with self.assertLogs("app.services.login_email_code", level=logging.DEBUG) as logs:
            self._request()
            code = self.sender.sent[-1][1]
            self._verify(code)
        stored = repr(self.store.rows)
        self.assertNotIn(EMAIL, stored)
        self.assertNotIn(code, stored.replace(self.store.rows[0]["code_hash"], ""))
        self.assertNotIn("1.2.3.4", stored)
        joined = "\n".join(logs.output)
        self.assertNotIn(EMAIL, joined)
        self.assertNotIn(code, joined)
        for row in self.store.rows:
            self.assertEqual(len(row["email_hash"]), 64)

    def test_delivery_failure_still_generic_and_code_unusable(self) -> None:
        self.sender.ok = False
        answer = self._request()
        self.assertEqual(answer["status"], "sent")
        self.assertEqual(self.store.rows[0]["status"], "failed")
        with self.assertRaises(LoginCodeError):
            self._verify(self.sender.sent[-1][1])

    def test_feature_switch_and_missing_key_turn_it_off(self) -> None:
        with patch.dict(os.environ, {"LOGIN_EMAIL_CODE_ENABLED": "false"}):
            self.assertFalse(lec.store_ready(self.store))
        with patch.dict(os.environ, {"OAUTH_ENCRYPTION_KEY": "", "LOGIN_CODE_SECRET": ""}):
            self.assertFalse(lec.store_ready(self.store))
        self.assertTrue(lec.store_ready(self.store))

    def test_email_templates_have_all_languages_and_no_code_in_subject(self) -> None:
        for lang in ("es", "en", "fr", "it", "pt", "es-MX", None, "zz"):
            subject, text, body = lec.code_email("482913", lang)
            self.assertNotIn("482913", subject)
            self.assertIn("482913", text)
            self.assertIn("482913", body)
        self.assertIn("10 minutos", lec.code_email("1", "es")[1])


class _Req:
    def __init__(self, host="9.9.9.9") -> None:
        self.method = "POST"
        self.url = type("U", (), {"path": "/auth/login/code/verify"})()
        self.client = type("C", (), {"host": host})()
        self.headers = {}


class _Table:
    """Falla si alguien intenta escribir en tablas de buzón."""

    def __init__(self, name, log):
        self.name = name
        self.log = log

    def __getattr__(self, op):
        def call(*args, **kwargs):
            if op in {"insert", "update", "upsert", "delete"}:
                self.log.append((self.name, op))
            return self
        return call


class _MailboxGuardClient:
    def __init__(self):
        self.writes: list = []

    def table(self, name):
        return _Table(name, self.writes)


class LoginCodeEndpointTests(unittest.TestCase):
    def setUp(self) -> None:
        lec._ready_cache.clear()
        self.store = MemoryStore()
        self.sender = Sender()
        self.patches = [
            patch.object(lec, "default_store", return_value=self.store),
            patch.object(lec, "deliver_code", self.sender),
            patch.object(lec, "find_eligible_account", side_effect=eligible),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)
        # request_code/verify_code capturan los defaults al definirse; se pasan por kwargs.
        orig_request, orig_verify = lec.request_code, lec.verify_code
        p1 = patch.object(lec, "request_code", lambda e, ip, language=None: orig_request(e, ip, language=language, store=self.store, eligibility=eligible, sender=self.sender))
        p2 = patch.object(lec, "verify_code", lambda e, c: orig_verify(e, c, store=self.store, eligibility=eligible))
        for p in (p1, p2):
            p.start()
            self.addCleanup(p.stop)

    def test_paths_are_public(self) -> None:
        for path in ("/auth/login/code/request", "/auth/login/code/verify"):
            req = _Req()
            req.url = type("U", (), {"path": path})()
            self.assertFalse(AuthenticationContextMiddleware._requires_identity(req))

    def test_full_flow_mints_session_without_touching_mailbox(self) -> None:
        guard = _MailboxGuardClient()
        minted = {"access_token": "acc", "refresh_token": "ref", "expires_in": "3600"}
        with patch("app.database.supabase.get_supabase_client", return_value=guard), patch(
            "app.services.yahoo_session._mint_session_from_link", return_value=minted
        ) as mint, patch("app.services.yahoo_session._ensure_yahoo_auth_user") as ensure, patch(
            "app.api.yahoo_mail.persist_yahoo_app_mailbox"
        ) as persist:
            answer = request_login_code(LoginCodeRequest(email=EMAIL, lang="es"), _Req())
            self.assertEqual(answer["status"], "sent")
            code = self.sender.sent[-1][1]
            result = verify_login_code(LoginCodeVerifyRequest(email=EMAIL, code=code), _Req())
        self.assertEqual(result["access_token"], "acc")
        self.assertEqual(result["refresh_token"], "ref")
        self.assertEqual(result["expires_in"], 3600)
        mint.assert_called_once()
        self.assertEqual(mint.call_args.args[1], EMAIL)
        ensure.assert_not_called()  # no reescribe metadata del usuario
        persist.assert_not_called()  # no reconecta ni guarda la llave del buzón
        self.assertEqual(guard.writes, [])

    def test_unknown_email_generic_http_answer(self) -> None:
        a = request_login_code(LoginCodeRequest(email=EMAIL), _Req("1.1.1.1"))
        b = request_login_code(LoginCodeRequest(email="otro@gmail.com"), _Req("2.2.2.2"))
        self.assertEqual(a, b)

    def test_bad_code_http_400_and_lock_429(self) -> None:
        request_login_code(LoginCodeRequest(email=EMAIL), _Req())
        code = self.sender.sent[-1][1]
        wrong = "000000" if code != "000000" else "111111"
        for _ in range(4):
            with self.assertRaises(HTTPException) as ctx:
                verify_login_code(LoginCodeVerifyRequest(email=EMAIL, code=wrong), _Req())
            self.assertEqual(ctx.exception.status_code, 400)
        with self.assertRaises(HTTPException) as ctx:
            verify_login_code(LoginCodeVerifyRequest(email=EMAIL, code=wrong), _Req())
        self.assertEqual(ctx.exception.status_code, 429)
        self.assertEqual(ctx.exception.detail["code"], "too_many_attempts")

    def test_rate_limit_http_429(self) -> None:
        for _ in range(3):
            request_login_code(LoginCodeRequest(email=EMAIL), _Req("3.3.3.3"))
        with self.assertRaises(HTTPException) as ctx:
            request_login_code(LoginCodeRequest(email=EMAIL), _Req("3.3.3.4"))
        self.assertEqual(ctx.exception.status_code, 429)

    def test_unavailable_store_returns_503(self) -> None:
        lec._ready_cache.clear()
        with patch.dict(os.environ, {"LOGIN_EMAIL_CODE_ENABLED": "off"}):
            with self.assertRaises(HTTPException) as ctx:
                request_login_code(LoginCodeRequest(email=EMAIL), _Req("4.4.4.4"))
        self.assertEqual(ctx.exception.status_code, 503)


class _Resp:
    def __init__(self, data=None, count=None):
        self.data = data
        self.count = count


class _Query:
    def __init__(self, client, name):
        self.client = client
        self.calls = [("table", name)]

    def __getattr__(self, op):
        def call(*args, **kwargs):
            self.calls.append((op, args, kwargs))
            return self
        return call

    def execute(self):
        self.client.queries.append(self.calls)
        return self.client.responses.pop(0) if self.client.responses else _Resp([])


class _FakeClient:
    def __init__(self, responses=None):
        self.responses = list(responses or [])
        self.queries: list = []

    def table(self, name):
        return _Query(self, name)


class EligibilityAndStoreTests(unittest.TestCase):
    def test_needs_active_mailbox(self) -> None:
        user = {"id": "00000000-0000-4000-8000-000000000002", "email": EMAIL}
        with patch("app.services.yahoo_session._find_user_by_email", return_value=user):
            yes = _FakeClient([_Resp([{"workspace_id": "w1"}]), _Resp([{"id": "acc"}])])
            self.assertIsNotNone(lec.find_eligible_account(EMAIL, client=yes))
            no_mailbox = _FakeClient([_Resp([{"workspace_id": "w1"}]), _Resp([])])
            self.assertIsNone(lec.find_eligible_account(EMAIL, client=no_mailbox))
            no_ws = _FakeClient([_Resp([])])
            self.assertIsNone(lec.find_eligible_account(EMAIL, client=no_ws))
        # solo lecturas: select/eq/in_/limit, ninguna escritura
        for query in yes.queries:
            ops = {c[0] for c in query[1:]}
            self.assertFalse(ops & {"insert", "update", "upsert", "delete"})
        mailbox_query = yes.queries[1]
        self.assertEqual(mailbox_query[0], ("table", "communication_accounts"))
        self.assertIn(("eq", ("status", "active"), {}), mailbox_query)
        with patch("app.services.yahoo_session._find_user_by_email", return_value={}):
            self.assertIsNone(lec.find_eligible_account("nadie@yahoo.com", client=_FakeClient()))

    def test_supabase_store_queries(self) -> None:
        client = _FakeClient([_Resp([], count=2)])
        store = SupabaseLoginCodeStore(client)
        self.assertEqual(store.count_since("email_hash", "x", T0), 2)
        self.assertEqual(client.queries[0][0], ("table", "login_email_codes"))
        client.responses = [_Resp([])]
        self.assertFalse(store.update("id1", {"status": "used"}, only_if_status="pending"))
        self.assertIn(("eq", ("status", "pending"), {}), client.queries[-1])

    def test_resolve_flag_off_when_store_missing(self) -> None:
        lec._ready_cache.clear()
        broken = _FakeClient()
        broken.table = lambda name: (_ for _ in ()).throw(RuntimeError("relation does not exist"))
        with patch.object(lec, "default_store", return_value=SupabaseLoginCodeStore(broken)):
            self.assertFalse(lec.email_code_available(EMAIL))


class ResolveFlagTests(unittest.TestCase):
    def setUp(self) -> None:
        mx = patch("app.services.mail_domain.lookup_mx_hosts", return_value=[])
        mx.start()
        self.addCleanup(mx.stop)

    def _resolve(self, email):
        return login_resolve.resolve_login(login_resolve.LoginResolveRequest(email=email), _Req("7.7.7.7"))

    def test_existing_with_mailbox_offers_code(self) -> None:
        with patch.object(login_resolve, "auth_user_exists", return_value=True), patch.object(
            lec, "email_code_available", return_value=True
        ):
            self.assertTrue(self._resolve(EMAIL)["email_code_available"])

    def test_new_email_keeps_current_flow(self) -> None:
        with patch.object(login_resolve, "auth_user_exists", return_value=False), patch.object(
            lec, "email_code_available", return_value=True
        ) as check:
            out = self._resolve("nuevo@yahoo.com")
        self.assertFalse(out["email_code_available"])
        self.assertEqual(out["next"], "yahoo_imap")
        check.assert_not_called()


if __name__ == "__main__":
    unittest.main()
