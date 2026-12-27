"""Pruebas de la migración por lote en PostgreSQL local desechable."""
from __future__ import annotations

import copy
import os
import uuid
from pathlib import Path

import pytest

DSN = os.environ.get("CONC01_PG_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="CONC01_PG_DSN no definido")
if DSN and any(h in DSN for h in ("supabase.co", "supabase.com", "pooler")):
    raise RuntimeError("CONC-01: prohibido usar una BD remota")

ROOT = Path(__file__).resolve().parents[3]
BASE = ROOT / "supabase/migrations/20261031_001_conc01_commit_message.sql"
MIGRATION = ROOT / "supabase/migrations/20261226_001_conc01_commit_messages_batch.sql"
ROLLBACK = ROOT / "supabase/rollbacks/20261226_001_conc01_commit_messages_batch_rollback.sql"


@pytest.fixture
def pg():
    import psycopg
    from psycopg.rows import dict_row

    conn = psycopg.connect(DSN, autocommit=True, row_factory=dict_row)
    conn.execute((Path(__file__).parent / "schema.sql").read_text())
    conn.execute("alter table communication_messages add column if not exists classification_rule_id uuid")
    conn.execute(BASE.read_text())
    conn.execute(MIGRATION.read_text())
    conn.execute(MIGRATION.read_text())  # reaplicable
    conn.execute("grant usage on schema public to service_role, anon, authenticated")
    conn.execute("grant all on all tables in schema public to service_role")

    ws, other_ws = str(uuid.uuid4()), str(uuid.uuid4())
    acc, other_acc = str(uuid.uuid4()), str(uuid.uuid4())
    conn.execute("insert into workspaces values (%s), (%s)", (ws, other_ws))
    conn.execute("insert into communication_accounts(id, workspace_id) values (%s,%s),(%s,%s)",
                 (acc, ws, other_acc, other_ws))
    token = f"classifying:{uuid.uuid4()}"

    def add(account=acc):
        mid = str(uuid.uuid4())
        conn.execute(
            "insert into communication_messages(id, account_id, triage_category, triage_reason) "
            "values (%s,%s,'classifying',%s)", (mid, account, token))
        return {
            "p_message_id": mid,
            "p_workspace_id": ws,
            "p_account_id": acc,
            "p_token": token,
            "p_ops": [{
                "table": "communication_messages",
                "kind": "update",
                "where": {"id": mid},
                "set": {
                    "normalized_subject": "aviso sintetico",
                    "direction": "inbound",
                    "case_processed": True,
                    "processed_at": "2026-12-26T20:00:00+00:00",
                    "triage_category": "informational",
                    "actionability_score": 0,
                    "triage_reason": "Aviso sintético",
                    "triaged_at": "2026-12-26T20:00:00+00:00",
                    "classification_rule_id": str(uuid.uuid4()),
                    "brain_confidence": 0.75,
                    "brain_signals": {"synthetic": True},
                },
            }],
        }

    def call(items):
        from psycopg.types.json import Jsonb
        return conn.execute("select public.conc01_commit_messages_batch(%s) as r", (Jsonb(items),)).fetchone()["r"]

    def row(item):
        return conn.execute("select * from communication_messages where id=%s", (item["p_message_id"],)).fetchone()

    try:
        yield {"conn": conn, "add": add, "call": call, "row": row,
               "other_ws": other_ws, "other_acc": other_acc}
    finally:
        conn.close()


def test_batch_commits_all_fields_and_is_idempotent(pg):
    items = [pg["add"]() for _ in range(80)]
    first = pg["call"](items)
    assert first["committed"] == 80
    assert [r["id"] for r in first["results"]] == [i["p_message_id"] for i in items]
    assert {r["status"] for r in first["results"]} == {"committed"}

    saved = pg["row"](items[0])
    expected = items[0]["p_ops"][0]["set"]
    assert saved["case_processed"] is True
    for key in ("normalized_subject", "direction", "triage_category", "actionability_score",
                "triage_reason", "brain_signals"):
        assert saved[key] == expected[key]
    assert str(saved["classification_rule_id"]) == expected["classification_rule_id"]
    assert float(saved["brain_confidence"]) == 0.75
    assert saved["processed_at"] is not None and saved["triaged_at"] is not None

    before = [pg["row"](i) for i in items]
    second = pg["call"](items)
    assert second["already_committed"] == 80
    assert second["committed"] == 0
    assert [pg["row"](i) for i in items] == before
    assert pg["call"]([])["results"] == []


def test_batch_preserves_fencing(pg):
    valid = pg["add"]()
    lost = pg["add"]()
    wrong_ws = pg["add"]()
    wrong_acc = pg["add"](account=pg["other_acc"])
    processed = pg["add"]()
    missing = pg["add"]()

    pg["conn"].execute("update communication_messages set triage_reason=%s where id=%s",
                       (f"classifying:{uuid.uuid4()}", lost["p_message_id"]))
    wrong_ws["p_workspace_id"] = pg["other_ws"]
    pg["conn"].execute(
        "update communication_messages set case_processed=true, triage_category='review', "
        "triage_reason='otro trabajador' where id=%s", (processed["p_message_id"],))
    pg["conn"].execute("delete from communication_messages where id=%s", (missing["p_message_id"],))

    rejected = [lost, wrong_ws, wrong_acc, processed]
    before = [pg["row"](i) for i in rejected]
    result = pg["call"]([valid, *rejected, missing])
    assert [r["status"] for r in result["results"]] == ["committed"] + ["claim_lost"] * 5
    assert result["claim_lost"] == 5
    assert [pg["row"](i) for i in rejected] == before

    # Repetir un commit anterior desde otro workspace tampoco revela ni cambia el resultado.
    replay = copy.deepcopy(valid)
    replay["p_workspace_id"] = pg["other_ws"]
    assert pg["call"]([replay])["results"][0]["status"] == "claim_lost"


def test_batch_error_rolls_back_everything(pg):
    import psycopg

    first, second = pg["add"](), pg["add"]()
    second["p_ops"][0]["set"]["triage_category"] = None  # NOT NULL
    with pytest.raises(psycopg.Error):
        pg["call"]([first, second])
    assert pg["row"](first)["case_processed"] is False
    assert pg["row"](second)["case_processed"] is False

    foreign = copy.deepcopy(second)
    foreign["p_ops"][0]["where"]["id"] = first["p_message_id"]
    with pytest.raises(psycopg.Error):
        pg["call"]([first, foreign])

    invalid = copy.deepcopy(first)
    invalid["p_token"] = "invalid"
    with pytest.raises(psycopg.Error):
        pg["call"]([invalid])

    case_op = copy.deepcopy(first)
    case_op["p_ops"][0]["table"] = "intelligent_cases"
    with pytest.raises(psycopg.Error):
        pg["call"]([case_op])

    with pytest.raises(psycopg.Error):
        pg["call"]([first, first])
    assert pg["row"](first)["case_processed"] is False


def test_batch_permissions_match_single_rpc_and_rollback(pg):
    conn = pg["conn"]
    funcs = conn.execute(
        "select proname, prosecdef, proconfig from pg_proc "
        "where pronamespace='public'::regnamespace "
        "and proname in ('conc01_commit_message','conc01_commit_messages_batch') order by proname"
    ).fetchall()
    assert len(funcs) == 2
    assert funcs[0]["prosecdef"] == funcs[1]["prosecdef"] is False
    assert funcs[0]["proconfig"] == funcs[1]["proconfig"]

    for role, allowed in (("anon", False), ("authenticated", False), ("service_role", True)):
        for fn in ("public.conc01_commit_message(uuid,uuid,uuid,text,jsonb)",
                   "public.conc01_commit_messages_batch(jsonb)"):
            got = conn.execute("select has_function_privilege(%s,%s,'EXECUTE') as ok", (role, fn)).fetchone()
            assert got["ok"] is allowed

    item = pg["add"]()
    conn.execute("set role service_role")
    try:
        assert pg["call"]([item])["committed"] == 1
    finally:
        conn.execute("reset role")

    conn.execute(ROLLBACK.read_text())
    assert conn.execute(
        "select to_regprocedure('public.conc01_commit_messages_batch(jsonb)') as f"
    ).fetchone()["f"] is None
    assert conn.execute(
        "select to_regprocedure('public.conc01_commit_message(uuid,uuid,uuid,text,jsonb)') as f"
    ).fetchone()["f"] is not None
    assert pg["row"](item)["case_processed"] is True


@pytest.mark.parametrize("migration_applied", [True, False])
def test_python_batch_against_postgres(pg, monkeypatch, migration_applied):
    import httpx
    from app.services.conc01_batch_commit import commit_without_case_batch
    from tests.conc01.pgclient import PgClient

    monkeypatch.setenv("BATCH_COMMIT_RPC_ENABLED", "true")
    monkeypatch.setattr("app.services.conc01_batch_commit.time.sleep", lambda _s: None)
    if not migration_applied:
        pg["conn"].execute(ROLLBACK.read_text())

    items = [pg["add"]() for _ in range(3)]
    client = PgClient(DSN)
    calls = []

    def hook(name, op, payload):
        if op == "rpc":
            calls.append(name)

    client.hooks.append(hook)
    original_rpc = client.rpc
    failed = {"done": False}

    def rpc(name, params):
        query = original_rpc(name, params)
        if name == "conc01_commit_messages_batch" and migration_applied and not failed["done"]:
            class LostResponse:
                def execute(self):
                    failed["done"] = True
                    query.execute()
                    raise httpx.RemoteProtocolError("Server disconnected")
            return LostResponse()
        return query

    client.rpc = rpc
    pending = [
        ({"id": i["p_message_id"]}, i["p_token"], i["p_ops"], "informational")
        for i in items
    ]
    try:
        result = commit_without_case_batch(
            client, pending,
            workspace_id=items[0]["p_workspace_id"],
            account_id=items[0]["p_account_id"],
        )
    finally:
        client.conn().close()
    assert [r[0] for r in result] == ["ok", "ok", "ok"]
    assert all(pg["row"](i)["case_processed"] for i in items)
    if migration_applied:
        assert calls == ["conc01_commit_messages_batch"] * 2
    else:
        assert calls == ["conc01_commit_messages_batch"] + ["conc01_commit_message"] * 3
