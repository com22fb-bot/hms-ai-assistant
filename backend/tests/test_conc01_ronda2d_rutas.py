"""Ronda 2D (OBS-RUTAS-DIRECTAS): candados sin BD que corren también en CI.

La evidencia de concurrencia real está en tests/conc01/test_conc01_ronda2d_pg.py (PG17).
Aquí solo se fija que ninguna ruta pueda volver a escribir directo en silencio.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

import app.services.case_engine as ce
from app.services.conc01_fenced_writes import BufferedClient, release_claim_payload

APP = Path(__file__).resolve().parents[1] / "app"
MSG = {"id": "00000000-0000-4000-8000-0000000000aa", "account_id": "acc", "subject": "x"}


class _RawClient:
    """Imita un cliente real: cualquier acceso a tabla queda registrado."""

    def __init__(self):
        self.touched = []

    def table(self, name):
        self.touched.append(name)
        raise AssertionError("no debió tocar la BD")


def test_process_message_cliente_directo_falla_cerrado_sin_tocar_bd():
    raw = _RawClient()
    with pytest.raises(RuntimeError, match="escrituras protegidas"):
        ce.process_message(client=raw, workspace_id="ws", account_id="acc", message=MSG)
    assert raw.touched == []


def test_marca_forjada_en_la_instancia_no_basta():
    raw = _RawClient()
    raw.supports_atomic_ops = True
    raw.conc01_direct_writes_ok = True
    with pytest.raises(RuntimeError, match="escrituras protegidas"):
        ce.process_message(client=raw, workspace_id="ws", account_id="acc", message=MSG)
    assert raw.touched == []


def test_buffered_client_es_la_unica_via_protegida():
    assert getattr(BufferedClient, "supports_atomic_ops", False) is True
    assert getattr(BufferedClient, "conc01_direct_writes_ok", False) is False


@pytest.mark.parametrize(
    ("before", "expected"),
    [
        ({"triage_category": "action_required", "triage_reason": "regla", "triaged_at": "t"},
         {"triage_category": "action_required", "triage_reason": "regla", "triaged_at": "t"}),
        ({"triage_category": "classifying", "triage_reason": "classifying:dead", "triaged_at": "t"},
         {"triage_category": "unreviewed", "triage_reason": None, "triaged_at": "t"}),
        ({}, {"triage_category": "unreviewed", "triage_reason": None, "triaged_at": None}),
    ],
)
def test_release_claim_payload_no_restaura_testigos(before, expected):
    assert release_claim_payload(before) == expected


def _process_message_calls():
    found = []
    for path in APP.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                fn = node.func
                name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", None)
                if name == "process_message":
                    client = next((k.value for k in node.keywords if k.arg == "client"), None)
                    found.append((path.relative_to(APP).as_posix(), getattr(client, "id", None)))
    return sorted(found)


def test_inventario_de_llamadas_a_process_message_solo_con_buffer():
    """Si aparece una ruta nueva o vuelve el cliente crudo, esta prueba obliga a revisarla."""
    assert _process_message_calls() == [
        ("services/case_engine.py", "wclient"),
        ("services/message_rules_service.py", "wclient"),
        ("services/safe_case_classifier.py", "wclient"),
    ]
