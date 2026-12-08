"""Pruebas unitarias de exclusion_gate e import_exclusion_policy (Pendiente 1)."""
from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_SECRET_KEY", "test-secret-key-not-real")

from app.services import exclusion_gate as gate
from app.services import import_exclusion_policy as policy
from tests.fake_supabase import FakeSupabase

pytestmark = pytest.mark.unit
SPEC = "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT)])"


class _Client:
    def __init__(self, result=None, raises=None):
        self.result, self.raises, self.calls = result, raises, []

    def uid(self, *args):
        self.calls.append(args)
        if self.raises:
            raise self.raises
        return self.result


def _lit(uid, block):
    return (f"1 (UID {uid} BODY[HEADER.FIELDS (FROM SUBJECT)] {{1}}".encode(), block)


def test_decide_sin_remitente_es_error():
    d = gate.decide(["social"], sender_raw="", sender="", subject="x")
    assert d.error and d.reason == gate.REASON_INCOMPLETE


def test_decide_excluye_y_permite():
    assert gate.decide(["social"], sender_raw="a@youtube.com", sender="a@youtube.com", subject="Nuevo video").excluded
    assert gate.decide(["social"], sender_raw="a@b.test", sender="a@b.test", subject="Hola").allowed


def test_metadata_error_codigo_desconocido_se_normaliza():
    assert gate.metadata_error("otra cosa").reason == gate.REASON_UNAVAILABLE


def test_gate_active_ignora_ids_desconocidos():
    assert not gate.gate_active(["no-existe"]) and not gate.gate_active(None)
    assert gate.gate_active(["social"])


def test_imap_lote_asigna_por_uid_y_uid_tras_literal():
    blk = b"From: a@b.test\r\n\r\n"
    client = _Client(("OK", [_lit("5", blk), b")", (b"2 (BODY[HEADER.FIELDS (FROM)] {1}", blk), b" UID 7)"]))
    out = gate.imap_header_batch(client, ["5", "7"], SPEC)
    assert out == {"5": blk, "7": blk}
    assert client.calls == [("FETCH", "5,7", SPEC)]


@pytest.mark.parametrize("result,expected", [
    (("NO", [b"x"]), gate.REASON_UNAVAILABLE),
    (("OK", []), gate.REASON_UNAVAILABLE),
    (("OK", None), gate.REASON_UNAVAILABLE),
    (("OK", [_lit("9", b"From: a@b.test\r\n\r\n")]), gate.REASON_UNAVAILABLE),
    (("OK", [_lit("5", b"From: a@b.test\r\n")]), gate.REASON_INCOMPLETE),
    (("OK", [_lit("5", b"")]), gate.REASON_INCOMPLETE),
    (("OK", [_lit("5", b"From: a\r\n\r\n"), _lit("5", b"From: b\r\n\r\n")]), gate.REASON_INCOMPLETE),
    (("OK", [_lit("5", b"From: a\r\n\r\n"), _lit("5", b"From: b\r\n\r\n"), _lit("5", b"From: c\r\n\r\n")]),
     gate.REASON_INCOMPLETE),
])
def test_imap_lote_respuestas_dudosas_nunca_autorizan(result, expected):
    out = gate.imap_header_batch(_Client(result), ["5"], SPEC)
    assert isinstance(out["5"], gate.GateDecision) and out["5"].reason == expected


def test_imap_lote_excepcion():
    out = gate.imap_header_batch(_Client(raises=OSError("x")), ["1", "2"], SPEC)
    assert {d.reason for d in out.values()} == {gate.REASON_REQUEST_FAILED}


def test_gmail_fields():
    ok = {"id": "m", "labelIds": ["INBOX"], "payload": {"headers": [{"name": "from", "value": "a@b.test"}]}}
    assert gate.gmail_fields("m", ok) == ("a@b.test", "", ["INBOX"])
    for bad in ({}, None, [], {**ok, "id": "x"}, {**ok, "payload": {}}, {**ok, "labelIds": "INBOX"}):
        assert isinstance(gate.gmail_fields("m", bad), gate.GateDecision)


def test_graph_fields():
    ok = {"id": "g", "subject": "s", "from": {"emailAddress": {"address": "a@b.test"}}}
    assert gate.graph_fields("g", ok)[1] == "s"
    for bad in ({}, None, {**ok, "id": "x"}, {"id": "g"}, {**ok, "from": "a@b.test"},
                {**ok, "from": {"emailAddress": {"address": " "}}}):
        assert isinstance(gate.graph_fields("g", bad), gate.GateDecision)


def _job(created_at, exclude, **extra):
    return {"id": created_at, "account_id": "a", "mode": "historical", "status": "completed",
            "created_at": created_at, "metadata": {"guided_import": True, "exclude": exclude}, **extra}


def test_politica_toma_la_inicial_mas_reciente_y_limpia():
    db = FakeSupabase({"gmail_sync_jobs": [
        _job("2026-10-01", ["promos"]), _job("2026-11-01", ["social", "basura"]),
        {**_job("2026-12-01", ["promos"]), "metadata": {"exclude": ["promos"]}},  # no guiada
        {**_job("2026-12-02", ["promos"]), "status": "failed"},
        {**_job("2026-12-03", ["promos"]), "account_id": "otra"},
    ]})
    assert policy.inherited_exclusions(db, "a") == ["social"]


def test_politica_sin_inicial_no_hereda():
    assert policy.inherited_exclusions(FakeSupabase({}), "a") == []


def test_politica_explicita_manda():
    db = FakeSupabase({"gmail_sync_jobs": [_job("2026-11-01", ["social"])]})
    assert policy.resolve_exclusions(db, "a", []) == []
    assert policy.resolve_exclusions(db, "a", None) == ["social"]


@pytest.mark.parametrize("bad", ["social", {"social": True}, 5])
def test_politica_exclude_malformado_falla_cerrado(bad):
    db = FakeSupabase({"gmail_sync_jobs": [_job("2026-11-01", bad)]})
    with pytest.raises(policy.ExclusionPolicyError):
        policy.inherited_exclusions(db, "a")


def test_politica_respuesta_no_lista_falla_cerrado():
    class Q:
        def __getattr__(self, _):
            return lambda *a, **k: self

        def execute(self):
            return SimpleNamespace(data={"id": "x"})

    with pytest.raises(policy.ExclusionPolicyError) as caught:
        policy.inherited_exclusions(SimpleNamespace(table=lambda _n: Q()), "a")
    assert str(caught.value) == policy.POLICY_ERROR_CODE


def test_modulos_no_importan_importadores():
    from pathlib import Path

    base = Path(__file__).resolve().parents[1] / "app" / "services"
    for name in ("exclusion_gate.py", "import_exclusion_policy.py"):
        text = (base / name).read_text(encoding="utf-8")
        for importer in ("gmail_full_sync", "gmail_sync", "yahoo_import", "microsoft_import",
                         "guided_import_job_service", "gmail_sync_job_service"):
            assert f"app.services.{importer}" not in text
