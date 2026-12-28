#!/usr/bin/env python3
"""Respaldo de los cuerpos de correo en R2 (bodies/) con manifiesto sha256.

Subcomandos:
  dump DIR [--bucket B] [--prefix bodies/] [--endpoint-url URL]
                      Lista y descarga (SOLO LECTURA: list-objects-v2 + get-object) todos los
                      objetos bajo el prefijo y escribe DIR/manifest.json + DIR/objects/<ruta relativa>.
  verify DIR          Recalcula sha256/tamaños de cada archivo, el content_sha256 del manifiesto
                      y detecta archivos faltantes o sobrantes. Sale con código 1 si algo falla.
  selftest            Pruebas sin red (cliente S3 falso): 0 objetos, objetos anidados, idempotencia,
                      corrupción de un byte, archivo faltante, archivo extra, manifiesto alterado
                      y path traversal. No toca la red.

Credenciales: las toma awscli de AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY (o de
R2_ACCESS_KEY_ID / R2_SECRET_ACCESS_KEY si las primeras no están). Endpoint: --endpoint-url,
R2_ENDPOINT o https://$CLOUDFLARE_ACCOUNT_ID.r2.cloudflarestorage.com.
Usa solo awscli + biblioteca estándar (sin boto3), igual que los workflows de respaldo.
Nunca escribe ni borra en R2. Nunca imprime claves ni contenido de objetos.
"""
import argparse, hashlib, json, os, subprocess, sys, tempfile

FORMAT = 1
DEFAULT_BUCKET = "donexto-backups"
DEFAULT_PREFIX = "bodies/"


def safe_join(root, rel):
    """Une root + ruta relativa y rechaza rutas que escapen de root (.., ., absolutas, NUL, barra invertida)."""
    if (not rel or "\x00" in rel or "\\" in rel or rel.startswith("/")
            or any(seg in ("..", ".", "") for seg in rel.split("/"))):
        raise ValueError(f"clave R2 no segura: {rel!r}")
    base = os.path.realpath(root)
    full = os.path.realpath(os.path.join(base, rel))
    if os.path.commonpath([base, full]) != base or full == base:
        raise ValueError(f"clave R2 fuera del destino: {rel!r}")
    return full


def norm_prefix(prefix):
    prefix = (prefix or DEFAULT_PREFIX).strip().lstrip("/")
    if not prefix.endswith("/"):
        prefix += "/"
    if any(seg in ("..", ".", "") for seg in prefix.rstrip("/").split("/")):
        raise ValueError(f"prefijo no seguro: {prefix!r}")
    return prefix


def resolve_endpoint(endpoint=None):
    endpoint = (endpoint or os.environ.get("R2_ENDPOINT") or "").strip()
    if not endpoint and os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip():
        endpoint = f"https://{os.environ['CLOUDFLARE_ACCOUNT_ID'].strip()}.r2.cloudflarestorage.com"
    if not endpoint:
        raise SystemExit("FALTA endpoint R2: use --endpoint-url, R2_ENDPOINT o CLOUDFLARE_ACCOUNT_ID")
    return endpoint


class AwsCliClient:
    """Cliente S3 mínimo de SOLO LECTURA sobre awscli (list-objects-v2 y get-object)."""

    def __init__(self, endpoint):
        self.endpoint = endpoint
        self.env = dict(os.environ)
        if not self.env.get("AWS_ACCESS_KEY_ID") and self.env.get("R2_ACCESS_KEY_ID"):
            self.env["AWS_ACCESS_KEY_ID"] = self.env["R2_ACCESS_KEY_ID"]
        if not self.env.get("AWS_SECRET_ACCESS_KEY") and self.env.get("R2_SECRET_ACCESS_KEY"):
            self.env["AWS_SECRET_ACCESS_KEY"] = self.env["R2_SECRET_ACCESS_KEY"]
        self.env.setdefault("AWS_DEFAULT_REGION", "auto")

    def _run(self, args):
        p = subprocess.run(["aws", "s3api", *args, "--endpoint-url", self.endpoint],
                           env=self.env, capture_output=True)
        if p.returncode != 0:
            err = p.stderr.decode("utf-8", "replace").strip().splitlines()
            raise RuntimeError(f"aws s3api {args[0]} falló: {err[-1] if err else p.returncode}")
        return p.stdout

    def list_keys(self, bucket, prefix):
        keys, token = [], None
        while True:
            args = ["list-objects-v2", "--bucket", bucket, "--prefix", prefix,
                    "--no-paginate", "--output", "json"]
            if token:
                args += ["--continuation-token", token]
            out = self._run(args).decode("utf-8")
            data = json.loads(out) if out.strip() else {}
            keys += [o["Key"] for o in data.get("Contents", []) or []]
            if not data.get("IsTruncated"):
                return keys
            token = data.get("NextContinuationToken")
            if not token:
                return keys

    def get(self, bucket, key):
        with tempfile.TemporaryDirectory() as t:
            dst = os.path.join(t, "obj")
            self._run(["get-object", "--bucket", bucket, "--key", key, dst])
            with open(dst, "rb") as f:
                return f.read()


def content_digest(manifest):
    core = {"bucket": manifest["bucket"], "prefix": manifest["prefix"],
            "objects": [{k: o[k] for k in ("key", "size", "sha256")} for o in manifest["objects"]]}
    return hashlib.sha256(json.dumps(core, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def dump(out, bucket=DEFAULT_BUCKET, prefix=DEFAULT_PREFIX, client=None, endpoint=None):
    prefix = norm_prefix(prefix)
    client = client or AwsCliClient(resolve_endpoint(endpoint))
    objroot = os.path.join(out, "objects")
    os.makedirs(objroot, exist_ok=True)
    objs = []
    for key in sorted(set(client.list_keys(bucket, prefix))):
        if not key.startswith(prefix):
            raise ValueError(f"objeto fuera del prefijo {prefix!r}")
        rel = key[len(prefix):]
        if rel == "" or key.endswith("/"):
            continue  # marcador de carpeta
        dst = safe_join(objroot, rel)
        data = client.get(bucket, key)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "wb") as f:
            f.write(data)
        objs.append({"key": key, "path": rel, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    m = {"format": FORMAT, "bucket": bucket, "prefix": prefix, "object_count": len(objs),
         "total_bytes": sum(o["size"] for o in objs), "objects": objs}
    m["content_sha256"] = content_digest(m)
    with open(os.path.join(out, "manifest.json"), "w") as f:
        json.dump(m, f, indent=2, sort_keys=True)
    print(f"bodies dump OK bucket={bucket} prefix={prefix} objects={m['object_count']} "
          f"bytes={m['total_bytes']} content_sha256={m['content_sha256']}")
    return m


def load(d):
    with open(os.path.join(d, "manifest.json")) as f:
        m = json.load(f)
    if m.get("format") != FORMAT:
        raise ValueError("formato de manifiesto desconocido")
    if m["object_count"] != len(m["objects"]):
        raise ValueError("object_count inconsistente")
    if m["total_bytes"] != sum(o["size"] for o in m["objects"]):
        raise ValueError("total_bytes inconsistente")
    if m["content_sha256"] != content_digest(m):
        raise ValueError("content_sha256 no coincide")
    return m


def verify(d):
    try:
        m = load(d)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as e:
        print(f"bodies verify FALLA manifiesto: {e}")
        return False
    root = os.path.join(d, "objects")
    bad, expected = 0, set()
    prefix = m["prefix"]
    for o in m["objects"]:
        rel = o["key"][len(prefix):] if o["key"].startswith(prefix) else None
        try:
            if rel is None or rel != o.get("path", rel):
                raise ValueError("clave fuera del prefijo")
            p = safe_join(root, rel)
        except ValueError:
            print("CLAVE NO SEGURA", o.get("key")); bad += 1; continue
        expected.add(os.path.normpath(rel))
        if not os.path.isfile(p) or os.path.islink(p):
            print("FALTA", o["key"]); bad += 1; continue
        with open(p, "rb") as f:
            data = f.read()
        if len(data) != o["size"] or hashlib.sha256(data).hexdigest() != o["sha256"]:
            print("HASH/TAMAÑO DISTINTO", o["key"]); bad += 1
    # archivos sobrantes (en objects/ o junto al manifiesto)
    found = set()
    for dirpath, dirnames, filenames in os.walk(root):
        for name in filenames + [n for n in dirnames if os.path.islink(os.path.join(dirpath, n))]:
            found.add(os.path.normpath(os.path.relpath(os.path.join(dirpath, name), root)))
    for extra in sorted(found - expected):
        print("SOBRA", extra); bad += 1
    for name in sorted(os.listdir(d)):
        if name not in ("manifest.json", "objects"):
            print("SOBRA", name); bad += 1
    print(f"bodies verify {'OK' if not bad else 'FALLA'} objects={len(m['objects'])} errores={bad}")
    return bad == 0


class _FakeClient:
    def __init__(self, objects):
        self.objects = objects
        self.writes = 0

    def list_keys(self, bucket, prefix):
        return [k for k in self.objects if k.startswith(prefix)]

    def get(self, bucket, key):
        return self.objects[key]


def selftest():
    with tempfile.TemporaryDirectory() as t:
        # 1) 0 objetos
        e = os.path.join(t, "empty")
        m0 = dump(e, client=_FakeClient({"db/x": b"no"}))
        assert m0["object_count"] == 0 and m0["total_bytes"] == 0 and verify(e), "0 objetos"
        # 2) objetos anidados + idempotencia; ignora otros prefijos
        objs = {"bodies/acc1/m1.json.gz": os.urandom(300), "bodies/acc1/sub/m2.json.gz": os.urandom(50),
                "bodies/acc2/m3.json.gz": b"", "bodies/raiz.json.gz": b"r",
                "bodies-snapshots/otro.tar.gpg": b"no", "db/x": b"no"}
        a, b = os.path.join(t, "a"), os.path.join(t, "b")
        m1 = dump(a, client=_FakeClient(objs)); m2 = dump(b, client=_FakeClient(dict(reversed(list(objs.items())))))
        assert m1["object_count"] == 4 and m1["content_sha256"] == m2["content_sha256"], "anidados/idempotencia"
        assert verify(a) and verify(b)
        # 3) corrupción de un byte
        c = os.path.join(t, "c"); dump(c, client=_FakeClient(objs))
        p = os.path.join(c, "objects", "acc1", "m1.json.gz")
        data = bytearray(open(p, "rb").read()); data[0] ^= 0x01; open(p, "wb").write(bytes(data))
        assert not verify(c), "corrupción no detectada"
        # 4) archivo faltante
        c = os.path.join(t, "d"); dump(c, client=_FakeClient(objs))
        os.remove(os.path.join(c, "objects", "acc2", "m3.json.gz"))
        assert not verify(c), "faltante no detectado"
        # 5) archivo extra
        c = os.path.join(t, "e"); dump(c, client=_FakeClient(objs))
        open(os.path.join(c, "objects", "acc1", "extra.bin"), "wb").write(b"x")
        assert not verify(c), "extra no detectado"
        # 6) manifiesto alterado
        c = os.path.join(t, "f"); dump(c, client=_FakeClient(objs))
        mp = os.path.join(c, "manifest.json"); mm = json.load(open(mp)); mm["objects"][0]["size"] += 1
        json.dump(mm, open(mp, "w"))
        assert not verify(c), "manifiesto alterado no detectado"
        # 7) path traversal
        for bad in ("../fuera", "a/../../x", "/abs", "a//b", "./a", "a\\b"):
            try:
                safe_join(t, bad); raise AssertionError(f"no rechazó {bad}")
            except ValueError:
                pass
        try:
            dump(os.path.join(t, "g"), client=_FakeClient({"bodies/../../escape.txt": b"x"}))
            raise AssertionError("dump aceptó traversal")
        except ValueError:
            pass
        assert not os.path.exists(os.path.join(t, "escape.txt"))
    print("SELFTEST OK (0 objetos, anidados, idempotencia, corrupción de 1 byte, faltante, extra, manifiesto alterado, traversal)")


def main(argv):
    ap = argparse.ArgumentParser(description="Respaldo solo lectura de bodies/ en R2")
    ap.add_argument("cmd", choices=["dump", "verify", "selftest"])
    ap.add_argument("dir", nargs="?")
    ap.add_argument("--bucket", default=os.environ.get("R2_BODIES_BUCKET", DEFAULT_BUCKET))
    ap.add_argument("--prefix", default=os.environ.get("BODY_OFFLOAD_R2_PREFIX", DEFAULT_PREFIX))
    ap.add_argument("--endpoint-url", default=None)
    a = ap.parse_args(argv)
    if a.cmd == "selftest":
        selftest(); return 0
    if not a.dir:
        ap.error("falta DIR")
    if a.cmd == "dump":
        dump(a.dir, a.bucket, a.prefix, endpoint=a.endpoint_url); return 0
    return 0 if verify(a.dir) else 1


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1:]))
