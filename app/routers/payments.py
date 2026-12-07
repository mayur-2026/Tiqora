import hashlib
import hmac
import json
import re
import uuid
from urllib.parse import urlparse
import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.config import get_settings
from app.database import get_db
from app.models.booking import Booking
from app.models.event import Event
from app.models.user import User
from app.schemas import BookingOut, CreateOrderIn, PaymentVerifyIn, StripeSessionOut
from app.services.booking_service import (
    create_pending_booking_for_hold,
    finalize_booking_from_payment,
)
from app.services.inventory import get_valid_hold
from app.services.security import get_current_user
from app.services.serializers import to_booking_out

router = APIRouter(prefix="/payments", tags=["payments"])
settings = get_settings()
_LOCAL_ORIGIN_RE = re.compile(r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$")


def _resolve_frontend_base(request: Request) -> str:
    raw_origin = request.headers.get("origin") or request.headers.get("referer") or ""
    if raw_origin:
        parsed = urlparse(raw_origin)
        if parsed.scheme and parsed.netloc:
            candidate = f"{parsed.scheme}://{parsed.netloc}".rstrip("/")
            if candidate in settings.cors_origin_list or (
                settings.APP_ENV != "production" and _LOCAL_ORIGIN_RE.match(candidate)
            ):
                return candidate
    return settings.FRONTEND_URL.rstrip("/")


def _verify_stripe_signature(raw_body: bytes, sig_header: str, secret: str) -> bool:
    parts: dict[str, list[str]] = {}
    for segment in sig_header.split(","):
        if "=" not in segment:
            continue
        k, v = segment.strip().split("=", 1)
        parts.setdefault(k, []).append(v)

    timestamp = (parts.get("t") or [None])[0]
    signatures = parts.get("v1") or []
    if not timestamp or not signatures:
        return False

    signed_payload = f"{timestamp}.".encode("utf-8") + raw_body
    expected = hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(expected, sig) for sig in signatures)


@router.post("/create-session", response_model=StripeSessionOut)
def create_stripe_checkout_session(
    payload: CreateOrderIn,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StripeSessionOut:
    if not settings.STRIPE_SECRET_KEY:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Stripe credentials are not configured on the backend.",
        )

    hold = get_valid_hold(db, uuid.UUID(payload.holdId))
    if hold.status != "ACTIVE":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Hold is no longer active.",
        )

    event = db.get(Event, hold.event_id)
    event_title = event.title if event else "Tiqora Ticket Booking"
    amount_cents = int(hold.price["total"]) * 100
    booking_uuid = uuid.uuid4()

    frontend_base = _resolve_frontend_base(request)
    success_url = (
        f"{frontend_base}/checkout/{hold.id}"
        f"?stripe_status=success&booking_id={booking_uuid}&session_id={{CHECKOUT_SESSION_ID}}"
    )
    cancel_url = f"{frontend_base}/checkout/{hold.id}?stripe_status=cancelled"

    form_data = {
        "mode": "payment",
        "success_url": success_url,
        "cancel_url": cancel_url,
        "line_items[0][price_data][currency]": "usd",
        "line_items[0][price_data][unit_amount]": str(amount_cents),
        "line_items[0][price_data][product_data][name]": f"Tiqora · {event_title}",
        "line_items[0][quantity]": "1",
        "metadata[hold_id]": str(hold.id),
        "metadata[user_id]": str(user.id),
        "metadata[booking_hint]": str(booking_uuid),
        "client_reference_id": str(hold.id),
    }
    if user.email:
        form_data["customer_email"] = user.email

    response = httpx.post(
        "https://api.stripe.com/v1/checkout/sessions",
        headers={"Authorization": f"Bearer {settings.STRIPE_SECRET_KEY}"},
        data=form_data,
        timeout=15.0,
    )
    if response.status_code >= 400:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to create Stripe Checkout session.",
        )

    session_data = response.json()
    session_id = str(session_data["id"])
    checkout_url = str(session_data["url"])

    booking = create_pending_booking_for_hold(db, hold, user, session_id, booking_id=booking_uuid)
    return StripeSessionOut(
        sessionId=session_id,
        checkoutUrl=checkout_url,
        publishableKey=settings.STRIPE_PUBLISHABLE_KEY,
        amount=amount_cents,
        currency="usd",
        bookingId=str(booking.id),
    )


@router.post("/verify", response_model=BookingOut)
def verify_stripe_session(
    payload: PaymentVerifyIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BookingOut:
    if not settings.STRIPE_SECRET_KEY:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Stripe secret key is not configured.",
        )

    booking = db.get(Booking, uuid.UUID(payload.bookingId))
    if not booking or (booking.user_id != user.id and user.role not in {"ADMIN", "SUPER_ADMIN"}):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
    if booking.stripe_session_id != payload.sessionId:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Stripe session mismatch"
        )

    if booking.status == "confirmed" and booking.payment_status == "paid":
        return to_booking_out(booking)

    response = httpx.get(
        f"https://api.stripe.com/v1/checkout/sessions/{payload.sessionId}",
        headers={"Authorization": f"Bearer {settings.STRIPE_SECRET_KEY}"},
        timeout=15.0,
    )
    if response.status_code >= 400:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not verify Stripe Checkout session.",
        )

    session_data = response.json()
    if session_data.get("payment_status") != "paid":
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail="Stripe payment has not been completed yet.",
        )

    payment_intent = str(session_data.get("payment_intent") or payload.sessionId)
    confirmed = finalize_booking_from_payment(db, booking, payment_intent)
    return to_booking_out(confirmed)


@router.post("/webhook")
async def stripe_webhook(
    request: Request,
    stripe_signature: str | None = Header(default=None, alias="Stripe-Signature"),
    db: Session = Depends(get_db),
) -> dict:
    if not settings.STRIPE_WEBHOOK_SECRET:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Stripe webhook secret is not configured.",
        )

    raw_body = await request.body()
    if not stripe_signature or not _verify_stripe_signature(
        raw_body, stripe_signature, settings.STRIPE_WEBHOOK_SECRET
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid Stripe signature"
        )

    event_payload = json.loads(raw_body.decode("utf-8"))
    if event_payload.get("event") == "checkout.session.completed" or event_payload.get("type") == "checkout.session.completed":
        session_obj = event_payload.get("data", {}).get("object", {})
        session_id = session_obj.get("id")
        payment_intent = session_obj.get("payment_intent") or session_id
        if session_id and payment_intent and session_obj.get("payment_status") == "paid":
            booking = db.scalar(
                select(Booking).where(Booking.stripe_session_id == str(session_id))
            )
            if booking:
                finalize_booking_from_payment(db, booking, str(payment_intent))

    return {"status": "ok"}
