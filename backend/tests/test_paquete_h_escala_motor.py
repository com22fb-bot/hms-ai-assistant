"""Paquete H: descarga IMAP reanudable, escala y calidad de casos.

Todos los datos son sintéticos; no se conecta a buzones ni a bases reales.
"""
from __future__ import annotations

import imaplib
import json
import ssl
import threading
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.services import (
    case_engine,
    guided_import_job_service as g,
    motor_paquete_d as motor,
    oauth_storage,
    safe_case_classifier as sc,
    yahoo_imap,
    yahoo_import as yi,
)
from tests.fake_supabase import FakeSupabase
from tests import motor_legacy_world as mw


def _mail(uid: str) -> bytes:
    return (
        f"From: remitente@correo.example\r\n"
        f"To: usuario@yahoo.com\r\n"
        f"Subject: Mensaje sintetico {uid}\r\n"
        f"Date: Thu, 15 Oct 2026 12:00:00 +0000\r\n"
        f"Message-ID: <m-{uid}@correo.example>\r\n"
        f"Content-Type: text/plain; charset=utf-8\r\n\r\n"
        f"Contenido sintetico {uid}"
    ).encode()


class _Server:
    def __init__(self, uids=("1", "2", "3")):
        from tests.imap_fake import FakeImapServer

        self.base = FakeImapServer({u: _mail(u) for u in uids})
        self.connections: list[_Conn] = []
        self.fail_on: list[tuple[str, BaseException]] = []
        self.always_fail = False
        self.open_failures: list[BaseException] = []
        self.bad_uids: set[str] = set()
        self.dead_calls = 0

    def open(self, *args, **kwargs):
        if self.open_failures:
            raise self.open_failures.pop(0)
        conn = _Conn(self)
        self.connections.append(conn)
        return conn


class _Conn:
    def __init__(self, server: _Server):
        self.server = server
        self.dead = False
        self.selected = None
        self.selects: list[str] = []
        self.fetches: list[tuple[str, str]] = []

    def _check(self, phase: str):
        if self.dead:
            self.server.dead_calls += 1
            raise imaplib.IMAP4.abort("conexión cerrada")
        if self.server.always_fail and phase != "list":
            self.dead = True
            raise ssl.SSLEOFError("corte sintético")
        for i, (wanted, error) in enumerate(self.server.fail_on):
            if wanted == phase:
                self.server.fail_on.pop(i)
                self.dead = True
                raise error

    def list(self):
        self._check("list")
        return "OK", [
            rb'(\HasNoChildren \Inbox) "/" "INBOX"',
            rb'(\HasNoChildren \Sent) "/" "Sent"',
        ]

    def select(self, mailbox, readonly=False):
        assert readonly is True
        self._check("select")
        self.selected = mailbox.strip('"')
        self.selects.append(self.selected)
        return "OK", [b"1"]

    def uid(self, command, *args):
        if command == "SEARCH":
            self._check("search")
            return "OK", [b"2 10 3 1"]
        spec = str(args[-1]) if args else ""
        phase = "sections"
        if "BODYSTRUCTURE" in spec:
            phase = "structure"
        elif "HEADER.FIELDS" in spec:
            phase = "gate"
        self._check(phase)
        assert self.selected is not None
        ids = str(args[0])
        self.fetches.append((phase, ids))
        if ids in self.server.bad_uids or any(x in self.server.bad_uids for x in ids.split(",")):
            if "," not in ids:
                raise imaplib.IMAP4.error("UID sintético no disponible")
            remaining = [x for x in ids.split(",") if x not in self.server.bad_uids]
            return self.server.base.uid(command, ",".join(remaining), *args[1:])
        return self.server.base.uid(command, *args)

    def logout(self):
        self.dead = True
        return "BYE", []


@pytest.fixture
def imap_env(monkeypatch):
    server = _Server()
    db = FakeSupabase({"communication_messages": [], "communication_threads": []})
    sleeps: list[float] = []
    monkeypatch.setattr(yi, "_open_mailbox_client", server.open)
    monkeypatch.setattr(yi, "_prepare_imap_secret", lambda e, p, **k: (e, p))
    monkeypatch.setattr(yi, "OAuthStorage", lambda: SimpleNamespace(client=db))
    monkeypatch.setattr(yi, "_get_or_create_thread", lambda **kw: {"id": "thread-1"})
    monkeypatch.setattr(yi, "_imap_sleep", sleeps.append)
    monkeypatch.delenv("IMAP_RECONNECT_BACKOFF_SECONDS", raising=False)
    return SimpleNamespace(server=server, db=db, sleeps=sleeps)


def _sync(refs=None, session=None, exclude=None, offset=0, batch_size=80):
    refs = refs if refs is not None else [yahoo_imap.encode_yahoo_ref("INBOX", u) for u in ("3", "2", "1")]
    return yi.sync_yahoo_page(
        account={"id": "acc-1", "workspace_id": "ws-1", "email": "usuario@yahoo.com"},
        app_password="sintetica",
        refs=refs,
        offset=offset,
        batch_size=batch_size,
        imap_session=session,
        exclude=exclude,
    )


@pytest.mark.parametrize("error", [
    ssl.SSLEOFError("eof"),
    imaplib.IMAP4.abort("abort"),
    EOFError("eof"),
    ConnectionResetError("reset"),
    BrokenPipeError("pipe"),
    TimeoutError("timeout"),
    OSError("os"),
])
@pytest.mark.parametrize("phase", ["structure", "sections"])
def test_reconnects_and_retries_same_batch_in_same_folder(imap_env, error, phase):
    server = imap_env.server
    session: dict = {}
    first = server.open()
    first.select('"INBOX"', readonly=True)
    session.update(client=first, selected_folder="INBOX")
    server.fail_on.append((phase, error))

    result = _sync(session=session)

    assert result["inserted"] == 3
    assert result["errors"] == 0
    assert len(server.connections) == 2
    assert server.connections[1].selects == ["INBOX"]
    assert imap_env.sleeps == [2.0]
    assert server.dead_calls == 0
    assert session["client"] is server.connections[1]
    assert session["selected_folder"] == "INBOX"


def test_reconnects_when_selecting_folder_and_in_exclusion_gate(imap_env):
    server = imap_env.server
    server.fail_on.extend([
        ("select", ConnectionResetError("reset")),
        ("gate", ssl.SSLEOFError("eof")),
    ])
    result = _sync(exclude=["social"])
    assert result["inserted"] == 3
    assert result["errors"] == 0
    assert len(server.connections) == 3
    assert imap_env.sleeps == [2.0, 2.0]


def test_exhausted_reconnects_stop_without_per_message_fallback(imap_env, monkeypatch):
    server = imap_env.server
    server.fail_on.append(("structure", ssl.SSLEOFError("eof")))
    original_open = server.open

    def open_then_fail(*a, **k):
        conn = original_open(*a, **k)
        if len(server.connections) > 1:
            conn.dead = False
        return conn

    monkeypatch.setattr(yi, "_open_mailbox_client", open_then_fail)
    calls = {"single": 0}
    original_single = yi._fetch_uid_message

    def single(*a, **k):
        calls["single"] += 1
        return original_single(*a, **k)

    monkeypatch.setattr(yi, "_fetch_uid_message", single)

    original_batch = yi._fetch_uid_batch

    def always_disconnect(client, uids):
        client.dead = True
        raise imaplib.IMAP4.abort("corte persistente")

    monkeypatch.setattr(yi, "_fetch_uid_batch", always_disconnect)
    session: dict = {}
    result = _sync(session=session)

    assert result["connection_lost"] is True
    # Corte de conexión: los mensajes se difieren, no se cuentan como errores.
    assert result["errors"] == 0
    assert result["deferred_count"] == 3
    assert result["inserted"] == 0
    assert calls["single"] == 0
    assert imap_env.sleeps == [2.0, 5.0, 10.0, 30.0]
    assert "client" not in session
    assert original_batch is not always_disconnect


def test_configurable_backoff_and_reconnect_after_failed_login_network(imap_env, monkeypatch):
    monkeypatch.setenv("IMAP_RECONNECT_BACKOFF_SECONDS", "0.1,0.2,0.3")
    server = imap_env.server
    server.fail_on.append(("structure", BrokenPipeError("pipe")))
    original_open = server.open
    state = {"n": 0}

    def flaky(*a, **k):
        state["n"] += 1
        if state["n"] == 2:
            raise yahoo_imap.YahooImapError("red", code="network")
        return original_open(*a, **k)

    monkeypatch.setattr(yi, "_open_mailbox_client", flaky)
    result = _sync()
    assert result["inserted"] == 3
    assert imap_env.sleeps == [0.1, 0.2]


def test_live_connection_uses_per_message_fallback_only_for_missing_uid(imap_env):
    server = imap_env.server
    server.bad_uids.add("2")
    result = _sync()
    assert result["inserted"] == 2
    assert result["errors"] == 1
    assert not result.get("connection_lost")
    assert len(server.connections) == 1
    assert imap_env.sleeps == []


def test_inventory_is_newest_to_oldest_per_folder(imap_env):
    snap = yi.yahoo_initial_snapshot("usuario@yahoo.com", "sintetica", history_days=-1)
    decoded = [yahoo_imap.decode_yahoo_ref(r) for r in snap["yahoo_refs"]]
    assert decoded == [
        ("INBOX", "10"), ("INBOX", "3"), ("INBOX", "2"), ("INBOX", "1"),
        ("Sent", "10"), ("Sent", "3"), ("Sent", "2"), ("Sent", "1"),
    ]


def test_inventory_reconnects_instead_of_silently_skipping_folder(imap_env):
    imap_env.server.fail_on.append(("search", ssl.SSLEOFError("eof")))
    snap = yi.yahoo_initial_snapshot("usuario@yahoo.com", "sintetica", history_days=-1)
    assert snap["eligible_messages"] == 8
    assert len(imap_env.server.connections) == 2


# ---------------------------------------------------------------------------
# Trabajos: estado honesto, reanudación, estado ligero y concurrencia
# ---------------------------------------------------------------------------

ACCOUNT = {
    "id": "acc-1", "workspace_id": "ws-1", "provider": "yahoo",
    "email": "usuario@yahoo.com", "status": "active", "last_sync_at": None,
}


@pytest.fixture
def jobs_env(monkeypatch):
    refs = [yahoo_imap.encode_yahoo_ref("INBOX", str(i)) for i in range(1, 5)]
    db = FakeSupabase({
        "communication_accounts": [dict(ACCOUNT)],
        "communication_messages": [],
        "intelligent_cases": [],
        "gmail_sync_jobs": [{
            "id": "job-1", "account_id": "acc-1", "workspace_id": "ws-1",
            "status": "queued", "mode": "historical", "batch_size": 2,
            "next_page_token": None, "created_at": "2026-12-01T00:00:00+00:00",
            "unique_estimate": 4, "errors": 0,
            "metadata": {
                "guided_import": True, "guided_mode": "initial",
                "history_days": -1, "yahoo_refs": refs,
            },
        }],
    })

    class Storage:
        client = db

        def get_account(self, _id):
            return dict(db.tables["communication_accounts"][0])

    monkeypatch.setattr(g, "_storage", lambda: Storage())
    monkeypatch.setattr(g, "_yahoo_secret", lambda a: ("usuario@yahoo.com", "sintetica", False))
    monkeypatch.setattr(g, "apply_active_rules_to_unprocessed_messages", lambda **k: None)
    monkeypatch.setattr(g, "match_watch_rules_for_account", lambda **k: None)
    monkeypatch.setattr(g.time, "sleep", lambda *_: None)

    state = SimpleNamespace(db=db, fail=True, lost=False, calls=[], classify_calls=[])

    def page(**kw):
        state.calls.append(list(kw["refs"][kw["offset"]:kw["offset"] + kw["batch_size"]]))
        chunk = state.calls[-1]
        inserted = []
        errors = 0
        duplicates = 0
        stored = {m["external_message_id"] for m in db.tables["communication_messages"]}
        for ref in chunk:
            folder, uid = yahoo_imap.decode_yahoo_ref(ref)
            ext = f"yahoo:{folder}:{uid}"
            if ext in stored:
                duplicates += 1
            elif state.fail and uid in {"3", "4"}:
                errors += 1
            else:
                mid = f"msg-{uid}"
                db.tables["communication_messages"].append(
                    {"id": mid, "account_id": "acc-1", "external_message_id": ext}
                )
                inserted.append(mid)
        end = kw["offset"] + len(chunk)
        out = {
            "page_found": len(chunk), "inserted": len(inserted),
            "inserted_message_ids": inserted, "duplicates": duplicates,
            "errors": errors, "has_more": end < len(kw["refs"]),
            "next_page_token": str(end) if end < len(kw["refs"]) else None,
        }
        if state.lost and errors:
            out["connection_lost"] = True
        return out

    def classify(**kw):
        state.classify_calls.append(kw)
        ids = kw.get("message_ids")
        if ids is None:
            return {"found": 0, "processed": 0, "errors": 0}
        return {"found": len(ids), "processed": len(ids), "errors": 1 if "msg-1" in ids else 0}

    monkeypatch.setattr(g, "sync_yahoo_page", page)
    monkeypatch.setattr(g, "classify_pending_messages", classify)
    started: list[str] = []
    monkeypatch.setattr(g, "_start_thread", lambda job_id: started.append(job_id) or True)
    state.started = started
    return state


@pytest.mark.parametrize("lost", [False, True])
def test_incomplete_download_is_not_completed_and_resumes_missing_only(jobs_env, lost):
    env = jobs_env
    env.lost = lost
    g._run_job("job-1")
    job = env.db.tables["gmail_sync_jobs"][0]

    assert job["status"] == "failed"
    assert job["status"] in {"queued", "running", "paused", "interrupted", "completed", "failed", "cancelled"}
    assert job["metadata"]["partial"] is True
    assert job["metadata"]["resumable"] is True
    assert job["metadata"]["download_errors"] == 2
    assert job["metadata"]["classification_errors"] == 1
    assert job["last_error"].startswith("imap_connection_lost" if lost else "download_incomplete")
    assert "@" not in job["last_error"]
    assert env.db.tables["communication_accounts"][0]["last_sync_at"] is None

    status = g.get_guided_import_status(dict(ACCOUNT))
    assert status["needs_initial_import"] is True
    assert status["resumable"] is True
    assert status["phase"] == "failed"
    assert status["progress"]["download_errors"] == 2

    env.fail = False
    env.lost = False
    env.calls.clear()
    resumed = g.start_guided_import(account=dict(ACCOUNT), mode="initial")
    assert resumed["id"] == "job-1" and resumed["resumed"] is True
    assert resumed["metadata"]["yahoo_refs"] == [
        yahoo_imap.encode_yahoo_ref("INBOX", "4"),
        yahoo_imap.encode_yahoo_ref("INBOX", "3"),
    ]
    assert env.started == ["job-1"]

    g._run_job("job-1")
    job = env.db.tables["gmail_sync_jobs"][0]
    assert job["status"] == "completed"
    assert job["metadata"]["download_errors"] == 0
    assert len(env.db.tables["communication_messages"]) == 4
    assert env.db.tables["communication_accounts"][0]["last_sync_at"]
    with pytest.raises(ValueError, match="ya fue completada"):
        g.start_guided_import(account=dict(ACCOUNT), mode="initial")


def test_legacy_completed_job_with_missing_mail_can_resume(jobs_env):
    env = jobs_env
    job = env.db.tables["gmail_sync_jobs"][0]
    job.update(status="completed", errors=2, messages_found=4, messages_inserted=2, duplicates=0)
    for uid in ("1", "2"):
        env.db.tables["communication_messages"].append(
            {"id": f"msg-{uid}", "account_id": "acc-1", "external_message_id": f"yahoo:INBOX:{uid}"}
        )
    status = g.get_guided_import_status(dict(ACCOUNT))
    assert status["needs_initial_import"] is True
    assert status["resumable"] is True

    resumed = g.start_guided_import(account=dict(ACCOUNT), mode="initial")
    assert resumed["resumed"] is True
    assert len(resumed["metadata"]["yahoo_refs"]) == 2


def test_classification_errors_alone_do_not_make_download_incomplete(jobs_env):
    env = jobs_env
    env.fail = False
    g._run_job("job-1")
    job = env.db.tables["gmail_sync_jobs"][0]
    assert job["status"] == "completed"
    assert job["metadata"]["download_errors"] == 0
    assert job["metadata"]["classification_errors"] == 1


def test_status_and_start_responses_never_include_reference_arrays(jobs_env, monkeypatch):
    from app.api import guided_import as api

    env = jobs_env
    job = env.db.tables["gmail_sync_jobs"][0]
    job["status"] = "running"
    big = [yahoo_imap.encode_yahoo_ref("INBOX", str(i)) for i in range(20000)]
    job["metadata"].update({
        "yahoo_refs": big, "refs": big[:10], "imap_refs": big[:10],
        "icloud_refs": big[:10], "microsoft_refs": big[:10],
        "nested": {"other_refs": big[:10]},
    })
    status = g.get_guided_import_status(dict(ACCOUNT))
    encoded = json.dumps(status)
    assert "_refs" not in encoded and '"refs"' not in encoded
    assert len(encoded) < 4000
    assert status["active"]["status"] == "running"
    assert status["progress"]["expected"] == 4
    assert len(job["metadata"]["yahoo_refs"]) == 20000  # la BD conserva el inventario

    monkeypatch.setattr(api, "_mailbox_account", lambda: dict(ACCOUNT))
    response = api.import_start(api.ImportStartRequest(mode="initial"))
    assert "yahoo_refs" not in json.dumps(response)
    auto = api.import_auto()
    assert "yahoo_refs" not in json.dumps(auto)


def test_final_classification_sweep_drains_all_pending(jobs_env, monkeypatch):
    env = jobs_env
    env.fail = False
    remaining = {"n": 1230}
    rounds = []

    def classify(**kw):
        if kw.get("message_ids") is not None:
            return {"found": 0, "processed": 0}
        n = min(500, remaining["n"])
        remaining["n"] -= n
        rounds.append(n)
        return {"found": n, "processed": n}

    monkeypatch.setattr(g, "classify_pending_messages", classify)
    g._run_job("job-1")
    assert rounds == [500, 500, 230]
    assert env.db.tables["gmail_sync_jobs"][0]["cases_processed"] == 1230


def test_final_sweep_has_safety_limit(jobs_env, monkeypatch):
    env = jobs_env
    env.fail = False
    monkeypatch.setenv("IMPORT_FINAL_SWEEP_MAX_ROUNDS", "3")
    rounds = []

    def classify(**kw):
        if kw.get("message_ids") is not None:
            return {"processed": 0}
        rounds.append(1)
        return {"found": 500, "processed": 500}

    monkeypatch.setattr(g, "classify_pending_messages", classify)
    g._run_job("job-1")
    assert len(rounds) == 3


def test_counter_locks_are_per_job(monkeypatch):
    entered = threading.Event()
    release = threading.Event()

    def hold():
        with g._job_lock("job-a"):
            entered.set()
            release.wait(5)

    t = threading.Thread(target=hold)
    t.start()
    assert entered.wait(2)
    try:
        acquired_other = threading.Event()

        def other():
            with g._job_lock("job-b"):
                acquired_other.set()

        o = threading.Thread(target=other)
        o.start()
        o.join(2)
        assert acquired_other.is_set()

        acquired_same = threading.Event()

        def same():
            with g._job_lock("job-a"):
                acquired_same.set()

        s = threading.Thread(target=same)
        s.start()
        assert not acquired_same.wait(0.05)
    finally:
        release.set()
        t.join(2)
    s.join(2)
    assert acquired_same.is_set()
    assert "job-a" not in g._job_locks and "job-b" not in g._job_locks


def test_global_import_limit_queues_excess_jobs_in_order(monkeypatch):
    monkeypatch.setenv("MAX_CONCURRENT_IMPORT_JOBS", "2")
    release = threading.Event()
    lock = threading.Lock()
    started: list[str] = []
    active = {"now": 0, "max": 0}
    done = threading.Event()

    def run(job_id):
        with lock:
            started.append(job_id)
            active["now"] += 1
            active["max"] = max(active["max"], active["now"])
        release.wait(5)
        with lock:
            active["now"] -= 1
            if len(started) == 5 and active["now"] == 0:
                done.set()

    monkeypatch.setattr(g, "_run_job", run)
    try:
        for i in range(5):
            assert g._start_thread(f"q{i}") is True
        deadline = time.monotonic() + 2
        while len(started) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert sorted(started) == ["q0", "q1"]
        assert list(g._import_queue) == ["q2", "q3", "q4"]
        assert g._start_thread("q3") is False
    finally:
        release.set()
    assert done.wait(3)
    deadline = time.monotonic() + 2
    while g._active_import_slots[0] and time.monotonic() < deadline:
        time.sleep(0.01)
    assert active["max"] == 2
    assert started[2:] == ["q2", "q3", "q4"]
    assert not g._running_jobs

    monkeypatch.delenv("MAX_CONCURRENT_IMPORT_JOBS")
    assert g.max_concurrent_import_jobs() == 8


def test_cancel_removes_queued_import(jobs_env, monkeypatch):
    env = jobs_env
    with g._registry_lock:
        g._running_jobs.add("job-1")
        g._import_queue.append("job-1")
    try:
        result = g.cancel_guided_import(dict(ACCOUNT))
        assert result["cancelled_jobs"] == ["job-1"]
        assert env.db.tables["gmail_sync_jobs"][0]["status"] == "cancelled"
        assert "job-1" not in g._import_queue
    finally:
        with g._registry_lock:
            g._running_jobs.discard("job-1")
            if "job-1" in g._import_queue:
                g._import_queue.remove("job-1")


# ---------------------------------------------------------------------------
# Clientes Supabase y clasificación
# ---------------------------------------------------------------------------

class _UrlLike:
    def __str__(self):
        return "https://synthetic.supabase.co/"


def test_worker_client_converts_non_string_url(monkeypatch):
    import supabase
    import app.database.supabase as dbmod

    created = []

    def create_client(url, key, options=None):
        client = SimpleNamespace(url=url, key=key)
        created.append(client)
        return client

    monkeypatch.setattr(supabase, "create_client", create_client)
    monkeypatch.setattr(dbmod, "_keep_admin_on_service_key", lambda c: None)
    base = SimpleNamespace(supabase_url=_UrlLike(), supabase_key="synthetic-key")
    worker = sc._make_worker_client(base)
    assert worker is not base
    assert worker.url == "https://synthetic.supabase.co/"
    assert worker.key == "synthetic-key"
    assert sc._make_worker_client(SimpleNamespace()) is not None
    fake = SimpleNamespace()
    assert sc._make_worker_client(fake) is fake


def test_release_message_claim_writes_unreviewed():
    db = FakeSupabase({"communication_messages": [{
        "id": "m1", "case_processed": False,
        "triage_category": "classifying", "triage_reason": "token-1",
    }]})
    assert sc._release_message_claim(db, "m1", "token-1") is True
    row = db.tables["communication_messages"][0]
    assert row["triage_category"] == "unreviewed"
    assert row["triage_reason"] is None


def test_oauth_storage_reuses_default_client_but_not_explicit(monkeypatch):
    import app.database.supabase as dbmod

    created = []

    def get_supabase_client():
        client = object()
        created.append(client)
        return client

    get_supabase_client.__module__ = "app.database.supabase"
    monkeypatch.setattr(dbmod, "get_supabase_client", get_supabase_client)
    monkeypatch.setattr(oauth_storage, "_shared_client", None)
    monkeypatch.setattr(oauth_storage, "_shared_client_key", None)
    monkeypatch.delenv("OAUTH_STORAGE_REUSE_CLIENT", raising=False)

    clients = []
    threads = [
        threading.Thread(target=lambda: clients.append(oauth_storage.OAuthStorage().client))
        for _ in range(8)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(created) == 1
    assert all(c is created[0] for c in clients)

    explicit = object()
    assert oauth_storage.OAuthStorage(explicit).client is explicit

    monkeypatch.setenv("OAUTH_STORAGE_REUSE_CLIENT", "false")
    assert oauth_storage.OAuthStorage().client is not created[0]


def _recent(days=1):
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


def _classify(monkeypatch, db, **kwargs):
    class Storage:
        client = db

        def get_account(self, account_id):
            return next(dict(a) for a in db.tables["communication_accounts"] if a["id"] == account_id)

    monkeypatch.setattr(oauth_storage, "OAuthStorage", lambda *a, **k: Storage())
    monkeypatch.setenv("BATCH_CLASSIFY_ENABLED", "true")
    monkeypatch.setenv("BATCH_CLASSIFY_COMMIT_WORKERS", "1")
    return sc.classify_pending_messages(account_id=mw.A1, workspace_id=mw.W1, **kwargs)


def _request(mid, thread=None, days=1):
    return mw.msg(
        mid, mw.A1, "Cliente <cliente@empresa.example>",
        f"Solicitud urgente de cotización {thread or mid}",
        "¿Me puedes enviar la cotización hoy? Necesito que confirmes el pedido.",
        _recent(days), thread=thread,
    )


def test_classification_reuses_preloaded_cases_after_creating_case(monkeypatch):
    messages = [
        _request("m1", thread="t-shared", days=3),
        _request("m2", thread="t-shared", days=2),
        _request("m3", thread="t-shared", days=1),
    ]
    db = mw.world(messages)
    direct = []
    original = case_engine._find_case_for_message

    def spy(**kw):
        direct.append(kw.get("thread_id"))
        return original(**kw)

    monkeypatch.setattr(case_engine, "_find_case_for_message", spy)
    result = _classify(monkeypatch, db)
    assert result["errors"] == 0
    assert result["created_cases"] == 1
    assert result["linked_cases"] == 2
    assert direct == []
    assert len({mw.link_of(db, m["id"]) for m in messages}) == 1


def test_preload_finds_cases_beyond_first_200(monkeypatch):
    cases = [
        mw.case_row(f"c{i}", thread=f"t-old-{i}", title=f"Caso distinto {i}")
        for i in range(250)
    ]
    target = mw.case_row(
        "c-target", thread="t-target", title="Solicitud urgente de cotización t-target",
        status="waiting_external", opened_at=_recent(3), last_activity_at=_recent(3),
        requester="cliente@empresa.example",
    )
    cases.append(target)
    foreign = mw.case_row(
        "c-foreign", account=mw.B1, workspace=mw.W2, thread="t-target",
        title="Solicitud urgente de cotización t-target",
    )
    cases.insert(0, foreign)
    db = mw.world([_request("m1", thread="t-target"), _request("m2", thread="t-new")], cases)

    result = _classify(monkeypatch, db)
    assert result["errors"] == 0
    assert mw.link_of(db, "m1") == "c-target"
    assert mw.link_of(db, "m2") != "c-foreign"


# ---------------------------------------------------------------------------
# K3 e historial
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("body", [
    "Aquí está el documento https://example.com/archivo?id=1&ver=2",
    "Consulta www.example.com/pagina?x=1",
    "Archivo: http://example.com/a?b",
    "Se envía el documento.\n¿Quieres navegar más rápido? Obtén el nuevo Internet Explorer 8 con Yahoo! México",
    "Documento adjunto\nObtén el nuevo Internet Explorer 8 ¿Listo?",
    "Gracias.\n> ¿Puedes enviar el archivo?\n> Quedo en espera",
    "Documento enviado.\n-----Original Message-----\n¿Me confirmas la reunión?",
    "Documento enviado.\nEl 3 de mayo de 2010, Persona escribió:\n¿Puedes confirmar?",
    "Documento enviado.\nOn Monday, Person wrote:\nCould you send it?",
    "Documento enviado.\nDe: Persona <persona@example.com>\nEnviado: lunes\nAsunto: Duda\n¿Puedes confirmar?",
])
def test_k3_ignores_urls_footers_and_quoted_text(body):
    assert motor.outbound_requests_action("Documento", body) is False


@pytest.mark.parametrize("subject,body", [
    ("Seguimiento", "Sí lo recibimos"),
    ("Recordatorio", "Recibido, gracias"),
    ("Reporte diario - seguimiento", "Se anexa reporte"),
    ("Reporte", "Se anexa el reporte diario. Saludos."),
])
def test_k3_simple_acknowledgements_are_informational(subject, body):
    message = {
        "subject": subject, "body_text": body, "direction": "outbound",
        "recipients": [{"email": "otra@example.com"}],
    }
    category, _score, _reason, actionable = motor.classify_outbound_k3(message, existing_case=None)
    assert category == "informational"
    assert actionable is False


@pytest.mark.parametrize("body", [
    "¿Puedes revisar el documento? https://example.com/a?b=1",
    "Recibido, gracias. Por favor confirma la fecha.",
    "Se anexa reporte. ¿Me confirmas que está completo?",
    "Favor de enviar la factura.\n> texto citado",
])
def test_k3_keeps_real_requests(body):
    assert motor.outbound_requests_action("Documento", body) is True


def test_k3_cleanup_is_reversible(monkeypatch):
    monkeypatch.setenv("MOTOR_K3_CLEAN_TEXT_ENABLED", "false")
    assert motor.outbound_requests_action("Documento", "Ver https://example.com/a?b=1") is True


def test_historical_backfill_archives_old_messages_and_keeps_recent(monkeypatch):
    old = _request("old", days=400)
    recent = _request("recent", days=10)
    db = mw.world([old, recent])
    monkeypatch.delenv("HISTORICAL_ACTIVE_CASE_DAYS", raising=False)

    result = _classify(monkeypatch, db, historical_backfill=True)

    assert result["errors"] == 0
    rows = {m["id"]: m for m in db.tables["communication_messages"]}
    assert rows["old"]["case_processed"] is True
    assert rows["old"]["triage_category"] == "informational"
    assert "Archivo histórico" in rows["old"]["triage_reason"]
    assert rows["old"]["body_text"] == old["body_text"]
    assert mw.link_of(db, "old") is None
    assert mw.link_of(db, "recent") is not None


def test_historical_window_does_not_change_normal_classification_and_is_reversible(monkeypatch):
    db = mw.world([_request("old1")])
    db.tables["communication_messages"][0]["received_at"] = _recent(400)
    _classify(monkeypatch, db)
    assert mw.link_of(db, "old1") is not None

    monkeypatch.setenv("HISTORICAL_ACTIVE_CASE_DAYS", "0")
    db2 = mw.world([_request("old2", days=400)])
    _classify(monkeypatch, db2, historical_backfill=True)
    assert mw.link_of(db2, "old2") is not None

    monkeypatch.setenv("HISTORICAL_ACTIVE_CASE_DAYS", "30")
    assert sc.is_historical_archive_message({"received_at": _recent(31)}) is True
    assert sc.is_historical_archive_message({"received_at": _recent(29)}) is False


def test_only_unlimited_historical_jobs_enable_archive(jobs_env):
    env = jobs_env
    env.fail = False
    g._run_job("job-1")
    assert env.classify_calls
    assert all(call.get("historical_backfill") is True for call in env.classify_calls)

    assert g._historical_classifier_kwargs({
        "mode": "historical", "metadata": {"guided_mode": "initial", "history_days": 183},
    }) == {}
    assert g._historical_classifier_kwargs({
        "mode": "incremental", "metadata": {"guided_mode": "incremental"},
    }) == {}
