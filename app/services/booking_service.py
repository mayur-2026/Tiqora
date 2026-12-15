import hashlib
import secrets
import uuid
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.config import get_settings
from app.models.booking import Booking, Hold, NotificationLog, Ticket
from app.models.event import Event
from app.models.show import Show, ShowSeat, TicketType
from app.models.user import User
from app.models.venue import Venue
from app.schemas import HoldSelectionSchema, PartnerBookingConfirmIn
from app.services.email_service import send_booking_confirmation_email
from app.services.inventory import create_hold_atomic, expire_stale_holds, get_valid_hold

settings = get_settings()


def _generate_reference() -> str:
    return f"BK{secrets.token_hex(3).upper()}"


def create_pending_booking_for_hold(
    db: Session,
    hold: Hold,
    user: User,
    stripe_session_id: str,
    booking_id: uuid.UUID | None = None,
) -> Booking:
    if hold.status != "ACTIVE":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Hold is {hold.status} and cannot be paid.",
        )

    show = db.get(Show, hold.show_id)
    event = db.get(Event, hold.event_id)
    venue = db.get(Venue, hold.venue_id)
    if not show or not event or not venue:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Show, event, or venue not found"
        )

    seat_labels = list(hold.selection.get("seatIds", []))
    ticket_lines: list[dict] = []
    if show.inventory_model == "general":
        quantities = hold.selection.get("quantities", {})
        for tt in show.ticket_types:
            qty = int(quantities.get(str(tt.id), 0))
            if qty > 0:
                ticket_lines.append({"name": tt.name, "quantity": qty, "unitPrice": tt.price})

    booking = Booking(
        id=booking_id or uuid.uuid4(),
        reference=_generate_reference(),
        user_id=user.id,
        show_id=show.id,
        event_id=event.id,
        hold_id=hold.id,
        event_title=event.title,
        event_image=event.image_url,
        venue_name=venue.name,
        venue_address=venue.address,
        city=venue.city,
        show_date=show.date,
        show_time=show.start_time,
        format=show.format,
        seat_labels=seat_labels,
        ticket_lines=ticket_lines,
        price=hold.price,
        total_amount=int(hold.price["total"]),
        stripe_session_id=stripe_session_id,
        status="pending",
        payment_status="pending",
    )
    db.add(booking)
    db.commit()
    db.refresh(booking)
    return booking


def finalize_booking_from_payment(
    db: Session,
    booking: Booking,
    payment_id: str,
) -> Booking:
    # Idempotency guard: duplicate confirmation/webhook for the same payment_id returns existing booking
    existing = db.scalar(select(Booking).where(Booking.payment_id == payment_id))
    if existing:
        return existing

    if booking.status == "confirmed" and booking.payment_status == "paid":
        return booking

    if not booking.hold_id:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Missing hold reference")

    hold = get_valid_hold(db, booking.hold_id)
    if hold.status != "ACTIVE":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Hold expired before payment confirmation; manual reconciliation required.",
        )

    show = db.get(Show, booking.show_id)
    if not show:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Show not found")

    if show.inventory_model == "assigned":
        seats = db.scalars(
            select(ShowSeat)
            .where(ShowSeat.show_id == show.id, ShowSeat.hold_id == hold.id)
            .with_for_update()
        ).all()
        if not seats or any(s.status != "HELD" for s in seats):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Held seats are no longer locked for this order",
            )
        for seat in seats:
            seat.status = "BOOKED"
            seat.hold_id = None
        labels = [f"Seat {s.seat_code}" for s in sorted(seats, key=lambda x: (x.row, x.number))]
    else:
        quantities = hold.selection.get("quantities", {})
        labels = []
        for tt_id_str, qty in quantities.items():
            tt = db.scalar(
                select(TicketType)
                .where(TicketType.id == uuid.UUID(str(tt_id_str)), TicketType.show_id == show.id)
                .with_for_update()
            )
            if tt:
                q_int = int(qty)
                tt.held_quantity = max(0, tt.held_quantity - q_int)
                tt.sold_quantity += q_int
                for idx in range(q_int):
                    labels.append(f"{tt.name} · {idx + 1}")

    hold.status = "CONVERTED"
    booking.payment_id = payment_id
    booking.status = "confirmed"
    booking.payment_status = "paid"

    for label in labels:
        db.add(
            Ticket(
                booking_id=booking.id,
                qr_token=secrets.token_urlsafe(24),
                label=label,
                status="valid",
            )
        )

    db.flush()
    db.refresh(booking)

    user = db.get(User, booking.user_id)
    if user:
        if user.email:
            sent, detail = send_booking_confirmation_email(user.email, booking)
            notif_status = "sent" if sent else ("pending" if "not configured" in detail else "failed")
            db.add(
                NotificationLog(
                    booking_id=booking.id,
                    channel="email",
                    recipient=user.email,
                    status=notif_status,
                    detail=detail,
                )
            )
        elif user.phone:
            db.add(
                NotificationLog(
                    booking_id=booking.id,
                    channel="sms",
                    recipient=user.phone,
                    status="pending",
                    detail="SMS provider not configured",
                )
            )

    db.commit()
    db.refresh(booking)
    return booking


def cancel_and_refund_booking(db: Session, booking: Booking) -> Booking:
    if booking.status in {"cancelled", "refunded"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This booking has already been cancelled or refunded",
        )

    show = db.get(Show, booking.show_id)
    if show:
        if show.inventory_model == "assigned" and booking.seat_labels:
            seats = db.scalars(
                select(ShowSeat)
                .where(
                    ShowSeat.show_id == show.id,
                    ShowSeat.seat_code.in_(booking.seat_labels),
                )
                .with_for_update()
            ).all()
            for seat in seats:
                if seat.status == "BOOKED":
                    seat.status = "AVAILABLE"
                    seat.hold_id = None
        elif show.inventory_model == "general" and booking.ticket_lines:
            by_name = {t.name: t for t in show.ticket_types}
            for line in booking.ticket_lines:
                tt = by_name.get(str(line.get("name")))
                if tt:
                    tt.sold_quantity = max(0, tt.sold_quantity - int(line.get("quantity", 0)))

    for ticket in booking.tickets:
        ticket.status = "cancelled"

    if booking.payment_status == "paid":
        booking.status = "refunded"
        booking.payment_status = "refunded"
        booking.refund_id = f"rfnd_{secrets.token_hex(6)}"
    else:
        booking.status = "cancelled"

    db.commit()
    db.refresh(booking)
    return booking


def _get_or_create_partner_user(db: Session, customer_email: str | None) -> User:
    email = (customer_email or "partner@zivva.ai").strip().lower()
    user = db.scalar(select(User).where(User.email == email, User.role == "CUSTOMER"))
    if user:
        return user
    display_name = "Zivva Partner" if email == "partner@zivva.ai" else email.split("@")[0]
    user = User(
        display_name=display_name,
        email=email,
        phone=None,
        role="CUSTOMER",
        is_verified=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _auto_select_for_show(db: Session, show: Show, quantity: int) -> HoldSelectionSchema | None:
    expire_stale_holds(db, show_id=show.id)
    if show.inventory_model == "assigned":
        seats = db.scalars(
            select(ShowSeat).where(ShowSeat.show_id == show.id, ShowSeat.status == "AVAILABLE")
        ).all()
        sorted_seats = sorted(seats, key=lambda s: (s.row, s.number))
        if len(sorted_seats) < quantity:
            return None
        return HoldSelectionSchema(
            seatIds=[s.seat_code for s in sorted_seats[:quantity]], quantities={}
        )

    for tt in show.ticket_types:
        available = tt.total_quantity - tt.sold_quantity - tt.held_quantity
        if available >= quantity and tt.per_customer_limit >= quantity:
            return HoldSelectionSchema(seatIds=[], quantities={str(tt.id): quantity})
    return None


def confirm_partner_booking(
    db: Session,
    payload: PartnerBookingConfirmIn,
    idempotency_key: str | None = None,
) -> Booking:
    effective_idem = (idempotency_key or payload.idempotencyKey or "").strip()
    if effective_idem:
        digest = hashlib.sha256(effective_idem.encode("utf-8")).hexdigest()[:24]
        payment_id = f"zivva_{digest}"
        existing = db.scalar(select(Booking).where(Booking.payment_id == payment_id))
        if existing:
            return existing
    else:
        ref = (payload.paymentReference or "").strip()
        payment_id = ref[:64] if ref else f"zivva_{secrets.token_hex(10)}"

    partner_user = _get_or_create_partner_user(db, payload.customerEmail)

    if payload.holdId:
        try:
            hold_uuid = uuid.UUID(payload.holdId)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid hold ID"
            ) from exc
        hold = get_valid_hold(db, hold_uuid)
        if hold.status != "ACTIVE":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Hold is {hold.status} and cannot be confirmed.",
            )
    elif payload.showId:
        try:
            show_uuid = uuid.UUID(payload.showId)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid show ID"
            ) from exc
        show = db.get(Show, show_uuid)
        if not show or show.status != "published":
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Published show not found"
            )
        selection = payload.selection or _auto_select_for_show(db, show, payload.quantity)
        if not selection:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="Not enough tickets available"
            )
        hold = create_hold_atomic(db, show.id, selection, partner_user.id)
    elif payload.eventId:
        try:
            event_uuid = uuid.UUID(payload.eventId)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid event ID"
            ) from exc
        shows = db.scalars(
            select(Show)
            .where(Show.event_id == event_uuid, Show.status == "published")
            .order_by(Show.date.asc(), Show.start_time.asc())
        ).all()
        if not shows:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="No published shows found for event"
            )
        chosen_show: Show | None = None
        chosen_selection: HoldSelectionSchema | None = None
        for show in shows:
            candidate = payload.selection or _auto_select_for_show(db, show, payload.quantity)
            if candidate:
                chosen_show = show
                chosen_selection = candidate
                break
        if not chosen_show or not chosen_selection:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="Not enough tickets available"
            )
        hold = create_hold_atomic(db, chosen_show.id, chosen_selection, partner_user.id)
    else:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Provide holdId (quote_id), showId, or eventId to confirm a booking.",
        )

    session_ref = f"partner_{payment_id}_{uuid.uuid4().hex[:8]}"
    booking = create_pending_booking_for_hold(
        db, hold, partner_user, stripe_session_id=session_ref, booking_id=uuid.uuid4()
    )
    return finalize_booking_from_payment(db, booking, payment_id)
