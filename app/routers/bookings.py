import uuid
from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.database import get_db
from app.models.booking import Booking, Ticket
from app.models.user import User
from app.schemas import BookingOut, PartnerBookingConfirmIn, QrValidateIn, TicketOut
from app.services.booking_service import cancel_and_refund_booking, confirm_partner_booking
from app.services.security import (
    bearer_scheme,
    get_current_user,
    is_valid_partner_request,
    require_admin,
    require_partner_api_key,
)
from app.services.serializers import to_booking_out

router = APIRouter(tags=["bookings"])


@router.get("/bookings", response_model=list[BookingOut])
def list_my_bookings(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[BookingOut]:
    rows = db.scalars(
        select(Booking).where(Booking.user_id == user.id).order_by(Booking.created_at.desc())
    ).all()
    return [to_booking_out(b) for b in rows]


@router.post(
    "/bookings/confirm",
    response_model=BookingOut,
    status_code=status.HTTP_201_CREATED,
    summary="Partner direct booking confirmation (holds, shows, or events to confirmed QR tickets)",
)
def partner_confirm_booking(
    payload: PartnerBookingConfirmIn,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _partner_key: str = Depends(require_partner_api_key),
    db: Session = Depends(get_db),
) -> BookingOut:
    booking = confirm_partner_booking(db, payload, idempotency_key=idempotency_key)
    return to_booking_out(booking)


@router.get("/bookings/{booking_id}", response_model=BookingOut)
def get_booking(
    booking_id: str,
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> BookingOut:
    booking: Booking | None = None
    try:
        booking = db.get(Booking, uuid.UUID(booking_id))
    except ValueError:
        booking = db.scalar(select(Booking).where(Booking.reference == booking_id))

    if is_valid_partner_request(request, credentials):
        if not booking:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
        return to_booking_out(booking)

    user = get_current_user(credentials, db)
    if not booking:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
    if user.role not in {"ADMIN", "SUPER_ADMIN"} and booking.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
    return to_booking_out(booking)


@router.post("/bookings/{booking_id}/cancel", response_model=BookingOut)
def cancel_booking(
    booking_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> BookingOut:
    booking = db.get(Booking, booking_id)
    if not booking:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
    if user.role not in {"ADMIN", "SUPER_ADMIN"} and booking.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
    updated = cancel_and_refund_booking(db, booking)
    return to_booking_out(updated)


@router.post("/tickets/validate", response_model=TicketOut)
def validate_qr_ticket(
    payload: QrValidateIn,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> TicketOut:
    ticket = db.scalar(select(Ticket).where(Ticket.qr_token == payload.qrToken))
    if not ticket:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invalid QR ticket")
    if ticket.status == "cancelled":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Ticket was cancelled")
    if ticket.status == "used":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Ticket already used")
    if payload.markUsed:
        ticket.status = "used"
        db.commit()
        db.refresh(ticket)
    return TicketOut(
        id=str(ticket.id),
        qrToken=ticket.qr_token,
        label=ticket.label,
        status=ticket.status,
    )
