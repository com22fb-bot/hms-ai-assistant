#!/usr/bin/env python3
"""Benchmark AISLADO del paquete de ahorro R2 y velocidad de ingesta.

No toca producción, ni Supabase, ni buzones reales, ni R2: usa un corpus
sintético reproducible (semilla fija) y un servidor IMAP falso local.

Mide:
  1. Almacenamiento de cuerpos: antes vs. después (ruido sin cuerpo completo +
     cuerpos pesados/antiguos en gzip en almacén local tipo R2).
  2. Tiempo de descarga IMAP: antes vs. después (filtrado por encabezados que
     evita bajar las partes de texto del ruido) con latencia simulada.
  3. Orden de descarga: posición media de los 10% más recientes.
"""
from __future__ import annotations

import json
import os
import random
import statistics
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.services import body_storage as bs  # noqa: E402
from app.services import ingest_order as io  # noqa: E402

SEED = 20261227
N = 4000
WORDS = ("hola gracias reunion proyecto informe datos semana equipo cliente servicio cuenta sistema proceso "
         "resultado siguiente manera parte tiempo trabajo casa ciudad mexico compra precio total fecha").split()


def text(rng: random.Random, n: int) -> str:
    return " ".join(rng.choice(WORDS) for _ in range(n))


def corpus() -> list[dict]:
    rng = random.Random(SEED)
    now = datetime(2026, 12, 27, tzinfo=timezone.utc)
    rows = []
    for i in range(N):
        kind = rng.random()
        age = rng.randint(0, 365)
        received = (now - timedelta(days=age, minutes=rng.randint(0, 1400))).isoformat()
        if kind < 0.45:  # promoción / boletín
            body = text(rng, rng.randint(300, 1500))
            html = "<html><body>" + "".join(f"<tr><td>{text(rng, 12)}</td></tr>" for _ in range(rng.randint(40, 200))) + "</body></html>"
            row = dict(sender="Tienda <news@tienda-ejemplo.com>", subject=rng.choice(["Ofertas de la semana", "Boletin mensual", "Descuentos exclusivos"]),
                       labels=["CATEGORY_PROMOTIONS"], headers={"List-Unsubscribe": "<mailto:u>"})
        elif kind < 0.75:  # importante
            body = text(rng, rng.randint(60, 400))
            html = "<div>" + "".join(f"<p>{text(rng, 15)}</p>" for _ in range(rng.randint(5, 40))) + "</div>"
            sender, subject = rng.choice([
                ("Banco <avisos@banco-ejemplo.com>", "Cargo a tu tarjeta"),
                ("Amazon <pedidos@amazon-ejemplo.com>", "Tu pedido fue enviado"),
                ("Google <no-reply@google-ejemplo.com>", "Alerta de seguridad"),
                ("Escuela <direccion@escuela-ejemplo>", "Aviso para familias"),
            ])
            row = dict(sender=sender, subject=subject, labels=["INBOX"], headers={})
        else:  # personal / otro
            body = text(rng, rng.randint(30, 300))
            html = None if rng.random() < 0.5 else "<p>" + text(rng, rng.randint(30, 200)) + "</p>"
            row = dict(sender="Ana <ana@ejemplo.com>", subject="Fotos y planes", labels=["INBOX"], headers={})
        row.update(id=f"m{i}", account_id="bench", body_text=body, body_html=html, snippet=body[:200],
                   received_at=received, case_processed=True, direction="inbound")
        rows.append(row)
    return rows


def size(row: dict) -> int:
    return len(str(row.get("body_text") or "").encode()) + len(str(row.get("body_html") or "").encode())


class _Table:
    def __init__(self, db):
        self.db, self.values, self.key = db, None, None

    def update(self, values):
        self.values = dict(values)
        return self

    def eq(self, _c, v):
        self.key = v
        return self

    def execute(self):
        self.db[self.key].update(self.values)


class _Client:
    def __init__(self, rows):
        self.db = {r["id"]: r for r in rows}

    def table(self, _n):
        return _Table(self.db)


def storage_bench(rows: list[dict]) -> dict:
    before = sum(size(r) for r in rows)
    os.environ[bs.NOISE_FLAG] = "true"
    trimmed = 0
    critical_trimmed = 0
    work = [dict(r) for r in rows]
    for r in work:
        if bs.trim_noise_row(r, r["headers"]):
            trimmed += 1
            if bs.is_important_mail(r["sender"], r["subject"], r["labels"]):
                critical_trimmed += 1
    after_noise = sum(size(r) for r in work)

    os.environ[bs.OFFLOAD_FLAG] = "true"
    tmp = tempfile.TemporaryDirectory()
    store = bs.LocalBodyStore(tmp.name)
    client = _Client(work)
    moved = 0
    gz_total = 0
    now = datetime(2026, 12, 27, tzinfo=timezone.utc)
    for r in work:
        if bs.offload_candidate(r, min_bytes=16384, older_than_days=90, now=now):
            res = bs.offload_message(client, r, store, dry_run=False)
            moved += 1
            gz_total += res["gz_bytes"]
    db_after = sum(size(r) for r in work)
    # verificar ida y vuelta de una muestra
    sample = [r for r in work if r.get("body_storage") == "r2"][:50]
    ok = 0
    for r in sample:
        t, h = bs.unpack_body(store.get(r["body_r2_key"]), r["body_sha256"])
        ok += 1
    tmp.cleanup()
    os.environ.pop(bs.NOISE_FLAG, None)
    os.environ.pop(bs.OFFLOAD_FLAG, None)
    mb = 1024 * 1024
    return {
        "mensajes": len(rows),
        "ruido_recortado": trimmed,
        "criticos_recortados": critical_trimmed,
        "cuerpos_movidos_a_r2": moved,
        "mb_antes": round(before / mb, 2),
        "mb_bd_tras_ruido": round(after_noise / mb, 2),
        "ahorro_ruido_pct": round((before - after_noise) * 100 / before, 1),
        "mb_bd_tras_ruido_y_r2": round(db_after / mb, 2),
        "mb_r2_gzip": round(gz_total / mb, 2),
        "ahorro_bd_total_pct": round((before - db_after) * 100 / before, 1),
        "mb_total_bd_mas_r2": round((db_after + gz_total) / mb, 2),
        "ahorro_total_incluyendo_r2_pct": round((before - db_after - gz_total) * 100 / before, 1),
        "muestra_roundtrip_ok": f"{ok}/{len(sample)}",
    }


def _raw(row: dict) -> bytes:
    extra = b"".join(f"{k}: {v}\r\n".encode() for k, v in row["headers"].items())
    html = row["body_html"]
    if html:
        b = "bnd"
        return (f"From: {row['sender']}\r\nSubject: {row['subject']}\r\n".encode() + extra +
                f"Content-Type: multipart/alternative; boundary={b}\r\n\r\n--{b}\r\nContent-Type: text/plain\r\n\r\n".encode()
                + row["body_text"].encode() + f"\r\n--{b}\r\nContent-Type: text/html\r\n\r\n".encode() + html.encode()
                + f"\r\n--{b}--\r\n".encode())
    return (f"From: {row['sender']}\r\nSubject: {row['subject']}\r\n".encode() + extra +
            b"Content-Type: text/plain\r\n\r\n" + row["body_text"].encode())


class _SlowServer:
    """Envuelve el IMAP falso y simula latencia por comando y por KB transferido."""

    def __init__(self, inner, rtt=0.004, per_kb=0.0004):
        self.inner, self.rtt, self.per_kb = inner, rtt, per_kb
        self.bytes = 0

    def uid(self, command, uid_set, *items):
        status, data = self.inner.uid(command, uid_set, *items)
        transferred = 0
        for item in data or []:
            if isinstance(item, tuple):
                transferred += len(item[1])
            elif isinstance(item, (bytes, bytearray)):
                transferred += len(item)
        self.bytes += transferred
        time.sleep(self.rtt + self.per_kb * transferred / 1024)
        return status, data


def download_bench(rows: list[dict]) -> dict:
    from tests.imap_fake import FakeImapServer
    from app.services.yahoo_import import _fetch_uid_batch

    subset = rows[:600]
    messages = {str(i + 1): _raw(r) for i, r in enumerate(subset)}
    uids = list(messages)
    results = {}
    for label, flag in (("antes", None), ("despues", "true")):
        if flag:
            os.environ[bs.NOISE_FLAG] = flag
        else:
            os.environ.pop(bs.NOISE_FLAG, None)
        server = _SlowServer(FakeImapServer(messages))
        skip = (lambda hdr: bs.headers_indicate_noise(hdr, ["INBOX"], "inbound")) if flag else None
        t0 = time.perf_counter()
        got = 0
        for start in range(0, len(uids), 40):
            got += len(_fetch_uid_batch(server, uids[start:start + 40], skip_body=skip))
        results[label] = {"segundos": round(time.perf_counter() - t0, 2), "mb_transferidos": round(server.bytes / 1024 / 1024, 2), "mensajes": got}
    os.environ.pop(bs.NOISE_FLAG, None)
    a, d = results["antes"], results["despues"]
    results["mejora_tiempo_pct"] = round((a["segundos"] - d["segundos"]) * 100 / a["segundos"], 1)
    results["menos_transferencia_pct"] = round((a["mb_transferidos"] - d["mb_transferidos"]) * 100 / a["mb_transferidos"], 1)
    return results


def order_bench() -> dict:
    rng = random.Random(SEED)
    base = datetime(2026, 1, 1, tzinfo=timezone.utc).timestamp()
    folders = {"INBOX": [], "Sent": [], "Archive": []}
    dates = {}
    for folder, count in (("INBOX", 3000), ("Sent", 800), ("Archive", 1200)):
        for uid in range(1, count + 1):
            ref = f"{folder}{uid}"
            folders[folder].append(ref)
            dates[ref] = base + rng.random() * 365 * 86400
    for folder in folders:
        folders[folder].sort(key=lambda r: dates[r], reverse=True)
    current = folders["INBOX"] + folders["Sent"] + folders["Archive"]
    newest = io.merge_newest_first(current, dates)
    top = set(sorted(current, key=lambda r: dates[r], reverse=True)[: len(current) // 10])

    def mean_pos(order):
        return statistics.mean(i for i, r in enumerate(order) if r in top)

    def top_in_first_pages(order, n=500):
        return sum(1 for r in order[:n] if r in top)

    return {
        "referencias": len(current),
        "posicion_media_10pct_mas_recientes_antes": round(mean_pos(current)),
        "posicion_media_10pct_mas_recientes_despues": round(mean_pos(newest)),
        "de_los_500_mas_recientes_en_primeras_500_antes": top_in_first_pages(current),
        "de_los_500_mas_recientes_en_primeras_500_despues": top_in_first_pages(newest),
    }


def main() -> None:
    rows = corpus()
    report = {
        "aislado": True,
        "semilla": SEED,
        "almacenamiento": storage_bench(rows),
        "descarga_imap_simulada": download_bench(rows),
        "orden": order_bench(),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
