"""Pruebas del paquete de ahorro R2 y velocidad de ingesta (aisladas, sin red)."""
from __future__ import annotations

import email
import os
import queue
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from app.services import body_storage as bs
from app.services import ingest_order as io


def _row(**kw):
    base = {
        "id": "m1",
        "account_id": "acc1",
        "sender": "Tienda <news@tienda-ejemplo.com>",
        "subject": "Ofertas de la semana",
        "labels": ["YAHOO", "INBOX"],
        "direction": "inbound",
        "snippet": "Hasta 40% en toda la tienda",
        "body_text": "Hasta 40% en toda la tienda. " * 200,
        "body_html": "<html>" + "<p>promo</p>" * 500 + "</html>",
        "received_at": (datetime.now(timezone.utc) - timedelta(days=120)).isoformat(),
        "case_processed": True,
    }
    base.update(kw)
    return base


class _FakeTable:
    def __init__(self, db):
        self.db = db
        self._update = None
        self._id = None

    def update(self, values):
        self._update = dict(values)
        return self

    def eq(self, _col, value):
        self._id = value
        return self

    def execute(self):
        self.db.setdefault(self._id, {}).update(self._update or {})
        return mock.Mock(data=[self.db[self._id]])


class _FakeClient:
    def __init__(self):
        self.db = {}

    def table(self, _name):
        return _FakeTable(self.db)


class NoiseBodyTests(unittest.TestCase):
    def tearDown(self):
        os.environ.pop(bs.NOISE_FLAG, None)

    def test_flag_off_by_default_keeps_bodies(self):
        os.environ.pop(bs.NOISE_FLAG, None)
        row = _row()
        before = dict(row)
        self.assertFalse(bs.trim_noise_row(row, {"List-Unsubscribe": "<mailto:x>"}))
        self.assertEqual(row, before)

    def test_noise_drops_full_body_keeps_summary(self):
        os.environ[bs.NOISE_FLAG] = "true"
        row = _row()
        self.assertTrue(bs.trim_noise_row(row, {"List-Unsubscribe": "<https://ejemplo/unsub>"}))
        self.assertIsNone(row["body_html"])
        self.assertEqual(row["body_text"], "Hasta 40% en toda la tienda")
        self.assertLessEqual(len(row["snippet"]), 280)
        self.assertEqual(row["subject"], "Ofertas de la semana")
        self.assertNotIn("body_storage", row)  # no requiere migración

    def test_gmail_promotions_label_is_noise(self):
        os.environ[bs.NOISE_FLAG] = "1"
        row = _row(subject="Nueva colección", labels=["CATEGORY_PROMOTIONS"])
        self.assertTrue(bs.trim_noise_row(row, []))

    def test_critical_mail_never_trimmed(self):
        os.environ[bs.NOISE_FLAG] = "true"
        critical = [
            _row(sender="Banco <avisos@banco-ejemplo.com>", subject="Cargo a tu tarjeta por $1,200"),
            _row(sender="Amazon <pedidos@amazon-ejemplo.com>", subject="Tu pedido fue enviado"),
            _row(sender="Google <no-reply@google-ejemplo.com>", subject="Alerta de seguridad: nuevo inicio de sesión"),
            _row(sender="Escuela <direccion@escuela-ejemplo>", subject="Boletín semanal para familias"),
            _row(sender="CFE <news@cfe-ejemplo>", subject="Tu recibo de luz"),
            _row(sender="Aerolínea <news@aero-ejemplo>", subject="Tu vuelo: itinerario"),
            _row(subject="Ofertas de la semana", labels=["YAHOO", "SENT"], direction="outbound"),
            _row(sender="Mamá <mama@ejemplo>", subject="Fotos"),
        ]
        for row in critical:
            before = dict(row)
            self.assertFalse(
                bs.trim_noise_row(row, {"List-Unsubscribe": "<mailto:x>", "List-Id": "lista"}),
                msg=row["subject"],
            )
            self.assertEqual(row, before)

    def test_personal_mail_without_bulk_signals_kept(self):
        os.environ[bs.NOISE_FLAG] = "true"
        row = _row(sender="Ana <ana@ejemplo.com>", subject="Fotos del fin de semana")
        self.assertFalse(bs.trim_noise_row(row, {}))

    def test_header_decision_uses_encoded_subject(self):
        os.environ[bs.NOISE_FLAG] = "true"
        hdr = email.message_from_string(
            "From: Tienda <news@tienda-ejemplo.com>\nSubject: =?utf-8?q?Ofertas_de_la_semana?=\n"
            "List-Unsubscribe: <mailto:x>\n\n"
        )
        self.assertTrue(bs.headers_indicate_noise(hdr, ["YAHOO", "INBOX"], "inbound"))
        bank = email.message_from_string(
            "From: Banco <avisos@banco-ejemplo.com>\nSubject: Cargo a tu tarjeta\nList-Unsubscribe: <mailto:x>\n\n"
        )
        self.assertFalse(bs.headers_indicate_noise(bank, ["YAHOO", "INBOX"], "inbound"))


class _CorruptingStore(bs.LocalBodyStore):
    def get(self, key):
        data = super().get(key)
        return None if data is None else data[:-3] + b"xyz"


class _FailingStore:
    def put(self, key, data, sha256):
        raise RuntimeError("R2 caído")

    def get(self, key):
        raise RuntimeError("R2 caído")


class R2RoundTripTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = bs.LocalBodyStore(self.tmp.name)
        os.environ[bs.OFFLOAD_FLAG] = "true"
        bs.set_store_for_tests(self.store)

    def tearDown(self):
        bs.set_store_for_tests(None)
        os.environ.pop(bs.OFFLOAD_FLAG, None)
        self.tmp.cleanup()

    def test_gzip_roundtrip_and_restore(self):
        row = _row(subject="Contrato", body_html="<p>contenido largo</p>" * 300)
        blob, sha = bs.pack_body(row["body_text"], row["body_html"])
        self.assertEqual(blob[:2], b"\x1f\x8b")
        self.assertLess(len(blob), len(row["body_html"]))
        self.assertEqual(bs.unpack_body(blob, sha), (row["body_text"], row["body_html"]))

        client = _FakeClient()
        original_text, original_html = row["body_text"], row["body_html"]
        result = bs.offload_message(client, row, self.store, dry_run=False)
        self.assertTrue(result["moved"])
        self.assertTrue(result["key"].startswith("bodies/acc1/"))
        stored = client.db["m1"]
        self.assertEqual(stored["body_storage"], "r2")
        self.assertIsNone(stored["body_html"])

        opened = {"id": "m1", **stored, "snippet": row["snippet"]}
        bs.hydrate_bodies([opened])
        self.assertEqual(opened["body_text"], original_text)
        self.assertEqual(opened["body_html"], original_html)
        self.assertTrue(opened["body_available"])

        self.assertTrue(bs.restore_message(client, {"id": "m1", **client.db["m1"]}, self.store))
        self.assertEqual(client.db["m1"]["body_html"], original_html)
        self.assertIsNone(client.db["m1"]["body_storage"])

    def test_dry_run_changes_nothing(self):
        client = _FakeClient()
        result = bs.offload_message(client, _row(), self.store, dry_run=True)
        self.assertFalse(result["moved"])
        self.assertEqual(client.db, {})
        self.assertIsNone(self.store.get(result["key"]))

    def test_apply_requires_flag(self):
        os.environ.pop(bs.OFFLOAD_FLAG, None)
        with self.assertRaises(RuntimeError):
            bs.offload_message(_FakeClient(), _row(), self.store, dry_run=False)

    def test_upload_failure_keeps_db_body(self):
        client = _FakeClient()
        with self.assertRaises(RuntimeError):
            bs.offload_message(client, _row(), _FailingStore(), dry_run=False)
        self.assertEqual(client.db, {})

    def test_corrupt_object_does_not_clear_db(self):
        client = _FakeClient()
        with self.assertRaises(Exception):
            bs.offload_message(client, _row(), _CorruptingStore(self.tmp.name), dry_run=False)
        self.assertEqual(client.db, {})

    def test_read_fallback_to_summary_when_missing_or_corrupt(self):
        row = {"id": "m1", "body_storage": "r2", "body_r2_key": "bodies/acc1/m1.json.gz",
               "body_sha256": "00", "body_text": "resumen guardado", "body_html": None, "snippet": "resumen"}
        bs.hydrate_bodies([row])
        self.assertEqual(row["body_text"], "resumen guardado")
        self.assertFalse(row["body_available"])
        bs.set_store_for_tests(_FailingStore())
        row2 = dict(row, body_text="")
        bs.hydrate_bodies([row2])
        self.assertEqual(row2["body_text"], "resumen")

    def test_rows_without_offload_untouched(self):
        row = {"id": "x", "body_text": "hola", "body_html": "<p>hola</p>"}
        self.assertEqual(bs.hydrate_bodies([dict(row)]), [row])

    def test_candidate_rules(self):
        now = datetime.now(timezone.utc)
        self.assertFalse(bs.offload_candidate(_row(case_processed=False), min_bytes=10, older_than_days=1, now=now))
        self.assertTrue(bs.offload_candidate(_row(), min_bytes=10, older_than_days=1, now=now))
        small_recent = _row(body_text="corto", body_html=None, received_at=now.isoformat())
        self.assertFalse(bs.offload_candidate(small_recent, min_bytes=10_000, older_than_days=90, now=now))

    def test_prefix_never_under_expiring_prefixes(self):
        with mock.patch.dict(os.environ, {"BODY_OFFLOAD_R2_PREFIX": "db/bodies"}):
            with self.assertRaises(ValueError):
                bs.offload_prefix()
        self.assertEqual(bs.offload_prefix(), "bodies")

    def test_unsafe_keys_rejected(self):
        with self.assertRaises(ValueError):
            self.store.put("../fuera.gz", b"x", "0")


class OrderTests(unittest.TestCase):
    def tearDown(self):
        os.environ.pop(io.NEWEST_FIRST_FLAG, None)

    def test_merge_newest_first_across_folders(self):
        refs = ["INBOX\x1f3", "INBOX\x1f2", "INBOX\x1f1", "Sent\x1f9", "Sent\x1f8"]
        dates = {
            "INBOX\x1f3": 100.0, "INBOX\x1f2": 50.0, "INBOX\x1f1": 10.0,
            "Sent\x1f9": 80.0, "Sent\x1f8": 20.0,
        }
        self.assertEqual(
            io.merge_newest_first(refs, dates),
            ["INBOX\x1f3", "Sent\x1f9", "INBOX\x1f2", "Sent\x1f8", "INBOX\x1f1"],
        )

    def test_flag_off_keeps_original_order(self):
        refs = ["INBOX\x1f1", "Sent\x1f2"]
        calls = []
        out = io.reorder_imap_refs(refs, lambda f, u: calls.append(f) or {}, lambda r: tuple(r.split("\x1f")))
        self.assertEqual(out, refs)
        self.assertEqual(calls, [])

    def test_flag_on_orders_and_falls_back_on_error(self):
        os.environ[io.NEWEST_FIRST_FLAG] = "true"
        refs = ["INBOX\x1f1", "INBOX\x1f0", "Sent\x1f5"]
        table = {"INBOX": {"1": 30.0, "0": 10.0}, "Sent": {"5": 20.0}}
        decode = lambda r: tuple(r.split("\x1f"))
        out = io.reorder_imap_refs(refs, lambda f, u: table[f], decode)
        self.assertEqual(out, ["INBOX\x1f1", "Sent\x1f5", "INBOX\x1f0"])

        def boom(_f, _u):
            raise OSError("imap")

        self.assertEqual(io.reorder_imap_refs(refs, boom, decode), refs)

    def test_graph_dates(self):
        os.environ[io.NEWEST_FIRST_FLAG] = "true"
        refs = ["inbox|a", "inbox|b", "sent|c"]
        dates = {"inbox|a": "2026-12-01T10:00:00Z", "inbox|b": "2026-11-01T10:00:00Z", "sent|c": "2026-11-15T10:00:00Z"}
        self.assertEqual(io.reorder_graph_refs(refs, dates), ["inbox|a", "sent|c", "inbox|b"])


class _RecordingImap:
    """IMAP mínimo: BODYSTRUCTURE + HEADER y partes de texto; registra lo pedido."""

    def __init__(self):
        from tests.imap_fake import FakeImapServer  # noqa: F401

    def test(self):
        pass


class HeaderFirstImapTests(unittest.TestCase):
    def tearDown(self):
        os.environ.pop(bs.NOISE_FLAG, None)

    def _server(self):
        from tests.imap_fake import FakeImapServer

        promo = (
            b"From: Tienda <news@tienda-ejemplo.com>\r\nSubject: Ofertas de la semana\r\n"
            b"List-Unsubscribe: <mailto:x>\r\nContent-Type: text/html\r\n\r\n"
            + b"<p>promo</p>" * 100
        )
        bank = (
            b"From: Banco <avisos@banco-ejemplo.com>\r\nSubject: Cargo a tu tarjeta\r\n"
            b"List-Unsubscribe: <mailto:x>\r\nContent-Type: text/plain\r\n\r\nCargo de 100"
        )
        return FakeImapServer({"1": promo, "2": bank})

    def _requested_sections(self, server):
        text = " ".join(str(item) for item in getattr(server, "requested", []) or getattr(server, "requests", []))
        return text

    def test_noise_body_parts_not_downloaded_when_enabled(self):
        from app.services.imap_structure import build_messages_batch, fetch_structures
        from app.services.yahoo_import import _fetch_uid_batch

        os.environ[bs.NOISE_FLAG] = "true"
        server = self._server()
        skip = lambda hdr: bs.headers_indicate_noise(hdr, ["YAHOO", "INBOX"], "inbound")
        out = _fetch_uid_batch(server, ["1", "2"], skip_body=skip)
        self.assertIn("1", out)
        self.assertIn("2", out)
        self.assertEqual(out["1"].body_html, "")
        self.assertIn("Cargo", out["2"].body_text)
        section_fetches = [op for op in server.ops if "BODY.PEEK[" in " ".join(map(str, op)) and "HEADER" not in " ".join(map(str, op))]
        fetched = ",".join(str(op[2]) for op in section_fetches).split(",")
        self.assertNotIn("1", fetched)
        self.assertIn("2", fetched)

    def test_flag_off_downloads_everything(self):
        from app.services.yahoo_import import _fetch_uid_batch

        os.environ.pop(bs.NOISE_FLAG, None)
        server = self._server()
        skip = lambda hdr: bs.headers_indicate_noise(hdr, ["YAHOO", "INBOX"], "inbound")
        out = _fetch_uid_batch(server, ["1", "2"], skip_body=skip)
        self.assertIn("promo", out["1"].body_html)


class DecoupleTests(unittest.TestCase):
    def test_flag_default_off(self):
        from app.services import guided_import_job_service as g

        os.environ.pop("INGEST_DECOUPLE_CLASSIFICATION", None)
        self.assertFalse(g.decouple_classification_enabled())
        q: queue.Queue = queue.Queue(maxsize=1)
        q.put_nowait(["a"])
        with self.assertRaises(queue.Full):
            q.put_nowait(["b"])


if __name__ == "__main__":
    unittest.main()
