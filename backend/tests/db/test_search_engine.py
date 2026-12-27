"""Motor de búsqueda de correos (hms_mail_threads) contra Postgres local.

Datos 100 % sintéticos. Usa la misma lista blanca de seguridad que las
pruebas de ronda 3: solo localhost y R3_TEST_ALLOW_LOCAL_DB=1.
"""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest

psycopg = pytest.importorskip("psycopg")

from tests.db.conftest import HERE, check_safe_dsn, UnsafeDsn, _dsn_for  # noqa: E402

MIGRATIONS = HERE.parents[2] / "supabase" / "migrations"
SEARCH_MIGRATION = MIGRATIONS / "20261227_001_search_engine_audit.sql"
BASE_FUNCTION = MIGRATIONS / "20260805113000_logistica1_search_rules_push.sql"

PROFILE_A = "00000000-0000-0000-0000-0000000000a1"
PROFILE_B = "00000000-0000-0000-0000-0000000000b1"
WS_A = "00000000-0000-0000-0000-0000000000a2"
WS_B = "00000000-0000-0000-0000-0000000000b2"
ACCOUNT_A = "00000000-0000-0000-0000-0000000000a3"
ACCOUNT_B = "00000000-0000-0000-0000-0000000000b3"


@pytest.fixture()
def conn():
    dsn = os.getenv("R3_TEST_DSN")
    try:
        params = check_safe_dsn(dsn)
    except UnsafeDsn as error:
        pytest.skip(f"BD de ensayo no habilitada: {error}")
    name = "srch_" + uuid.uuid4().hex[:10]
    with psycopg.connect(_dsn_for(params, params["dbname"]), autocommit=True) as admin:
        admin.execute(f'create database "{name}"')
    c = psycopg.connect(_dsn_for(params, name), autocommit=True)
    try:
        c.execute("create extension if not exists citext")
        c.execute("create extension if not exists pg_trgm")
        for f in ("supabase_stubs.sql", "schema_prod_tables.sql", "schema_prod_constraints.sql", "schema_prod_security.sql"):
            c.execute((HERE / f).read_text())
        c.execute(BASE_FUNCTION.read_text())
        _seed(c)
        yield c
    finally:
        c.close()
        with psycopg.connect(_dsn_for(params, params["dbname"]), autocommit=True) as admin:
            admin.execute(f'drop database if exists "{name}"')


def _seed(c):
    c.execute("insert into profiles(id,email) values (%s,'a@example.test'),(%s,'b@example.test')", (PROFILE_A, PROFILE_B))
    c.execute("insert into workspaces(id,name) values (%s,'A'),(%s,'B')", (WS_A, WS_B))
    c.execute(
        "insert into communication_accounts(id,workspace_id,provider) values (%s,%s,'yahoo'),(%s,%s,'google')",
        (ACCOUNT_A, WS_A, ACCOUNT_B, WS_B),
    )
    rows = [
        (ACCOUNT_A, "Banco Azteca <avisos@bancoazteca.test>", '["hector@example.test"]', "Facturación de diciembre",
         "facturacion de diciembre", "Tu factura del mes", "Adjuntamos tu factura del banco. Descuento 50% aplicado.",
         '["\\\\Inbox","\\\\Seen"]', "notice", "inbound", 1),
        (ACCOUNT_A, "Amazon <orders@amazon.test>", '["hector@example.test"]', "Tu pedido fue enviado",
         "tu pedido fue enviado", "Pedido 123", "Tu pedido llegará mañana", '["\\\\Inbox"]', "notice", "inbound", 2),
        (ACCOUNT_A, "José Pérez <jose@example.test>", '["hector@example.test"]', "Reunión del sábado",
         "reunion del sabado", "Nos vemos", "Confirmamos la reunión", '["\\\\Inbox"]', "social", "inbound", 3),
        (ACCOUNT_A, "Tienda <promo@tienda.test>", '["hector@example.test"]', "Oferta especial",
         "oferta especial", "Ahorra", "Promoción de temporada", '["\\\\Inbox"]', "promotional", "inbound", 4),
        (ACCOUNT_A, "Yo <hector@example.test>", '["cliente@example.test"]', "Cotización enviada",
         "cotizacion enviada", "Adjunto", "Te envío la cotización", '["\\\\Sent"]', "informational", "outbound", 5),
        (ACCOUNT_A, "Soporte <s@soporte.test>", '["hector@example.test"]', "Ruta C:\\Temp",
         "ruta temp", "clave", "archivo a_b", '["\\\\Inbox"]', "notice", "inbound", 6),
        (ACCOUNT_A, "Soporte <s@soporte.test>", '["hector@example.test"]', "Ruta normal",
         "ruta normal", "clave", "archivo axb", '["\\\\Inbox"]', "notice", "inbound", 7),
        (ACCOUNT_B, "Otro <otro@example.test>", '["b@example.test"]', "Factura secreta de otra cuenta",
         "factura secreta", "privado", "factura del banco de otro usuario", '["INBOX"]', "notice", "inbound", 0),
    ]
    for r in rows:
        c.execute(
            "insert into communication_messages(account_id,sender,recipients,subject,normalized_subject,snippet,"
            "body_text,labels,triage_category,direction,received_at) "
            "values (%s,%s,%s::jsonb,%s,%s,%s,%s,%s::jsonb,%s,%s, now() - (%s || ' days')::interval)",
            r,
        )


def search(c, term=None, *, account=ACCOUNT_A, profile=PROFILE_A, category=None, direction=None,
           favorites=False, limit=40, offset=0):
    rows = c.execute(
        "select subject, total_count from hms_mail_threads(%s,%s,%s,%s,%s,%s,%s,%s)",
        (account, profile, term, category, direction, favorites, limit, offset),
    ).fetchall()
    return sorted(r[0] for r in rows)


def apply_fix(c):
    c.execute(SEARCH_MIGRATION.read_text())


def test_migracion_idempotente_y_permisos(conn):
    apply_fix(conn)
    apply_fix(conn)
    acl = conn.execute("select proacl::text from pg_proc where proname='hms_mail_threads'").fetchone()[0]
    assert "anon=" not in acl and "authenticated=" not in acl
    assert "service_role=X" in acl
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("set role anon")
        try:
            conn.execute("select * from hms_mail_threads(%s,%s,'factura')", (ACCOUNT_A, PROFILE_A))
        finally:
            conn.execute("reset role")


def test_fallas_previas_reproducidas(conn):
    # Comportamiento anterior (antes de la migración), documentado como evidencia.
    assert search(conn, "factura banco") == []
    assert len(search(conn, "%")) == 7
    assert len(search(conn, "inbox")) == 6


def test_acentos_y_mayusculas(conn):
    apply_fix(conn)
    for term in ("factura", "FACTURA", "facturacion", "Facturación"):
        assert search(conn, term) == ["Facturación de diciembre"], term
    for term in ("jose", "josé", "JOSÉ"):
        assert search(conn, term) == ["Reunión del sábado"], term


def test_varias_palabras_en_cualquier_orden(conn):
    apply_fix(conn)
    for term in ("factura banco", "banco factura", "factura   banco", "factura, diciembre", "BANCO facturación"):
        assert search(conn, term) == ["Facturación de diciembre"], term
    assert search(conn, "factura pedido") == []


def test_busqueda_parcial_y_comillas(conn):
    apply_fix(conn)
    assert search(conn, "factur") == ["Facturación de diciembre"]
    assert search(conn, '"pedido"') == ["Tu pedido fue enviado"]
    assert search(conn, "(pedido)") == ["Tu pedido fue enviado"]


def test_caracteres_especiales_literales(conn):
    apply_fix(conn)
    assert search(conn, "%") == ["Facturación de diciembre"]
    assert search(conn, "50%") == ["Facturación de diciembre"]
    assert search(conn, "_") == ["Ruta C:\\Temp"]
    assert search(conn, "a_b") == ["Ruta C:\\Temp"]
    assert search(conn, "\\") == ["Ruta C:\\Temp"]


def test_etiquetas_tecnicas_no_cuentan(conn):
    apply_fix(conn)
    assert search(conn, "inbox") == []
    assert search(conn, "seen") == []


def test_vacio_y_sin_resultados(conn):
    apply_fix(conn)
    assert len(search(conn, None)) == 7
    assert len(search(conn, "   ")) == 7
    assert search(conn, "zzzz") == []


def test_filtros_combinados(conn):
    apply_fix(conn)
    assert search(conn, "cotizacion", direction="outbound") == ["Cotización enviada"]
    assert search(conn, "cotizacion", direction="inbound") == []
    assert search(conn, "factura banco", category="notice") == ["Facturación de diciembre"]
    assert search(conn, "factura banco", category="promotional") == []
    conn.execute(
        "insert into message_watch_rules(workspace_id,account_id,profile_id,source_message_id,match_type) "
        "select %s, account_id, %s, id, 'sender' from communication_messages where subject='Tu pedido fue enviado'",
        (WS_A, PROFILE_A),
    )
    assert search(conn, None, favorites=True) == ["Tu pedido fue enviado"]
    assert search(conn, "pedido", favorites=True) == ["Tu pedido fue enviado"]
    assert search(conn, "factura", favorites=True) == []


def test_aislamiento_entre_cuentas(conn):
    apply_fix(conn)
    assert search(conn, "secreta") == []
    assert search(conn, "factura banco") == ["Facturación de diciembre"]
    assert search(conn, "secreta", account=ACCOUNT_B, profile=PROFILE_B) == ["Factura secreta de otra cuenta"]
    assert search(conn, "cotizacion", account=ACCOUNT_B, profile=PROFILE_B) == []


def test_paginacion_con_busqueda(conn):
    apply_fix(conn)
    total = conn.execute(
        "select distinct total_count from hms_mail_threads(%s,%s,null)", (ACCOUNT_A, PROFILE_A)
    ).fetchall()
    assert total == [(7,)]
    page = search(conn, None, limit=3, offset=6)
    assert len(page) == 1
