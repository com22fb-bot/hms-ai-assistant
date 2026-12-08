# Pendiente 6 — Verificación de producción (403, variables de Railway y navegación)

- **Fecha:** 7-dic-2026, 8:30 p. m. (hora CDMX) · **Para:** LSCA Héctor M. Salcido Roacho
- **Rama:** `fix/p6-health-commit` · **Base:** `origin/main` `b4a7270` · **Estado:** PARCIAL (código listo; dos verificaciones dependen de acceso que no tengo).
- **Método:** solo lectura (GET públicos, `gh run list`). Sin cambios de variables, sin despliegues manuales, sin escrituras.

## 1. Evidencia recogida (7-dic-2026, ~8:25 p. m. hora CDMX)

| Punto | Evidencia | Resultado |
|---|---|---|
| 403 del job "verify" del despliegue | Acta 22-oct (F3): era Bot Fight Mode de Cloudflare contra el UA `curl/8.18.0`; corregido en #175 (run 39893881472 verify=success). Últimas 5 ejecuciones de "Deploy Donexto app" (23-oct a 27-nov): **todas success**. Hoy `GET /admin` con UA `curl/8.18.0` → **200** | **Cerrado con evidencia** |
| Navegación pública | `www.donexto.com/` 200 · `app.donexto.com/` 200 · `app.donexto.com/admin` 308 → `www.donexto.com/admin` · `www.donexto.com/asistencia` 200 · `app.donexto.com/manifest.webmanifest` 200 · `api.donexto.com/health` 200 | **OK** (sin sesión; la navegación autenticada requiere a Héctor) |
| Monitoreo | "Donexto uptime" cada ~15 min: 12/12 success hoy; "Backend tests + brain eval" success en `b4a7270` | OK |
| Commit desplegado del backend | `/health` solo da `version: 0.4.6` (valor fijo en `config.py`), así que **no se puede probar qué commit corre** | **Corregido en este PR**: `/health` agrega `commit` (SHA corto de `RAILWAY_GIT_COMMIT_SHA`, variable que Railway inyecta sola) |
| Variables de Railway | El MCP de Railway no tiene rol de lectura; `/env-status` exige sesión admin | **No verificable** desde aquí. Dato visible: producción reporta `data_mutations_enabled: false` (`inventory_read_only`) |

## 2. Cambio de código

`backend/app/api/system.py`: `deployed_commit()` devuelve 7 caracteres hexadecimales de `RAILWAY_GIT_COMMIT_SHA` o `null`. Nunca refleja texto arbitrario. El contrato previo de `/health` no cambia (solo se agrega un campo).

**Pruebas:** `backend/tests/test_p6_health_commit.py` — 6 casos (SHA válido, mayúsculas, vacío, inyección, corto, no hex): **6 fallan en main, 6 pasan** con el cambio; `test_proxy_gate.py` y `test_preferences_auth.py` siguen pasando.

**Autorrevisión adversarial:** exposición de información → solo SHA corto de un commit (sin rama, autor ni variables); valor manipulado en la variable → se descarta si no es hex; ausencia de la variable → `null`, sin error.

## 3. Pendiente para cerrar P6 (requiere a Héctor o acceso)

1. Tras el despliegue automático de este PR, `curl https://api.donexto.com/health` debe mostrar `commit` = SHA de main. Eso confirma también P1 (#227) y P2 (#228) en producción.
2. Variables de Railway: revisarlas en el panel o dar rol de lectura (viewer) al MCP de Railway. No se cambió ninguna.
3. `data_mutations_enabled=false` en producción: confirmar que es intencional (modo inventario de solo lectura). No se cambió.
