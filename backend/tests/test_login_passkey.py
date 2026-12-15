"""Entrar con huella o cara (passkey / WebAuthn) y los interruptores del login.

Usa un autenticador de software (llave P-256 real) para firmar el registro y la
entrada, así que la verificación criptográfica es la de producción (py_webauthn).
"""

import base64
import hashlib
import json
import os
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_SECRET_KEY", "test-secret-key-not-real")
os.environ.setdefault("OAUTH_ENCRYPTION_KEY", "test-oauth-encryption-key-32chars!!")

import cbor2
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import HTTPException
from fastapi.testclient import TestClient
from fastapi import FastAPI

from app.api import login_passkey as api
from app.middleware.authentication_context import AuthenticationContextMiddleware
from app.services import login_passkey as lp

T0 = datetime(2026, 12, 15, 22, 0, tzinfo=timezone.utc)
USER = "8a3c1a52-1b0e-4d7e-9a43-0f6f1c2b9d11"
OTHER = "1f0e2d3c-4b5a-4968-8776-655443322110"
ORIGIN = "https://app.donexto.com"
RP = "app.donexto.com"


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class MemoryStore:
    def __init__(self) -> None:
        self.challenges: dict[str, dict] = {}
        self.credentials: list[dict] = []

    def insert_challenge(self, row):
        self.challenges[row["id"]] = dict(row, used_at=None)

    def get_challenge(self, row_id):
        row = self.challenges.get(row_id)
        return dict(row) if row else None

    def consume_challenge(self, row_id, used_at):
        row = self.challenges.get(row_id)
        if not row or row.get("used_at"):
            return False
        row["used_at"] = used_at.isoformat()
        return True

    def purge_challenges(self, before):
        for key in [k for k, v in self.challenges.items() if lp.parse_ts(v["created_at"]) < before]:
            del self.challenges[key]

    def list_credentials(self, user_id):
        return [dict(r) for r in self.credentials if r["user_id"] == user_id and not r.get("revoked_at")]

    def get_credential(self, credential_id):
        for row in self.credentials:
            if row["credential_id"] == credential_id and not row.get("revoked_at"):
                return dict(row)
        return None

    def insert_credential(self, row):
        self.credentials.append(dict(row))

    def update_credential(self, row_id, values):
        for row in self.credentials:
            if row["id"] == row_id:
                row.update(values)


class SoftAuthenticator:
    """Autenticador de plataforma simulado (como la huella del teléfono)."""

    def __init__(self, user_id: str, rp_id: str = RP, origin: str = ORIGIN) -> None:
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.credential_id = os.urandom(32)
        self.user_id = user_id
        self.rp_id = rp_id
        self.origin = origin
        self.count = 0

    def _client_data(self, kind: str, challenge: str) -> bytes:
        return json.dumps(
            {"type": kind, "challenge": challenge, "origin": self.origin, "crossOrigin": False}
        ).encode()

    def create(self, options: dict) -> dict:
        numbers = self.key.public_key().public_numbers()
        cose = cbor2.dumps(
            {1: 2, 3: -7, -1: 1, -2: numbers.x.to_bytes(32, "big"), -3: numbers.y.to_bytes(32, "big")}
        )
        auth_data = (
            hashlib.sha256(self.rp_id.encode()).digest()
            + bytes([0x45])
            + (0).to_bytes(4, "big")
            + bytes(16)
            + len(self.credential_id).to_bytes(2, "big")
            + self.credential_id
            + cose
        )
        attestation = cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": auth_data})
        return {
            "id": b64(self.credential_id),
            "rawId": b64(self.credential_id),
            "type": "public-key",
            "response": {
                "clientDataJSON": b64(self._client_data("webauthn.create", options["challenge"])),
                "attestationObject": b64(attestation),
                "transports": ["internal", "hybrid"],
            },
        }

    def get(self, options: dict, *, user_handle: str | None = None) -> dict:
        self.count += 1
        auth_data = hashlib.sha256(self.rp_id.encode()).digest() + bytes([0x05]) + self.count.to_bytes(4, "big")
        client_data = self._client_data("webauthn.get", options["challenge"])
        signature = self.key.sign(auth_data + hashlib.sha256(client_data).digest(), ec.ECDSA(hashes.SHA256()))
        return {
            "id": b64(self.credential_id),
            "rawId": b64(self.credential_id),
            "type": "public-key",
            "response": {
                "clientDataJSON": b64(client_data),
                "authenticatorData": b64(auth_data),
                "signature": b64(signature),
                "userHandle": user_handle if user_handle is not None else b64(uuid.UUID(self.user_id).bytes),
            },
        }


class Base(unittest.TestCase):
    def setUp(self) -> None:
        lp._ready_cache.clear()
        self.store = MemoryStore()
        self.env = patch.dict(os.environ, {}, clear=False)
        self.env.start()
        for name in ("LOGIN_PASSKEY_ENABLED", "LOGIN_PERSISTENT_INSTALLED_ENABLED", "LOGIN_PASSKEY_RP_ID", "LOGIN_PASSKEY_ORIGINS"):
            os.environ.pop(name, None)

    def tearDown(self) -> None:
        self.env.stop()
        lp._ready_cache.clear()

    def enroll(self, auth: SoftAuthenticator, user: str = USER, now: datetime = T0) -> dict:
        start = lp.registration_options(user, "hector@example.com", store=self.store, now=now)
        credential = auth.create(start["options"])
        return lp.register(user, start["challenge_id"], credential, store=self.store, now=now)


class RegistrationAndLoginTests(Base):
    def test_register_then_login_with_real_signature(self) -> None:
        auth = SoftAuthenticator(USER)
        self.assertEqual(self.enroll(auth), {"status": "ok", "has_passkey": True})
        self.assertEqual(len(self.store.credentials), 1)
        saved = self.store.credentials[0]
        self.assertEqual(saved["credential_id"], b64(auth.credential_id))
        self.assertEqual(saved["user_id"], USER)
        self.assertNotIn("hector@example.com", json.dumps(saved))
        self.assertEqual(lp.status_for(USER, store=self.store), {"enabled": True, "has_passkey": True, "count": 1})

        start = lp.login_options(store=self.store, now=T0)
        self.assertFalse(start["options"].get("allowCredentials"))
        self.assertEqual(start["options"]["rpId"], RP)
        self.assertEqual(start["options"]["userVerification"], "required")
        account = lp.authenticate(start["challenge_id"], auth.get(start["options"]), store=self.store, now=T0)
        self.assertEqual(account.user_id, USER)
        self.assertEqual(self.store.credentials[0]["sign_count"], 1)
        self.assertIsNotNone(self.store.credentials[0]["last_used_at"])

    def test_registration_requires_resident_key_and_user_verification(self) -> None:
        start = lp.registration_options(USER, "hector@example.com", store=self.store, now=T0)
        selection = start["options"]["authenticatorSelection"]
        self.assertEqual(selection["residentKey"], "required")
        self.assertEqual(selection["userVerification"], "required")
        self.assertEqual(start["options"]["rp"]["id"], RP)
        self.assertEqual(unb64(start["options"]["user"]["id"]), uuid.UUID(USER).bytes)

    def test_challenge_is_single_use(self) -> None:
        auth = SoftAuthenticator(USER)
        self.enroll(auth)
        start = lp.login_options(store=self.store, now=T0)
        assertion = auth.get(start["options"])
        lp.authenticate(start["challenge_id"], assertion, store=self.store, now=T0)
        with self.assertRaises(lp.PasskeyError) as ctx:
            lp.authenticate(start["challenge_id"], assertion, store=self.store, now=T0)
        self.assertEqual(ctx.exception.code, "bad_challenge")

    def test_expired_challenge_is_rejected(self) -> None:
        auth = SoftAuthenticator(USER)
        self.enroll(auth)
        start = lp.login_options(store=self.store, now=T0)
        with self.assertRaises(lp.PasskeyError) as ctx:
            lp.authenticate(
                start["challenge_id"], auth.get(start["options"]), store=self.store, now=T0 + timedelta(minutes=6)
            )
        self.assertEqual(ctx.exception.code, "expired")

    def test_wrong_origin_is_rejected(self) -> None:
        auth = SoftAuthenticator(USER)
        self.enroll(auth)
        start = lp.login_options(store=self.store, now=T0)
        auth.origin = "https://evil.example"
        with self.assertRaises(lp.PasskeyError) as ctx:
            lp.authenticate(start["challenge_id"], auth.get(start["options"]), store=self.store, now=T0)
        self.assertEqual(ctx.exception.code, "bad_credential")

    def test_registration_with_wrong_origin_is_rejected(self) -> None:
        auth = SoftAuthenticator(USER, origin="https://evil.example")
        with self.assertRaises(lp.PasskeyError):
            self.enroll(auth)
        self.assertEqual(self.store.credentials, [])

    def test_signature_from_another_key_is_rejected(self) -> None:
        auth = SoftAuthenticator(USER)
        self.enroll(auth)
        impostor = SoftAuthenticator(USER)
        impostor.credential_id = auth.credential_id
        start = lp.login_options(store=self.store, now=T0)
        with self.assertRaises(lp.PasskeyError) as ctx:
            lp.authenticate(start["challenge_id"], impostor.get(start["options"]), store=self.store, now=T0)
        self.assertEqual(ctx.exception.code, "bad_credential")

    def test_user_handle_must_match_credential_owner(self) -> None:
        auth = SoftAuthenticator(USER)
        self.enroll(auth)
        start = lp.login_options(store=self.store, now=T0)
        assertion = auth.get(start["options"], user_handle=b64(uuid.UUID(OTHER).bytes))
        with self.assertRaises(lp.PasskeyError):
            lp.authenticate(start["challenge_id"], assertion, store=self.store, now=T0)

    def test_unknown_passkey(self) -> None:
        auth = SoftAuthenticator(USER)
        start = lp.login_options(store=self.store, now=T0)
        with self.assertRaises(lp.PasskeyError) as ctx:
            lp.authenticate(start["challenge_id"], auth.get(start["options"]), store=self.store, now=T0)
        self.assertEqual(ctx.exception.code, "unknown_passkey")

    def test_register_challenge_cannot_be_used_to_login(self) -> None:
        auth = SoftAuthenticator(USER)
        self.enroll(auth)
        start = lp.registration_options(USER, "hector@example.com", store=self.store, now=T0)
        with self.assertRaises(lp.PasskeyError):
            lp.authenticate(start["challenge_id"], auth.get(start["options"]), store=self.store, now=T0)

    def test_register_challenge_belongs_to_its_user(self) -> None:
        auth = SoftAuthenticator(OTHER)
        start = lp.registration_options(USER, "hector@example.com", store=self.store, now=T0)
        with self.assertRaises(lp.PasskeyError):
            lp.register(OTHER, start["challenge_id"], auth.create(start["options"]), store=self.store, now=T0)

    def test_revoked_passkey_cannot_login(self) -> None:
        auth = SoftAuthenticator(USER)
        self.enroll(auth)
        self.store.credentials[0]["revoked_at"] = T0.isoformat()
        start = lp.login_options(store=self.store, now=T0)
        with self.assertRaises(lp.PasskeyError):
            lp.authenticate(start["challenge_id"], auth.get(start["options"]), store=self.store, now=T0)

    def test_same_passkey_is_not_registered_twice_and_is_excluded(self) -> None:
        auth = SoftAuthenticator(USER)
        self.enroll(auth)
        start = lp.registration_options(USER, "hector@example.com", store=self.store, now=T0)
        excluded = [item["id"] for item in start["options"].get("excludeCredentials", [])]
        self.assertEqual(excluded, [b64(auth.credential_id)])
        with self.assertRaises(lp.PasskeyError) as ctx:
            lp.register(USER, start["challenge_id"], auth.create(start["options"]), store=self.store, now=T0)
        self.assertEqual(ctx.exception.code, "already_registered")

    def test_only_challenge_hashes_are_stored(self) -> None:
        start = lp.login_options(store=self.store, now=T0)
        row = self.store.challenges[start["challenge_id"]]
        self.assertEqual(row["challenge_hash"], hashlib.sha256(unb64(start["options"]["challenge"])).hexdigest())
        self.assertNotIn(start["options"]["challenge"], json.dumps(row))


class FlagTests(Base):
    def test_features_default_on_when_table_exists(self) -> None:
        self.assertEqual(lp.features(self.store), {"persistent_installed": True, "passkey": True})

    def test_passkey_kill_switch(self) -> None:
        os.environ["LOGIN_PASSKEY_ENABLED"] = "false"
        self.assertEqual(lp.features(self.store)["passkey"], False)
        with self.assertRaises(lp.PasskeyUnavailable):
            lp.login_options(store=self.store, now=T0)
        with self.assertRaises(lp.PasskeyUnavailable):
            lp.registration_options(USER, "hector@example.com", store=self.store, now=T0)
        self.assertEqual(lp.status_for(USER, store=self.store)["enabled"], False)

    def test_persistent_kill_switch(self) -> None:
        os.environ["LOGIN_PERSISTENT_INSTALLED_ENABLED"] = "off"
        self.assertEqual(lp.features(self.store)["persistent_installed"], False)

    def test_missing_table_turns_passkey_off(self) -> None:
        broken = MagicMock()
        broken.get_credential.side_effect = RuntimeError("relation does not exist")
        self.assertEqual(lp.features(broken)["passkey"], False)
        with self.assertRaises(lp.PasskeyUnavailable):
            lp.login_options(store=broken, now=T0)

    def test_origins_from_env(self) -> None:
        os.environ["LOGIN_PASSKEY_ORIGINS"] = "https://app.donexto.com, https://staging.donexto.com/"
        self.assertEqual(lp.expected_origins(), ["https://app.donexto.com", "https://staging.donexto.com"])


class ApiTests(Base):
    def setUp(self) -> None:
        super().setUp()
        self.store_patch = patch.object(lp, "default_store", return_value=self.store)
        self.store_patch.start()
        self.limit_patch = patch.object(api, "allow_request", return_value=True)
        self.limit_patch.start()
        app = FastAPI()
        app.include_router(api.public_router)
        self.client = TestClient(app)

    def tearDown(self) -> None:
        self.store_patch.stop()
        self.limit_patch.stop()
        super().tearDown()

    def test_features_endpoint(self) -> None:
        response = self.client.get("/auth/login/features")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok", "persistent_installed": True, "passkey": True})

    def test_passkey_login_opens_same_session_as_email_code(self) -> None:
        auth = SoftAuthenticator(USER)
        self.enroll(auth, now=datetime.now(timezone.utc))
        start = self.client.post("/auth/login/passkey/options").json()
        assertion = auth.get(start["options"])
        tokens = {"access_token": "acc", "refresh_token": "ref", "expires_in": "3600"}
        with patch("app.database.supabase.get_supabase_client", return_value=MagicMock()), patch.object(
            lp, "email_for_user", return_value="hector@example.com"
        ), patch("app.services.yahoo_session._mint_session_from_link", return_value=tokens) as mint:
            response = self.client.post(
                "/auth/login/passkey/verify",
                json={"challenge_id": start["challenge_id"], "credential": assertion},
            )
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["access_token"], "acc")
        self.assertEqual(body["refresh_token"], "ref")
        self.assertEqual(body["expires_in"], 3600)
        self.assertEqual(mint.call_args.args[1], "hector@example.com")

    def test_bad_passkey_is_400_and_does_not_mint(self) -> None:
        auth = SoftAuthenticator(USER)
        start = self.client.post("/auth/login/passkey/options").json()
        with patch("app.services.yahoo_session._mint_session_from_link") as mint:
            response = self.client.post(
                "/auth/login/passkey/verify",
                json={"challenge_id": start["challenge_id"], "credential": auth.get(start["options"])},
            )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"]["code"], "unknown_passkey")
        mint.assert_not_called()

    def test_kill_switch_returns_503(self) -> None:
        os.environ["LOGIN_PASSKEY_ENABLED"] = "0"
        self.assertEqual(self.client.post("/auth/login/passkey/options").status_code, 503)
        self.assertEqual(self.client.get("/auth/login/features").json()["passkey"], False)


class RouteProtectionTests(unittest.TestCase):
    def _path(self, path: str):
        request = MagicMock()
        request.method = "POST"
        request.url.path = path
        return AuthenticationContextMiddleware._requires_identity(request)

    def test_login_routes_are_public_and_registration_needs_session(self) -> None:
        self.assertFalse(self._path("/auth/login/features"))
        self.assertFalse(self._path("/auth/login/passkey/options"))
        self.assertFalse(self._path("/auth/login/passkey/verify"))
        self.assertTrue(self._path("/identity/passkey/status"))
        self.assertTrue(self._path("/identity/passkey/register/options"))
        self.assertTrue(self._path("/identity/passkey/register/verify"))

    def test_routes_are_declared_and_mounted_in_main(self) -> None:
        paths = {route.path for route in api.public_router.routes + api.identity_router.routes}
        self.assertEqual(
            paths,
            {
                "/auth/login/features",
                "/auth/login/passkey/options",
                "/auth/login/passkey/verify",
                "/identity/passkey/status",
                "/identity/passkey/register/options",
                "/identity/passkey/register/verify",
            },
        )
        source = open(os.path.join(os.path.dirname(__file__), "..", "main.py"), encoding="utf-8").read()
        self.assertIn("app.include_router(login_passkey_public_router)", source)
        self.assertIn("app.include_router(login_passkey_identity_router)", source)

if __name__ == "__main__":
    unittest.main()
