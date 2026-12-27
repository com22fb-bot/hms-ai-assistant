import contextlib, io, json, os, sys, tempfile, unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import backup_r2_bodies as b

OBJS = {
    "bodies/acc1/m1.json.gz": b"uno" * 40,
    "bodies/acc1/sub/m2.json.gz": b"dos",
    "bodies/acc2/m3.json.gz": b"",
    "bodies/raiz.json.gz": b"raiz",
    "bodies-snapshots/no.tar.gpg": b"otro prefijo",
    "db/no.dump.gpg": b"otro prefijo",
}


class Fake:
    def __init__(self, objects):
        self.objects = dict(objects)
        self.calls = []

    def list_keys(self, bucket, prefix):
        self.calls.append(("list", bucket, prefix))
        return [k for k in self.objects if k.startswith(prefix)]

    def get(self, bucket, key):
        self.calls.append(("get", bucket, key))
        return self.objects[key]


def quiet(fn, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **k)


class BodiesBackup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.t = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def d(self, name):
        return os.path.join(self.t, name)

    def test_cero_objetos(self):
        out = self.d("empty")
        m = quiet(b.dump, out, client=Fake({"db/x": b"x"}))
        self.assertEqual(m["object_count"], 0)
        self.assertEqual(m["total_bytes"], 0)
        self.assertEqual(m["objects"], [])
        with open(os.path.join(out, "manifest.json")) as f:
            self.assertEqual(json.load(f)["content_sha256"], m["content_sha256"])
        self.assertTrue(quiet(b.verify, out))
        self.assertEqual(quiet(b.main, ["verify", out]), 0)

    def test_objetos_anidados_y_solo_lectura(self):
        out = self.d("nested")
        fake = Fake(OBJS)
        m = quiet(b.dump, out, client=fake)
        self.assertEqual(m["object_count"], 4)
        self.assertEqual(sorted(o["path"] for o in m["objects"]),
                         ["acc1/m1.json.gz", "acc1/sub/m2.json.gz", "acc2/m3.json.gz", "raiz.json.gz"])
        self.assertEqual([o["key"] for o in m["objects"]], sorted(o["key"] for o in m["objects"]))
        self.assertTrue(os.path.isfile(os.path.join(out, "objects", "acc1", "sub", "m2.json.gz")))
        self.assertEqual(m["total_bytes"], sum(len(OBJS[o["key"]]) for o in m["objects"]))
        self.assertTrue(all(c[0] in ("list", "get") for c in fake.calls))
        self.assertTrue(quiet(b.verify, out))

    def test_idempotente_y_prefijo_sin_barra(self):
        a, c = self.d("a"), self.d("c")
        m1 = quiet(b.dump, a, client=Fake(OBJS))
        m2 = quiet(b.dump, c, prefix="bodies", client=Fake(dict(reversed(list(OBJS.items())))))
        self.assertEqual(m1["content_sha256"], m2["content_sha256"])
        self.assertEqual(m2["prefix"], "bodies/")

    def test_corrupcion_de_un_byte(self):
        out = self.d("corrupt")
        quiet(b.dump, out, client=Fake(OBJS))
        p = os.path.join(out, "objects", "acc1", "m1.json.gz")
        data = bytearray(open(p, "rb").read())
        data[5] ^= 0x01
        open(p, "wb").write(bytes(data))
        self.assertFalse(quiet(b.verify, out))
        self.assertEqual(quiet(b.main, ["verify", out]), 1)

    def test_archivo_faltante(self):
        out = self.d("missing")
        quiet(b.dump, out, client=Fake(OBJS))
        os.remove(os.path.join(out, "objects", "acc2", "m3.json.gz"))
        self.assertFalse(quiet(b.verify, out))

    def test_archivo_extra(self):
        out = self.d("extra")
        quiet(b.dump, out, client=Fake(OBJS))
        open(os.path.join(out, "objects", "acc1", "extra.bin"), "wb").write(b"x")
        self.assertFalse(quiet(b.verify, out))
        out2 = self.d("extra2")
        quiet(b.dump, out2, client=Fake(OBJS))
        open(os.path.join(out2, "suelto.txt"), "wb").write(b"x")
        self.assertFalse(quiet(b.verify, out2))

    def test_manifiesto_alterado(self):
        out = self.d("manifest")
        quiet(b.dump, out, client=Fake(OBJS))
        mp = os.path.join(out, "manifest.json")
        m = json.load(open(mp))
        m["objects"][0]["sha256"] = "0" * 64
        json.dump(m, open(mp, "w"))
        self.assertFalse(quiet(b.verify, out))

    def test_path_traversal(self):
        for bad in ("../fuera.txt", "a/../../x", "/abs", "a//b", "./a", "a\\b", "", "a/.."):
            with self.assertRaises(ValueError, msg=bad):
                b.safe_join(self.t, bad)
        for key in ("bodies/../escape.txt", "bodies/a/../../escape.txt", "bodies//escape.txt"):
            with self.assertRaises(ValueError, msg=key):
                quiet(b.dump, self.d("trav"), client=Fake({key: b"x"}))
        self.assertFalse(os.path.exists(os.path.join(self.t, "escape.txt")))
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(self.t), "escape.txt")))

    def test_manifiesto_con_clave_traversal_falla_verify(self):
        out = self.d("mtrav")
        quiet(b.dump, out, client=Fake(OBJS))
        mp = os.path.join(out, "manifest.json")
        m = json.load(open(mp))
        m["objects"][0]["key"] = "bodies/../../fuera"
        m["objects"][0]["path"] = "../../fuera"
        m["content_sha256"] = b.content_digest(m)
        json.dump(m, open(mp, "w"))
        self.assertFalse(quiet(b.verify, out))

    def test_marcador_de_carpeta_se_ignora(self):
        out = self.d("marker")
        m = quiet(b.dump, out, client=Fake({"bodies/": b"", "bodies/acc1/": b"", "bodies/acc1/m.json.gz": b"x"}))
        self.assertEqual(m["object_count"], 1)
        self.assertTrue(quiet(b.verify, out))

    def test_selftest(self):
        quiet(b.selftest)


if __name__ == "__main__":
    unittest.main()
