"""DON-102 E/F + autovigilancia: webhook firmado, diagnóstico IA y self-check.

Sin red real: el envío HTTP y la IA se sustituyen. Datos sintéticos.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import time

import pytest

from app.services import alert_notifications as alerts
from app.services import self_check as sc
from tests.fake_supabase import FakeSupabase


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    alerts.reset_state()
    monkeypatch.setattr(alerts, "_sleep", lambda *_: None)
    monkeypatch.setattr(alerts, "_spawn", lambda target: target())  # síncrono en pruebas
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("DONEXTO_ALERT_WEBHOOK_URL", "https://alerts.example/hook")
    monkeypatch.setenv("DONEXTO_ALERT_WEBHOOK_SECRET", "  secreto-sintetico \n")
    db = FakeSupabase({"admin_events": [], "system_incidents": []})

    class Storage:
        client = db

    monkeypatch.setattr(alerts, "_admin_storage", lambda: Storage())
    with sc._lock:
        sc._open_conditions.clear()
        sc._db_failures.clear()
        sc._auth_failures.clear()
    yield db
    alerts.reset_state()


def _capture(monkeypatch, fail_times=0):
    calls = []
    state = {"fail": fail_times}

    def post(url, body, headers, timeout):
        calls.append({"url": url, "body": body, "headers": headers, "timeout": timeout})
        if state["fail"] > 0:
            state["fail"] -= 1
            raise TimeoutError("sin respuesta")
        return 200

    monkeypatch.setattr(alerts, "_post", post)
    return calls


def test_signature_format_and_secret_strip():
    body = b'{"a":1}'
    header = alerts.sign_body("  secreto-sintetico \n", body, 1798000000)
    expected = hmac.new(b"secreto-sintetico", b"1798000000." + body, hashlib.sha256).hexdigest()
    assert header == f"t=1798000000,v1={expected}"


def test_webhook_sends_signed_payload_without_pii(monkeypatch, _clean):
    db = _clean
    calls = _capture(monkeypatch)
    alerts.notify_alert({
        "type": "import_watchdog_paused", "job_id": "job-1", "mailbox_id": "acc-1", "workspace_id": "ws-1",
        "reason": "watchdog_error_rate_exceeded",
        "counts": {"download_errors": 22, "sample": 900, "email": "usuario@yahoo.com"},
        "error_rate": 0.024,
        "technical": {"error_type": "YahooImapError", "stage": "fetch_or_parse",
                      "detail": "fallo de usuario@yahoo.com", "subject": "Asunto privado",
                      "download_failures": [{"stage": "fetch_or_parse", "error_type": "YahooImapError",
                                             "imap_response": "UNAVAILABLE", "uid": "5"}]},
        "technical_summary": "22 errores de descarga",
    })
    assert len(calls) == 1
    call = calls[0]
    assert call["timeout"] == 5.0
    header = call["headers"]["X-Donexto-Signature"]
    t = int(header.split(",")[0].split("=")[1])
    expected = hmac.new(b"secreto-sintetico", f"{t}.".encode() + call["body"], hashlib.sha256).hexdigest()
    assert header.endswith(expected)
    payload = json.loads(call["body"])
    for key in ("type", "job_id", "incident_id", "mailbox_id", "workspace_id", "reason", "counts",
                "error_rate", "occurred_at", "environment", "ai_diagnosis"):
        assert key in payload
    text = call["body"].decode()
    assert "usuario@yahoo.com" not in text
    assert "Asunto privado" not in text
    assert "email" not in payload["counts"]
    assert db.tables["admin_events"][0]["meta"]["diagnosis_source"] == "technical"


def test_webhook_retries_twice_then_gives_up(monkeypatch):
    calls = _capture(monkeypatch, fail_times=5)
    alerts.notify_alert({"type": "import_failed", "job_id": "job-2", "reason": "x"})
    assert len(calls) == 3


def test_missing_env_skips_silently(monkeypatch):
    monkeypatch.delenv("DONEXTO_ALERT_WEBHOOK_URL")
    calls = _capture(monkeypatch)
    alerts.notify_alert({"type": "import_failed", "job_id": "job-3", "reason": "x"})
    assert calls == []


def test_debounce_one_alert_per_job_and_reason(monkeypatch):
    calls = _capture(monkeypatch)
    for _ in range(3):
        alerts.notify_alert({"type": "import_failed", "job_id": "job-4", "reason": "download_incomplete"})
    alerts.notify_alert({"type": "import_failed", "job_id": "job-4", "reason": "imap_connection_lost"})
    assert len(calls) == 2


def test_incident_alerts_grouped_within_10_minutes(monkeypatch):
    calls = _capture(monkeypatch)
    clock = {"t": 1_000_000.0}
    monkeypatch.setattr(alerts, "_now", lambda: clock["t"])
    base = {"type": "system_incident", "reason": "http_5xx", "fingerprint": "http_5xx|POST|/gmail/import/start|500|"}
    alerts.notify_alert({**base, "incident_id": "i1"})
    clock["t"] += 120
    alerts.notify_alert({**base, "incident_id": "i2"})
    clock["t"] += 600
    alerts.notify_alert({**base, "incident_id": "i3"})
    assert len(calls) == 2


def test_ai_failure_falls_back_to_technical_summary(monkeypatch, _clean):
    db = _clean
    _capture(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "clave-sintetica")

    def boom(_technical):
        raise TimeoutError("ia lenta")

    monkeypatch.setattr(alerts, "_ai_request", boom)
    result = alerts.process_alert({"type": "import_failed", "job_id": "job-5", "reason": "r",
                                   "technical_summary": "resumen técnico saneado"})
    assert result["source"] == "technical"
    assert result["diagnosis"] == "resumen técnico saneado"
    assert db.tables["admin_events"][0]["meta"]["ai_diagnosis"] == "resumen técnico saneado"


def test_ai_diagnosis_used_and_rate_limited(monkeypatch):
    _capture(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "clave-sintetica")
    calls = []
    monkeypatch.setattr(alerts, "_ai_request", lambda technical: calls.append(technical) or "Yahoo frenó las lecturas.")
    first = alerts.process_alert({"type": "import_failed", "job_id": "job-6", "reason": "r",
                                  "technical": {"error_type": "YahooImapError", "subject": "privado"}})
    assert first["source"] == "ai" and first["diagnosis"] == "Yahoo frenó las lecturas."
    assert "subject" not in calls[0]
    for i in range(alerts.AI_MAX_PER_HOUR + 3):
        alerts.process_alert({"type": "import_failed", "job_id": f"job-rl-{i}", "reason": "r"})
    assert len(calls) == alerts.AI_MAX_PER_HOUR


def test_notify_never_blocks_or_raises(monkeypatch):
    spawned = []
    monkeypatch.setattr(alerts, "_spawn", lambda target: spawned.append(target))
    started = time.monotonic()
    alerts.notify_alert({"type": "import_failed", "job_id": "job-7", "reason": "r"})
    assert time.monotonic() - started < 0.5
    assert len(spawned) == 1

    def bad_spawn(_target):
        raise RuntimeError("sin hilos")

    monkeypatch.setattr(alerts, "_spawn", bad_spawn)
    alerts.notify_alert({"type": "import_failed", "job_id": "job-8", "reason": "r"})


def test_watchdog_diagnosis_updates_existing_admin_event(monkeypatch, _clean):
    db = _clean
    db.tables["admin_events"].append({"id": "ev-1", "detail": "pausa", "meta": {"kind": "import_watchdog"}})
    _capture(monkeypatch)
    alerts.process_alert({"type": "import_watchdog_paused", "job_id": "job-9", "reason": "watchdog_stalled",
                          "admin_event_id": "ev-1", "technical_summary": "sin avance"})
    row = db.tables["admin_events"][0]
    assert row["meta"]["ai_diagnosis"] == "sin avance"
    assert len(db.tables["admin_events"]) == 1


# ------------------------------------------------------------------ autovigilancia
def _ok_sites():
    return [{"site": s, "status": 200, "ok": True, "missing_headers": []} for s in sc.DEFAULT_SITES]


def _ok_tls():
    return [{"host": h, "ok": True, "days_left": 60.0} for h in sc.DEFAULT_TLS_HOSTS]


def _quiet_security():
    return {"auth_failures_10m": 0, "max_auth_failures_one_origin_10m": 0, "deltas": {}}


def test_site_check_detects_down_and_missing_headers():
    def fetch(url):
        if url.endswith("/admin"):
            return 503, {}
        if "app." in url:
            return 200, {"strict-transport-security": "max-age=1"}
        return 200, {"strict-transport-security": "max-age=1", "x-content-type-options": "nosniff"}

    results = sc.check_sites(fetch)
    assert [r["ok"] for r in results] == [True, False, True]
    assert results[2]["missing_headers"] == ["x-content-type-options"]
    active = sc.evaluate(results, {"ok": True, "latency_ms": 10}, _ok_tls(), _quiet_security())
    assert "site_down:https://www.donexto.com/admin" in active
    assert "site_headers_missing:https://app.donexto.com" in active


def test_database_check_latency_and_failure():
    ok = sc.check_database(lambda: None)
    assert ok["ok"] is True
    bad = sc.check_database(lambda: (_ for _ in ()).throw(ConnectionError("cortado")))
    assert bad["ok"] is False and bad["error_type"] == "ConnectionError"
    active = sc.evaluate(_ok_sites(), {"ok": True, "latency_ms": 9000}, _ok_tls(), _quiet_security())
    assert active["db_degraded"]["type"] == "db_degraded"


def test_tls_expiry_threshold():
    tls = [{"host": "www.donexto.com", "ok": True, "days_left": 10.0},
           {"host": "app.donexto.com", "ok": True, "days_left": 45.0}]
    active = sc.evaluate(_ok_sites(), {"ok": True, "latency_ms": 5}, tls, _quiet_security())
    assert list(active) == ["tls_expiring:www.donexto.com"]


def test_security_anomaly_from_repeated_origin():
    for _ in range(16):
        sc.record_auth_failure("203.0.113.9", 401)
    security = sc.check_security()
    assert security["max_auth_failures_one_origin_10m"] >= 16
    active = sc.evaluate(_ok_sites(), {"ok": True, "latency_ms": 5}, _ok_tls(), security)
    assert active["security_anomaly"]["type"] == "security_anomaly"
    assert "203.0.113.9" not in json.dumps(active)


def test_self_check_debounce_and_recovery(monkeypatch):
    sent = []
    monkeypatch.setattr(sc, "_record_incident", lambda condition, recovered: None)
    import app.services.alert_notifications as an
    monkeypatch.setattr(an, "notify_alert", lambda event: sent.append(event["type"]))
    down = [{"site": s, "status": 503 if i == 0 else 200, "ok": i != 0, "missing_headers": []}
            for i, s in enumerate(sc.DEFAULT_SITES)]
    for _ in range(3):
        sc.run_once(site_results=down, db_result={"ok": True, "latency_ms": 5}, tls_results=_ok_tls(),
                    security=_quiet_security())
    assert sent == ["site_down"]
    sc.run_once(site_results=_ok_sites(), db_result={"ok": True, "latency_ms": 5}, tls_results=_ok_tls(),
                security=_quiet_security())
    assert sent == ["site_down", "site_down_recovered"]
    sc.run_once(site_results=down, db_result={"ok": True, "latency_ms": 5}, tls_results=_ok_tls(),
                security=_quiet_security())
    assert sent[-1] == "site_down" and len(sent) == 3


def test_self_check_disabled_outside_railway(monkeypatch):
    for key in ("DONEXTO_SELF_CHECK_ENABLED", "RAILWAY_ENVIRONMENT_NAME", "RAILWAY_SERVICE_ID"):
        monkeypatch.delenv(key, raising=False)
    assert sc.enabled() is False
    monkeypatch.setenv("RAILWAY_ENVIRONMENT_NAME", "production")
    assert sc.enabled() is True
    monkeypatch.setenv("DONEXTO_SELF_CHECK_ENABLED", "false")
    assert sc.enabled() is False
