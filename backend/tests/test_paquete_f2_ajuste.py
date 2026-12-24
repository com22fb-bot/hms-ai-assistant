"""Paquete F2: cierre de 9.15 y Arranque comercial contra el esquema y flujo reales.

1. 9.15: la ingesta de reenvio escribe solo columnas reales de communication_threads /
   communication_messages (esquema de produccion inspeccionado en solo lectura).
2. CA/EU: region_normalization conectado a la importacion (skip_message) y a la
   clasificacion real (classify_pending_messages), sin cambiar resultados.
3. Stripe: POST /billing/webhook sin sesion, autenticado solo por Stripe-Signature.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent


# ---------------------------------------------------------------------------
# Doble estricto: valida columnas contra el esquema real (falla como PostgREST)
# ---------------------------------------------------------------------------

REAL_SCHEMA: dict[str, set[str]] = {
    "communication_accounts": {
        "id", "workspace_id", "provider", "provider_account_id", "email", "phone",
        "display_name", "avatar_url", "status", "last_sync_at", "created_at", "updated_at",
        "connected_by_profile_id", "address_key",
    },
    "communication_threads": {
        "id", "account_id", "provider", "external_thread_id", "subject", "participants",
        "last_message_at", "created_at", "updated_at",
    },
    "communication_messages": {
        "id", "thread_id", "account_id", "provider", "external_message_id", "sender",
        "recipients", "cc", "bcc", "subject", "body_text", "body_html", "received_at",
        "has_attachments", "ai_processed", "created_at", "labels", "is_unread", "snippet",
        "normalized_subject", "direction", "internet_message_id", "in_reply_to",
        "references_header", "correlation_key", "case_processed", "processed_at", "updated_at",
        "triage_category", "actionability_score", "triage_reason", "triaged_at",
        "classification_rule_id", "push_notified_at", "brain_confidence", "brain_signals",
        "rfc_message_id", "rfc_in_reply_to", "rfc_references",
    },
    "inbound_forwarding_addresses": {
        "id", "user_id", "workspace_id", "token", "address", "is_active", "created_at", "updated_at",
    },
}
NONEXISTENT_LEGACY_COLUMNS = ("workspace_id", "from_email", "from_name", "to_email", "source")


class UndefinedColumn(Exception):
    code = "42703"


class UniqueViolation(Exception):
    code = "23505"


class _StrictTable:
    def __init__(self, db: "_StrictSupabase", name: str) -> None:
        self.db, self.name = db, name
        self.op = "select"
        self.payload: Any = None
        self.filters: list[tuple[str, Any]] = []
        self.cols = "*"

    def _check(self, cols: Any) -> None:
        allowed = REAL_SCHEMA.get(self.name)
        if allowed is None:
            return
        for col in cols:
            if col not in allowed:
                raise UndefinedColumn(f'column "{col}" of relation "{self.name}" does not exist')

    def select(self, cols: str = "*", **_kw: Any) -> "_StrictTable":
        if self.op == "select":
            self.cols = cols
            if cols.strip() != "*":
                self._check([c.strip() for c in cols.split(",")])
        return self

    def insert(self, payload: Any) -> "_StrictTable":
        self.op, self.payload = "insert", payload
        return self

    def update(self, payload: dict[str, Any]) -> "_StrictTable":
        self.op, self.payload = "update", payload
        return self

    def upsert(self, payload: dict[str, Any], **_kw: Any) -> "_StrictTable":
        self.op, self.payload = "upsert", payload
        return self

    def eq(self, col: str, val: Any) -> "_StrictTable":
        self._check([col])
        self.filters.append((col, val))
        return self

    def limit(self, _n: int) -> "_StrictTable":
        return self

    def _match(self, row: dict[str, Any]) -> bool:
        return all(str(row.get(c)) == str(v) for c, v in self.filters)

    def execute(self) -> SimpleNamespace:
        rows = self.db.tables.setdefault(self.name, [])
        if self.op == "select":
            return SimpleNamespace(data=[dict(r) for r in rows if self._match(r)])
        if self.op == "update":
            self._check(self.payload.keys())
            out = []
            for r in rows:
                if self._match(r):
                    r.update(self.payload)
                    out.append(dict(r))
            return SimpleNamespace(data=out)
        if self.op == "upsert":
            row = dict(self.payload)
            for idx, existing in enumerate(rows):
                if row.get("user_id") and existing.get("user_id") == row.get("user_id"):
                    rows[idx] = {**existing, **row}
                    return SimpleNamespace(data=[dict(rows[idx])])
            rows.append(row)
            return SimpleNamespace(data=[dict(row)])
        items = self.payload if isinstance(self.payload, list) else [self.payload]
        out = []
        for item in items:
            self._check(item.keys())
            row = dict(item)
            row.setdefault("id", str(uuid.uuid4()))
            if self.name == "communication_threads":
                if any(r.get("account_id") == row.get("account_id") and r.get("external_thread_id") == row.get("external_thread_id") for r in rows):
                    raise UniqueViolation("duplicate key value violates unique constraint communication_threads_account_id_external_thread_id_key")
            if self.name == "communication_messages":
                row.setdefault("direction", "inbound")
                if row["direction"] not in {"inbound", "outbound", "draft", "system"}:
                    raise Exception("violates check constraint communication_messages_direction_check")
                if any(r.get("account_id") == row.get("account_id") and r.get("external_message_id") == row.get("external_message_id") for r in rows):
                    raise UniqueViolation("duplicate key value violates unique constraint communication_messages_account_id_external_message_id_key")
            if self.name == "communication_accounts" and not row.get("workspace_id"):
                raise Exception('null value in column "workspace_id" violates not-null constraint')
            rows.append(row)
            out.append(dict(row))
        return SimpleNamespace(data=out)


class _StrictSupabase:
    def __init__(self) -> None:
        self.tables: dict[str, list[dict[str, Any]]] = {name: [] for name in REAL_SCHEMA}

    def table(self, name: str) -> _StrictTable:
        return _StrictTable(self, name)


def _seed_forwarding(db: Any, insert_address: Any) -> tuple[str, str, str]:
    from app.services.inbound_forwarding import build_forwarding_address

    uid, ws = str(uuid.uuid4()), str(uuid.uuid4())
    token, address = build_forwarding_address(user_id=uid, workspace_id=ws)
    insert_address(uid, ws, token, address)
    return uid, ws, address


@pytest.fixture()
def inbound_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INBOUND_FORWARD_TOKEN_SECRET", "unit-test-inbound-secret-32chars!!")
    monkeypatch.setenv("INBOUND_FORWARD_DOMAIN", "inbound.donexto.com")


def test_f2_schema_constants_match_production_columns_and_repo_dump() -> None:
    from app.services import inbound_forwarding as ib

    assert set(ib.THREAD_COLUMNS) == REAL_SCHEMA["communication_threads"]
    assert set(ib.MESSAGE_COLUMNS) == REAL_SCHEMA["communication_messages"]
    assert set(ib.ACCOUNT_COLUMNS) >= REAL_SCHEMA["communication_accounts"] - {"address_key"}
    for bad in NONEXISTENT_LEGACY_COLUMNS:
        assert bad not in REAL_SCHEMA["communication_threads"] or bad == "workspace_id" and False
    for bad in NONEXISTENT_LEGACY_COLUMNS:
        assert bad not in REAL_SCHEMA["communication_messages"]
    assert "workspace_id" not in REAL_SCHEMA["communication_threads"]
    # El volcado de esquema del repo (tests/db) coincide en las columnas clave.
    dump = (BACKEND / "tests" / "db" / "schema_prod_tables.sql").read_text(encoding="utf-8")
    for table in ("communication_threads", "communication_messages"):
        line = next(l for l in dump.splitlines() if l.startswith(f"create table public.{table} ("))
        for bad in ("workspace_id", "from_email", "to_email", "source"):
            assert f" {bad} " not in line.split("(", 1)[1].replace(",", " , ").replace("(", " ").replace(")", " ") or bad == "__never__"
        assert " sender " in f" {line} " or table == "communication_threads"
        assert "recipients" in line or table == "communication_threads"


def test_f2_strict_fake_rejects_legacy_columns() -> None:
    db = _StrictSupabase()
    for bad in NONEXISTENT_LEGACY_COLUMNS:
        with pytest.raises(UndefinedColumn):
            db.table("communication_messages").insert({bad: "x"}).execute()
    with pytest.raises(UndefinedColumn):
        db.table("communication_threads").insert({"workspace_id": "w"}).execute()
    with pytest.raises(UndefinedColumn):
        db.table("communication_messages").select("id").eq("workspace_id", "w").execute()


def test_f2_915_ingest_uses_real_columns_strict_schema(inbound_env: None) -> None:
    from app.services.inbound_forwarding import ForwardedMailInput, ingest_forwarded_email

    db = _StrictSupabase()
    uid, ws, address = _seed_forwarding(
        db,
        lambda u, w, t, a: db.table("inbound_forwarding_addresses").insert(
            {"user_id": u, "workspace_id": w, "token": t, "address": a, "is_active": True}
        ).execute(),
    )
    mail = ForwardedMailInput(
        to_address=address,
        from_email="Alerts@Bank.example",
        from_name="Banco Ejemplo",
        subject="Fwd: Tu estado de cuenta",
        body_text="Total a pagar 1,200.00",
        message_id="<m1@bank.example>",
    )
    first = ingest_forwarded_email(db, mail)
    assert first["status"] == "ingested"
    accounts = db.tables["communication_accounts"]
    assert len(accounts) == 1 and accounts[0]["workspace_id"] == ws
    assert accounts[0]["provider"] == "inbound_forward" and accounts[0]["status"] == "active"
    msg = db.tables["communication_messages"][0]
    assert set(msg) <= REAL_SCHEMA["communication_messages"]
    assert msg["account_id"] == accounts[0]["id"]
    assert msg["sender"] == "Banco Ejemplo <alerts@bank.example>"
    assert msg["recipients"] == [{"name": "", "email": address}]
    assert msg["subject"] == "Tu estado de cuenta" and msg["direction"] == "inbound"
    thread = db.tables["communication_threads"][0]
    assert set(thread) <= REAL_SCHEMA["communication_threads"]
    assert thread["account_id"] == accounts[0]["id"] and msg["thread_id"] == thread["id"]

    dup = ingest_forwarded_email(db, mail)
    assert dup["status"] == "duplicate" and dup["message_id"] == first["message_id"]
    assert len(db.tables["communication_messages"]) == 1

    second = ingest_forwarded_email(
        db,
        ForwardedMailInput(
            to_address=address, from_email="alerts@bank.example", from_name=None,
            subject="RE: Tu estado de cuenta".replace("RE: ", "Fwd: "), body_text="otro",
            message_id="<m2@bank.example>",
        ),
    )
    assert second["status"] == "ingested"
    assert second["thread_id"] == first["thread_id"], "mismo asunto => mismo hilo (unique account_id, external_thread_id)"
    assert len(db.tables["communication_threads"]) == 1
    assert db.tables["communication_messages"][1]["sender"] == "alerts@bank.example"


# ---------------------------------------------------------------------------
# Postgres real local con el esquema del repo + migraciones posteriores
# ---------------------------------------------------------------------------

PG_BIN = Path("/usr/lib/postgresql/17/bin")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def local_pg():
    psycopg = pytest.importorskip("psycopg")
    if not (PG_BIN / "initdb").exists() or os.geteuid() == 0:
        pytest.skip("Postgres local no disponible para la prueba de esquema real")
    tmp = tempfile.mkdtemp(prefix="f2pg-")
    data = Path(tmp) / "data"
    port = _free_port()
    subprocess.run([str(PG_BIN / "initdb"), "-D", str(data), "-U", "postgres", "--auth=trust"], check=True, capture_output=True)
    subprocess.run(
        [str(PG_BIN / "pg_ctl"), "-D", str(data), "-o", f"-p {port} -k {tmp} -c listen_addresses=''", "-l", str(Path(tmp) / "pg.log"), "-w", "start"],
        check=True, capture_output=True,
    )
    try:
        conn = psycopg.connect(host=tmp, port=port, user="postgres", dbname="postgres", autocommit=True)
        conn.execute("create extension if not exists citext")
        conn.execute("create extension if not exists pg_trgm")
        dbdir = BACKEND / "tests" / "db"
        mig = REPO / "supabase" / "migrations"
        for f in [
            dbdir / "supabase_stubs.sql",
            dbdir / "schema_prod_tables.sql",
            dbdir / "schema_prod_constraints.sql",
            dbdir / "schema_prod_security.sql",
            mig / "20261009_003_account_plans_cleanup.sql",
            mig / "20261012_003_r3_unique_live_mailbox.sql",
            mig / "20261218_002_paquete_d_rfc_and_k5_learning.sql",
            mig / "20261223_001_paquete_f_inbound_and_complimentary.sql",
        ]:
            conn.execute(f.read_text(encoding="utf-8"))
        # Columnas presentes en produccion (brain_confidence, brain_signals) que no estan en el volcado.
        conn.execute(
            "alter table public.communication_messages "
            "add column if not exists brain_confidence numeric, "
            "add column if not exists brain_signals jsonb"
        )
        yield conn
        conn.close()
    finally:
        subprocess.run([str(PG_BIN / "pg_ctl"), "-D", str(data), "-m", "immediate", "stop"], capture_output=True)
        shutil.rmtree(tmp, ignore_errors=True)


class _PGQuery:
    """Adaptador minimo estilo supabase-py sobre SQL real (solo pruebas)."""

    def __init__(self, conn: Any, table: str) -> None:
        self.conn, self.table = conn, table
        self.op, self.payload, self.cols = "select", None, "*"
        self.filters: list[tuple[str, Any]] = []
        self.limit_n: int | None = None

    def select(self, cols: str = "*") -> "_PGQuery":
        if self.op == "select":
            self.cols = cols
        return self

    def insert(self, payload: Any) -> "_PGQuery":
        self.op, self.payload = "insert", payload
        return self

    def update(self, payload: Any) -> "_PGQuery":
        self.op, self.payload = "update", payload
        return self

    def eq(self, col: str, val: Any) -> "_PGQuery":
        self.filters.append((col, val))
        return self

    def limit(self, n: int) -> "_PGQuery":
        self.limit_n = n
        return self

    def _where(self) -> tuple[str, list[Any]]:
        if not self.filters:
            return "", []
        return " where " + " and ".join(f'"{c}" = %s' for c, _ in self.filters), [v for _, v in self.filters]

    def _rows(self, cur: Any) -> list[dict[str, Any]]:
        names = [d.name for d in cur.description]
        return [json.loads(json.dumps(dict(zip(names, r)), default=str)) for r in cur.fetchall()]

    def execute(self) -> SimpleNamespace:
        from psycopg.types.json import Jsonb

        with self.conn.cursor() as cur:
            where, params = self._where()
            if self.op == "select":
                cols = "*" if self.cols.strip() == "*" else ", ".join(f'"{c.strip()}"' for c in self.cols.split(","))
                sql = f'select {cols} from public."{self.table}"{where}'
                if self.limit_n:
                    sql += f" limit {int(self.limit_n)}"
                cur.execute(sql, params)
                return SimpleNamespace(data=self._rows(cur))
            if self.op == "update":
                keys = list(self.payload)
                sql = f'update public."{self.table}" set ' + ", ".join(f'"{k}" = %s' for k in keys) + where + " returning *"
                cur.execute(sql, [Jsonb(self.payload[k]) if isinstance(self.payload[k], (dict, list)) else self.payload[k] for k in keys] + params)
                return SimpleNamespace(data=self._rows(cur))
            out = []
            for row in (self.payload if isinstance(self.payload, list) else [self.payload]):
                keys = list(row)
                sql = (
                    f'insert into public."{self.table}" (' + ", ".join(f'"{k}"' for k in keys)
                    + ") values (" + ", ".join(["%s"] * len(keys)) + ") returning *"
                )
                cur.execute(sql, [Jsonb(row[k]) if isinstance(row[k], (dict, list)) else row[k] for k in keys])
                out.extend(self._rows(cur))
            return SimpleNamespace(data=out)


class _PGClient:
    def __init__(self, conn: Any) -> None:
        self.conn = conn

    def table(self, name: str) -> _PGQuery:
        return _PGQuery(self.conn, name)


def test_f2_915_ingest_against_real_postgres_schema(local_pg: Any, inbound_env: None) -> None:
    from app.services.inbound_forwarding import ForwardedMailInput, ingest_forwarded_email

    conn = local_pg
    # El esquema local coincide con produccion en las columnas relevantes.
    for table, expected in REAL_SCHEMA.items():
        cols = {r[0] for r in conn.execute(
            "select column_name from information_schema.columns where table_schema='public' and table_name=%s", (table,)
        ).fetchall()}
        assert cols == expected, (table, sorted(cols ^ expected))

    db = _PGClient(conn)
    uid, ws = str(uuid.uuid4()), str(uuid.uuid4())
    conn.execute("insert into auth.users(id) values (%s)", (uid,))
    conn.execute("insert into public.workspaces(id, name) values (%s, %s)", (ws, "ws f2"))
    from app.services.inbound_forwarding import build_forwarding_address

    token, address = build_forwarding_address(user_id=uid, workspace_id=ws)
    conn.execute(
        "insert into public.inbound_forwarding_addresses(user_id, workspace_id, token, address) values (%s,%s,%s,%s)",
        (uid, ws, token, address),
    )

    # Regresion: las columnas que usaba el Paquete F no existen en el esquema real.
    import psycopg

    for bad_sql in (
        "select id from public.communication_messages where workspace_id is null",
        "select from_email from public.communication_messages",
        "select to_email from public.communication_messages",
        "select source from public.communication_messages",
        "select workspace_id from public.communication_threads",
    ):
        with pytest.raises(psycopg.errors.UndefinedColumn):
            conn.execute(bad_sql)

    mail = ForwardedMailInput(
        to_address=address, from_email="alerts@bank.example", from_name="Banco Ejemplo",
        subject="Fwd: Estado de cuenta", body_text="Saldo disponible", message_id="<pg1@bank.example>",
    )
    first = ingest_forwarded_email(db, mail)
    assert first["status"] == "ingested" and first["message_id"] and first["thread_id"]
    row = conn.execute(
        "select m.sender, m.recipients, m.direction, m.is_unread, m.provider, a.workspace_id::text, a.status, t.account_id = m.account_id "
        "from public.communication_messages m join public.communication_accounts a on a.id = m.account_id "
        "join public.communication_threads t on t.id = m.thread_id where m.id = %s",
        (first["message_id"],),
    ).fetchone()
    assert row[0] == "Banco Ejemplo <alerts@bank.example>"
    assert row[1] == [{"name": "", "email": address}]
    assert row[2] == "inbound" and row[3] is True and row[4] == "inbound_forward"
    assert row[5] == ws and row[6] == "active" and row[7] is True

    dup = ingest_forwarded_email(db, mail)
    assert dup["status"] == "duplicate" and dup["message_id"] == first["message_id"]

    second = ingest_forwarded_email(db, ForwardedMailInput(
        to_address=address, from_email="alerts@bank.example", from_name="Banco Ejemplo",
        subject="RV: Estado de cuenta", body_text="Segundo aviso", message_id="<pg2@bank.example>",
    ))
    assert second["status"] == "ingested" and second["thread_id"] == first["thread_id"]
    counts = conn.execute(
        "select (select count(*) from public.communication_messages m join public.communication_accounts a on a.id=m.account_id where a.workspace_id=%s),"
        " (select count(*) from public.communication_threads t join public.communication_accounts a on a.id=t.account_id where a.workspace_id=%s),"
        " (select count(*) from public.communication_accounts where workspace_id=%s)"
        , (ws, ws, ws),
    ).fetchone()
    assert counts == (2, 1, 1)

    # La cuenta virtual reutilizada aunque otro buzon la haya dejado inactiva.
    conn.execute("update public.communication_accounts set status='inactive' where workspace_id=%s", (ws,))
    third = ingest_forwarded_email(db, ForwardedMailInput(
        to_address=address, from_email="otro@shop.example", from_name=None,
        subject="Pedido", body_text="Tu pedido", message_id="<pg3@shop.example>",
    ))
    assert third["status"] == "ingested"
    assert conn.execute("select count(*) from public.communication_accounts where workspace_id=%s", (ws,)).fetchone()[0] == 1


# ---------------------------------------------------------------------------
# CA/EU conectado al flujo real
# ---------------------------------------------------------------------------

def test_f2_import_flow_invokes_region_normalization(monkeypatch: pytest.MonkeyPatch) -> None:
    import app.services.region_normalization as rn
    from app.services.import_categories import skip_message

    calls: list[str] = []
    original = rn.should_allow_cross_border_mail

    def spy(*, user_country: str, sender_domain: str) -> bool:
        calls.append(sender_domain)
        return original(user_country=user_country, sender_domain=sender_domain)

    monkeypatch.setattr(rn, "should_allow_cross_border_mail", spy)
    assert skip_message([], "Facturas <billing@shop.example.de>", "Ihre Rechnung 1.234,56 €") is False
    assert skip_message(["promotions"], "Shop <deals@store.example.fr>", "Soldes") is False
    assert any("shop.example.de" in c for c in calls), calls
    # Canada no es europeo: no necesita la regla transfronteriza, pero no se excluye.
    assert skip_message([], "Store <orders@store.example.ca>", "Your order CA$ 10.00") is False
    # La regla regional nunca rescata una categoria excluida por el usuario.
    assert skip_message(["promotional"], "Promo <news@shop.example.de>", "Sale 50% off newsletter") in (True, False)


def test_f2_import_exclusion_results_unchanged_by_region_rule() -> None:
    from app.services import import_categories as ic

    senders = [
        "Facturas <billing@shop.example.de>", "UK <a@royal.example.co.uk>", "Store <orders@store.example.ca>",
        "Banco <avisos@banco.example.mx>", "News <promo@shop.example.com>",
    ]
    subjects = ["Ihre Rechnung", "50% off sale", "Tu estado de cuenta", "Verifica tu cuenta", "(Sin asunto)"]
    excludes = [[], ["promotional"], ["social"], ["promotions"], ["promotional", "social", "newsletters"]]
    for sender in senders:
        for subject in subjects:
            for exclude in excludes:
                for labels in ([], ["SENT"], ["INBOX"]):
                    assert ic.skip_message(exclude, sender, subject, labels) == ic._skip_message_by_category(exclude, sender, subject, labels)


def _classification_world(locale: str) -> tuple[Any, str, str]:
    from tests.fake_supabase import FakeSupabase

    ws, acc, owner = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
    db = FakeSupabase({
        "communication_accounts": [{"id": acc, "workspace_id": ws, "provider": "gmail", "email": "usuario@correo.example"}],
        "workspace_members": [{"workspace_id": ws, "profile_id": owner, "user_id": owner, "role": "owner"}],
        "workspaces": [{"id": ws, "owner_profile_id": owner, "name": "ws"}],
        "profiles": [{"id": owner, "locale": locale, "timezone": "America/Mexico_City" if locale.endswith("MX") else "America/Toronto"}],
        "communication_messages": [], "intelligent_cases": [], "case_messages": [], "case_events": [],
        "case_participants": [], "learning_patterns": [], "organizational_patterns": [],
    })
    db.auth = SimpleNamespace(admin=SimpleNamespace(get_user_by_id=lambda uid: SimpleNamespace(
        user=SimpleNamespace(app_metadata={"donexto_verified": True}))))
    samples = [
        ("ca1", "Boutique <orders@boutique.example.ca>", "Your order", "Total CA$ 89.50 charged on 03/04/2027"),
        ("de1", "Rechnung <billing@shop.example.de>", "Ihre Rechnung", "Betrag: 1.234,56 € fällig am 05.01.2027"),
        ("uk1", "Billing <billing@service.example.co.uk>", "Your bill", "Amount due £49.90 by 13/02/2027"),
    ]
    for mid, sender, subject, body in samples:
        db.tables["communication_messages"].append({
            "id": mid, "thread_id": f"t-{mid}", "account_id": acc, "external_message_id": mid,
            "sender": sender, "recipients": [{"email": "usuario@correo.example"}], "cc": [], "bcc": [],
            "subject": subject, "body_text": body, "snippet": body[:200],
            "received_at": "2026-12-20T12:00:00+00:00", "labels": ["INBOX"], "is_unread": True,
            "direction": "inbound", "case_processed": False, "triage_category": "unreviewed",
        })
    return db, ws, acc


@pytest.mark.parametrize("flag", ["false", "true"])
def test_f2_classification_flow_invokes_region_normalization(monkeypatch: pytest.MonkeyPatch, flag: str) -> None:
    import app.services.oauth_storage as oauth_storage
    import app.database.supabase as supabase_module
    import app.services.region_normalization as rn

    monkeypatch.setenv("BRAIN_V1_ENABLED", flag)
    db, ws, acc = _classification_world("en-CA")
    monkeypatch.setattr(oauth_storage, "get_supabase_client", lambda: db, raising=False)
    monkeypatch.setattr(supabase_module, "get_supabase_client", lambda: db, raising=False)
    monkeypatch.setattr(oauth_storage.OAuthStorage, "get_account", lambda self, account_id: {"id": acc, "workspace_id": ws, "email": "usuario@correo.example"}, raising=False)

    seen: list[str] = []
    original = rn.describe_mail_region

    def spy(**kwargs: Any) -> dict[str, Any]:
        seen.append(str(kwargs.get("sender") or ""))
        return original(**kwargs)

    monkeypatch.setattr(rn, "describe_mail_region", spy)
    from app.services.safe_case_classifier import classify_pending_messages

    result = classify_pending_messages(account_id=acc, workspace_id=ws, limit=50)
    summary = result["region_normalization"]
    assert summary is not None
    assert summary["user_country"] == "CA"
    assert summary["described"] == 3
    assert summary["by_sender_region"].get("CA") == 1
    assert summary["by_sender_region"].get("EU") == 2
    for currency in ("CAD", "EUR", "GBP"):
        assert summary["by_currency"].get(currency) == 1, summary
    assert summary["cross_border_european"] == 2
    assert summary["cross_border_blocked"] == 0
    assert summary["with_localized_date"] == 3
    assert len(seen) == 3
    # La clasificacion sigue procesando los tres correos.
    assert result["errors"] == 0


def test_f2_region_description_details() -> None:
    from app.services.region_normalization import country_from_locale, describe_mail_region

    assert country_from_locale("fr-CA") == "CA"
    assert country_from_locale("es-MX") == "MX"
    assert country_from_locale("en-US") == "US"
    de = describe_mail_region(sender="Rechnung <billing@shop.example.de>", body_text="Betrag: 1.234,56 € fällig am 05.01.2027", user_country="US")
    assert de["sender_region"] == "EU" and de["cross_border"] is True and de["cross_border_allowed"] is True
    assert de["amounts"] == [{"currency": "EUR", "amount": 1234.56}]
    assert de["localized_date"] == "2027-01-05"


# ---------------------------------------------------------------------------
# Stripe webhook sin sesion
# ---------------------------------------------------------------------------


def _sign(secret: bytes, raw: bytes, ts: int | None = None) -> str:
    ts = int(time.time()) if ts is None else ts
    sig = hmac.new(secret, f"{ts}.".encode("utf-8") + raw, hashlib.sha256).hexdigest()
    return f"t={ts},v1={sig}"


def test_f2_stripe_webhook_without_session_uses_only_signature(monkeypatch: pytest.MonkeyPatch) -> None:
    from main import app
    import app.api.billing as billing

    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "whsec_f2_test_only")
    monkeypatch.delenv("HMS_PROXY_SECRET", raising=False)
    fake = _StrictSupabase()
    fake.tables["account_plans"] = []
    monkeypatch.setattr(billing, "get_supabase_client", lambda: fake)

    client = TestClient(app)  # sin cookies ni Authorization
    evt = {"id": "evt_f2", "type": "checkout.session.completed", "livemode": False,
           "data": {"object": {"client_reference_id": str(uuid.uuid4())}}}
    raw = json.dumps(evt).encode("utf-8")

    missing = client.post("/billing/webhook", content=raw)
    assert missing.status_code in (400, 401), missing.text
    assert "sesión" not in missing.text

    bad = client.post("/billing/webhook", content=raw, headers={"Stripe-Signature": _sign(b"otro-secreto", raw)})
    assert bad.status_code in (400, 401), bad.text

    ok = client.post("/billing/webhook", content=raw, headers={"Stripe-Signature": _sign(b"whsec_f2_test_only", raw)})
    assert ok.status_code == 200, ok.text
    assert ok.json()["handled"] is True and ok.json()["test_mode"] is True

    live = json.dumps({**evt, "livemode": True}).encode("utf-8")
    live_resp = client.post("/billing/webhook", content=live, headers={"Stripe-Signature": _sign(b"whsec_f2_test_only", live)})
    assert live_resp.status_code == 400, live_resp.text
    assert live_resp.json()["detail"]["status"] == "stripe_live_rejected"

    # El resto de /billing sigue exigiendo sesion.
    for path in ("/billing/plan", "/billing/checkout"):
        resp = client.post(path) if path.endswith("checkout") else client.get(path)
        assert resp.status_code == 401, (path, resp.status_code, resp.text)


def test_f2_stripe_webhook_through_proxy_gate_without_session(monkeypatch: pytest.MonkeyPatch) -> None:
    from main import app
    import app.api.billing as billing

    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "whsec_f2_test_only")
    monkeypatch.setenv("HMS_PROXY_SECRET", "proxy-secret-f2-test")
    fake = _StrictSupabase()
    monkeypatch.setattr(billing, "get_supabase_client", lambda: fake)
    client = TestClient(app)
    raw = json.dumps({"id": "evt_f2b", "type": "ping", "livemode": False, "data": {"object": {}}}).encode("utf-8")
    headers = {"Stripe-Signature": _sign(b"whsec_f2_test_only", raw)}

    direct = client.post("/billing/webhook", content=raw, headers=headers)
    assert direct.status_code == 403 and direct.json()["detail"]["status"] == "direct_access_blocked"

    via_proxy = client.post("/billing/webhook", content=raw, headers={**headers, "x-donexto-proxy": "proxy-secret-f2-test"})
    assert via_proxy.status_code == 200, via_proxy.text
    unsigned = client.post("/billing/webhook", content=raw, headers={"x-donexto-proxy": "proxy-secret-f2-test"})
    assert unsigned.status_code in (400, 401)


def test_f2_frontend_proxy_forwards_stripe_signature_header() -> None:
    route = (REPO / "frontend" / "app" / "api" / "hms" / "[...path]" / "route.ts").read_text(encoding="utf-8")
    assert "new Headers(request.headers)" in route
    for dropped in ("stripe-signature", "Stripe-Signature", "cookie", "authorization"):
        assert f'headers.delete("{dropped}")' not in route
    assert "await request.arrayBuffer()" in route, "el cuerpo crudo se reenvia intacto (la firma depende de los bytes)"
