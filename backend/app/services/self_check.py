"""Autovigilancia periódica de Donexto (DON-102): sitios, base de datos, TLS y seguridad.

Cada DONEXTO_SELF_CHECK_INTERVAL_S (300 s) un hilo de fondo revisa:
- HTTP de www.donexto.com, www.donexto.com/admin y app.donexto.com
  (estado 200 + cabeceras de seguridad esperadas);
- conectividad y latencia de Supabase, y frecuencia de cortes;
- vencimiento del certificado TLS de los dominios (alerta < 21 días);
- señales de seguridad ya disponibles: picos de 401/403/429, bloqueos por
  límite de tasa, rechazos de Turnstile y 401/403 repetidos desde un mismo
  origen (guardado solo como hash corto, nunca la IP).

Al fallar o cruzar un umbral: incidente + evento en /admin + diagnóstico IA
saneado + webhook firmado (site_down, site_headers_missing, db_degraded,
tls_expiring, security_anomaly). Una alerta por condición hasta que se
recupera; entonces se envía un evento "<tipo>_recovered".

Nunca corre en el camino de una petición, usa tiempos máximos y no guarda
datos personales. Si el propio backend está caído no puede avisar: esa
vigilancia debe hacerse desde fuera.
"""
from __future__ import annotations

import hashlib
import logging
import os
import socket
import ssl
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from datetime import datetime, timezone
from typing import Any, Callable

logger = logging.getLogger(__name__)

DEFAULT_SITES = (
    "https://www.donexto.com",
    "https://www.donexto.com/admin",
    "https://app.donexto.com",
)
DEFAULT_TLS_HOSTS = ("www.donexto.com", "app.donexto.com")
EXPECTED_HEADERS = ("strict-transport-security", "x-content-type-options")
HTTP_TIMEOUT_S = 10.0
DB_TIMEOUT_NOTE = "latencia"

_lock = threading.Lock()
_started = False
_open_conditions: dict[str, dict[str, Any]] = {}
_db_failures: deque[float] = deque(maxlen=200)
_auth_failures: deque[tuple[float, str, int]] = deque(maxlen=5000)
_security_counters: dict[str, int] = {}
_last_security_snapshot: dict[str, int] = {}

_now: Callable[[], float] = time.time


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, "").strip() or default)
    except ValueError:
        return default


def enabled() -> bool:
    raw = os.getenv("DONEXTO_SELF_CHECK_ENABLED", "").strip().lower()
    if raw:
        return raw in {"1", "true", "yes", "on"}
    # Por defecto solo donde hay despliegue real (Railway), nunca en pruebas locales.
    return bool(os.getenv("RAILWAY_ENVIRONMENT_NAME") or os.getenv("RAILWAY_SERVICE_ID"))


def interval_seconds() -> float:
    return max(60.0, _env_float("DONEXTO_SELF_CHECK_INTERVAL_S", 300.0))


def sites() -> list[str]:
    raw = os.getenv("DONEXTO_SELF_CHECK_SITES", "").strip()
    return [s.strip() for s in raw.split(",") if s.strip()] or list(DEFAULT_SITES)


# ------------------------------------------------------------------ señales de seguridad
def record_auth_failure(client_ip: str | None, status: int) -> None:
    """Guarda solo un hash corto del origen; nunca la IP."""
    try:
        digest = hashlib.sha256(("donexto|" + str(client_ip or "")).encode()).hexdigest()[:12]
        with _lock:
            _auth_failures.append((_now(), digest, int(status)))
    except Exception:
        pass


def bump_security(name: str) -> None:
    with _lock:
        _security_counters[name] = _security_counters.get(name, 0) + 1


def _security_totals() -> dict[str, int]:
    totals = dict(_security_counters)
    try:
        from app.services import runtime_metrics

        snap = runtime_metrics.snapshot()
        counters = snap.get("security") if isinstance(snap, dict) else None
        source = counters if isinstance(counters, dict) else snap
        if isinstance(source, dict):
            for key in ("unauthorized_401", "rate_limited_429", "rate_limit_blocks", "direct_access_403"):
                if isinstance(source.get(key), int):
                    totals[key] = source[key]
    except Exception:
        pass
    return totals


# ------------------------------------------------------------------ chequeos
def _http_get(url: str) -> tuple[int, dict[str, str]]:
    req = urllib.request.Request(url, method="GET", headers={"User-Agent": "donexto-self-check"})
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_S) as response:  # noqa: S310
            return int(response.status), {k.lower(): v for k, v in response.headers.items()}
    except urllib.error.HTTPError as error:
        return int(error.code), {k.lower(): v for k, v in (error.headers or {}).items()}


def check_sites(fetch: Callable[[str], tuple[int, dict[str, str]]] = _http_get) -> list[dict[str, Any]]:
    results = []
    for url in sites():
        started = time.perf_counter()
        try:
            status, headers = fetch(url)
            missing = [h for h in EXPECTED_HEADERS if h not in headers]
            results.append({
                "site": url, "status": status, "ok": status == 200,
                "missing_headers": missing,
                "latency_ms": round((time.perf_counter() - started) * 1000),
            })
        except Exception as error:
            results.append({
                "site": url, "status": 0, "ok": False, "missing_headers": [],
                "error_type": type(error).__name__,
                "latency_ms": round((time.perf_counter() - started) * 1000),
            })
    return results


def _db_ping() -> None:
    from app.services.oauth_storage import OAuthStorage

    OAuthStorage().client.table("admin_events").select("id").limit(1).execute()


def check_database(ping: Callable[[], None] = _db_ping) -> dict[str, Any]:
    started = time.perf_counter()
    try:
        ping()
        latency = (time.perf_counter() - started) * 1000
        return {"ok": True, "latency_ms": round(latency)}
    except Exception as error:
        with _lock:
            _db_failures.append(_now())
        return {"ok": False, "latency_ms": round((time.perf_counter() - started) * 1000),
                "error_type": type(error).__name__}


def _tls_expiry(host: str) -> datetime:
    context = ssl.create_default_context()
    with socket.create_connection((host, 443), timeout=HTTP_TIMEOUT_S) as sock:
        with context.wrap_socket(sock, server_hostname=host) as tls:
            cert = tls.getpeercert()
    return datetime.strptime(cert["notAfter"], "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc)


def check_tls(expiry: Callable[[str], datetime] = _tls_expiry) -> list[dict[str, Any]]:
    out = []
    for host in DEFAULT_TLS_HOSTS:
        try:
            not_after = expiry(host)
            days = (not_after - datetime.now(timezone.utc)).total_seconds() / 86400
            out.append({"host": host, "ok": True, "days_left": round(days, 1)})
        except Exception as error:
            out.append({"host": host, "ok": False, "error_type": type(error).__name__})
    return out


def check_security() -> dict[str, Any]:
    global _last_security_snapshot
    window = 600.0
    now = _now()
    totals = _security_totals()
    deltas = {k: totals.get(k, 0) - _last_security_snapshot.get(k, 0) for k in set(totals) | set(_last_security_snapshot)}
    _last_security_snapshot = totals
    with _lock:
        recent = [item for item in _auth_failures if now - item[0] <= window]
        turnstile = _security_counters.get("turnstile_rejected", 0)
    per_origin: dict[str, int] = {}
    for _t, digest, _s in recent:
        per_origin[digest] = per_origin.get(digest, 0) + 1
    top = max(per_origin.values()) if per_origin else 0
    return {
        "auth_failures_10m": len(recent),
        "max_auth_failures_one_origin_10m": top,
        "deltas": {k: v for k, v in deltas.items() if v > 0},
        "turnstile_rejected_total": turnstile,
    }


# ------------------------------------------------------------------ evaluación
def evaluate(
    site_results: list[dict[str, Any]],
    db_result: dict[str, Any],
    tls_results: list[dict[str, Any]],
    security: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    """Devuelve condiciones activas: clave -> {type, reason, counts, technical}."""
    active: dict[str, dict[str, Any]] = {}
    for item in site_results:
        if not item.get("ok"):
            active[f"site_down:{item['site']}"] = {
                "type": "site_down", "reason": f"{item['site']} respondió {item.get('status')}",
                "counts": {"http_status": int(item.get("status") or 0)},
                "technical": {"stage": "http_check", "error_type": item.get("error_type", ""),
                              "code": str(item.get("status") or 0), "summary": item["site"]},
            }
        elif item.get("missing_headers"):
            active[f"site_headers_missing:{item['site']}"] = {
                "type": "site_headers_missing",
                "reason": f"{item['site']} sin cabeceras: {', '.join(item['missing_headers'])}",
                "counts": {"http_status": int(item.get("status") or 0)},
                "technical": {"stage": "http_headers", "summary": ",".join(item["missing_headers"])},
            }
    latency_limit = _env_float("DONEXTO_SELF_CHECK_DB_LATENCY_MS", 3000.0)
    now = _now()
    with _lock:
        drops = len([t for t in _db_failures if now - t <= 1800])
    if not db_result.get("ok") or float(db_result.get("latency_ms") or 0) > latency_limit or drops >= 3:
        active["db_degraded"] = {
            "type": "db_degraded",
            "reason": "Supabase no responde" if not db_result.get("ok") else "Supabase lento o con cortes repetidos",
            "counts": {"errors": drops},
            "technical": {"stage": "supabase", "error_type": db_result.get("error_type", ""),
                          "summary": f"latencia_ms={db_result.get('latency_ms')} cortes_30m={drops}"},
        }
    tls_limit = _env_float("DONEXTO_SELF_CHECK_TLS_DAYS", 21.0)
    for item in tls_results:
        if item.get("ok") and float(item.get("days_left") or 0) < tls_limit:
            active[f"tls_expiring:{item['host']}"] = {
                "type": "tls_expiring", "reason": f"certificado de {item['host']} vence en {item['days_left']} días",
                "counts": {}, "technical": {"stage": "tls", "summary": f"days_left={item['days_left']}"},
            }
    auth_limit = _env_float("DONEXTO_SELF_CHECK_AUTH_FAILURES", 30.0)
    origin_limit = _env_float("DONEXTO_SELF_CHECK_AUTH_PER_ORIGIN", 15.0)
    deltas = security.get("deltas") or {}
    if (
        security.get("auth_failures_10m", 0) >= auth_limit
        or security.get("max_auth_failures_one_origin_10m", 0) >= origin_limit
        or deltas.get("rate_limit_blocks", 0) >= auth_limit
        or deltas.get("turnstile_rejected", 0) >= 10
    ):
        active["security_anomaly"] = {
            "type": "security_anomaly", "reason": "pico de accesos rechazados o bloqueos",
            "counts": {"errors": int(security.get("auth_failures_10m", 0))},
            "technical": {"stage": "security", "summary": (
                f"rechazos_10m={security.get('auth_failures_10m')} "
                f"max_un_origen={security.get('max_auth_failures_one_origin_10m')} "
                f"bloqueos_tasa={deltas.get('rate_limit_blocks', 0)}"
            )},
        }
    return active


def _record_incident(condition: dict[str, Any], recovered: bool) -> None:
    try:
        from app.services.system_incident_service import record_incident

        record_incident(
            component="self_check",
            event_type=("recovered_" if recovered else "") + str(condition["type"]),
            summary=("Recuperado: " if recovered else "Autovigilancia: ") + str(condition.get("reason") or ""),
            severity="info" if recovered else "high",
            status="resolved" if recovered else "open",
            detected_by="self_check",
            metadata={"kind": "self_check", "type": condition["type"]},
        )
    except Exception as error:
        logger.warning("self_check incident write failed err=%s", type(error).__name__)


def apply_conditions(active: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Antirrebote: alerta al aparecer una condición y 'recovered' al desaparecer."""
    from app.services.alert_notifications import notify_alert

    events: list[dict[str, Any]] = []
    with _lock:
        new_keys = [k for k in active if k not in _open_conditions]
        recovered_keys = [k for k in _open_conditions if k not in active]
        recovered = {k: _open_conditions.pop(k) for k in recovered_keys}
        for k in new_keys:
            _open_conditions[k] = active[k]
    for key in new_keys:
        condition = active[key]
        _record_incident(condition, recovered=False)
        event = {**condition, "dedupe": "caller", "fingerprint": key, "technical_summary": condition.get("reason"),
                 "title": f"Autovigilancia: {condition['type']}"}
        notify_alert(event)
        events.append(event)
    for key, condition in recovered.items():
        done = {**condition, "dedupe": "caller", "type": f"{condition['type']}_recovered", "fingerprint": f"{key}|recovered",
                "reason": f"recuperado: {condition.get('reason')}",
                "technical_summary": f"Recuperado: {condition.get('reason')}",
                "title": f"Autovigilancia: {condition['type']} recuperado"}
        _record_incident(condition, recovered=True)
        notify_alert(done)
        events.append(done)
    return events


def run_once(**overrides: Any) -> dict[str, Any]:
    site_results = overrides.get("site_results")
    if site_results is None:
        site_results = check_sites()
    db_result = overrides.get("db_result") or check_database()
    tls_results = overrides.get("tls_results")
    if tls_results is None:
        tls_results = check_tls()
    security = overrides.get("security") or check_security()
    active = evaluate(site_results, db_result, tls_results, security)
    events = apply_conditions(active)
    return {"sites": site_results, "database": db_result, "tls": tls_results,
            "security": security, "active": sorted(active), "events": [e["type"] for e in events]}


def _loop() -> None:
    time.sleep(min(60.0, interval_seconds()))
    while True:
        try:
            run_once()
        except Exception as error:
            logger.warning("self_check run failed err=%s", type(error).__name__)
        time.sleep(interval_seconds())


def start_self_check() -> bool:
    global _started
    if not enabled():
        return False
    with _lock:
        if _started:
            return False
        _started = True
    threading.Thread(target=_loop, name="donexto-self-check", daemon=True).start()
    logger.info("self_check started interval_s=%d", int(interval_seconds()))
    return True
