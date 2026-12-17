"""9.16 Bóveda cifrada de buzones para usuarios que regresan."""

from __future__ import annotations

import json
import logging
import os
import re
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_SECRET_KEY", "test-secret-key-not-real")
os.environ.setdefault("OAUTH_ENCRYPTION_KEY", "test-oauth-encryption-key-32chars!!")

from fastapi import HTTPException

from app.api import account_return
from app.api.account_return import DeleteConfirmRequest, ReturnVerifyRequest
from app.middleware.authentication_context import AuthenticationContextMiddleware
from app.services import login_email_code as lec
from app.services import mailbox_vault as mv
from tests.fake_supabase import FakeSupabase, UniqueViolation, _Query

EMAIL = "hsalcidor@yahoo.com"
APP_PASSWORD = "abcdwxyzqrstmnop"
ROOT = Path(__file__).resolve().parents[2]
MIGRATION = ROOT / "supabase/migrations/20261216_003_mailbox_account_vault_916.sql"
ROLLBACK = ROOT / "supabase/rollbacks/20261216_003_mailbox_account_vault_916_rollback.sql"


class _VaultQuery(_Query):
    def insert(self, payload, **kwargs):
        if self.table == mv.AUDIT_TABLE:
            # Como en producción: sin SELECT en la auditoría, solo returning=minimal.
            assert kwargs.get("returning") == "minimal", "audit insert must use returning=minimal"
        return super().insert(payload)


class VaultFake(FakeSupabase):
    """FakeSupabase + índice único de email_lookup_hmac y defaults de la tabla."""

    def table(self, name):
        return _VaultQuery(self, name)

    def _derive(self, table, row):
        if table == mv.VAULT_TABLE:
            row.setdefault("first_registered_at", "2026-10-31T12:00:00+00:00")
            row.setdefault("created_at", row["first_registered_at"])
        return super()._derive(table, row)

    def _check_unique(self, table, row, rows):
        if table == mv.VAULT_TABLE:
            for other in rows:
                if other.get("id") != row.get("id") and other.get("email_lookup_hmac") == row.get("email_lookup_hmac"):
                    raise UniqueViolation("duplicate key value violates unique constraint (23505)")
            return
        super()._check_unique(table, row, rows)


def yahoo_payload(password: str = APP_PASSWORD) -> dict:
    return mv.build_credential_payload(
        source_provider="yahoo",
        access_token=password,
        token_uri="imap://imap.mail.yahoo.com:993",
        scopes=["imap", "readonly"],
        metadata={"protocol": "imap", "auth": "app_password", "host": "imap.mail.yahoo.com",
                  "port": 993, "readonly": True, "connected_by_profile_id": "u-old", "workspace_id": "w-old"},
    )


class KeysAndCrypto(unittest.TestCase):
    def test_email_normalization_and_hmac_determinism(self):
        self.assertEqual(mv.normalize_email("  HSalcidoR@Yahoo.COM "), EMAIL)
        # NFKC: letras de ancho completo se vuelven ASCII.
        self.assertEqual(mv.normalize_email("ｈsalcidor@yahoo.com"), EMAIL)
        a = mv.email_lookup_hmac(" HSALCIDOR@yahoo.com")
        b = mv.email_lookup_hmac(EMAIL)
        self.assertEqual(a, b)
        self.assertEqual(len(a), 32)
        self.assertNotEqual(a, mv.email_lookup_hmac("otro@yahoo.com"))
        self.assertTrue(mv.hmac_matches(a, b))
        self.assertFalse(mv.hmac_matches(a, mv.email_lookup_hmac("otro@yahoo.com")))

    def test_keys_are_derived_and_separated(self):
        enc, mac = mv.encryption_key(), mv.hmac_key()
        raw = os.environ["OAUTH_ENCRYPTION_KEY"].encode()
        self.assertEqual(len(enc), 32)
        self.assertNotEqual(enc, mac)
        self.assertNotIn(enc, raw)
        self.assertNotEqual(enc, raw[:32])
        self.assertNotEqual(mac, raw[:32])
        # La llave del código por correo (9.13) tampoco coincide.
        self.assertNotEqual(mac, lec._hash_key())

    def test_dedicated_hmac_key_override(self):
        before = mv.email_lookup_hmac(EMAIL)
        with patch.dict(os.environ, {"VAULT_HMAC_KEY": "x" * 40}):
            self.assertNotEqual(mv.email_lookup_hmac(EMAIL), before)
        with patch.dict(os.environ, {"VAULT_HMAC_KEY": "short"}):
            self.assertEqual(mv.email_lookup_hmac(EMAIL), before)

    def test_missing_key_is_unavailable_not_crash(self):
        with patch.dict(os.environ, {"OAUTH_ENCRYPTION_KEY": ""}):
            self.assertFalse(mv.keys_ready())
            with self.assertRaises(mv.VaultUnavailable):
                mv.find_vault_record(EMAIL, client=VaultFake())

    def test_aes_gcm_roundtrip_nonce_and_tamper(self):
        aad = b"aad"
        one = mv.encrypt_bytes(b"secreto", aad)
        two = mv.encrypt_bytes(b"secreto", aad)
        self.assertNotEqual(one, two)  # nonce aleatorio
        self.assertEqual(one[0], mv.CIPHER_VERSION)
        self.assertEqual(mv.decrypt_bytes(one, aad), b"secreto")
        with self.assertRaises(mv.VaultError):
            mv.decrypt_bytes(one, b"otro-aad")
        tampered = bytearray(one); tampered[-1] ^= 1
        with self.assertRaises(mv.VaultError):
            mv.decrypt_bytes(bytes(tampered), aad)
        with self.assertRaises(mv.VaultError):
            mv.decrypt_bytes(one, aad, key=mv.hmac_key())  # otra llave no abre

    def test_bytea_roundtrip(self):
        blob = bytes(range(40))
        self.assertEqual(mv.from_pg_bytea(mv.to_pg_bytea(blob)), blob)
        self.assertTrue(mv.to_pg_bytea(blob).startswith("\\x"))


class VaultStorage(unittest.TestCase):
    def setUp(self):
        self.db = VaultFake()

    def rows(self):
        return self.db.tables.get(mv.VAULT_TABLE, [])

    def test_upsert_encrypts_and_preserves_first_registered_at(self):
        row_id = mv.upsert_vault_record(EMAIL, "yahoo", yahoo_payload(), "active", client=self.db)
        self.assertEqual(len(self.rows()), 1)
        row = self.rows()[0]
        dump = json.dumps(row)
        self.assertNotIn(APP_PASSWORD, dump)
        self.assertNotIn(EMAIL, dump)
        self.assertNotIn("first_registered_at", self.db.calls[-1][2])
        row["first_registered_at"] = "2026-05-12T00:00:00+00:00"
        again = mv.upsert_vault_record(EMAIL.upper(), "yahoo", yahoo_payload("nuevaclave12345x"), "active", client=self.db)
        self.assertEqual(row_id, again)
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(self.rows()[0]["first_registered_at"], "2026-05-12T00:00:00+00:00")
        record = mv.find_vault_record(EMAIL, client=self.db)
        self.assertEqual(record.email(), EMAIL)
        self.assertEqual(record.credential()["access_token"], "nuevaclave12345x")
        # La metadata guardada no identifica al usuario anterior.
        self.assertNotIn("connected_by_profile_id", record.credential()["metadata"])
        self.assertNotIn(APP_PASSWORD, repr(record))

    def test_rows_cannot_be_swapped_between_users(self):
        mv.upsert_vault_record(EMAIL, "yahoo", yahoo_payload(), client=self.db)
        mv.upsert_vault_record("otro@yahoo.com", "yahoo", yahoo_payload("otraclave1234567"), client=self.db)
        a, b = self.rows()
        a["credential_ciphertext"], b["credential_ciphertext"] = b["credential_ciphertext"], a["credential_ciphertext"]
        with self.assertRaises(mv.VaultError):
            mv.find_vault_record(EMAIL, client=self.db).credential()

    def test_find_unknown_returns_none(self):
        self.assertIsNone(mv.find_vault_record("nadie@yahoo.com", client=self.db))
        self.assertIsNone(mv.find_vault_record("no-es-correo", client=self.db))

    def test_pause_cancel_expire_preserve_row(self):
        mv.upsert_vault_record(EMAIL, "yahoo", yahoo_payload(), client=self.db)
        for status in ("paused", "cancelled", "expired"):
            self.assertTrue(mv.update_subscription_status(EMAIL, status, client=self.db))
            self.assertEqual(len(self.rows()), 1)
            self.assertEqual(self.rows()[0]["last_subscription_status"], status)
            self.assertEqual(mv.find_vault_record(EMAIL, client=self.db).credential()["access_token"], APP_PASSWORD)
        with self.assertRaises(mv.VaultError):
            mv.update_subscription_status(EMAIL, "deleted", client=self.db)
        self.assertFalse(mv.update_subscription_status("nadie@yahoo.com", "paused", client=self.db))

    def test_purge_deletes_ciphertext_and_writes_anonymous_audit_idempotent(self):
        mv.upsert_vault_record(EMAIL, "yahoo", yahoo_payload(), client=self.db)
        first = mv.purge_vault_record(EMAIL, client=self.db)
        self.assertEqual(first, {"status": "purged", "purged": True})
        self.assertEqual(self.rows(), [])
        audit = self.db.tables[mv.AUDIT_TABLE]
        self.assertEqual(len(audit), 1)
        self.assertEqual(set(audit[0]) - {"id"}, {"action", "provider"})
        self.assertEqual(audit[0]["action"], "vault_purged")
        self.assertNotIn(EMAIL, json.dumps(audit))
        second = mv.purge_vault_record(EMAIL, client=self.db)
        self.assertEqual(second, {"status": "already_absent", "purged": False})
        self.assertEqual(len(self.db.tables[mv.AUDIT_TABLE]), 1)

    def test_purge_by_id(self):
        row_id = mv.upsert_vault_record(EMAIL, "yahoo", yahoo_payload(), client=self.db)
        self.assertTrue(mv.purge_vault_record(row_id, client=self.db)["purged"])

    def test_unique_race_rereads_and_updates(self):
        real_find = mv.find_vault_record
        calls = {"n": 0}

        def racing_find(email, client=None):
            calls["n"] += 1
            if calls["n"] == 1:
                # Otra conexión inserta justo antes que nosotros.
                self.db.tables.setdefault(mv.VAULT_TABLE, []).append(
                    self.db._derive(mv.VAULT_TABLE, {"id": "otro", "email_lookup_hmac": mv.to_pg_bytea(mv.email_lookup_hmac(EMAIL)),
                     "email_ciphertext": mv.to_pg_bytea(mv.encrypt_bytes(EMAIL.encode(), mv._aad("email", mv.email_lookup_hmac(EMAIL)))),
                     "credential_ciphertext": mv.to_pg_bytea(b"\x01" + b"0" * 40), "provider": "yahoo",
                     "credential_version": 1, "last_subscription_status": "active"}))
                return None
            return real_find(email, client=client)

        with patch.object(mv, "find_vault_record", side_effect=racing_find):
            row_id = mv.upsert_vault_record(EMAIL, "yahoo", yahoo_payload(), client=self.db)
        self.assertEqual(row_id, "otro")
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(real_find(EMAIL, client=self.db).credential()["access_token"], APP_PASSWORD)

    def test_hook_on_credentials_saved_never_raises(self):
        account = {"id": "a1", "provider": "yahoo", "email": EMAIL}
        mv.vault_on_credentials_saved(account=account, access_token=APP_PASSWORD, refresh_token=None,
                                      token_uri="imap://x", scopes=["imap"], metadata={"auth": "app_password"},
                                      client=self.db)
        self.assertEqual(len(self.rows()), 1)

        class Broken:
            def table(self, _n):
                raise RuntimeError("relation mailbox_account_vault does not exist " + APP_PASSWORD)

        with self.assertLogs(mv.logger, level="WARNING") as logs:
            mv.vault_on_credentials_saved(account=account, access_token=APP_PASSWORD, refresh_token=None,
                                          token_uri=None, scopes=None, metadata={"auth": "app_password"},
                                          client=Broken())
        self.assertNotIn(APP_PASSWORD, "\n".join(logs.output))
        self.assertNotIn(EMAIL, "\n".join(logs.output))

    def test_oauth_refresh_without_refresh_token_keeps_vault(self):
        account = {"id": "g1", "provider": "google", "email": "g@gmail.com"}
        mv.vault_on_credentials_saved(account=account, access_token="ya29.first", refresh_token="1//keep",
                                      token_uri=None, scopes=None, metadata={}, client=self.db)
        mv.vault_on_credentials_saved(account=account, access_token="ya29.second", refresh_token=None,
                                      token_uri=None, scopes=None, metadata={}, client=self.db)
        cred = mv.find_vault_record("g@gmail.com", client=self.db).credential()
        self.assertEqual(cred["refresh_token"], "1//keep")
        self.assertEqual(cred["kind"], "oauth")

    def test_provider_mapping(self):
        self.assertEqual(mv.vault_provider("gmail_imap"), "google")
        self.assertEqual(mv.vault_provider("icloud"), "other")
        self.assertEqual(mv.vault_provider("microsoft"), "microsoft")
        self.assertEqual(mv.vault_provider("rara"), "other")


class Reactivation(unittest.TestCase):
    def setUp(self):
        self.db = VaultFake()
        mv.upsert_vault_record(EMAIL, "yahoo", yahoo_payload(), "expired", client=self.db)
        self.restored = []

    def restorer(self, **kwargs):
        self.restored.append(kwargs)

    def test_success_restores_without_new_app_password(self):
        seen = []

        def verifier(provider, email, secret):
            seen.append((provider, email, secret))
            return email.upper()

        result = mv.reactivate_mailbox(EMAIL, user_id="u-new", workspace_id="w-new", client=self.db,
                                       verifier=verifier, restorer=self.restorer)
        self.assertEqual(result, {"status": "reactivated"})
        self.assertEqual(seen, [("yahoo", EMAIL, APP_PASSWORD)])
        self.assertEqual(self.restored[0]["user_id"], "u-new")
        self.assertEqual(self.restored[0]["workspace_id"], "w-new")
        self.assertEqual(self.restored[0]["credential"]["access_token"], APP_PASSWORD)
        row = self.db.tables[mv.VAULT_TABLE][0]
        self.assertIsNotNone(row["reactivated_at"])
        self.assertEqual(row["last_subscription_status"], "active")
        self.assertNotIn(APP_PASSWORD, json.dumps(result))

    def test_revoked_credential_returns_reconnection_required(self):
        def verifier(*_a):
            raise RuntimeError("Yahoo dijo AUTHENTICATIONFAILED para " + APP_PASSWORD)

        with self.assertLogs(mv.logger, level="INFO") as logs:
            result = mv.reactivate_mailbox(EMAIL, user_id="u", workspace_id="w", client=self.db,
                                           verifier=verifier, restorer=self.restorer)
        self.assertEqual(result, {"status": "reconnection_required"})
        self.assertEqual(self.restored, [])
        joined = "\n".join(logs.output)
        self.assertNotIn(APP_PASSWORD, joined)
        self.assertNotIn(EMAIL, joined)
        self.assertNotIn("AUTHENTICATIONFAILED", joined)
        self.assertIsNone(self.db.tables[mv.VAULT_TABLE][0].get("reactivated_at"))

    def test_verified_address_mismatch_is_rejected(self):
        result = mv.reactivate_mailbox(EMAIL, user_id="u", workspace_id="w", client=self.db,
                                       verifier=lambda *_a: "otra@yahoo.com", restorer=self.restorer)
        self.assertEqual(result["status"], "reconnection_required")
        self.assertEqual(self.restored, [])

    def test_oauth_credentials_need_normal_reconnect(self):
        mv.upsert_vault_record("g@gmail.com", "google",
                               mv.build_credential_payload(source_provider="google", access_token="ya29.tok",
                                                           refresh_token="1//r"), client=self.db)
        result = mv.reactivate_mailbox("g@gmail.com", user_id="u", workspace_id="w", client=self.db,
                                       verifier=lambda *_a: "g@gmail.com", restorer=self.restorer)
        self.assertEqual(result["status"], "reconnection_required")

    def test_no_history(self):
        result = mv.reactivate_mailbox("nadie@yahoo.com", user_id="u", workspace_id="w", client=self.db,
                                       verifier=lambda *_a: "x", restorer=self.restorer)
        self.assertEqual(result["status"], "no_history")


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


class MemoryCodeStore:
    def __init__(self):
        self.rows = []

    def count_since(self, column, value, since):
        return sum(1 for r in self.rows if r[column] == value and lec.parse_ts(r["created_at"]) >= since)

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
        pass


def make_context(email=EMAIL, mailbox=None):
    user = SimpleNamespace(id="u-new", email=email)
    return SimpleNamespace(user=user, workspace_id="w-new", google_account=mailbox)


class Endpoints(unittest.TestCase):
    def setUp(self):
        self.db = VaultFake()
        self.store = MemoryCodeStore()
        self.sent = []
        self.ctx = make_context()
        lec._ready_cache.clear()
        self.patches = [
            patch.object(mv, "_default_client", return_value=self.db),
            patch.object(lec, "default_store", return_value=self.store),
            patch.object(lec, "deliver_code", side_effect=lambda e, c, l: self.sent.append((e, c)) or True),
            patch.object(account_return, "require_request_context", side_effect=lambda: self.ctx),
            patch.object(account_return, "client_ip", return_value="203.0.113.9"),
            patch.object(account_return, "allow_request", return_value=True),
        ]
        for p in self.patches:
            p.start()
        self.request = SimpleNamespace(headers={}, client=SimpleNamespace(host="203.0.113.9"))

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        lec._ready_cache.clear()

    def seed(self):
        mv.upsert_vault_record(EMAIL, "yahoo", yahoo_payload(), "expired", client=self.db)

    def test_routes_are_protected_by_session(self):
        mw = AuthenticationContextMiddleware.__new__(AuthenticationContextMiddleware)
        for path in ("/account/return/status", "/account/return/check", "/account/return/verify", "/account/delete/confirm"):
            req = SimpleNamespace(method="POST", url=SimpleNamespace(path=path))
            self.assertTrue(AuthenticationContextMiddleware._requires_identity(req), path)

    def test_status_reports_history_only_for_session_email(self):
        self.assertFalse(account_return.return_status()["has_history"])
        self.seed()
        status = account_return.return_status()
        self.assertTrue(status["has_history"])
        self.assertTrue(status["offer_reactivation"])
        self.assertEqual(status["copy"]["title"], "Bienvenido de nuevo")
        self.ctx = make_context(mailbox={"id": "m1"})
        self.assertFalse(account_return.return_status()["offer_reactivation"])
        self.assertNotIn(APP_PASSWORD, json.dumps(status))

    def test_check_sends_code_only_with_history(self):
        result = account_return.return_check(self.request)
        self.assertEqual(result["status"], "sent")
        self.assertEqual(self.sent, [])  # sin historial: respuesta igual, sin correo
        self.seed()
        account_return.return_check(self.request)
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.sent[0][0], EMAIL)

    def test_verify_with_valid_code_reactivates(self):
        self.seed()
        account_return.return_check(self.request)
        code = self.sent[0][1]
        with patch.object(mv, "_default_verifier", side_effect=lambda p, e, s: e), \
             patch.object(mv, "_default_restorer") as restorer:
            result = account_return.return_verify(ReturnVerifyRequest(code=code), self.request)
        self.assertEqual(result["status"], "reactivated")
        self.assertEqual(result["message"], "Tu conexión fue reactivada. No necesitas crear una nueva contraseña de aplicación.")
        self.assertTrue(restorer.called)
        self.assertNotIn(APP_PASSWORD, json.dumps(result))

    def test_verify_revoked_returns_reconnection_required(self):
        self.seed()
        account_return.return_check(self.request)
        code = self.sent[0][1]
        with patch.object(mv, "_default_verifier", side_effect=RuntimeError("revoked " + APP_PASSWORD)):
            result = account_return.return_verify(ReturnVerifyRequest(code=code), self.request)
        self.assertEqual(result["status"], "reconnection_required")
        self.assertIn("La conexión guardada ya no es válida", result["message"])
        self.assertNotIn(APP_PASSWORD, json.dumps(result))

    def test_invalid_code_blocks_reactivation(self):
        self.seed()
        account_return.return_check(self.request)
        good = self.sent[0][1]
        bad = "000000" if good != "000000" else "111111"
        with patch.object(mv, "reactivate_mailbox") as reactivate:
            with self.assertRaises(HTTPException) as err:
                account_return.return_verify(ReturnVerifyRequest(code=bad), self.request)
        self.assertEqual(err.exception.status_code, 400)
        self.assertFalse(reactivate.called)
        self.assertNotIn(APP_PASSWORD, json.dumps(err.exception.detail))

    def test_expired_code_blocks_reactivation(self):
        self.seed()
        account_return.return_check(self.request)
        code = self.sent[0][1]
        for row in self.store.rows:
            row["expires_at"] = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
        with patch.object(mv, "reactivate_mailbox") as reactivate:
            with self.assertRaises(HTTPException) as err:
                account_return.return_verify(ReturnVerifyRequest(code=code), self.request)
        self.assertEqual(err.exception.detail["code"], "expired")
        self.assertFalse(reactivate.called)

    def test_code_for_another_email_does_not_work(self):
        self.seed()
        account_return.return_check(self.request)
        code = self.sent[0][1]
        self.ctx = make_context(email="intruso@yahoo.com")
        with self.assertRaises(HTTPException):
            account_return.return_verify(ReturnVerifyRequest(code=code), self.request)

    def test_delete_requires_confirmation_then_purges_idempotently(self):
        self.seed()
        with self.assertRaises(HTTPException) as err:
            account_return.delete_confirm(DeleteConfirmRequest(confirmation="si"))
        self.assertEqual(err.exception.detail["code"], "confirmation_required")
        self.assertEqual(len(self.db.tables[mv.VAULT_TABLE]), 1)
        first = account_return.delete_confirm(DeleteConfirmRequest(confirmation="ELIMINAR"))
        self.assertEqual(first["vault"], "purged")
        self.assertFalse(first["account_deleted"])
        self.assertEqual(self.db.tables[mv.VAULT_TABLE], [])
        second = account_return.delete_confirm(DeleteConfirmRequest(confirmation="eliminar"))
        self.assertEqual(second["vault"], "already_absent")
        audit = self.db.tables[mv.AUDIT_TABLE]
        self.assertEqual(len(audit), 1)
        self.assertNotIn(EMAIL, json.dumps(audit))

    def test_self_delete_flag_never_deletes_protected(self):
        self.seed()
        with patch.dict(os.environ, {"ACCOUNT_SELF_DELETE_ENABLED": "true", "PROTECTED_EMAILS": EMAIL}), \
             patch("app.services.account_lifecycle.protected_emails", return_value={EMAIL}), \
             patch("app.api.admin_ops.purge_user_everything") as purge:
            result = account_return.delete_confirm(DeleteConfirmRequest(confirmation="ELIMINAR"))
        self.assertFalse(purge.called)
        self.assertFalse(result["account_deleted"])


class LifecycleHooks(unittest.TestCase):
    def test_admin_and_cleanup_mark_status_but_never_purge(self):
        db = VaultFake()
        mv.upsert_vault_record(EMAIL, "yahoo", yahoo_payload(), client=db)
        mv.mark_status_best_effort(EMAIL, "cancelled", client=db)
        self.assertEqual(db.tables[mv.VAULT_TABLE][0]["last_subscription_status"], "cancelled")
        mv.mark_status_best_effort(EMAIL, "expired", client=db)
        self.assertEqual(len(db.tables[mv.VAULT_TABLE]), 1)
        mv.mark_status_best_effort(None, "expired", client=db)  # sin correo: no hace nada

    def test_save_credentials_vaults_mailbox(self):
        from app.services.oauth_storage import OAuthStorage

        db = VaultFake({"communication_accounts": [{"id": "acc1", "provider": "yahoo", "email": EMAIL,
                                                    "provider_account_id": EMAIL, "status": "active",
                                                    "workspace_id": "w1"}]})
        storage = OAuthStorage(client=db)
        storage.save_credentials("acc1", access_token=APP_PASSWORD, token_uri="imap://imap.mail.yahoo.com:993",
                                 scopes=["imap"], metadata={"auth": "app_password", "protocol": "imap"})
        record = mv.find_vault_record(EMAIL, client=db)
        self.assertIsNotNone(record)
        self.assertEqual(record.credential()["kind"], "app_password")
        self.assertEqual(record.credential()["source_provider"], "yahoo")


class MigrationSql(unittest.TestCase):
    def test_migration_has_strict_rls_and_no_pii_audit(self):
        sql = MIGRATION.read_text()
        low = re.sub(r"\s+", " ", sql.lower())
        for table in ("mailbox_account_vault", "account_deletion_audit"):
            self.assertIn(f"alter table public.{table} enable row level security", low)
            self.assertIn(f"alter table public.{table} force row level security", low)
            self.assertIn(f"revoke all on public.{table} from anon, authenticated", low)
        self.assertIn("grant select, insert, update, delete on public.mailbox_account_vault to service_role", low)
        self.assertIn("grant insert on public.account_deletion_audit to service_role", low)
        self.assertIn("create policy vault_no_client_access on public.mailbox_account_vault", low)
        self.assertIn("unique (email_lookup_hmac)", low)
        self.assertIn("check (provider in ('yahoo','google','microsoft','other'))", low)
        self.assertIn("check (action = 'vault_purged')", low)
        audit = low.split("create table if not exists public.account_deletion_audit", 1)[1].split(");", 1)[0]
        for forbidden in ("email", "user_id", "credential", "profile"):
            self.assertNotIn(forbidden, audit)
        self.assertNotIn("user_id", low.split("create table if not exists public.mailbox_account_vault", 1)[1].split(");", 1)[0])
        self.assertNotIn("drop table", low)

    def test_rollback_only_drops_new_objects(self):
        sql = ROLLBACK.read_text().lower()
        drops = re.findall(r"drop (table|function) if exists ([\w.]+)", sql)
        self.assertEqual({name for _k, name in drops},
                         {"public.mailbox_account_vault", "public.account_deletion_audit",
                          "public.mailbox_account_vault_touch()".rstrip("()")})


if __name__ == "__main__":
    unittest.main()
