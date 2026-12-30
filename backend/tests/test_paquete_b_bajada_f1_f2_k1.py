"""Pruebas reproducibles del Paquete B: 9. F1 + 10. F2 + 11. K1.

Solo usa mocks/fixtures locales; nunca conecta a buzones reales ni a Supabase.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from unittest import mock

import pytest

from app.services import account_lifecycle as lc
from app.services import gmail_full_sync as gfs
from app.services import gmail_import_inventory as gi
from app.services import guided_import_job_service as guided
from app.services import imap_structure as ims
from app.services import microsoft_import as mi
from app.services import yahoo_import as yi
from app.services.yahoo_imap import encode_yahoo_ref


# ==================================================================== helpers
def _plain_struct_and_body(uid: str, subject: str, sender: str = "aviso@banco.test", body: str = "Hola"):
    hdr = (
        f"From: {sender}\r\n"
        f"To: usuario@correo.test\r\n"
        f"Subject: {subject}\r\n"
        f"Date: Thu, 15 Oct 2026 12:00:00 +0000\r\n"
        f"Message-ID: <m-{uid}@correo.test>\r\n\r\n"
    ).encode("utf-8")
    body_b = body.encode("utf-8")
    struct_item = (
        f'1 (UID {uid} FLAGS (\\Seen) BODYSTRUCTURE ("TEXT" "PLAIN" ("CHARSET" "UTF-8") NIL NIL "7BIT" {len(body_b)} 1) '
        f'BODY[HEADER] {{{len(hdr)}}}'.encode("utf-8"),
        hdr,
    )
    part_item = (
        f"1 (UID {uid} BODY[1] {{{len(body_b)}}}".encode("utf-8"),
        body_b,
    )
    return struct_item, part_item


def _alt_struct_and_bodies(uid: str, subject: str):
    hdr = (
        f"From: info@tienda.test\r\n"
        f"To: usuario@correo.test\r\n"
        f"Subject: {subject}\r\n"
        f"Date: Thu, 15 Oct 2026 12:00:00 +0000\r\n"
        f"Message-ID: <alt-{uid}@correo.test>\r\n\r\n"
    ).encode("utf-8")
    plain_b = f"Texto plano {uid}".encode("utf-8")
    html_b = f"<p>HTML {uid}</p>".encode("utf-8")
    struct_item = (
        f'1 (UID {uid} FLAGS (\\Seen) BODYSTRUCTURE '
        f'(("TEXT" "PLAIN" ("CHARSET" "UTF-8") NIL NIL "7BIT" {len(plain_b)} 1)'
        f'("TEXT" "HTML" ("CHARSET" "UTF-8") NIL NIL "7BIT" {len(html_b)} 1) "ALTERNATIVE") '
        f'BODY[HEADER] {{{len(hdr)}}}'.encode("utf-8"),
        hdr,
    )
    parts_items = [
        (f"1 (UID {uid} BODY[1] {{{len(plain_b)}}}".encode("utf-8"), plain_b),
        (f" BODY[2] {{{len(html_b)}}}".encode("utf-8"), html_b),
        b")",
    ]
    return struct_item, parts_items


class _FakeTable:
    def __init__(self, db, name):
        self.db = db
        self.name = name
        self._op = "select"
        self._payload = None
        self._filters = {}

    def select(self, *_a, **_k):
        self._op = "select"
        return self

    def eq(self, col, val):
        self._filters[col] = val
        return self

    def in_(self, col, vals):
        self._filters[f"in:{col}"] = list(vals)
        return self

    def limit(self, *_a):
        return self

    def update(self, payload):
        self._op = "update"
        self._payload = payload
        return self

    def insert(self, payload):
        self._op = "insert"
        self._payload = payload
        return self

    def upsert(self, payload, on_conflict=None, ignore_duplicates=False, **_kw):
        self._op = "upsert"
        self._payload = payload
        self._conflict = [c.strip() for c in on_conflict.split(",")]
        self._ignore = ignore_duplicates
        return self

    def execute(self):
        self.db.calls.append((self.name, self._op, self._payload))
        if self._op == "upsert":
            rows = self._payload if isinstance(self._payload, list) else [self._payload]
            table = self.db.tables.setdefault(self.name, [])
            created = []
            for row in rows:
                found = next((r for r in table if all(r.get(c) == row.get(c) for c in self._conflict)), None)
                if found is not None:
                    if not self._ignore:
                        found.update(row)
                        created.append(found)
                    continue
                self.db.seq += 1
                item = dict(row)
                item["id"] = f"{self.name}-{self.db.seq}"
                table.append(item)
                created.append(item)
            return type("R", (), {"data": created})()
        if self._op == "insert":
            rows = self._payload if isinstance(self._payload, list) else [self._payload]
            created = []
            for row in rows:
                self.db.seq += 1
                item = dict(row)
                item["id"] = f"{self.name}-{self.db.seq}"
                self.db.tables.setdefault(self.name, []).append(item)
                created.append(item)
            return type("R", (), {"data": created})()
        if self._op == "select":
            rows = list(self.db.tables.get(self.name, []))
            for k, v in self._filters.items():
                if k.startswith("in:"):
                    col = k[3:]
                    rows = [r for r in rows if r.get(col) in v]
                else:
                    rows = [r for r in rows if r.get(k) == v]
            return type("R", (), {"data": rows})()
        return type("R", (), {"data": []})()


class _FakeDB:
    def __init__(self, initial=None):
        self.tables = {k: list(v) for k, v in (initial or {}).items()}
        self.calls = []
        self.seq = 0

    def table(self, name):
        return _FakeTable(self, name)


class _FakeStorage:
    def __init__(self, db, account=None):
        self.client = db
        self._account = account

    def get_account(self, _account_id):
        return self._account


# ==================================================================== 9. F1
class TestF1AllFoldersAndSpamTrashNoEngine:
    def test_f1_imap_snapshot_all_folders_except_drafts_and_readonly(self):
        select_calls = []

        class _Imap:
            def list(self):
                return "OK", [
                    rb'(\HasNoChildren \Inbox) "/" "INBOX"',
                    rb'(\HasNoChildren \Sent) "/" "Sent"',
                    rb'(\HasNoChildren) "/" "Bancos"',
                    rb'(\HasNoChildren) "/" "Archive"',
                    rb'(\HasNoChildren \Drafts) "/" "Drafts"',
                    rb'(\HasNoChildren \Junk) "/" "Bulk Mail"',
                    rb'(\HasNoChildren \Trash) "/" "Trash"',
                    rb'(\Noselect \HasChildren) "/" "[Gmail]"',
                    rb'(\HasNoChildren \All) "/" "[Gmail]/All Mail"',
                ]

            def select(self, mailbox, readonly=False):
                select_calls.append((mailbox, readonly))
                self.current = mailbox.strip('"')
                return "OK", [b"1"]

            def uid(self, cmd, _charset, *criteria):
                assert cmd == "SEARCH"
                if "UNSEEN" in criteria:
                    return "OK", [b"10"]
                mapping = {
                    "INBOX": b"10 11",
                    "Sent": b"20",
                    "Bancos": b"30",
                    "Archive": b"31",
                    "Drafts": b"40",
                    "Bulk Mail": b"50",
                    "Trash": b"60",
                    "[Gmail]/All Mail": b"99",
                }
                return "OK", [mapping.get(self.current, b"")]

            def logout(self):
                pass

        with mock.patch.object(yi, "_open_mailbox_client", return_value=_Imap()),              mock.patch.dict(os.environ, {"IMPORT_ALL_FOLDERS_ENABLED": "true", "IMPORT_SPAM_TRASH_NO_ENGINE_ENABLED": "true"}):
            snap = yi.yahoo_initial_snapshot("user@yahoo.com", "abcdefghijklmnop", history_days=90)

        # Estricto solo lectura en cada select
        assert select_calls
        assert all(ro is True for _, ro in select_calls)
        selected_names = [m.strip('"') for m, _ in select_calls]
        assert "[Gmail]" not in selected_names
        assert "[Gmail]/All Mail" not in selected_names

        refs = snap["yahoo_refs"]
        # Borradores nunca se descargan
        assert not any(r.startswith("Drafts") for r in refs)
        # Todas las demás carpetas sí se incluyen (incluye personalizadas + spam/papelera)
        assert encode_yahoo_ref("INBOX", "10") in refs
        assert encode_yahoo_ref("Sent", "20") in refs
        assert encode_yahoo_ref("Bancos", "30") in refs
        assert encode_yahoo_ref("Archive", "31") in refs
        assert encode_yahoo_ref("Bulk Mail", "50") in refs
        assert encode_yahoo_ref("Trash", "60") in refs
        assert snap["breakdown"]["other_folders"] == 2
        assert snap["breakdown"]["spam_trash_no_engine"] == 2

        # Reversibilidad por banderas
        with mock.patch.object(yi, "_open_mailbox_client", return_value=_Imap()),              mock.patch.dict(os.environ, {"IMPORT_ALL_FOLDERS_ENABLED": "false", "IMPORT_SPAM_TRASH_NO_ENGINE_ENABLED": "false"}):
            snap_off = yi.yahoo_initial_snapshot("user@yahoo.com", "abcdefghijklmnop", history_days=90)
        assert snap_off["yahoo_refs"] == [
            # Paquete H: de más reciente a más antiguo.
            encode_yahoo_ref("INBOX", "11"),
            encode_yahoo_ref("INBOX", "10"),
            encode_yahoo_ref("Sent", "20"),
        ]

    def test_f1_imap_spam_and_trash_saved_without_triggering_engine(self):
        msgs = {
            "10": _plain_struct_and_body("10", "Estado de cuenta"),
            "30": _plain_struct_and_body("30", "Factura luz"),
            "50": _plain_struct_and_body("50", "Oferta spam"),
            "60": _plain_struct_and_body("60", "Correo borrado"),
        }

        class _Imap:
            def list(self):
                return "OK", [
                    rb'(\Inbox) "/" "INBOX"',
                    b'() "/" "Bancos"',
                    rb'(\Junk) "/" "Bulk Mail"',
                    rb'(\Trash) "/" "Trash"',
                ]

            def select(self, mailbox, readonly=False):
                assert readonly is True
                return "OK", [b"1"]

            def uid(self, cmd, ids, spec):
                assert cmd == "FETCH"
                out = []
                for uid in str(ids).split(","):
                    st, pt = msgs[uid]
                    if "BODYSTRUCTURE" in spec:
                        out.extend([st, b")"])
                    else:
                        out.extend([pt, b")"])
                return "OK", out

            def logout(self):
                pass

        db = _FakeDB()
        refs = [
            encode_yahoo_ref("INBOX", "10"),
            encode_yahoo_ref("Bancos", "30"),
            encode_yahoo_ref("Bulk Mail", "50"),
            encode_yahoo_ref("Trash", "60"),
        ]
        with mock.patch.object(yi, "OAuthStorage", lambda: _FakeStorage(db)),              mock.patch.object(yi, "_open_mailbox_client", return_value=_Imap()),              mock.patch.object(yi, "_prepare_imap_secret", lambda e, p, **k: (e, p)):
            res = yi.sync_yahoo_page(
                account={"id": "acc-1", "email": "user@yahoo.com"},
                app_password="p",
                refs=refs,
                offset=0,
            )

        assert res["inserted"] == 4
        assert len(res["inserted_message_ids"]) == 2  # solo INBOX + Bancos van al motor
        assert res["no_engine_inserted"] == 2
        assert len(res["no_engine_message_ids"]) == 2

        saved = {r["external_message_id"]: r for r in db.tables["communication_messages"]}
        assert saved["yahoo:INBOX:10"]["case_processed"] is False
        assert saved["yahoo:Bancos:30"]["case_processed"] is False
        assert saved["yahoo:Bulk Mail:50"]["case_processed"] is True
        assert saved["yahoo:Trash:60"]["case_processed"] is True

    def test_f1_microsoft_all_folders_except_drafts_and_spam_trash_no_engine(self):
        account = {"id": "acc-ms", "email": "u@outlook.com", "provider": "microsoft"}

        def fake_graph_get(_acc, url, params=None):
            if url.endswith("/me/mailFolders"):
                return {
                    "value": [
                        {"id": "f-inbox", "displayName": "Inbox"},
                        {"id": "f-sent", "displayName": "Sent Items"},
                        {"id": "f-draft", "displayName": "Drafts"},
                        {"id": "f-fact", "displayName": "Facturas"},
                        {"id": "f-junk", "displayName": "Junk Email"},
                        {"id": "f-trash", "displayName": "Deleted Items"},
                    ]
                }
            if "/mailFolders/f-inbox/messages" in url:
                return {"value": [{"id": "m-in"}]}
            if "/mailFolders/f-sent/messages" in url:
                return {"value": [{"id": "m-sent"}]}
            if "/mailFolders/f-draft/messages" in url:
                return {"value": [{"id": "m-draft"}]}
            if "/mailFolders/f-fact/messages" in url:
                return {"value": [{"id": "m-fact"}]}
            if "/mailFolders/f-junk/messages" in url:
                return {"value": [{"id": "m-junk"}]}
            if "/mailFolders/f-trash/messages" in url:
                return {"value": [{"id": "m-trash"}]}
            if "/mailFolders/inbox/messages" in url:
                return {"@odata.count": 1, "value": []}
            msg_id = url.rsplit("/", 1)[-1]
            return {
                "id": msg_id,
                "subject": f"Asunto {msg_id}",
                "from": {"emailAddress": {"name": "Remitente", "address": "r@test.com"}},
                "toRecipients": [{"emailAddress": {"name": "U", "address": "u@outlook.com"}}],
                "receivedDateTime": "2026-10-15T12:00:00Z",
                "isRead": True,
                "body": {"contentType": "text", "content": f"Cuerpo {msg_id}"},
                "bodyPreview": f"Cuerpo {msg_id}",
                "conversationId": f"conv-{msg_id}",
                "internetMessageId": f"<{msg_id}@test.com>",
                "hasAttachments": False,
                "internetMessageHeaders": [],
            }

        db = _FakeDB()
        with mock.patch.object(mi, "_graph_get_with_refresh", side_effect=fake_graph_get),              mock.patch.object(mi, "OAuthStorage", lambda: _FakeStorage(db)):
            snap = mi.microsoft_initial_snapshot(account, history_days=90)
            refs = snap["microsoft_refs"]
            assert "inbox|m-in" in refs
            assert "sent|m-sent" in refs
            assert "other|m-fact" in refs
            assert "spam|m-junk" in refs
            assert "trash|m-trash" in refs
            assert not any("m-draft" in r for r in refs)
            assert snap["excluded"]["drafts"] == 1

            res = mi.sync_microsoft_page(account=account, refs=refs, offset=0)

        assert res["inserted"] == 5
        assert len(res["inserted_message_ids"]) == 3  # inbox + sent + other
        assert res["no_engine_inserted"] == 2  # spam + trash
        saved = {r["external_message_id"]: r for r in db.tables["communication_messages"]}
        assert saved["microsoft:inbox:m-in"]["case_processed"] is False
        assert saved["microsoft:other:m-fact"]["case_processed"] is False
        assert saved["microsoft:spam:m-junk"]["case_processed"] is True
        assert saved["microsoft:trash:m-trash"]["case_processed"] is True

        # F2: escritura en lote (1 solo INSERT para los 5 mensajes)
        msg_inserts = [c for c in db.calls if c[0] == "communication_messages" and c[1] == "upsert"]
        assert len(msg_inserts) == 1
        assert isinstance(msg_inserts[0][2], list) and len(msg_inserts[0][2]) == 5

    def test_f1_gmail_spam_trash_saved_without_engine(self):
        list_kwargs = []

        class _Exec:
            def __init__(self, payload):
                self._payload = payload

            def execute(self, **_k):
                return self._payload

        class _Messages:
            def list(self, **kw):
                list_kwargs.append(kw)
                return _Exec({"messages": [{"id": "g-spam"}, {"id": "g-trash"}, {"id": "g-inbox"}]})

            def get(self, userId, id, format):
                label_map = {"g-spam": ["SPAM"], "g-trash": ["TRASH"], "g-inbox": ["INBOX"]}
                return _Exec({
                    "id": id,
                    "threadId": f"th-{id}",
                    "labelIds": label_map[id],
                    "snippet": f"Snippet {id}",
                    "payload": {
                        "headers": [
                            {"name": "Subject", "value": f"Asunto {id}"},
                            {"name": "From", "value": "sender@example.com"},
                            {"name": "To", "value": "u@gmail.com"},
                            {"name": "Date", "value": "Thu, 15 Oct 2026 12:00:00 +0000"},
                        ],
                        "mimeType": "text/plain",
                        "body": {"data": "SG9sYQ=="},
                    },
                })

        class _Users:
            def messages(self):
                return _Messages()

        class _Service:
            def users(self):
                return _Users()

        now = datetime(2026, 10, 20, 12, 0, tzinfo=timezone.utc)
        with mock.patch.object(gi, "_service", return_value=_Service()):
            snap = gi.initial_import_snapshot(mock.MagicMock(), cutoff_at=now, history_days=90)
        assert "(in:spam OR in:trash) -in:drafts" in snap["spam_trash_query"]

        db = _FakeDB()
        account = {"id": "acc-g", "email": "u@gmail.com", "provider": "google"}
        with mock.patch.object(gfs, "build", return_value=_Service()),              mock.patch.object(gfs, "OAuthStorage", lambda: _FakeStorage(db, account=account)):
            res = gfs.sync_gmail_page(
                credentials=mock.MagicMock(),
                account_id="acc-g",
                query=snap["spam_trash_query"],
                exclude=[],
                include_spam_trash=True,
            )

        assert list_kwargs[-1].get("includeSpamTrash") is True
        assert res["inserted"] == 3
        assert len(res["inserted_message_ids"]) == 1  # solo g-inbox
        assert res["no_engine_inserted"] == 2  # g-spam + g-trash
        saved = {r["external_message_id"]: r for r in db.tables["communication_messages"]}
        assert saved["g-inbox"]["case_processed"] is False
        assert saved["g-spam"]["case_processed"] is True
        assert saved["g-trash"]["case_processed"] is True

        # F2: escritura en lote (1 solo INSERT para los 3 mensajes)
        msg_inserts = [c for c in db.calls if c[0] == "communication_messages" and c[1] == "upsert"]
        assert len(msg_inserts) == 1
        assert isinstance(msg_inserts[0][2], list) and len(msg_inserts[0][2]) == 3




    def test_f1_guided_job_gmail_runs_spam_trash_phase_without_classifying_it(self, monkeypatch):
        job_state = {
            "id": "job-g1",
            "account_id": "acc-g",
            "workspace_id": "ws-g",
            "status": "queued",
            "batch_size": 50,
            "query": "before:100 -in:spam -in:trash -in:drafts",
            "next_page_token": None,
            "metadata": {
                "guided_import": True,
                "spam_trash_query": "before:100 (in:spam OR in:trash) -in:drafts",
            },
        }
        sync_calls = []
        classified_ids = []

        class _Chain:
            def __getattr__(self, _):
                return lambda *a, **k: self

        class _S:
            client = _Chain()

            def get_account(self, _):
                return {"id": "acc-g", "workspace_id": "ws-g", "provider": "google", "email": "u@gmail.com"}

        monkeypatch.setattr(guided, "_job", lambda _id: dict(job_state))
        monkeypatch.setattr(guided, "_update_job", lambda _id, vals: job_state.update(vals) or dict(job_state))
        monkeypatch.setattr(guided, "_storage", lambda: _S())
        monkeypatch.setattr(guided, "apply_active_rules_to_unprocessed_messages", lambda **k: None)
        monkeypatch.setattr(guided, "match_watch_rules_for_account", lambda **k: None)
        monkeypatch.setattr(guided, "_notify_or_suppress", lambda **k: None)

        def fake_sync(**kw):
            sync_calls.append((kw["query"], kw.get("include_spam_trash")))
            if kw.get("include_spam_trash"):
                return {
                    "page_found": 2,
                    "inserted": 2,
                    "inserted_message_ids": [],
                    "no_engine_inserted": 2,
                    "no_engine_message_ids": ["spam-1", "trash-1"],
                    "duplicates": 0,
                    "errors": 0,
                    "next_page_token": None,
                    "has_more": False,
                }
            return {
                "page_found": 1,
                "inserted": 1,
                "inserted_message_ids": ["normal-1"],
                "no_engine_inserted": 0,
                "no_engine_message_ids": [],
                "duplicates": 0,
                "errors": 0,
                "next_page_token": None,
                "has_more": False,
            }

        def fake_classify(**kw):
            ids = kw.get("message_ids") or []
            classified_ids.extend(ids)
            return {"processed": len(ids), "created_cases": 0, "linked_cases": 0, "errors": 0}

        monkeypatch.setattr(guided, "sync_gmail_page", fake_sync)
        monkeypatch.setattr(guided, "classify_pending_messages", fake_classify)
        with mock.patch("app.api.auth.get_google_credentials_for_account", return_value=mock.MagicMock()):
            guided._run_job("job-g1")

        assert job_state["status"] == "completed"
        assert len(sync_calls) == 2
        assert sync_calls[0][1] is False
        assert sync_calls[1][1] is True
        assert classified_ids == ["normal-1"]
        assert "spam-1" not in classified_ids
        assert "trash-1" not in classified_ids
        assert job_state["metadata"].get("no_engine_inserted") == 2


# ==================================================================== 10. F2
class TestF2SpeedBatchingAndConnectionReuse:
    def test_f2_imap_batch_sections_reduces_roundtrips(self):
        plain_uids = [str(100 + i) for i in range(10)]
        alt_uids = [str(200 + i) for i in range(10)]
        all_uids = plain_uids + alt_uids
        plain_data = {u: _plain_struct_and_body(u, f"Plain {u}", body=f"Cuerpo {u}") for u in plain_uids}
        alt_data = {u: _alt_struct_and_bodies(u, f"Alt {u}") for u in alt_uids}

        class _CountingImap:
            def __init__(self):
                self.fetch_calls = []

            def uid(self, cmd, ids, spec):
                assert cmd == "FETCH"
                self.fetch_calls.append((ids, spec))
                out = []
                for u in str(ids).split(","):
                    if "BODYSTRUCTURE" in spec:
                        st = plain_data[u][0] if u in plain_data else alt_data[u][0]
                        out.extend([st, b")"])
                    elif u in plain_data:
                        out.extend([plain_data[u][1], b")"])
                    else:
                        out.extend(alt_data[u][1])
                return "OK", out

        # Con F2 activado: 1 fetch de estructuras + 2 fetches agrupados de secciones = 3 roundtrips
        client_batch = _CountingImap()
        with mock.patch.dict(os.environ, {"IMAP_BATCH_SECTIONS_ENABLED": "true"}):
            got_batch = yi._fetch_uid_batch(client_batch, all_uids)
        assert len(got_batch) == 20
        assert len(client_batch.fetch_calls) == 3
        assert got_batch["100"].body_text == "Cuerpo 100"
        assert "Texto plano 200" in got_batch["200"].body_text
        assert "<p>HTML 200</p>" in got_batch["200"].body_html

        # Reversibilidad: con IMAP_BATCH_SECTIONS_ENABLED=false cae a 1 + 20 = 21 roundtrips
        client_legacy = _CountingImap()
        with mock.patch.dict(os.environ, {"IMAP_BATCH_SECTIONS_ENABLED": "false"}):
            got_legacy = yi._fetch_uid_batch(client_legacy, all_uids)
        assert len(got_legacy) == 20
        assert len(client_legacy.fetch_calls) == 21

    def test_f2_imap_connection_reused_across_pages_and_closed_at_end(self):
        opens = 0
        logouts = 0
        msgs = {str(i): _plain_struct_and_body(str(i), f"S{i}") for i in range(1, 7)}

        class _Imap:
            def select(self, mailbox, readonly=False):
                return "OK", [b"1"]

            def uid(self, cmd, ids, spec):
                out = []
                for u in str(ids).split(","):
                    st, pt = msgs[u]
                    out.extend([st, b")"] if "BODYSTRUCTURE" in spec else [pt, b")"])
                return "OK", out

            def logout(self):
                nonlocal logouts
                logouts += 1

        def fake_open(*_a, **_k):
            nonlocal opens
            opens += 1
            return _Imap()

        db = _FakeDB()
        refs = [encode_yahoo_ref("INBOX", str(i)) for i in range(1, 7)]
        session = {}
        with mock.patch.object(yi, "OAuthStorage", lambda: _FakeStorage(db)),              mock.patch.object(yi, "_open_mailbox_client", side_effect=fake_open),              mock.patch.object(yi, "_prepare_imap_secret", lambda e, p, **k: (e, p)),              mock.patch.dict(os.environ, {"IMAP_REUSE_CONNECTION_ENABLED": "true"}):
            for offset in (0, 2, 4):
                r = yi.sync_yahoo_page(
                    account={"id": "acc-r", "email": "u@yahoo.com"},
                    app_password="p",
                    refs=refs,
                    offset=offset,
                    batch_size=2,
                    imap_session=session,
                )
                assert r["inserted"] == 2
        assert opens == 1  # 1 sola conexión para las 3 páginas
        assert logouts == 0  # sigue abierta hasta el cierre del job
        guided._close_imap_session(session)
        assert logouts == 1
        assert "client" not in session

        # Reversibilidad: con IMAP_REUSE_CONNECTION_ENABLED=false abre y cierra por página
        opens_off = 0
        logouts_off = 0

        class _ImapOff(_Imap):
            def logout(self):
                nonlocal logouts_off
                logouts_off += 1

        def fake_open_off(*_a, **_k):
            nonlocal opens_off
            opens_off += 1
            return _ImapOff()

        db2 = _FakeDB()
        with mock.patch.object(yi, "OAuthStorage", lambda: _FakeStorage(db2)),              mock.patch.object(yi, "_open_mailbox_client", side_effect=fake_open_off),              mock.patch.object(yi, "_prepare_imap_secret", lambda e, p, **k: (e, p)),              mock.patch.dict(os.environ, {"IMAP_REUSE_CONNECTION_ENABLED": "false"}):
            for offset in (0, 2):
                yi.sync_yahoo_page(
                    account={"id": "acc-r2", "email": "u@yahoo.com"},
                    app_password="p",
                    refs=refs[:4],
                    offset=offset,
                    batch_size=2,
                    imap_session={},
                )
        assert opens_off == 2
        assert logouts_off == 2

    def test_f2_batch_thread_prefetch_avoids_per_message_thread_queries(self):
        msgs = {str(i): _plain_struct_and_body(str(i), f"S{i}") for i in range(1, 5)}

        class _Imap:
            def select(self, mailbox, readonly=False):
                return "OK", [b"1"]

            def uid(self, cmd, ids, spec):
                out = []
                for u in str(ids).split(","):
                    st, pt = msgs[u]
                    out.extend([st, b")"] if "BODYSTRUCTURE" in spec else [pt, b")"])
                return "OK", out

            def logout(self):
                pass

        existing_threads = [
            {"id": f"th-{i}", "account_id": "acc-t", "external_thread_id": f"m-{i}@correo.test"}
            for i in range(1, 5)
        ]
        db = _FakeDB({"communication_threads": existing_threads})
        refs = [encode_yahoo_ref("INBOX", str(i)) for i in range(1, 5)]
        create_calls = 0

        def fail_if_called(**_k):
            nonlocal create_calls
            create_calls += 1
            return {"id": "unexpected"}

        with mock.patch.object(yi, "OAuthStorage", lambda: _FakeStorage(db)),              mock.patch.object(yi, "_open_mailbox_client", return_value=_Imap()),              mock.patch.object(yi, "_get_or_create_thread", side_effect=fail_if_called),              mock.patch.object(yi, "_prepare_imap_secret", lambda e, p, **k: (e, p)):
            r = yi.sync_yahoo_page(
                account={"id": "acc-t", "email": "u@yahoo.com"},
                app_password="p",
                refs=refs,
                offset=0,
            )

        assert r["inserted"] == 4
        assert create_calls == 0  # los 4 hilos se precargaron en 1 sola consulta batch
        thread_selects = [c for c in db.calls if c[0] == "communication_threads" and c[1] == "select"]
        assert len(thread_selects) == 1


# ==================================================================== 11. K1
class TestK1HistoryWindow:
    def _client(self, email: str, plans=()):
        class _Q:
            def __init__(self, rows):
                self.rows = rows

            def select(self, *_a, **_k):
                return self

            def eq(self, *_a, **_k):
                return self

            def in_(self, *_a, **_k):
                return self

            def limit(self, *_a):
                return self

            def execute(self):
                return type("R", (), {"data": self.rows})()

        class _C:
            def table(self, name):
                if name == "workspace_members":
                    return _Q([{"profile_id": "p1"}])
                if name == "profiles":
                    return _Q([{"id": "p1", "email": email}])
                if name == "account_plans":
                    return _Q(list(plans))
                return _Q([])

        return _C()

    def test_k1_owner_mailboxes_6_months_and_new_users_90_days(self):
        with mock.patch.dict(
            os.environ,
            {
                "ACCOUNT_CLEANUP_PROTECTED_EMAILS": "hsalcidor@yahoo.com",
                "ADMIN_EMAILS": "",
                "HISTORY_EXTENDED_EMAILS": "",
                "PROTECTED_HISTORY_DAYS": "",
            },
        ):
            assert lc.history_days_for_workspace(self._client("hmcelinfo@gmail.com"), "w") == 180
            assert lc.history_days_for_workspace(self._client("hsalcidor@yahoo.com"), "w") == 180
            assert lc.history_days_for_workspace(self._client("nuevo.usuario@example.com"), "w") == 90
            assert lc.history_days_for_workspace(
                self._client("anual@example.com", [{"plan_code": "annual", "status": "active"}]),
                "w",
            ) == 183

    def test_k1_env_configurable_extended_emails_and_rollback_to_unlimited(self):
        with mock.patch.dict(
            os.environ,
            {
                "ACCOUNT_CLEANUP_PROTECTED_EMAILS": "",
                "HISTORY_EXTENDED_EMAILS": "especial@example.com",
                "PROTECTED_HISTORY_DAYS": "",
            },
        ):
            assert lc.history_days_for_workspace(self._client("especial@example.com"), "w") == 180
            assert lc.history_days_for_workspace(self._client("otro@example.com"), "w") == 90

        with mock.patch.dict(os.environ, {"PROTECTED_HISTORY_DAYS": "-1"}):
            assert lc.history_days_for_workspace(self._client("hmcelinfo@gmail.com"), "w") == -1
