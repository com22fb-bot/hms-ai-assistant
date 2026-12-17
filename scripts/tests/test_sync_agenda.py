"""Pruebas de scripts/sync_agenda_supabase.py (sin red, con datos ficticios)."""
import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sync_agenda_supabase as s  # noqa: E402

FIXTURE = """# Agenda
<!-- agenda-produccion:inicio -->
## Lo que hizo Héctor con Cursor (8-dic a 15-dic)
- Commit abc (no es un punto de agenda)

## Bloquea salida a producción
- [x] HECHO (15-dic-2026 3:19 p. m. CDMX) · Asistente · 9.13 Login con código — PR #244 fusionado.
- [ ] PENDIENTE · Asistente · 9.14 Login con Google — No iniciada.
- [ ] PENDIENTE · Héctor · S3 Confirmar modo solo lectura — Escribir a ejemplo@correo.com si hay duda.
- [ ] EN CURSO · Héctor + Asistente · P6 / S6 Variables de Railway — En revisión.

## Mercadotecnia
- [ ] PENDIENTE · Asistente · NUEVO 15-dic · Campaña en YouTube — Solo registrado.

## Administración / cargos / tokens
- [ ] PENDIENTE · Asistente · Cargo Railway Hobby 5 USD (vence 15-dic) — Verificar cobro.
- [ ] PENDIENTE · Asistente · Cargo ChatGPT Go 100 MXN (venció 9-dic) — Sin confirmar.
- [ ] PENDIENTE · Asistente · Cargo Futuro 10 USD (vence 20-dic) — Próximo.

## Cerrados desde el 8-dic (evidencia)
- [x] HECHO · 9.11 Ocultar el botón flotante — PR #238, 8-dic.
<!-- agenda-produccion:fin -->
## Cerrados
- [x] Fuera del bloque: no cuenta.
"""
TODAY = date(2026, 12, 16)


class SyncAgendaTest(unittest.TestCase):
    def build(self, expenses=None):
        return s.build(FIXTURE, TODAY, expenses or [])

    def test_counts_and_sections(self):
        items, charges, rows = self.build()
        self.assertEqual(len(items), 9)
        self.assertEqual(sum(1 for i in items if i["estado"] == "hecho"), 2)
        self.assertEqual(sum(1 for i in items if i["estado"] == "en_curso"), 1)
        self.assertEqual([i["number"] for i in items], [1, 2, 3, 4, 5, 6, 7, 8, None])
        self.assertEqual(items[-1]["section"], "Cerrados desde el 8-dic")
        self.assertEqual(len(charges), 3)
        self.assertEqual(len(rows), 12)
        summary = s.summary(items, charges)
        self.assertEqual(summary["te_toca_a_ti"], 2)

    def test_fields(self):
        items, _, _ = self.build()
        first = items[0]
        self.assertEqual(first["slug"], "9-13")
        self.assertEqual(first["evidence_url"], "https://github.com/com22fb-bot/hms-ai-assistant/pull/244")
        self.assertEqual(first["completed_iso"], "2026-12-15T15:19:00-06:00")
        self.assertEqual(items[3]["slug"], "p6-s6")
        self.assertEqual(items[3]["responsable"], "Héctor + Asistente")
        yt = items[4]
        self.assertEqual(yt["title"], "Campaña en YouTube")
        self.assertEqual(yt["nuevo"], "15-dic")
        self.assertIn("[correo]", items[2]["note"])
        self.assertNotIn("@", items[2]["note"])

    def test_charges_status(self):
        _, charges, _ = self.build()
        st = {c["concept"]: c["charge_status"] for c in charges}
        self.assertEqual(st["Cargo Railway Hobby 5 USD"], "Vencido")
        self.assertEqual(st["Cargo ChatGPT Go 100 MXN"], "Vencido")
        self.assertEqual(st["Cargo Futuro 10 USD"], "Próximo")
        rail = next(c for c in charges if c["service"] == "Railway")
        self.assertEqual((rail["amount"], rail["currency"], rail["due_date"]), (5.0, "USD", "2026-12-15"))
        self.assertEqual(rail["slug"], "railway")

    def test_expenses_mark_paid(self):
        items, charges, rows = self.build([{"servicio": "Railway", "monto": 5, "moneda": "USD", "proximo_cobro": "2027-01-15"}])
        rail = next(c for c in charges if c["service"] == "Railway")
        self.assertEqual(rail["charge_status"], "Pagado")
        self.assertEqual(rail["next_charge"], "2027-01-15")
        item = next(i for i in items if i["title"].startswith("Cargo Railway"))
        self.assertEqual(item["estado"], "hecho")
        row = next(r for r in rows if r["external_id"] == "agenda-cargo-railway")
        self.assertEqual(row["metadata"]["kind"], "cargo")
        self.assertEqual(row["status"], "resuelto")

    def test_rows_only_agenda_prefixes(self):
        _, _, rows = self.build()
        ids = [r["external_id"] for r in rows]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(i.startswith(("agenda-item-", "agenda-cargo-")) for i in ids))
        kinds = {r["metadata"]["kind"] for r in rows}
        self.assertEqual(kinds, {"agenda_item", "cargo"})

    def test_plan_idempotent_and_preserves_ui(self):
        _, _, rows = self.build()
        now = "2026-12-16T20:00:00+00:00"
        first = s.plan(rows, {}, "2026-12-16T00:00:00+00:00", now)
        self.assertEqual({a for a, _ in first}, {"insert"})
        existing = {b["external_id"]: {"external_id": b["external_id"], "title": b["title"], "detail": b["detail"],
                                       "status": b["status"], "meta": b["meta"], "metadata": b["metadata"]} for _, b in first}
        again = s.plan(rows, existing, "2026-12-16T00:00:00+00:00", now)
        self.assertEqual({a for a, _ in again}, {"igual"})
        # Héctor cambió el estado y agregó una nota desde /admin después de editar pendientes.md.
        ext = "agenda-item-9-14"
        existing[ext]["meta"] = {"kind": "agenda", "estado": "en_curso", "historial": [{"estado": "en_curso", "at": now}]}
        existing[ext]["metadata"] = dict(existing[ext]["metadata"], notas=[{"at": now, "text": "ok"}], ui_updated_at="2026-12-16T21:00:00+00:00")
        third = dict((b["external_id"], (a, b)) for a, b in s.plan(rows, existing, "2026-12-16T00:00:00+00:00", now))
        action, body = third[ext]
        self.assertEqual(body["meta"]["estado"], "en_curso")
        self.assertEqual(body["metadata"]["notas"], [{"at": now, "text": "ok"}])

    def test_plan_rejects_foreign_ids(self):
        with self.assertRaises(AssertionError):
            s.plan([{"external_id": "pedido-x", "meta": {"estado": "hecho"}, "metadata": {}}], {}, "x", "y")

    def test_missing_block(self):
        with self.assertRaises(SystemExit):
            s.parse_agenda("sin bloque", TODAY)


if __name__ == "__main__":
    unittest.main()
