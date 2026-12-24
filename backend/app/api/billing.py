from __future__ import annotations

from fastapi import APIRouter, Request

from app.database.supabase import get_supabase_client
from app.security.identity import require_request_context
from app.services.stripe_checkout import (
    create_checkout_session,
    handle_stripe_test_webhook,
    plan_payload,
    verify_stripe_webhook_signature,
)


router = APIRouter(prefix="/billing", tags=["Billing"])


@router.get("/plan")
def billing_plan() -> dict[str, object]:
    require_request_context()
    return plan_payload()


@router.post("/checkout")
def billing_checkout() -> dict[str, object]:
    context = require_request_context()
    email = (context.user.email or "").strip().lower()
    return create_checkout_session(
        customer_email=email,
        client_reference_id=context.user.id,
    )


@router.post("/webhook")
async def billing_webhook(request: Request) -> dict[str, object]:
    raw_body = await request.body()
    verify_stripe_webhook_signature(
        raw_body=raw_body,
        signature_header=request.headers.get("stripe-signature"),
    )
    return handle_stripe_test_webhook(raw_body, client=get_supabase_client())
