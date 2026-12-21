#!/usr/bin/env python3
"""Paquete D (punto 21): medicion EN SECO sobre la evidencia del dry-run legacy 2026-11-28.

Lee resultados_dryrun.json (sin cuerpos: solo asunto, dominio del remitente,
direccion y resultado del motor de entonces) y re-evalua la clasificacion por
contenido con classify_message del motor actual. No se conecta a ninguna base
de datos, no escribe nada y no procesa buzones.

Limite: al no haber cuerpos, la medicion usa solo el asunto (+ dominio).
Es una aproximacion de la clasificacion por contenido, no el pipeline completo
(sin hilos, sin casos existentes, sin Enviados cruzados).

Conjunto 603: buzon Gmail (account_id8 c0b4e704) con received_at entre
2026-04-24 y 2026-10-24 inclusive. Referencia de "16 asuntos": los 16
candidatos a compromiso del diagnostico 2026-11-30 (13 seguridad, 2 remitente
conocido, 1 contenido).

Uso: python scripts/paquete_d_medicion_dryrun.py /ruta/resultados_dryrun.json
"""
from __future__ import annotations

import collections
import json
import os
import sys

os.environ["BRAIN_V1_ENABLED"] = "false"
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from app.services import safe_case_classifier as scc  # noqa: E402

GMAIL = "c0b4e704"
START, END = "2026-04-24", "2026-10-25"
# Indices de los 16 candidatos (diagnostico_dryrun_legacy_2026-11-30, seccion 1).
CANDIDATOS_16 = [741, 136, 621, 1038, 93, 820, 772, 877, 950, 1027, 1039, 1041, 1044, 1076, 1167, 1175]


def classify_subject_only(r: dict) -> tuple:
    domain = r.get("sender_domain") or "desconocido.example"
    if r.get("direction") == "outbound":
        sender = "yo@buzon-propio.example"
        labels = ["SENT"]
    else:
        sender = f"remitente@{domain}"
        labels = ["INBOX"]
    message = {
        "id": r["id"], "sender": sender, "subject": r.get("subject") or "",
        "body_text": "", "snippet": "", "labels": labels, "direction": r.get("direction"),
        "is_unread": bool(r.get("is_unread")),
    }
    return scc.classify_message(message, existing_case=None)


def summarize(rows: list[dict]) -> dict:
    base_cat = collections.Counter(r["category"] for r in rows)
    new_cat: collections.Counter = collections.Counter()
    base_act = sum(1 for r in rows if r["actionable"])
    new_act = 0
    changes: collections.Counter = collections.Counter()
    family_hits: collections.Counter = collections.Counter()
    for r in rows:
        cat, _score, reason, actionable = classify_subject_only(r)
        new_cat[cat] += 1
        new_act += 1 if actionable else 0
        if cat != r["category"]:
            changes[f"{r['category']} -> {cat}"] += 1
        if "Familia" in reason:
            family_hits[reason.split(":")[0]] += 1
    return {
        "mensajes": len(rows),
        "base_categorias": dict(base_cat),
        "nuevo_categorias": dict(new_cat),
        "base_accionables": base_act,
        "nuevo_accionables_solo_asunto": new_act,
        "cambios_categoria": dict(changes),
        "familias": dict(family_hits),
    }


def main() -> None:
    path = sys.argv[1]
    data = json.load(open(path, encoding="utf-8"))
    results = data["results"]
    sel = [r for r in results if r["account_id8"] == GMAIL and START <= r["received_at"] < END]
    out = {
        "fuente": os.path.basename(path),
        "total_dryrun": len(results),
        "conjunto_603": summarize(sel),
        "direccion_603": dict(collections.Counter(r["direction"] for r in sel)),
        "todo_el_dryrun": summarize(results),
    }
    cand = []
    for i in CANDIDATOS_16:
        r = results[i]
        cat, _s, reason, act = classify_subject_only(r)
        in603 = r["account_id8"] == GMAIL and START <= r["received_at"] < END
        cand.append({
            "idx": i, "en_603": in603, "asunto": (r.get("subject") or "")[:70],
            "base": [r["category"], r["actionable"], r["decision"]],
            "nuevo_solo_asunto": [cat, act, reason[:80]],
        })
    out["candidatos_16"] = cand
    out["candidatos_16_en_603"] = sum(1 for c in cand if c["en_603"])
    out["candidatos_16_siguen_accionables_solo_asunto"] = sum(1 for c in cand if c["nuevo_solo_asunto"][1])
    out["candidatos_16_base_accionables"] = sum(1 for c in cand if c["base"][1])
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
