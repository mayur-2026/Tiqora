import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.config import get_settings
from app.models.booking import Hold
from app.models.show import Show, ShowSeat, TicketType
from app.schemas import HoldSelectionSchema

settings = get_settings()


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def compute_price(subtotal: int, ticket_count: int) -> dict:
    convenience_fee = ticket_count * settings.CONVENIENCE_FEE_PER_TICKET
    gst = int(
        (Decimal(convenience_fee) * Decimal(str(settings.GST_RATE_ON_FEE))).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP
        )
    )
    return {
        "subtotal": subtotal,
        "convenienceFee": convenience_fee,
        "gst": gst,
        "discount": 0,
        "total": subtotal + convenience_fee + gst,
    }


def _release_hold_inventory(db: Session, hold: Hold) -> None:
    show = db.get(Show, hold.show_id)
    if not show:
        return
    if show.inventory_model == "assigned":
        seats = db.scalars(
            select(ShowSeat).where(ShowSeat.show_id == show.id, ShowSeat.hold_id == hold.id)
        ).all()
        for seat in seats:
            if seat.status == "HELD":
                seat.status = "AVAILABLE"
                seat.hold_id = None
    else:
        quantities = hold.selection.get("quantities", {})
        for tt_id_str, qty in quantities.items():
            try:
                tt_uuid = uuid.UUID(str(tt_id_str))
            except ValueError:
                continue
            tt = db.get(TicketType, tt_uuid)
            if tt:
                tt.held_quantity = max(0, tt.held_quantity - int(qty))


def expire_stale_holds(db: Session, show_id: uuid.UUID | None = None) -> int:
    now = datetime.now(timezone.utc)
    stmt = select(Hold).where(Hold.status == "ACTIVE", Hold.expires_at <= now)
    if show_id is not None:
        stmt = stmt.where(Hold.show_id == show_id)
    expired_holds = db.scalars(stmt).all()
    for hold in expired_holds:
        _release_hold_inventory(db, hold)
        hold.status = "EXPIRED"
    if expired_holds:
        db.flush()
    return len(expired_holds)


def create_hold_atomic(
    db: Session,
    show_id: uuid.UUID,
    selection: HoldSelectionSchema,
    user_id: uuid.UUID | None,
) -> Hold:
    expire_stale_holds(db, show_id=show_id)

    show = db.get(Show, show_id)
    if not show:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Show not found")
    if show.status != "published":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Show is not published")

    hold_id = uuid.uuid4()
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=settings.HOLD_DURATION_MINUTES)

    if show.inventory_model == "assigned":
        seat_codes = list(dict.fromkeys(selection.seatIds))
        if not seat_codes or selection.quantities:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Select one or more seats",
            )
        # Lock matching rows with FOR UPDATE on PostgreSQL
        stmt = (
            select(ShowSeat)
            .where(ShowSeat.show_id == show.id, ShowSeat.seat_code.in_(seat_codes))
            .with_for_update()
        )
        locked_seats = db.scalars(stmt).all()
        if len(locked_seats) != len(seat_codes):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="One or more seats do not exist",
            )
        if any(s.status != "AVAILABLE" for s in locked_seats):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="One or more selected seats are no longer available",
            )
        for seat in locked_seats:
            seat.status = "HELD"
            seat.hold_id = hold_id

        subtotal = sum(s.price for s in locked_seats)
        price = compute_price(subtotal, len(locked_seats))
        clean_selection = {"seatIds": seat_codes, "quantities": {}}
    else:
        clean_quantities = {k: int(v) for k, v in selection.quantities.items() if int(v) > 0}
        if selection.seatIds or not clean_quantities:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Choose at least one ticket",
            )
        subtotal = 0
        total_qty = 0
        for tt_id_str, qty in clean_quantities.items():
            try:
                tt_uuid = uuid.UUID(tt_id_str)
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Invalid ticket type ID",
                ) from exc
            tt = db.scalar(
                select(TicketType)
                .where(TicketType.id == tt_uuid, TicketType.show_id == show.id)
                .with_for_update()
            )
            if not tt:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, detail="Ticket type not found"
                )
            available = tt.total_quantity - tt.sold_quantity - tt.held_quantity
            if qty > tt.per_customer_limit or qty > available:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Not enough {tt.name} tickets available",
                )
            tt.held_quantity += qty
            subtotal += tt.price * qty
            total_qty += qty

        price = compute_price(subtotal, total_qty)
        clean_selection = {"seatIds": [], "quantities": clean_quantities}

    hold = Hold(
        id=hold_id,
        show_id=show.id,
        event_id=show.event_id,
        venue_id=show.venue_id,
        user_id=user_id,
        selection=clean_selection,
        price=price,
        status="ACTIVE",
        expires_at=expires_at,
    )
    db.add(hold)
    db.commit()
    db.refresh(hold)
    return hold


def get_valid_hold(db: Session, hold_id: uuid.UUID) -> Hold:
    hold = db.get(Hold, hold_id)
    if not hold:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hold not found")
    now = datetime.now(timezone.utc)
    if hold.status == "ACTIVE" and _as_utc(hold.expires_at) <= now:
        _release_hold_inventory(db, hold)
        hold.status = "EXPIRED"
        db.commit()
        db.refresh(hold)
    return hold


def release_hold_by_id(db: Session, hold_id: uuid.UUID) -> None:
    hold = get_valid_hold(db, hold_id)
    if hold.status == "ACTIVE":
        _release_hold_inventory(db, hold)
        hold.status = "RELEASED"
        db.commit()
