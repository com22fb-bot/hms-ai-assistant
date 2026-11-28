#!/usr/bin/env python3
"""Respaldo de Supabase Storage (archivos reales + manifiesto con sha256).

Subcomandos:
  dump DIR            Lee buckets y objetos (SOLO LECTURA) con SUPABASE_URL + SUPABASE_SECRET_KEY
                      y escribe DIR/manifest.json + DIR/objects/<bucket>/<path>.
  verify DIR          Recalcula sha256/tamaños contra el manifiesto.
  restore DIR --to-dir T           Reconstruye los objetos en un directorio aislado y verifica hashes.
  restore DIR --to-url URL         Sube a OTRO proyecto Storage (key en RESTORE_STORAGE_KEY).
                                   Se niega si URL es el proyecto de producción (SUPABASE_URL o PROD_REF).
  selftest            Fixture sintético en un servidor HTTP local que imita la API de Storage:
                      dump -> verify -> restore (dir y url) -> compara. No toca la red externa.

Idempotente: nunca escribe ni borra en el origen; el manifiesto es determinista
(orden por bucket/path, sin marcas de tiempo de la corrida) y su content_sha256
es igual entre corridas si Storage no cambió. Funciona con 0 buckets/objetos.
Nunca imprime claves.
"""
import hashlib, json, os, sys, urllib.parse, urllib.request, urllib.error

PROD_REF = os.environ.get("PROD_REF", "tgirnpystoydvbxlvlzz")
FORMAT = 1


def _req(method, url, key, body=None, headers=None, raw=False):
    h = {"apikey": key, "Authorization": f"Bearer {key}"}
    data = None
    if body is not None and not isinstance(body, (bytes, bytearray)):
        data = json.dumps(body).encode(); h["Content-Type"] = "application/json"
    elif body is not None:
        data = bytes(body)
    h.update(headers or {})
    r = urllib.request.Request(url, data=data, method=method, headers=h)
    with urllib.request.urlopen(r, timeout=120) as resp:
        b = resp.read()
        return b if raw else (json.loads(b) if b else None)


def safe_join(root, *parts):
    """Une root + bucket + path y rechaza claves que escapen de root (.., absolutas, NUL)."""
    for part in parts:
        if not part or "\x00" in part or part.startswith("/") or any(seg in ("..", "") for seg in part.split("/")):
            raise ValueError(f"clave de Storage no segura: {part!r}")
    base = os.path.realpath(root)
    full = os.path.realpath(os.path.join(base, *parts))
    if os.path.commonpath([base, full]) != base or full == base:
        raise ValueError(f"clave de Storage fuera del destino: {parts!r}")
    return full


def _q(path):
    return urllib.parse.quote(path, safe="/")


def list_objects(base, key, bucket, prefix=""):
    out, offset = [], 0
    while True:
        items = _req("POST", f"{base}/storage/v1/object/list/{_q(bucket)}", key,
                     {"prefix": prefix, "limit": 1000, "offset": offset,
                      "sortBy": {"column": "name", "order": "asc"}}) or []
        for it in items:
            full = f"{prefix}{it['name']}"
            if it.get("id") is None:  # carpeta
                out += list_objects(base, key, bucket, full + "/")
            else:
                out.append((full, it))
        if len(items) < 1000:
            return out
        offset += 1000


def content_digest(manifest):
    core = {"buckets": manifest["buckets"],
            "objects": [{k: o[k] for k in ("bucket", "path", "size", "sha256")} for o in manifest["objects"]]}
    return hashlib.sha256(json.dumps(core, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def dump(out, base=None, key=None):
    base = (base or os.environ["SUPABASE_URL"]).rstrip("/")
    key = key or os.environ["SUPABASE_SECRET_KEY"]
    os.makedirs(os.path.join(out, "objects"), exist_ok=True)
    buckets = sorted(_req("GET", f"{base}/storage/v1/bucket", key) or [], key=lambda b: b["id"])
    mb, mo = [], []
    for b in buckets:
        mb.append({k: b.get(k) for k in ("id", "name", "public", "file_size_limit", "allowed_mime_types")})
        for path, it in sorted(list_objects(base, key, b["id"])):
            data = _req("GET", f"{base}/storage/v1/object/authenticated/{_q(b['id'])}/{_q(path)}", key, raw=True)
            dst = safe_join(os.path.join(out, "objects"), b["id"], path)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, "wb") as f:
                f.write(data)
            meta = it.get("metadata") or {}
            mo.append({"bucket": b["id"], "path": path, "size": len(data),
                       "sha256": hashlib.sha256(data).hexdigest(),
                       "content_type": meta.get("mimetype"), "cache_control": meta.get("cacheControl"),
                       "user_metadata": it.get("user_metadata"),
                       "created_at": it.get("created_at"), "updated_at": it.get("updated_at")})
    m = {"format": FORMAT, "source_ref": urllib.parse.urlparse(base).hostname.split(".")[0],
         "bucket_count": len(mb), "object_count": len(mo), "total_bytes": sum(o["size"] for o in mo),
         "buckets": mb, "objects": mo}
    m["content_sha256"] = content_digest(m)
    with open(os.path.join(out, "manifest.json"), "w") as f:
        json.dump(m, f, indent=2, sort_keys=True)
    print(f"storage dump OK buckets={m['bucket_count']} objects={m['object_count']} bytes={m['total_bytes']} content_sha256={m['content_sha256']}")
    return m


def load(d):
    with open(os.path.join(d, "manifest.json")) as f:
        m = json.load(f)
    assert m.get("format") == FORMAT, "formato de manifiesto desconocido"
    assert m["object_count"] == len(m["objects"]) and m["bucket_count"] == len(m["buckets"]), "conteos inconsistentes"
    assert m["content_sha256"] == content_digest(m), "content_sha256 no coincide"
    return m


def verify(d, root=None):
    m = load(d); root = root or os.path.join(d, "objects"); bad = 0
    ids = {b["id"] for b in m["buckets"]}
    for o in m["objects"]:
        p = safe_join(root, o["bucket"], o["path"])
        if o["bucket"] not in ids or not os.path.isfile(p):
            print("FALTA", o["bucket"], o["path"]); bad += 1; continue
        data = open(p, "rb").read()
        if len(data) != o["size"] or hashlib.sha256(data).hexdigest() != o["sha256"]:
            print("HASH/TAMAÑO DISTINTO", o["bucket"], o["path"]); bad += 1
    print(f"storage verify {'OK' if not bad else 'FALLA'} objects={len(m['objects'])} errores={bad}")
    return bad == 0


def restore_dir(d, target):
    import shutil
    m = load(d)
    for b in m["buckets"]:
        os.makedirs(safe_join(target, b["id"]), exist_ok=True)
    for o in m["objects"]:
        dst = safe_join(target, o["bucket"], o["path"])
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(safe_join(os.path.join(d, "objects"), o["bucket"], o["path"]), dst)
    return verify(d, root=target)


def restore_url(d, url, key):
    host = urllib.parse.urlparse(url).hostname or ""
    prod = urllib.parse.urlparse(os.environ.get("SUPABASE_URL", "")).hostname
    if PROD_REF in host or (prod and host == prod):
        sys.exit("NEGADO: el destino es producción; restaurar solo en un proyecto aislado")
    m = load(d); url = url.rstrip("/")
    for b in m["buckets"]:
        try:
            _req("POST", f"{url}/storage/v1/bucket", key, {k: v for k, v in b.items() if v is not None})
        except urllib.error.HTTPError as e:
            if e.code not in (400, 409):
                raise
    for o in m["objects"]:
        data = open(safe_join(os.path.join(d, "objects"), o["bucket"], o["path"]), "rb").read()
        h = {"Content-Type": o.get("content_type") or "application/octet-stream", "x-upsert": "false"}
        if o.get("cache_control"):
            h["Cache-Control"] = f"max-age={o['cache_control'].replace('max-age=', '')}"
        _req("POST", f"{url}/storage/v1/object/{_q(o['bucket'])}/{_q(o['path'])}", key, data, h)
    # comprobación: volver a leer desde el destino y comparar hashes
    import tempfile
    with tempfile.TemporaryDirectory() as t:
        m2 = dump(t, url, key)
    ok = m2["content_sha256"] == m["content_sha256"]
    print(f"storage restore-url {'OK' if ok else 'FALLA'} objects={m2['object_count']}")
    return ok


def selftest():
    import tempfile, threading, http.server
    def make_handler(store):
      class H(http.server.BaseHTTPRequestHandler):
          def log_message(self, *a): pass
          def _send(self, code, body=b"", ctype="application/json"):
              self.send_response(code); self.send_header("Content-Type", ctype)
              self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
          def do_GET(self):
              p = urllib.parse.unquote(self.path)
              if p == "/storage/v1/bucket":
                  return self._send(200, json.dumps(list(store["buckets"].values())).encode())
              pre = "/storage/v1/object/authenticated/"
              if p.startswith(pre):
                  b, path = p[len(pre):].split("/", 1)
                  return self._send(200, store["objects"][(b, path)][0], "application/octet-stream")
              self._send(404)
          def do_POST(self):
              n = int(self.headers.get("Content-Length") or 0); body = self.rfile.read(n)
              p = urllib.parse.unquote(self.path)
              if p == "/storage/v1/bucket":
                  b = json.loads(body); store["buckets"][b["id"]] = b; return self._send(200, b"{}")
              pre = "/storage/v1/object/list/"
              if p.startswith(pre):
                  b = p[len(pre):]; q = json.loads(body); prefix = q["prefix"]; seen, items = set(), []
                  for (bb, path), (data, ct) in sorted(store["objects"].items()):
                      if bb != b or not path.startswith(prefix): continue
                      rest = path[len(prefix):]
                      if "/" in rest:
                          f = rest.split("/")[0]
                          if f not in seen: seen.add(f); items.append({"name": f, "id": None})
                      else:
                          items.append({"name": rest, "id": "x", "metadata": {"mimetype": ct, "cacheControl": "max-age=3600", "size": len(data)}})
                  return self._send(200, json.dumps(items[q["offset"]:q["offset"] + q["limit"]]).encode())
              pre = "/storage/v1/object/"
              if p.startswith(pre):
                  b, path = p[len(pre):].split("/", 1)
                  if (b, path) in store["objects"]: return self._send(409, b"{}")
                  store["objects"][(b, path)] = (body, self.headers.get("Content-Type")); return self._send(200, b"{}")
              self._send(404)
      return H

    def serve(store):
        s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), make_handler(store))
        threading.Thread(target=s.serve_forever, daemon=True).start(); return s

    store = {"buckets": {}, "objects": {}}
    src = serve(store); base = f"http://127.0.0.1:{src.server_port}"
    with tempfile.TemporaryDirectory() as t:
        # 1) 0 objetos
        m0 = dump(os.path.join(t, "empty"), base, "fake")
        assert m0["object_count"] == 0 and verify(os.path.join(t, "empty"))
        # 2) fixture sintético
        store["buckets"] = {"avatars": {"id": "avatars", "name": "avatars", "public": False},
                            "docs": {"id": "docs", "name": "docs", "public": False, "file_size_limit": 1048576}}
        store["objects"] = {("avatars", "u1/foto.png"): (os.urandom(2048), "image/png"),
                            ("avatars", "u2/a b/ñandú.jpg"): (os.urandom(10), "image/jpeg"),
                            ("docs", "contrato.pdf"): (b"%PDF-1.4 sintetico", "application/pdf"),
                            ("docs", "vacio.txt"): (b"", "text/plain")}
        d1, d2 = os.path.join(t, "a"), os.path.join(t, "b")
        m1 = dump(d1, base, "fake"); m2 = dump(d2, base, "fake")
        assert m1["object_count"] == 4 and m1["content_sha256"] == m2["content_sha256"], "no idempotente"
        assert restore_dir(d1, os.path.join(t, "restaurado"))
        dst = serve({"buckets": {}, "objects": {}})
        assert restore_url(d1, f"http://127.0.0.1:{dst.server_port}", "fake")
        # 3) corrupción detectada
        with open(os.path.join(d1, "objects", "docs", "contrato.pdf"), "ab") as f: f.write(b"x")
        assert not verify(d1)
        # 4) claves maliciosas rechazadas (path traversal)
        for bad in ("../fuera.txt", "a/../../x", "/abs", "a//b"):
            try:
                safe_join(t, "docs", bad); raise AssertionError(f"no rechazó {bad}")
            except ValueError:
                pass
        store["objects"][("docs", "../../escape.txt")] = (b"x", "text/plain")
        try:
            dump(os.path.join(t, "c"), base, "fake"); raise AssertionError("dump aceptó traversal")
        except ValueError:
            pass
        assert not os.path.exists(os.path.join(t, "escape.txt"))
    print("SELFTEST OK (0 objetos, 4 objetos/2 buckets, idempotencia, restauración dir+url, corrupción detectada, traversal rechazado)")


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a: sys.exit(__doc__)
    if a[0] == "dump": dump(a[1])
    elif a[0] == "verify": sys.exit(0 if verify(a[1]) else 1)
    elif a[0] == "restore" and a[2] == "--to-dir": sys.exit(0 if restore_dir(a[1], a[3]) else 1)
    elif a[0] == "restore" and a[2] == "--to-url": sys.exit(0 if restore_url(a[1], a[3], os.environ["RESTORE_STORAGE_KEY"]) else 1)
    elif a[0] == "selftest": selftest()
    else: sys.exit(__doc__)
