"""Stripe Test Checkout para Plan Normal $19.99/mes. Sin Live."""

from __future__ import annotations

import os
from urllib.parse import urlencode

import httpx
from fastapi import HTTPException

STRIPE_API = "https://api.stripe.com/v1/checkout/sessions"
PLAN_CODE = "normal"
PLAN_AMOUNT_LABEL = "$19.99"
PLAN_INTERVAL = "mes"


def stripe_secret_key() -> str:
    return os.getenv("STRIPE_SECRET_KEY", "").strip()


def stripe_price_id() -> str:
    return (
        os.getenv("STRIPE_PRICE_NORMAL_MONTHLY", "").strip()
        or os.getenv("STRIPE_PRICE_ID", "").strip()
    )


def stripe_success_url() -> str:
    return os.getenv(
        "STRIPE_SUCCESS_URL",
        "https://app.donexto.com/?donexto=billing_ok",
    ).strip()


def stripe_cancel_url() -> str:
    return os.getenv(
        "STRIPE_CANCEL_URL",
        "https://app.donexto.com/?donexto=billing_cancel",
    ).strip()


def missing_stripe_message() -> str:
    if not stripe_secret_key():
        return "falta STRIPE_SECRET_KEY en Railway"
    if stripe_secret_key().startswith("sk_live_"):
        return (
            "Stripe Live no está habilitado. En Railway usa una clave "
            "sk_test_ (Test Mode)."
        )
    if not stripe_price_id():
        return "falta STRIPE_PRICE_NORMAL_MONTHLY en Railway"
    return ""


def plan_payload() -> dict[str, object]:
    missing = missing_stripe_message()
    return {
        "status": "ok" if not missing else "not_configured",
        "plan_code": PLAN_CODE,
        "plan_name": "Plan Normal",
        "amount_label": PLAN_AMOUNT_LABEL,
        "interval": PLAN_INTERVAL,
        "test_mode": True,
        "checkout_ready": not missing,
        "message": missing
        or "Checkout de Stripe Test listo para Plan Normal $19.99/mes.",
    }


def create_checkout_session(*, customer_email: str, client_reference_id: str) -> dict[str, object]:
    missing = missing_stripe_message()
    if missing:
        raise HTTPException(
            status_code=503,
            detail={
                "status": "stripe_not_configured",
                "message": missing,
            },
        )

    body = {
        "mode": "subscription",
        "success_url": stripe_success_url(),
        "cancel_url": stripe_cancel_url(),
        "client_reference_id": client_reference_id,
        "customer_email": customer_email,
        "line_items[0][price]": stripe_price_id(),
        "line_items[0][quantity]": "1",
        "allow_promotion_codes": "true",
        "metadata[plan_code]": PLAN_CODE,
        "metadata[app]": "donexto",
    }
    try:
        response = httpx.post(
            STRIPE_API,
            content=urlencode(body),
            headers={
                "Authorization": f"Bearer {stripe_secret_key()}",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            timeout=18.0,
        )
    except httpx.HTTPError as error:
        raise HTTPException(
            status_code=503,
            detail={
                "status": "stripe_unreachable",
                "message": "No fue posible hablar con Stripe Test.",
                "technical_detail": str(error),
            },
        ) from error

    payload = response.json() if response.content else {}
    if response.status_code >= 400:
        stripe_message = ""
        if isinstance(payload, dict):
            err = payload.get("error")
            if isinstance(err, dict):
                stripe_message = str(err.get("message") or "")
        raise HTTPException(
            status_code=503,
            detail={
                "status": "stripe_error",
                "message": stripe_message
                or "Stripe Test rechazó el Checkout. Revisa STRIPE_PRICE_NORMAL_MONTHLY.",
            },
        )

    checkout_url = payload.get("url") if isinstance(payload, dict) else None
    if not checkout_url:
        raise HTTPException(
            status_code=503,
            detail={
                "status": "stripe_error",
                "message": "Stripe Test no devolvió una URL de Checkout.",
            },
        )
    return {
        "status": "ok",
        "checkout_url": checkout_url,
        "session_id": payload.get("id"),
        "test_mode": True,
        "plan_code": PLAN_CODE,
    }


import hashlib
import hmac
import json
import time
from typing import Any


def stripe_webhook_secret() -> str:
    return os.getenv("STRIPE_WEBHOOK_SECRET", "").strip()


def verify_stripe_webhook_signature(
    *,
    raw_body: bytes,
    signature_header: str | None,
    tolerance_seconds: int = 300,
    now_ts: int | None = None,
) -> None:
    """Verifica firma Stripe-Signature (t=...,v1=...) en tiempo constante."""
    secret = stripe_webhook_secret()
    if not secret:
        raise HTTPException(
            status_code=503,
            detail={
                "status": "stripe_webhook_not_configured",
                "message": "falta STRIPE_WEBHOOK_SECRET en Railway",
            },
        )
    header = (signature_header or "").strip()
    if not header:
        raise HTTPException(
            status_code=400,
            detail={"status": "missing_signature", "message": "Falta Stripe-Signature."},
        )
    timestamp: int | None = None
    signatures: list[str] = []
    for part in header.split(","):
        k, _, v = part.strip().partition("=")
        if k == "t" and v.isdigit():
            timestamp = int(v)
        elif k == "v1" and v:
            signatures.append(v.strip())
    if timestamp is None or not signatures:
        raise HTTPException(
            status_code=400,
            detail={"status": "invalid_signature_format", "message": "Formato de Stripe-Signature inválido."},
        )
    ref_now = int(time.time()) if now_ts is None else int(now_ts)
    if abs(ref_now - timestamp) > tolerance_seconds:
        raise HTTPException(
            status_code=400,
            detail={"status": "expired_signature", "message": "Timestamp de Stripe-Signature expirado."},
        )
    signed_payload = f"{timestamp}.".encode("utf-8") + raw_body
    expected = hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
    if not any(hmac.compare_digest(sig, expected) for sig in signatures):
        raise HTTPException(
            status_code=400,
            detail={"status": "invalid_signature", "message": "Firma Stripe-Signature inválida."},
        )


def handle_stripe_test_webhook(raw_body: bytes, *, client: Any | None = None) -> dict[str, Any]:
    """Procesa eventos de Stripe Test ($19.99 Plan Normal). Rechaza eventos Live."""
    try:
        event = json.loads(raw_body.decode("utf-8") or "{}")
    except Exception as error:
        raise HTTPException(
            status_code=400,
            detail={"status": "invalid_json", "message": "Payload JSON de webhook inválido."},
        ) from error
    if not isinstance(event, dict):
        raise HTTPException(
            status_code=400,
            detail={"status": "invalid_event", "message": "Evento de Stripe inválido."},
        )
    if event.get("livemode") is True:
        raise HTTPException(
            status_code=400,
            detail={
                "status": "stripe_live_rejected",
                "message": "Stripe Live no está habilitado; solo se aceptan eventos de Test Mode.",
            },
        )

    event_type = str(event.get("type") or "")
    data_obj = (event.get("data") or {}).get("object") or {}
    if not isinstance(data_obj, dict):
        data_obj = {}
    user_id = str(data_obj.get("client_reference_id") or (data_obj.get("metadata") or {}).get("user_id") or "").strip()

    if event_type == "checkout.session.completed":
        if client is not None and user_id:
            client.table("account_plans").upsert(
                {"user_id": user_id, "plan_code": "monthly", "status": "active"},
                on_conflict="user_id",
            ).execute()
        return {
            "status": "ok",
            "handled": True,
            "event_type": event_type,
            "test_mode": True,
            "plan_code": PLAN_CODE,
            "amount_label": PLAN_AMOUNT_LABEL,
            "user_id": user_id or None,
        }

    if event_type in {"customer.subscription.deleted", "invoice.payment_failed"}:
        new_status = "canceled" if event_type == "customer.subscription.deleted" else "lapsed"
        if client is not None and user_id:
            client.table("account_plans").update({"status": new_status}).eq("user_id", user_id).execute()
        return {
            "status": "ok",
            "handled": True,
            "event_type": event_type,
            "test_mode": True,
            "new_status": new_status,
            "user_id": user_id or None,
        }

    return {
        "status": "ok",
        "handled": False,
        "event_type": event_type,
        "test_mode": True,
    }
