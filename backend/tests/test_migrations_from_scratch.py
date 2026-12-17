"""Pruebas reproducibles para S5 (OBS-06): migraciones ejecutables desde cero.

Ejecución completa contra PostgreSQL en memoria (PGlite):
    node scripts/check_migrations_from_scratch.mjs
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS_DIR = REPO_ROOT / "supabase" / "migrations"
CHECK_SCRIPT = REPO_ROOT / "scripts" / "check_migrations_from_scratch.mjs"


def _migration_files() -> list[Path]:
    return sorted(MIGRATIONS_DIR.glob("*.sql"))


def test_migrations_exist_and_non_empty() -> None:
    files = _migration_files()
    assert len(files) >= 47, f"Se esperaban >= 47 migraciones, encontradas {len(files)}"
    for path in files:
        content = path.read_text(encoding="utf-8").strip()
        assert content, f"Migración vacía: {path.name}"


def test_migrations_filenames_strictly_ordered_and_unique() -> None:
    names = [p.name for p in _migration_files()]
    assert names == sorted(names)
    assert len(names) == len(set(names))
    for name in names:
        assert re.match(r"^[0-9]+_[a-zA-Z0-9_]+\.sql$", name), (
            f"Nombre de migración fuera de convención: {name}"
        )


def test_s5_obs06_idempotent_guards_present() -> None:
    triage = (MIGRATIONS_DIR / "20260805040500_logistica1_triage_categories.sql").read_text(
        encoding="utf-8"
    ).lower()
    assert "add column if not exists triage_category" in triage

    reclass = (
        MIGRATIONS_DIR / "20260805044000_logistica1_reclassification_favorites_mailbox.sql"
    ).read_text(encoding="utf-8").lower()
    assert "create table if not exists public.case_reclassification_runs" in reclass

    lockdown = (
        MIGRATIONS_DIR / "20261007_001_lockdown_security_definer_rpcs.sql"
    ).read_text(encoding="utf-8").lower()
    assert "to_regprocedure('public.donexto_account_exists(text)')" in lockdown

    revoke = (
        MIGRATIONS_DIR / "20261209_002_revoke_truncate_remaining_public_tables.sql"
    ).read_text(encoding="utf-8").lower()
    assert "to_regclass(format('public.%i', tbl))" in revoke


def test_migrations_execute_from_scratch_in_pglite() -> None:
    node = shutil.which("node")
    if not node or not CHECK_SCRIPT.exists():
        pytest.skip("node o scripts/check_migrations_from_scratch.mjs no disponible")

    pglite_candidates = [
        os.environ.get("PGLITE_MODULE", ""),
        "/workspace/admin_agenda_pgcheck/node_modules/@electric-sql/pglite/dist",
        str(REPO_ROOT / "node_modules" / "@electric-sql" / "pglite" / "dist"),
    ]
    if not any(c and Path(c).exists() for c in pglite_candidates):
        pytest.skip(
            "@electric-sql/pglite no está instalado en este runner; "
            "ejecuta localmente: node scripts/check_migrations_from_scratch.mjs"
        )

    proc = subprocess.run(
        [node, str(CHECK_SCRIPT)],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, f"Fallo en PGlite:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "0 errores" in proc.stdout
