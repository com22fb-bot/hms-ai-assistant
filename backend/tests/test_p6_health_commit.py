"""P6 (2026-12-07): /health expone el commit desplegado para verificar despliegues.

UNITARIAS, sin red. Falla en main (sin campo "commit") y pasa con el cambio.
"""
from __future__ import annotations

import os

os.environ.setdefault("SUPABASE_URL", "http://127.0.0.1:9")
os.environ.setdefault("SUPABASE_SECRET_KEY", "dummy-unit-test")

import pytest

from app.api import system


@pytest.mark.parametrize("raw, expected", [
    ("b4a7270c0ffee1234567890abcdef1234567890", "b4a7270"),
    ("B4A7270C0FFEE", "b4a7270"),
    ("", None),
    ("<script>", None),
    ("abc", None),
    ("zzzzzzzzzz", None),
])
def test_health_commit(monkeypatch, raw, expected):
    monkeypatch.setenv("RAILWAY_GIT_COMMIT_SHA", raw)
    body = system.health()
    assert body["commit"] == expected
    assert body["status"] == "ok" and "version" in body   # contrato previo intacto
