"""DON-101: la página diferida no bloquea el cursor y el FETCH rechazado se diagnostica.

Servidor IMAP falso; datos sintéticos; sin red.
"""
from __future__ import annotations

import imaplib
from types import SimpleNamespace

import pytest

from app.services import guided_import_job_service as g
from app.services import yahoo_imap
from app.services import yahoo_import as yi
from app.services.imap_structure import ImapFetchRefused, fetch_structures
from tests.fake_supabase import FakeSupabase
from tests.test_paquete_h_escala_motor import _Server


def _env(monkeypatch, server):
    db = FakeSupabase({"communication_messages": [], "communication_threads": []})
    monkeypatch.setattr(yi, "_open_mailbox_client", server.open)
    monkeypatch.setattr(yi, "_prepare_imap_secret", lambda e, p, **k: (e, p))
    monkeypatch.setattr(yi, "OAuthStorage", lambda: SimpleNamespace(client=db))
    monkeypatch.setattr(yi, "_get_or_create_thread", lambda **kw: {"id": "thread-1"})
    monkeypatch.setattr(yi, "_imap_sleep", lambda *_a, **_k: None)
    return db


class _LimitFetch:
    """UID FETCH de estructura responde NO [LIMIT]; lo demás funciona."""

    def __init__(self):
        self.calls = 0

    def uid(self, command, *args):
        self.calls += 1
        return "NO", [b"[LIMIT] UID FETCH rate limit"]


def test_fetch_refusal_keeps_server_response():
    with pytest.raises(ImapFetchRefused) as info:
        fetch_structures(_LimitFetch(), ["10", "11"])
    assert "LIMIT" in str(info.value)
    assert yi.is_throttle_error(info.value)


def test_limit_on_fetch_defers_page_without_per_message_storm(monkeypatch):
    server = _Server(uids=tuple(str(i) for i in range(1, 7)))
    _env(monkeypatch, server)
    refused = {"n": 0}
    original = server.base.uid

    def uid(command, *args):
        spec = str(args[-1]) if args else ""
        if command == "FETCH" and "BODYSTRUCTURE" in spec:
            refused["n"] += 1
            return "NO", [b"[LIMIT] UID FETCH rate limit"]
        return original(command, *args)

    monkeypatch.setattr(server.base, "uid", uid)
    refs = [yahoo_imap.encode_yahoo_ref("INBOX", str(i)) for i in range(1, 7)]
    result = yi.sync_yahoo_page(
        account={"id": "acc-1", "workspace_id": "ws-1", "email": "usuario@yahoo.com"},
        app_password="sintetica", refs=refs, offset=0, batch_size=80,
    )
    assert result["inserted"] == 0
    assert result["deferred_count"] >= 1
    # Un lote rechazado por [LIMIT] no se repite mensaje por mensaje.
    assert refused["n"] <= 3


def test_deferred_page_moves_to_end_and_cursor_advances(monkeypatch):
    refs = [f"Inbox\x1f{i}" for i in range(1, 7)]
    job = {
        "id": "job-1",
        "status": "running",
        "batch_size": 2,
        "next_page_token": "0",
        "metadata": {"yahoo_refs": list(refs), "guided_import": True},
    }
    updates: list[dict] = []

    monkeypatch.setattr(g, "_job", lambda _id: job)
    monkeypatch.setattr(g, "_job_lock", lambda _id: __import__("contextlib").nullcontext())

    def update(_id, values):
        updates.append(values)
        job.update({k: v for k, v in values.items() if k != "metadata"})
        if "metadata" in values:
            job["metadata"] = values["metadata"]

    monkeypatch.setattr(g, "_update_job", update)
    monkeypatch.setattr(g.time, "sleep", lambda *_a: None)
    page = {"deferred_count": 2, "deferred_refs": refs[:2], "provider_blocked": False}
    paused = g._handle_provider_deferral("job-1", {"provider": "yahoo"}, page, 0)
    assert paused is False
    assert job["metadata"]["yahoo_refs"] == refs[2:] + refs[:2]
    # El cursor se queda en 0, pero ahora 0 apunta a la página siguiente.
    assert job["next_page_token"] == "0"
    assert job["metadata"]["yahoo_refs"][0] == refs[2]


def test_final_sweep_advances_even_if_deferred_fail_again(monkeypatch):
    refs = [f"Inbox\x1f{i}" for i in range(1, 5)]
    job = {
        "id": "job-2",
        "status": "running",
        "batch_size": 2,
        "next_page_token": "2",
        "metadata": {
            "yahoo_refs": list(refs),
            "deferred_hold": refs[2:],
            "deferred_sweep": True,
        },
    }
    monkeypatch.setattr(g, "_job", lambda _id: job)
    monkeypatch.setattr(g, "_job_lock", lambda _id: __import__("contextlib").nullcontext())

    def update(_id, values):
        job.update({k: v for k, v in values.items() if k != "metadata"})
        if "metadata" in values:
            job["metadata"] = values["metadata"]

    monkeypatch.setattr(g, "_update_job", update)
    monkeypatch.setattr(g.time, "sleep", lambda *_a: None)
    page = {"deferred_count": 2, "deferred_refs": refs[2:], "provider_blocked": False}
    g._handle_provider_deferral("job-2", {"provider": "yahoo"}, page, 2)
    assert int(job["next_page_token"]) > 2


def test_connection_drop_shrinks_batch_and_caps_growth():
    pace = yi.ProviderPace(40)
    pace.connection_drop()
    assert pace.chunk == 20
    pace.connection_drop()
    assert pace.chunk == 5
    pace.connection_drop()
    assert pace.chunk == 1
    for _ in range(30):
        pace.success()
    assert pace.chunk <= 4


def test_login_limit_logs_in_once(monkeypatch):
    calls = {"n": 0}

    def boom(*_a, **_k):
        calls["n"] += 1
        raise yahoo_imap.classify_yahoo_app_error("[LIMIT] LOGIN Rate limit hit.", "secreta")

    monkeypatch.setattr(yi, "_open_mailbox_client", boom)
    monkeypatch.setattr(yi, "_existing_message_ids", lambda **_k: set())
    with pytest.raises(yi.ProviderThrottled):
        yi.sync_yahoo_page(
            account={"id": "acc-1", "workspace_id": "ws-1", "email": "usuario@yahoo.com"},
            app_password="sintetica",
            refs=["Inbox\x1f1"],
            offset=0,
        )
    assert calls["n"] == 1
