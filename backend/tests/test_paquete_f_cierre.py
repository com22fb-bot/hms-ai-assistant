"""Pruebas unitarias e integración del Paquete F (9.15, comercial CA/EU + cortesías + Stripe Test, DELETE /account, modo demo tiendas)."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.account_delete import router as account_delete_router
from app.api.admin_ops import router as admin_ops_router
from app.api.billing import router as billing_router
from app.api.inbound_forward import router as inbound_forward_router
from app.api.system import router as system_router
from app.services.account_lifecycle import ANNUAL_HISTORY_DAYS, history_days_for_plan
from app.services.classification_catalog.commerce import COMMERCE
from app.services.complimentary_licenses import (
    COMPLIMENTARY_PLAN_CODE,
    is_complimentary_active,
)
from app.services.inbound_forwarding import (
    build_forwarding_address,
    extract_token_from_address,
    strip_forward_prefix,
)
from app.services.region_normalization import (
    classify_sender_region,
    extract_normalized_money,
    normalize_country_code,
    parse_localized_date,
    should_allow_cross_border_mail,
)
from app.services.store_demo import is_store_demo_user


class _FakeTable:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows
        self._op = 'select'
        self._filters: list[tuple[str, Any]] = []
        self._payload: Any = None

    def select(self, *_args: Any, **_kwargs: Any) -> '_FakeTable':
        self._op = 'select'
        return self

    def insert(self, payload: dict[str, Any]) -> '_FakeTable':
        self._op = 'insert'
        self._payload = payload
        return self

    def upsert(self, payload: dict[str, Any], **_kwargs: Any) -> '_FakeTable':
        self._op = 'upsert'
        self._payload = payload
        return self

    def update(self, payload: dict[str, Any]) -> '_FakeTable':
        self._op = 'update'
        self._payload = payload
        return self

    def delete(self) -> '_FakeTable':
        self._op = 'delete'
        return self

    def eq(self, col: str, val: Any) -> '_FakeTable':
        self._filters.append((col, val))
        return self

    def limit(self, _n: int) -> '_FakeTable':
        return self

    def _matches(self, row: dict[str, Any]) -> bool:
        return all(str(row.get(c)) == str(v) for c, v in self._filters)

    def execute(self) -> SimpleNamespace:
        if self._op == 'select':
            return SimpleNamespace(data=[dict(r) for r in self._rows if self._matches(r)])
        if self._op == 'insert':
            row = dict(self._payload)
            row.setdefault('id', f'row-{len(self._rows) + 1}')
            self._rows.append(row)
            return SimpleNamespace(data=[dict(row)])
        if self._op == 'upsert':
            row = dict(self._payload)
            uid = row.get('user_id')
            for idx, existing in enumerate(self._rows):
                if uid and existing.get('user_id') == uid:
                    self._rows[idx] = {**existing, **row}
                    return SimpleNamespace(data=[dict(self._rows[idx])])
            self._rows.append(row)
            return SimpleNamespace(data=[dict(row)])
        if self._op == 'update':
            updated = []
            for r in self._rows:
                if self._matches(r):
                    r.update(self._payload)
                    updated.append(dict(r))
            return SimpleNamespace(data=updated)
        if self._op == 'delete':
            kept, removed = [], []
            for r in self._rows:
                if self._matches(r):
                    removed.append(r)
                else:
                    kept.append(r)
            self._rows[:] = kept
            return SimpleNamespace(data=removed)
        return SimpleNamespace(data=[])


class _FakeSupabase:
    def __init__(self) -> None:
        self.tables: dict[str, list[dict[str, Any]]] = {
            'inbound_forwarding_addresses': [],
            'communication_accounts': [],
            'communication_threads': [],
            'communication_messages': [],
            'account_plans': [],
        }

    def table(self, name: str) -> _FakeTable:
        self.tables.setdefault(name, [])
        return _FakeTable(self.tables[name])


def _fake_ctx(user_id: str = 'user-1', email: str = 'demo@example.com', workspace_id: str = 'ws-1') -> Any:
    return SimpleNamespace(
        user=SimpleNamespace(id=user_id, email=email, full_name='Demo User'),
        workspace_id=workspace_id,
        workspace_name='Demo WS',
        membership_role='owner',
    )


# =====================================================================
# BLOQUE 1 — 9.15 Reenvío inbound sin contraseñas de app
# =====================================================================


def test_915_deterministic_address_and_prefix_stripping(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv('INBOUND_FORWARD_TOKEN_SECRET', 'unit-test-inbound-secret-32chars!!')
    monkeypatch.setenv('INBOUND_FORWARD_DOMAIN', 'inbound.donexto.com')
    tok1, addr1 = build_forwarding_address(user_id='u-123', workspace_id='ws-456')
    tok2, addr2 = build_forwarding_address(user_id='u-123', workspace_id='ws-456')
    assert tok1 == tok2 and len(tok1) == 16
    assert addr1 == addr2 and addr1.startswith('in+') and addr1.endswith('@inbound.donexto.com')
    assert extract_token_from_address(f'Donexto <{addr1}>') == tok1
    assert extract_token_from_address('random@other.com') is None
    assert strip_forward_prefix('Fwd: RV: Cargo de tarjeta') == 'Cargo de tarjeta'


def test_915_inbound_endpoints_gated_signed_and_idempotent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv('INBOUND_FORWARD_TOKEN_SECRET', 'unit-test-inbound-secret-32chars!!')
    monkeypatch.setenv('INBOUND_FORWARD_WEBHOOK_SECRET', 'whsec_test_inbound_123')
    monkeypatch.delenv('INBOUND_FORWARD_ENABLED', raising=False)

    fake_db = _FakeSupabase()
    app = FastAPI()
    app.include_router(inbound_forward_router)

    monkeypatch.setattr('app.api.inbound_forward.require_request_context', lambda: _fake_ctx())
    monkeypatch.setattr('app.api.inbound_forward.get_supabase_client', lambda: fake_db)
    monkeypatch.setattr('app.api.inbound_forward.require_data_mutations_enabled', lambda _op: None)

    client = TestClient(app)

    # GET devuelve dirección determinista, solo correos nuevos y sin contraseñas
    cfg = client.get('/mail/inbound-forwarding')
    assert cfg.status_code == 200
    data = cfg.json()
    assert data['enabled'] is False
    assert data['only_new_mail'] is True
    assert data['requires_app_password'] is False
    address = data['address']
    assert address.startswith('in+') and '@inbound.donexto.com' in address
    assert len(data['instructions']) >= 4

    # POST bloqueado (503) cuando INBOUND_FORWARD_ENABLED=false
    body = {
        'to': address,
        'from_email': 'alerts@bank.example.com',
        'subject': 'Fwd: Tu estado de cuenta',
        'body_text': 'Total a pagar $120.00 USD',
        'message_id': 'ext-msg-001',
    }
    raw = json.dumps(body).encode('utf-8')
    r_off = client.post('/mail/inbound-forwarding/receive', content=raw)
    assert r_off.status_code == 503

    # Activar bandera y probar rechazo sin firma (401)
    monkeypatch.setenv('INBOUND_FORWARD_ENABLED', 'true')
    r_noauth = client.post('/mail/inbound-forwarding/receive', content=raw)
    assert r_noauth.status_code == 401

    # Firma HMAC-SHA256 válida ingesta y segunda llamada es idempotente (duplicate)
    sig = hmac.new(b'whsec_test_inbound_123', raw, hashlib.sha256).hexdigest()
    r_ok = client.post(
        '/mail/inbound-forwarding/receive',
        content=raw,
        headers={'X-Donexto-Inbound-Signature': f'sha256={sig}'},
    )
    assert r_ok.status_code == 200
    assert r_ok.json()['status'] == 'ingested'
    assert r_ok.json()['subject'] == 'Tu estado de cuenta'

    r_dup = client.post(
        '/mail/inbound-forwarding/receive',
        content=raw,
        headers={'X-Donexto-Inbound-Secret': 'whsec_test_inbound_123'},
    )
    assert r_dup.status_code == 200
    assert r_dup.json()['status'] == 'duplicate'


# =====================================================================
# BLOQUE 2 — Arranque comercial (dir CA/EU, lic cortesías, P4 Stripe Test)
# =====================================================================


def test_commercial_canada_and_european_cross_border_normalization() -> None:
    assert normalize_country_code('Canada') == 'CA'
    assert normalize_country_code('UK') == 'GB'

    # Dominios canadienses y europeos jamás se excluyen para usuarios en EE. UU./CA
    ca_info = classify_sender_region('orders@amazon.ca')
    assert ca_info.is_canadian is True and ca_info.country == 'CA'
    eu_info = classify_sender_region('facturas@amazon.es')
    assert eu_info.is_european is True and eu_info.country == 'ES'
    assert should_allow_cross_border_mail(user_country='US', sender_domain='service@royalmail.co.uk') is True
    assert should_allow_cross_border_mail(user_country='CA', sender_domain='info@dhl.de') is True
    assert 'amazon.ca' in COMMERCE and 'canadapost.ca' in COMMERCE and 'royalmail.com' in COMMERCE

    # Monedas CAD, EUR, GBP, USD con formatos norteamericanos y europeos
    m_eu = extract_normalized_money('Total facture: 1.234,56 € y £49.90')
    assert {(m.currency, m.amount) for m in m_eu} >= {('EUR', 1234.56), ('GBP', 49.9)}
    m_ca = extract_normalized_money('Order total CA$ 89.50 and $19.99', default_country='CA')
    assert ('CAD', 89.5) in {(m.currency, m.amount) for m in m_ca}
    assert ('CAD', 19.99) in {(m.currency, m.amount) for m in m_ca}

    # Fechas ISO, europeas (DD.MM.YYYY), francés/español y US
    assert parse_localized_date('Due 2026-12-23') == date(2026, 12, 23)
    assert parse_localized_date('Rechnung vom 23.12.2026') == date(2026, 12, 23)
    assert parse_localized_date('Le 23 déc. 2026') == date(2026, 12, 23)
    assert parse_localized_date('Due 12/23/2026', prefer_dmy=False) == date(2026, 12, 23)
    assert parse_localized_date('Date 23/12/2026', prefer_dmy=True) == date(2026, 12, 23)


def test_commercial_complimentary_licenses_grant_list_and_revoke(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv('ADMIN_EMAILS', 'admin@example.com')
    fake_db = _FakeSupabase()
    app = FastAPI()
    app.include_router(admin_ops_router)
    monkeypatch.setattr('app.api.admin_ops.require_request_context', lambda: _fake_ctx(user_id='adm-1', email='admin@example.com'))
    monkeypatch.setattr('app.api.admin_ops.get_supabase_client', lambda: fake_db)

    client = TestClient(app)
    future_iso = (datetime.now(timezone.utc) + timedelta(days=90)).isoformat()
    r_grant = client.post(
        '/admin/users/fam-001/complimentary',
        json={'note': 'Familiar directo', 'expires_at': future_iso},
    )
    assert r_grant.status_code == 200
    assert r_grant.json()['plan_code'] == COMPLIMENTARY_PLAN_CODE
    assert r_grant.json()['billing_exempt'] is True
    assert history_days_for_plan('complimentary') == ANNUAL_HISTORY_DAYS

    r_list = client.get('/admin/licenses/complimentary')
    assert r_list.status_code == 200
    assert r_list.json()['total'] == 1
    assert r_list.json()['licenses'][0]['active'] is True

    # Expiración verificada
    past_iso = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    assert is_complimentary_active({'plan_code': 'complimentary', 'status': 'active', 'complimentary_expires_at': past_iso}) is False

    r_rev = client.delete('/admin/users/fam-001/complimentary')
    assert r_rev.status_code == 200
    assert r_rev.json()['status'] == 'revoked'
    assert r_rev.json()['plan_code'] == 'trial'


def test_commercial_stripe_test_checkout_and_webhook_1999(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv('STRIPE_SECRET_KEY', 'sk_test_mock_only_never_real')
    monkeypatch.setenv('STRIPE_PRICE_NORMAL_MONTHLY', 'price_test_1999')
    monkeypatch.setenv('STRIPE_WEBHOOK_SECRET', 'whsec_test_1999')

    fake_db = _FakeSupabase()
    app = FastAPI()
    app.include_router(billing_router)
    monkeypatch.setattr('app.api.billing.require_request_context', lambda: _fake_ctx(user_id='u-bill-1', email='buyer@example.com'))
    monkeypatch.setattr('app.api.billing.get_supabase_client', lambda: fake_db)

    class _FakeResp:
        status_code = 200
        content = b'{"id": "cs_test_123", "url": "https://checkout.stripe.com/c/pay/cs_test_123"}'
        def json(self) -> dict[str, Any]:
            return {'id': 'cs_test_123', 'url': 'https://checkout.stripe.com/c/pay/cs_test_123'}

    monkeypatch.setattr('app.services.stripe_checkout.httpx.post', lambda *_a, **_kw: _FakeResp())

    client = TestClient(app)
    plan = client.get('/billing/plan')
    assert plan.status_code == 200
    assert plan.json()['amount_label'] == '$19.99'
    assert plan.json()['test_mode'] is True
    assert plan.json()['checkout_ready'] is True

    chk = client.post('/billing/checkout')
    assert chk.status_code == 200
    assert chk.json()['session_id'] == 'cs_test_123'

    # Webhook firmado válido (Test Mode) activa account_plans
    evt = {
        'id': 'evt_test_1',
        'type': 'checkout.session.completed',
        'livemode': False,
        'data': {'object': {'client_reference_id': 'u-bill-1'}},
    }
    raw = json.dumps(evt).encode('utf-8')
    ts = int(time.time())
    sig = hmac.new(b'whsec_test_1999', f'{ts}.'.encode('utf-8') + raw, hashlib.sha256).hexdigest()
    wh = client.post('/billing/webhook', content=raw, headers={'Stripe-Signature': f't={ts},v1={sig}'})
    assert wh.status_code == 200
    assert wh.json()['handled'] is True
    assert fake_db.tables['account_plans'][0]['status'] == 'active'

    # Webhook livemode=True debe ser rechazado (400)
    live_evt = {**evt, 'livemode': True}
    raw_live = json.dumps(live_evt).encode('utf-8')
    sig_live = hmac.new(b'whsec_test_1999', f'{ts}.'.encode('utf-8') + raw_live, hashlib.sha256).hexdigest()
    wh_live = client.post('/billing/webhook', content=raw_live, headers={'Stripe-Signature': f't={ts},v1={sig_live}'})
    assert wh_live.status_code == 400


# =====================================================================
# BLOQUE 3 — Eliminar cuenta autogestionada (Apple 5.1.1(v) / Google Play)
# =====================================================================


def test_self_account_deletion_requires_confirmation_and_purges_donexto_only(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_db = _FakeSupabase()
    app = FastAPI()
    app.include_router(account_delete_router)

    monkeypatch.setenv('SELF_ACCOUNT_DELETE_ENABLED', 'true')
    monkeypatch.setattr('app.api.account_delete.require_request_context', lambda: _fake_ctx(user_id='u-del-1', email='bye@example.com'))
    monkeypatch.setattr('app.api.account_delete.get_supabase_client', lambda: fake_db)
    monkeypatch.setattr('app.api.account_delete.require_data_mutations_enabled', lambda _op: None)

    called: dict[str, Any] = {}
    monkeypatch.setattr('app.api.account_delete.purge_vault_record', lambda email, client=None: called.setdefault('vault', email) and {'status': 'purged'})
    monkeypatch.setattr('app.api.account_delete.purge_user_everything', lambda _c, uid: called.setdefault('purge', uid) and {'mode': 'transactional', 'rows_total': 12})

    client = TestClient(app)

    # Sin confirmación correcta -> 400
    bad = client.post('/account/delete', json={'confirmation': 'CANCELAR'})
    assert bad.status_code == 400

    # Bandera apagada -> 503
    monkeypatch.setenv('SELF_ACCOUNT_DELETE_ENABLED', 'false')
    off = client.post('/account/delete', json={'confirmation': 'ELIMINAR'})
    assert off.status_code == 503

    # Confirmación válida -> borra en Donexto sin tocar buzones originales
    monkeypatch.setenv('SELF_ACCOUNT_DELETE_ENABLED', 'true')
    ok = client.request('DELETE', '/account', json={'confirmation': 'ELIMINAR'})
    assert ok.status_code == 200
    res = ok.json()
    assert res['account_deleted'] is True
    assert res['external_mailboxes_untouched'] is True
    assert called['vault'] == 'bye@example.com'
    assert called['purge'] == 'u-del-1'


# =====================================================================
# BLOQUE 4 — Tiendas: modo demo aislado para revisores
# =====================================================================


def test_store_demo_mode_isolated_and_gated(monkeypatch: pytest.MonkeyPatch) -> None:
    app = FastAPI()
    app.include_router(system_router)
    client = TestClient(app)

    monkeypatch.delenv('STORE_REVIEW_DEMO_ENABLED', raising=False)
    r_off = client.get('/system/store-demo-status')
    assert r_off.status_code == 200
    assert r_off.json()['store_demo_enabled'] is False
    assert r_off.json()['sample_cases'] == []
    assert is_store_demo_user('reviewer-demo@donexto.com') is False

    monkeypatch.setenv('STORE_REVIEW_DEMO_ENABLED', 'true')
    r_on = client.get('/system/store-demo-status')
    assert r_on.status_code == 200
    assert r_on.json()['store_demo_enabled'] is True
    assert len(r_on.json()['sample_cases']) == 3
    assert all(c['is_demo'] is True for c in r_on.json()['sample_cases'])
    assert is_store_demo_user('reviewer-demo@donexto.com') is True
    assert is_store_demo_user('other@example.com') is False
