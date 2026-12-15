from datetime import timezone
from app.models.booking import Booking, Hold
from app.models.event import Event
from app.models.show import Show, ShowSeat, TicketType
from app.models.user import User
from app.models.venue import Venue
from app.schemas import (
    BookingOut,
    EventOut,
    HoldOut,
    HoldSelectionSchema,
    PriceBreakdownOut,
    SeatOut,
    ShowOut,
    TicketLineOut,
    TicketOut,
    TicketTypeOut,
    UserProfileOut,
    VenueOut,
)


def to_user_out(user: User) -> UserProfileOut:
    return UserProfileOut(
        id=str(user.id),
        displayName=user.display_name,
        email=user.email or "",
        phone=user.phone or "",
        avatarUrl=user.avatar_url,
        role=user.role,
    )


def to_venue_out(venue: Venue) -> VenueOut:
    return VenueOut(
        id=str(venue.id),
        name=venue.name,
        city=venue.city,
        address=venue.address,
        kind=venue.kind,
        timezone=venue.timezone,
        capacity=venue.capacity,
        active=venue.active,
    )


def to_event_out(event: Event) -> EventOut:
    return EventOut(
        id=str(event.id),
        title=event.title,
        category=event.category,
        categoryLabel=event.category_label,
        imageUrl=event.image_url,
        city=event.city,
        venueNames=list(event.venue_names or []),
        rating=event.rating,
        language=event.language,
        durationMinutes=event.duration_minutes,
        description=event.description,
        startsOn=event.starts_on,
        priceFrom=event.price_from,
        format=event.format,
        artists=list(event.artists or []),
        featured=event.featured,
        status=event.status,
    )


def to_seat_out(seat: ShowSeat) -> SeatOut:
    return SeatOut(
        id=seat.seat_code,
        row=seat.row,
        number=seat.number,
        section=seat.section,
        price=seat.price,
        status=seat.status,
    )


def to_ticket_type_out(tt: TicketType) -> TicketTypeOut:
    return TicketTypeOut(
        id=str(tt.id),
        name=tt.name,
        description=tt.description,
        price=tt.price,
        totalQuantity=tt.total_quantity,
        soldQuantity=tt.sold_quantity,
        heldQuantity=tt.held_quantity,
        perCustomerLimit=tt.per_customer_limit,
    )


def to_show_out(show: Show) -> ShowOut:
    sorted_seats = sorted(show.show_seats, key=lambda s: (s.row, s.number))
    return ShowOut(
        id=str(show.id),
        eventId=str(show.event_id),
        venueId=str(show.venue_id),
        date=show.date,
        startTime=show.start_time,
        endTime=show.end_time,
        format=show.format,
        inventoryModel=show.inventory_model,
        seatMap=[to_seat_out(s) for s in sorted_seats],
        ticketTypes=[to_ticket_type_out(t) for t in show.ticket_types],
        status=show.status,
    )


def to_hold_out(hold: Hold) -> HoldOut:
    return HoldOut(
        id=str(hold.id),
        showId=str(hold.show_id),
        eventId=str(hold.event_id),
        venueId=str(hold.venue_id),
        selection=HoldSelectionSchema(**hold.selection),
        status=hold.status,
        expiresAt=(
            hold.expires_at.replace(tzinfo=timezone.utc)
            if hold.expires_at.tzinfo is None
            else hold.expires_at.astimezone(timezone.utc)
        ).isoformat(),
        price=PriceBreakdownOut(**hold.price),
        demo=False,
    )


def to_booking_out(booking: Booking) -> BookingOut:
    return BookingOut(
        id=str(booking.id),
        reference=booking.reference,
        userId=str(booking.user_id),
        showId=str(booking.show_id),
        eventId=str(booking.event_id),
        eventTitle=booking.event_title,
        eventImage=booking.event_image,
        venueName=booking.venue_name,
        venueAddress=booking.venue_address,
        city=booking.city,
        showDate=booking.show_date,
        showTime=booking.show_time,
        format=booking.format,
        seatLabels=list(booking.seat_labels or []),
        ticketLines=[TicketLineOut(**line) for line in (booking.ticket_lines or [])],
        price=PriceBreakdownOut(**booking.price),
        total_cents=int(booking.total_amount) * 100,
        currency="USD",
        status=booking.status,
        paymentStatus=booking.payment_status,
        tickets=[
            TicketOut(id=str(t.id), qrToken=t.qr_token, label=t.label, status=t.status)
            for t in booking.tickets
        ],
        createdAt=(
            booking.created_at.replace(tzinfo=timezone.utc)
            if booking.created_at.tzinfo is None
            else booking.created_at.astimezone(timezone.utc)
        ).isoformat(),
        demo=False,
    )
