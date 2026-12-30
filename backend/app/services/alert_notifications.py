"""Alertas operativas de Donexto: webhook firmado + diagnóstico con IA (DON-102 E/F).

Eventos que alertan:
- el vigilante pausa una descarga;
- una descarga termina fallida;
- se abre un incidente nuevo (http_5xx / excepción no controlada).

Garantías:
- Nunca bloquea ni rompe la petición o el trabajo: todo corre en un hilo de
  fondo; cualquier error se registra solo con el tipo.
- Firma: cabecera X-Donexto-Signature: t=<segundos unix>,v1=<hex HMAC-SHA256 de "<t>.<cuerpo>">
  con el secreto sin espacios alrededor (.strip()).
- Sin contenido de correos, direcciones, tokens ni datos personales.
- Antirrebote: una alerta por trabajo y motivo; incidentes agrupados por huella
  dentro de 10 minutos. La IA tiene además un tope por hora (costo).
- Si faltan las variables del webhook, se omite en silencio (se registra una vez).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any, Callable

from app.services.resilience import error_location, sanitize_error_text

logger = logging.getLogger(__name__)

WEBHOOK_TIMEOUT_S = 5.0
WEBHOOK_RETRIES = 2
WEBHOOK_RETRY_DELAYS = (1.0, 3.0)
INCIDENT_GROUP_SECONDS = 600.0
AI_TIMEOUT_S = 10.0
AI_MAX_TOKENS = 220
AI_DEFAULT_MODEL = "gpt-4.1-mini"
AI_MAX_PER_HOUR = 12

_lock = threading.Lock()
_sent_jobs: dict[tuple[str, str], float] = {}
_incident_groups: dict[str, float] = {}
_ai_calls: list[float] = []
_missing_logged = False

# Sustituibles en pruebas.
_sleep: Callable[[float], None] = time.sleep
_now: Callable[[], float] = time.time


def _spawn(target: Callable[[], None]) -> None:
    threading.Thread(target=target, name="donexto-alert", daemon=True).start()


def reset_state() -> None:
    global _missing_logged
    with _lock:
        _sent_jobs.clear()
        _incident_groups.clear()
        _ai_calls.clear()
        _missing_logged = False


# ------------------------------------------------------------------ saneado
_ALLOWED_COUNT_KEYS = {
    "found", "inserted", "processed", "classification_errors", "download_errors",
    "errors", "sample", "error_rate", "http_status", "grouped",
}


def _safe_text(value: Any, limit: int = 160) -> str:
    return sanitize_error_text(str(value or ""), limit=limit)


def sanitize_counts(counts: Any) -> dict[str, Any]:
    if not isinstance(counts, dict):
        return {}
    out: dict[str, Any] = {}
    for key, value in counts.items():
        if key in _ALLOWED_COUNT_KEYS and isinstance(value, (int, float)) and not isinstance(value, bool):
            out[key] = value
    return out


def sanitize_technical(data: dict[str, Any] | None) -> dict[str, Any]:
    """Solo datos técnicos: tipo de excepción, etapa, códigos, conteos, ubicación."""
    data = data or {}
    allowed = ("error_type", "stage", "code", "imap_response", "location", "summary")
    out: dict[str, Any] = {}
    for key in allowed:
        if data.get(key) not in (None, ""):
            out[key] = _safe_text(data.get(key), 200)
    failures = data.get("download_failures")
    if isinstance(failures, list) and failures:
        compact: dict[str, int] = {}
        for item in failures:
            if isinstance(item, dict):
                label = ":".join(
                    str(item.get(k) or "") for k in ("stage", "error_type", "imap_response")
                ).strip(":")
                compact[label] = compact.get(label, 0) + 1
        out["download_failures"] = {_safe_text(k, 80): v for k, v in compact.items()}
    summary = data.get("download_error_summary")
    if isinstance(summary, dict) and summary:
        out["download_error_summary"] = {
            _safe_text(k, 80): int(v or 0) for k, v in summary.items() if isinstance(v, (int, float))
        }
    return out


# ------------------------------------------------------------------ firma
def sign_body(secret: str, body: bytes, timestamp: int) -> str:
    mac = hmac.new(secret.strip().encode("utf-8"), f"{timestamp}.".encode("utf-8") + body, hashlib.sha256)
    return f"t={timestamp},v1={mac.hexdigest()}"


def _webhook_config() -> tuple[str, str] | None:
    global _missing_logged
    url = os.getenv("DONEXTO_ALERT_WEBHOOK_URL", "").strip()
    secret = os.getenv("DONEXTO_ALERT_WEBHOOK_SECRET", "").strip()
    if not url or not secret:
        with _lock:
            if not _missing_logged:
                _missing_logged = True
                logger.info("alert webhook not configured; alerts are skipped")
        return None
    return url, secret


def _post(url: str, body: bytes, headers: dict[str, str], timeout: float) -> int:
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as response:  # noqa: S310
        return int(getattr(response, "status", 200) or 200)


def send_webhook(payload: dict[str, Any]) -> bool:
    config = _webhook_config()
    if config is None:
        return False
    url, secret = config
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
    for attempt in range(WEBHOOK_RETRIES + 1):
        try:
            headers = {
                "Content-Type": "application/json",
                "X-Donexto-Signature": sign_body(secret, body, int(_now())),
            }
            status = _post(url, body, headers, WEBHOOK_TIMEOUT_S)
            if 200 <= status < 300:
                return True
            raise RuntimeError(f"webhook status {status}")
        except Exception as error:
            logger.warning("alert webhook attempt=%d failed err=%s", attempt + 1, type(error).__name__)
            if attempt < WEBHOOK_RETRIES:
                _sleep(WEBHOOK_RETRY_DELAYS[min(attempt, len(WEBHOOK_RETRY_DELAYS) - 1)])
    return False


# ------------------------------------------------------------------ IA
def _ai_allowed() -> bool:
    if os.getenv("DONEXTO_ALERT_AI_ENABLED", "true").strip().lower() in {"0", "false", "no", "off"}:
        return False
    if not os.getenv("OPENAI_API_KEY", "").strip():
        return False
    now = _now()
    with _lock:
        while _ai_calls and now - _ai_calls[0] > 3600:
            _ai_calls.pop(0)
        if len(_ai_calls) >= AI_MAX_PER_HOUR:
            return False
        _ai_calls.append(now)
    return True


def _ai_request(technical: dict[str, Any]) -> str:
    model = os.getenv("DONEXTO_ALERT_AI_MODEL", "").strip() or AI_DEFAULT_MODEL
    prompt = (
        "Eres el asistente técnico de Donexto (descarga y análisis de correo). Con SOLO estos datos "
        "técnicos, escribe en español sencillo 2 o 3 frases: qué pasó y la causa más probable. "
        "No inventes datos.\n" + json.dumps(technical, ensure_ascii=False, sort_keys=True)
    )
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": AI_MAX_TOKENS,
        "temperature": 0.2,
    }
    req = urllib.request.Request(
        "https://api.openai.com/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + os.getenv("OPENAI_API_KEY", "").strip(),
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=AI_TIMEOUT_S) as response:  # noqa: S310
        data = json.loads(response.read().decode("utf-8"))
    return str(data["choices"][0]["message"]["content"]).strip()


def diagnose(technical: dict[str, Any], fallback: str) -> tuple[str, str]:
    """Devuelve (diagnóstico, origen) con origen 'ai' o 'technical'."""
    try:
        if _ai_allowed():
            text = _ai_request(technical)
            if "@" in text:
                text = sanitize_error_text(text, limit=600)
            text = text[:600]
            if text:
                return text, "ai"
    except Exception as error:
        status = getattr(error, "code", None)
        code = ""
        if isinstance(error, urllib.error.HTTPError):
            try:
                body = json.loads(error.read().decode("utf-8", "replace"))
                code = str((body.get("error") or {}).get("code") or (body.get("error") or {}).get("type") or "")[:60]
            except Exception:
                code = ""
        # Solo estado y código (sin clave ni contenido).
        logger.warning(
            "alert AI diagnosis failed err=%s status=%s code=%s",
            type(error).__name__, status if isinstance(status, int) else "-", code or "-",
        )
    return fallback[:600], "technical"


# ------------------------------------------------------------------ admin_events
def _admin_storage():
    from app.services.oauth_storage import OAuthStorage

    return OAuthStorage()


def _store_admin_diagnosis(event: dict[str, Any], diagnosis: str, source: str) -> None:
    try:
        client = _admin_storage().client
        admin_event_id = event.get("admin_event_id")
        label = "IA" if source == "ai" else "técnico"
        note = f" Diagnóstico ({label}): {diagnosis}"
        if admin_event_id:
            rows = getattr(
                client.table("admin_events").select("detail,meta").eq("id", admin_event_id).execute(), "data", None
            ) or []
            current = rows[0] if rows else {}
            meta = dict(current.get("meta") or {})
            meta.update({"ai_diagnosis": diagnosis, "diagnosis_source": source})
            client.table("admin_events").update({
                "detail": (str(current.get("detail") or "") + note)[:4000],
                "meta": meta,
            }).eq("id", admin_event_id).execute()
            return
        title = _safe_text(event.get("title") or ("Alerta Donexto: " + str(event.get("type") or "")), 200)
        client.table("admin_events").insert({
            "source": "monitor",
            "severity": "aviso",
            "title": title or "Alerta Donexto",
            "detail": (str(event.get("technical_summary") or "") + note)[:4000],
            "status": "abierto",
            "created_by": "donexto_alerts",
            "meta": {
                "kind": "donexto_alert",
                "type": event.get("type"),
                "job_id": event.get("job_id"),
                "incident_id": event.get("incident_id"),
                "reason": event.get("reason"),
                "ai_diagnosis": diagnosis,
                "diagnosis_source": source,
            },
        }).execute()
    except Exception as error:
        logger.warning("alert admin event write failed err=%s", type(error).__name__)


# ------------------------------------------------------------------ antirrebote
def _should_send(event: dict[str, Any]) -> bool:
    now = _now()
    if event.get("dedupe") == "caller":
        return True  # la autovigilancia ya controla su propio antirrebote
    with _lock:
        if event.get("type") == "system_incident":
            fingerprint = str(event.get("fingerprint") or event.get("reason") or "incident")
            last = _incident_groups.get(fingerprint)
            if last is not None and now - last < INCIDENT_GROUP_SECONDS:
                return False
            _incident_groups[fingerprint] = now
            for key in [k for k, v in _incident_groups.items() if now - v > INCIDENT_GROUP_SECONDS * 6]:
                _incident_groups.pop(key, None)
            return True
        key = (str(event.get("job_id") or ""), str(event.get("reason") or event.get("type") or ""))
        if key in _sent_jobs:
            return False
        _sent_jobs[key] = now
        return True


def _environment() -> str:
    from app.services.system_incident_service import runtime_environment

    return runtime_environment()


def process_alert(event: dict[str, Any]) -> dict[str, Any] | None:
    """Trabajo de fondo: diagnóstico, /admin y webhook. Nunca lanza."""
    try:
        if not _should_send(event):
            return None
        technical = sanitize_technical(event.get("technical"))
        technical["type"] = str(event.get("type") or "")
        technical["reason"] = _safe_text(event.get("reason"), 120)
        counts = sanitize_counts(event.get("counts"))
        fallback = str(event.get("technical_summary") or "") or json.dumps(technical, ensure_ascii=False, sort_keys=True)
        if "@" in fallback:
            fallback = sanitize_error_text(fallback, 600)
        diagnosis, source = diagnose(technical, fallback)
        _store_admin_diagnosis(event, diagnosis, source)
        payload: dict[str, Any] = {
            "type": event.get("type"),
            "job_id": event.get("job_id"),
            "incident_id": event.get("incident_id"),
            "mailbox_id": event.get("mailbox_id"),
            "workspace_id": event.get("workspace_id"),
            "reason": _safe_text(event.get("reason"), 120),
            "counts": counts,
            "error_rate": event.get("error_rate"),
            "occurred_at": event.get("occurred_at") or datetime.now(timezone.utc).isoformat(),
            "environment": _environment(),
            "ai_diagnosis": diagnosis,
            "diagnosis_source": source,
            "technical": technical,
        }
        sent = send_webhook(payload)
        return {"sent": sent, "diagnosis": diagnosis, "source": source, "payload": payload}
    except Exception as error:
        logger.warning("alert processing failed err=%s at=%s", type(error).__name__, error_location(error))
        return None


def notify_alert(event: dict[str, Any]) -> None:
    """Encola la alerta en segundo plano. Nunca bloquea ni lanza."""
    try:
        snapshot = json.loads(json.dumps(event, default=str))
        _spawn(lambda: process_alert(snapshot))
    except Exception as error:
        logger.warning("alert enqueue failed err=%s", type(error).__name__)
