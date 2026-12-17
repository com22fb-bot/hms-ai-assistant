#!/usr/bin/env node
/**
 * S5 (OBS-06): Verifica que TODAS las migraciones en supabase/migrations/
 * se ejecuten con 0 errores desde cero en una base PostgreSQL limpia (PGlite)
 * con el entorno base de Supabase (esquema auth, roles, extensiones).
 *
 * Uso:
 *   node scripts/check_migrations_from_scratch.mjs
 *   PGLITE_MODULE=/ruta/a/@electric-sql/pglite/dist node scripts/check_migrations_from_scratch.mjs
 */
import { readdirSync, readFileSync, existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(__dirname, "..");
const migDir = path.join(repoRoot, "supabase", "migrations");

async function loadPglite() {
  const candidates = [
    process.env.PGLITE_MODULE,
    "@electric-sql/pglite",
    "/workspace/admin_agenda_pgcheck/node_modules/@electric-sql/pglite/dist",
  ].filter(Boolean);

  for (const candidate of candidates) {
    try {
      if (candidate.startsWith("/")) {
        if (!existsSync(path.join(candidate, "index.js"))) continue;
        const mod = await import(path.join(candidate, "index.js"));
        const extensions = {};
        for (const ext of ["pgcrypto", "unaccent", "uuid_ossp", "pg_trgm", "citext", "hstore"]) {
          const extPath = path.join(candidate, "contrib", `${ext}.js`);
          if (existsSync(extPath)) {
            const m = await import(extPath);
            extensions[ext] = m[ext] || m.default;
          }
        }
        return { PGlite: mod.PGlite, extensions };
      }
      const mod = await import(candidate);
      const extensions = {};
      for (const ext of ["pgcrypto", "unaccent", "uuid_ossp", "pg_trgm", "citext", "hstore"]) {
        try {
          const m = await import(`${candidate}/contrib/${ext}`);
          extensions[ext] = m[ext] || m.default;
        } catch {}
      }
      return { PGlite: mod.PGlite, extensions };
    } catch {}
  }
  throw new Error(
    "No se encontró @electric-sql/pglite. Instala @electric-sql/pglite o define PGLITE_MODULE."
  );
}

async function bootstrapSupabaseBase(db) {
  await db.exec(`
    DO \$\$
    BEGIN
      IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN CREATE ROLE anon NOLOGIN; END IF;
      IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN CREATE ROLE authenticated NOLOGIN; END IF;
      IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN CREATE ROLE service_role NOLOGIN BYPASSRLS; END IF;
      IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'supabase_auth_admin') THEN CREATE ROLE supabase_auth_admin NOLOGIN; END IF;
      IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'dashboard_user') THEN CREATE ROLE dashboard_user NOLOGIN; END IF;
      IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticator') THEN CREATE ROLE authenticator NOLOGIN; END IF;
    END
    \$\$;

    GRANT USAGE ON SCHEMA public TO anon, authenticated, service_role;

    CREATE SCHEMA IF NOT EXISTS auth;
    CREATE TABLE IF NOT EXISTS auth.users (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      email text,
      encrypted_password text,
      email_confirmed_at timestamptz,
      created_at timestamptz DEFAULT now(),
      updated_at timestamptz DEFAULT now(),
      raw_user_meta_data jsonb DEFAULT '{}'::jsonb,
      raw_app_meta_data jsonb DEFAULT '{}'::jsonb,
      aud text,
      role text
    );

    CREATE OR REPLACE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE AS \$\$
      SELECT NULLIF(current_setting('request.jwt.claim.sub', true), '')::uuid;
    \$\$;

    CREATE OR REPLACE FUNCTION auth.role() RETURNS text LANGUAGE sql STABLE AS \$\$
      SELECT NULLIF(current_setting('request.jwt.claim.role', true), '');
    \$\$;

    CREATE OR REPLACE FUNCTION auth.jwt() RETURNS jsonb LANGUAGE sql STABLE AS \$\$
      SELECT COALESCE(NULLIF(current_setting('request.jwt.claims', true), ''), '{}')::jsonb;
    \$\$;

    CREATE SCHEMA IF NOT EXISTS extensions;
  `);
}

async function run() {
  const { PGlite, extensions } = await loadPglite();
  const files = readdirSync(migDir).filter((f) => f.endsWith(".sql")).sort();
  if (files.length === 0) {
    throw new Error(`No se encontraron migraciones en ${migDir}`);
  }

  const db = new PGlite({ extensions });
  await bootstrapSupabaseBase(db);

  let ok = 0;
  const failures = [];
  for (const file of files) {
    const sql = readFileSync(path.join(migDir, file), "utf8");
    try {
      await db.exec(sql);
      ok++;
    } catch (err) {
      failures.push({
        file,
        code: err.code || null,
        message: err.message,
      });
      try { await db.exec("ROLLBACK;"); } catch {}
    }
  }

  if (failures.length > 0) {
    console.error(`FAIL: ${ok}/${files.length} migraciones OK, ${failures.length} fallaron:`);
    for (const f of failures) {
      console.error(`  - ${f.file} [${f.code || "ERR"}]: ${f.message}`);
    }
    process.exit(1);
  }

  // Verificar idempotencia de las 4 migraciones corregidas en S5 (OBS-06)
  const s5Files = [
    "20260805040500_logistica1_triage_categories.sql",
    "20260805044000_logistica1_reclassification_favorites_mailbox.sql",
    "20261007_001_lockdown_security_definer_rpcs.sql",
    "20261209_002_revoke_truncate_remaining_public_tables.sql",
  ];
  for (const file of s5Files) {
    const sql = readFileSync(path.join(migDir, file), "utf8");
    await db.exec(sql);
  }

  // Verificar también una segunda corrida limpia completa (doble verificación desde cero)
  const db2 = new PGlite({ extensions });
  await bootstrapSupabaseBase(db2);
  for (const file of files) {
    const sql = readFileSync(path.join(migDir, file), "utf8");
    await db2.exec(sql);
  }

  console.log(`OK: ${ok}/${files.length} migraciones aplicadas desde cero con 0 errores (2 pasadas limpias + re-ejecución idempotente S5).`);
}

run().catch((err) => {
  console.error(err);
  process.exit(1);
});
