#!/usr/bin/env python3
"""Sincroniza la Agenda de salida a producción con public.admin_events (/admin › Agenda en vivo).

Lee el bloque <!-- agenda-produccion:inicio --> … <!-- agenda-produccion:fin --> de pendientes.md
(el mismo que dibuja agenda_diaria_grafica.py) y hace upsert IDEMPOTENTE de:
  · agenda-item-<slug>   metadata.kind = "agenda_item"  (sección, responsable, número, evidencia…)
  · agenda-cargo-<slug>  metadata.kind = "cargo"        (concepto, monto, moneda, vencimiento, estado del cargo)

Reglas:
  · Solo toca filas cuyo external_id empieza con "agenda-item-" o "agenda-cargo-". Nunca borra nada
    y nunca toca las filas "pedido-…" de la Bitácora ni otros eventos.
  · Conserva lo que se hizo desde el panel: notas, pagos marcados y estados cambiados en /admin
    después de la última modificación de pendientes.md (metadata.ui_updated_at).
  · Los correos que aparezcan en las notas se reemplazan por "[correo]" (sin datos personales).
  · Cargos: con --gastos (por defecto si hay credenciales) lee public.admin_expenses SOLO LECTURA,
    igual que la agenda en imágenes, para no mostrar como vencido un cargo ya pagado.

Uso:
  python3 scripts/sync_agenda_supabase.py --dry-run [--archivo /workspace/agenda_diaria/pendientes.md] [--hoy 2026-12-16] [--sin-red] [--json]
  doppler run -p donexto -c prd -- python3 scripts/sync_agenda_supabase.py            # escribe
Requiere SUPABASE_URL y SUPABASE_SECRET_KEY para leer/escribir (nunca se imprimen).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import unicodedata
import urllib.parse
import urllib.request
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

DEFAULT_FILE = Path("/workspace/agenda_diaria/pendientes.md")
START, END = "<!-- agenda-produccion:inicio -->", "<!-- agenda-produccion:fin -->"
CDMX = timezone(timedelta(hours=-6))
MESES = {"ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6, "jul": 7, "ago": 8, "sep": 9, "oct": 10, "nov": 11, "dic": 12}
PRIORITY = {"Bloquea salida a producción": 1, "Lanzamiento en tiendas": 2, "Mercadotecnia": 3, "Administración / cargos / tokens": 3}
REPO_PR = "https://github.com/com22fb-bot/hms-ai-assistant/pull/"
EMAIL_RE = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.I)
PRESERVE_META = ("notas", "paid_at", "paid_by", "ui_updated_at", "created_in")


# ---------------------------------------------------------------- lectura de pendientes.md
def clean(text: str) -> str:
    text = re.sub(r"\*\*|`", "", text or "")
    text = EMAIL_RE.sub("[correo]", text)
    return " ".join(text.split())


def slugify(text: str, limit: int = 60) -> str:
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"[^a-z0-9]+", "-", t).strip("-")
    return t[:limit].strip("-") or "punto"


CODE_RE = re.compile(r"^((?:9\.\d+)|(?:P\d+\s*/\s*S\d+)|(?:P2 F2)|(?:[SCP]\d+))\b")


def parse_date_text(text: str, today: date) -> tuple[str | None, str | None]:
    """'(15-dic-2026 3:19 p. m. CDMX)' → ('2026-12-15', ISO con hora CDMX si la hay)."""
    m = re.search(r"(\d{1,2})-(ene|feb|mar|abr|may|jun|jul|ago|sep|oct|nov|dic)(?:-(\d{4}))?", text or "")
    if not m:
        return None, None
    year = int(m.group(3)) if m.group(3) else today.year
    d = date(year, MESES[m.group(2)], int(m.group(1)))
    if not m.group(3) and d - today > timedelta(days=200):
        d = date(year - 1, d.month, d.day)
    t = re.search(r"(\d{1,2}):(\d{2})\s*(a|p)\.\s*m\.", text[m.end():m.end() + 40])
    iso = None
    if t:
        h = int(t.group(1)) % 12 + (12 if t.group(3) == "p" else 0)
        iso = datetime(d.year, d.month, d.day, h, int(t.group(2)), tzinfo=CDMX).isoformat()
    return d.isoformat(), iso


def parse_agenda(text: str, today: date) -> list[dict]:
    if START not in text:
        raise SystemExit("pendientes.md no tiene el bloque " + START)
    block = text.split(START, 1)[1].split(END, 1)[0]
    items, section, mode, number = [], None, None, 0
    for line in block.splitlines():
        s = line.strip()
        if s.startswith("## "):
            name = s[3:].strip()
            mode = "skip" if name.startswith("Lo que hizo") else ("closed" if name.startswith("Cerrados") else "group")
            section = name
            continue
        m = re.match(r"^- \[( |x)\]\s*(.+)$", s)
        if not m or mode not in ("group", "closed"):
            continue
        parts = [p.strip() for p in m.group(2).split(" · ")]
        sm = re.match(r"^(HECHO|EN CURSO|PENDIENTE)\b\s*(.*)$", parts[0], re.I)
        if sm:
            state, extra = sm.group(1).upper(), sm.group(2).strip()
        else:
            state, extra = ("HECHO" if m.group(1) == "x" else "PENDIENTE"), ""
        if len(parts) >= 3:
            who, title = parts[1], " · ".join(parts[2:])
        else:
            who, title = "", " · ".join(parts[1:])
        note = ""
        if " — " in title:
            title, note = title.split(" — ", 1)
        nuevo = None
        nm = re.match(r"^NUEVO\s+(\d{1,2}-\w+)\s*·\s*(.+)$", title.strip(), re.I)
        if nm:
            nuevo, title = nm.group(1), nm.group(2)
        num = None
        if mode == "group":
            number += 1
            num = number
        estado = {"HECHO": "hecho", "EN CURSO": "en_curso", "PENDIENTE": "pendiente"}[state]
        done_day, done_iso = parse_date_text(extra, today) if estado == "hecho" else (None, None)
        title = clean(title)
        items.append({
            "section": section if mode == "group" else "Cerrados desde el 8-dic",
            "number": num,
            "estado": estado,
            "estado_texto": clean(extra),
            "responsable": clean(who),
            "title": title,
            "note": clean(note),
            "nuevo": nuevo,
            "completed_day": done_day,
            "completed_iso": done_iso,
            "evidence_url": (REPO_PR + re.search(r"PR #(\d+)", title + " " + note).group(1)) if re.search(r"PR #(\d+)", title + " " + note) else None,
        })
    used: Counter = Counter()
    for it in items:
        cm = CODE_RE.match(it["title"])
        cargo = re.match(r"^Cargo\s+(\S+)", it["title"])
        base = "cargo-" + slugify(cargo.group(1), 40) if cargo else slugify(cm.group(1) if cm else it["title"], 60)
        used[base] += 1
        it["slug"] = base if used[base] == 1 else f"{base}-{used[base]}"
    return items


def parse_charges(items: list[dict], expenses: list[dict], today: date) -> list[dict]:
    charges, by_name = [], {str(e.get("servicio", "")).lower(): e for e in expenses}
    for it in items:
        m = re.match(r"^Cargo\s+(\S+)", it["title"])
        if not m:
            continue
        service = m.group(1)
        concept = it["title"].split(" (")[0]
        am = re.search(r"(\d+(?:[.,]\d+)?)\s*(USD|MXN)", it["title"])
        amount = float(am.group(1).replace(",", ".")) if am else None
        currency = am.group(2) if am else ""
        dm = re.search(r"\((?:vence|venció)\s+([^)]+)\)", it["title"])
        due_day, _ = parse_date_text(dm.group(1), today) if dm else (None, None)
        exp = next((v for k, v in by_name.items() if k == service.lower() or k.startswith(service.lower())), None)
        next_charge, source = None, "pendientes.md"
        if exp and exp.get("proximo_cobro"):
            next_charge = str(exp["proximo_cobro"])[:10]
            source = "admin_expenses"
            if exp.get("monto") is not None:
                amount = float(exp["monto"])
            currency = exp.get("moneda") or currency
        ref = next_charge or due_day
        if it["estado"] == "hecho" or (next_charge and next_charge > today.isoformat()):
            status = "Pagado"
        elif ref and ref < today.isoformat():
            status = "Vencido"
        elif ref == today.isoformat():
            status = "Vence hoy"
        else:
            status = "Próximo"
        if status == "Pagado" and it["estado"] != "hecho":
            it["estado"] = "hecho"
            it["estado_texto"] = "Pagado según Mis gastos del admin"
        charges.append({"slug": slugify(service, 40), "service": service, "concept": concept, "amount": amount,
                        "currency": currency, "due_date": due_day, "next_charge": next_charge,
                        "charge_status": status, "note": it["note"], "source": source})
    return charges


# ---------------------------------------------------------------- filas para admin_events
def content_hash(obj: dict) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def item_row(it: dict) -> dict:
    meta_core = {k: it[k] for k in ("section", "number", "estado", "estado_texto", "responsable", "title", "note", "nuevo", "evidence_url")}
    done = it["estado"] == "hecho"
    row = {
        "external_id": "agenda-item-" + it["slug"],
        "title": it["title"][:200],
        "detail": it["note"],
        "source": "manual",
        "severity": "aviso" if it["section"].startswith("Bloquea") and not done else "info",
        "status": "resuelto" if done else "abierto",
        "ended_at": it["completed_iso"] or (it["completed_day"] + "T12:00:00-06:00" if it["completed_day"] else None) if done else None,
        "created_by": "agenda-sync",
        "priority": PRIORITY.get(it["section"], 4),
        "sort_order": it["number"],
        "evidence_url": it["evidence_url"],
        "evidence_type": "pr" if it["evidence_url"] else None,
        "meta": {"kind": "agenda", "estado": it["estado"]},
        "metadata": {
            "kind": "agenda_item", "section": it["section"], "responsable": it["responsable"],
            "item_number": it["number"], "estado_texto": it["estado_texto"], "nuevo": it["nuevo"],
            "source": "pendientes.md", "content_hash": content_hash(meta_core),
        },
    }
    return row


def cargo_row(c: dict) -> dict:
    paid = c["charge_status"] == "Pagado"
    core = {k: c[k] for k in ("concept", "amount", "currency", "due_date", "next_charge", "charge_status", "note")}
    return {
        "external_id": "agenda-cargo-" + c["slug"],
        "title": c["concept"][:200],
        "detail": c["note"],
        "source": "manual",
        "severity": "info" if paid else "aviso",
        "status": "resuelto" if paid else "abierto",
        "ended_at": None,
        "created_by": "agenda-sync",
        "priority": 2,
        "sort_order": None,
        "meta": {"kind": "agenda", "estado": "hecho" if paid else "pendiente"},
        "metadata": {"kind": "cargo", "service": c["service"], "concept": c["concept"], "amount": c["amount"],
                     "currency": c["currency"], "due_date": c["due_date"], "next_charge": c["next_charge"],
                     "charge_status": c["charge_status"], "source": c["source"], "content_hash": content_hash(core)},
    }


def plan(rows: list[dict], existing: dict[str, dict], file_mtime_iso: str, now_iso: str) -> list[tuple[str, dict]]:
    """Devuelve [(accion, cuerpo)] con accion insert | update | igual."""
    out = []
    for row in rows:
        ext = row["external_id"]
        assert ext.startswith(("agenda-item-", "agenda-cargo-")), ext
        cur = existing.get(ext)
        if cur is None:
            body = dict(row)
            body["meta"] = dict(row["meta"], historial=[{"estado": row["meta"]["estado"], "at": now_iso}])
            out.append(("insert", body))
            continue
        cur_md = cur.get("metadata") or {}
        cur_meta = cur.get("meta") or {}
        body = dict(row)
        md = dict(row["metadata"])
        for k in PRESERVE_META:
            if k in cur_md:
                md[k] = cur_md[k]
        estado = row["meta"]["estado"]
        ui_newer = str(cur_md.get("ui_updated_at") or "") > file_mtime_iso
        if ui_newer or cur_md.get("paid_at"):
            estado = cur_meta.get("estado") or estado
            body["status"] = cur.get("status", body["status"])
            body.pop("ended_at", None)
            if md.get("kind") == "cargo" and cur_md.get("paid_at"):
                md["charge_status"] = "Pagado"
        hist = list(cur_meta.get("historial") or [])
        if not hist or hist[-1].get("estado") != estado:
            hist.append({"estado": estado, "at": now_iso})
        body["meta"] = dict(cur_meta, kind=cur_meta.get("kind", "agenda"), estado=estado, historial=hist)
        body["metadata"] = md
        same = (cur_md.get("content_hash") == md.get("content_hash") and cur_meta.get("estado") == estado
                and cur.get("title") == body["title"] and (cur.get("detail") or "") == (body["detail"] or ""))
        out.append(("igual" if same else "update", body))
    return out


# ---------------------------------------------------------------- red (Supabase REST)
def _req(method: str, path: str, body=None, prefer: str | None = None):
    url = os.environ["SUPABASE_URL"].rstrip("/") + "/rest/v1/" + path
    key = os.environ["SUPABASE_SECRET_KEY"]
    headers = {"apikey": key, "Authorization": "Bearer " + key, "Content-Type": "application/json"}
    if prefer:
        headers["Prefer"] = prefer
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read()
        return json.loads(raw) if raw else None


def read_existing() -> dict[str, dict]:
    rows = _req("GET", "admin_events?select=id,external_id,title,detail,status,meta,metadata&or=(external_id.like.agenda-item-*,external_id.like.agenda-cargo-*)&limit=2000")
    return {r["external_id"]: r for r in rows or []}


def read_expenses() -> list[dict]:
    return _req("GET", "admin_expenses?select=servicio,monto,moneda,proximo_cobro,activo") or []


def apply(actions: list[tuple[str, dict]]) -> Counter:
    done: Counter = Counter()
    for action, body in actions:
        if action == "insert":
            _req("POST", "admin_events?select=id", body, "return=minimal")
        elif action == "update":
            ext = urllib.parse.quote(body["external_id"], safe="")
            _req("PATCH", f"admin_events?external_id=eq.{ext}", {k: v for k, v in body.items() if k != "external_id"}, "return=minimal")
        done[action] += 1
    return done


# ---------------------------------------------------------------- main
def build(text: str, today: date, expenses: list[dict]) -> tuple[list[dict], list[dict], list[dict]]:
    items = parse_agenda(text, today)
    charges = parse_charges(items, expenses, today)
    rows = [item_row(it) for it in items] + [cargo_row(c) for c in charges]
    return items, charges, rows


def summary(items: list[dict], charges: list[dict]) -> dict:
    mine = [it for it in items if "Héctor" in it["responsable"] and it["estado"] != "hecho"]
    return {
        "puntos": len(items),
        "estados": dict(Counter(it["estado"] for it in items)),
        "secciones": dict(Counter(it["section"] for it in items)),
        "cargos": len(charges),
        "cargos_estado": {c["concept"]: c["charge_status"] for c in charges},
        "te_toca_a_ti": len(mine),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--archivo", type=Path, default=DEFAULT_FILE)
    ap.add_argument("--dry-run", action="store_true", help="no escribe nada en Supabase")
    ap.add_argument("--sin-red", action="store_true", help="no lee Supabase (ni gastos ni filas existentes)")
    ap.add_argument("--hoy", help="fecha de hoy YYYY-MM-DD (pruebas)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    today = date.fromisoformat(a.hoy) if a.hoy else datetime.now(CDMX).date()
    has_creds = bool(os.environ.get("SUPABASE_URL") and os.environ.get("SUPABASE_SECRET_KEY"))
    if not a.dry_run and not has_creds:
        print("Faltan SUPABASE_URL o SUPABASE_SECRET_KEY (usa doppler run).", file=sys.stderr)
        return 2
    online = has_creds and not a.sin_red
    expenses = read_expenses() if online else []
    text = a.archivo.read_text(encoding="utf-8")
    items, charges, rows = build(text, today, expenses)
    existing = read_existing() if online else {}
    mtime = datetime.fromtimestamp(a.archivo.stat().st_mtime, timezone.utc).isoformat()
    now_iso = datetime.now(timezone.utc).isoformat()
    actions = plan(rows, existing, mtime, now_iso)
    orphans = sorted(set(existing) - {r["external_id"] for r in rows})
    result = summary(items, charges)
    result.update({"acciones": dict(Counter(x for x, _ in actions)), "huerfanos_sin_tocar": len(orphans),
                   "gastos_leidos": len(expenses), "modo": "dry-run" if a.dry_run else "escritura"})
    if not a.dry_run:
        result["aplicado"] = dict(apply(actions))
    if a.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        for k, v in result.items():
            print(f"{k}: {v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
