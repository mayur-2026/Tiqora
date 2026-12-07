import uuid
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.database import get_db
from app.models.booking import Booking
from app.models.event import Event
from app.models.show import Show, ShowSeat, TicketType
from app.models.user import User
from app.models.venue import Seat, Venue
from app.schemas import (
    BookingOut,
    DashboardSummaryOut,
    EventOut,
    EventSaveIn,
    ShowOut,
    ShowSaveIn,
    VenueOut,
    VenueSaveIn,
)
from app.services.inventory import expire_stale_holds
from app.services.security import require_admin
from app.services.serializers import to_booking_out, to_event_out, to_show_out, to_venue_out

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)])


def _compute_dashboard(db: Session, city: str | None = None) -> DashboardSummaryOut:
    events = db.scalars(select(Event).where(Event.status == "published")).all()
    shows = db.scalars(select(Show).where(Show.status == "published")).all()
    venues = {v.id: v for v in db.scalars(select(Venue)).all()}
    bookings = db.scalars(select(Booking)).all()

    if city and city.strip().lower() != "all":
        normalized_city = city.strip().lower()
        events = [e for e in events if e.city.strip().lower() == normalized_city]
        shows = [
            s
            for s in shows
            if venues.get(s.venue_id) and venues[s.venue_id].city.strip().lower() == normalized_city
        ]
        bookings = [b for b in bookings if b.city.strip().lower() == normalized_city]

    total_capacity = 0
    sold_count = 0
    for s in shows:
        if s.inventory_model == "assigned":
            total_capacity += len(s.show_seats)
            sold_count += sum(1 for seat in s.show_seats if seat.status == "BOOKED")
        else:
            total_capacity += sum(t.total_quantity for t in s.ticket_types)
            sold_count += sum(t.sold_quantity for t in s.ticket_types)

    revenue = sum(b.total_amount for b in bookings if b.payment_status == "paid")
    occupancy = 0 if total_capacity == 0 else round((sold_count / total_capacity) * 100)
    return DashboardSummaryOut(
        events=len(events),
        shows=len(shows),
        ticketsSold=sold_count,
        bookings=len(bookings),
        revenue=revenue,
        occupancy=occupancy,
    )


@router.get("/dashboard", response_model=DashboardSummaryOut)
def admin_dashboard(
    city: str | None = None, db: Session = Depends(get_db)
) -> DashboardSummaryOut:
    return _compute_dashboard(db, city=city)


@router.get("/reports", response_model=DashboardSummaryOut)
def admin_reports(city: str | None = None, db: Session = Depends(get_db)) -> DashboardSummaryOut:
    return _compute_dashboard(db, city=city)


@router.get("/venues", response_model=list[VenueOut])
def admin_list_venues(db: Session = Depends(get_db)) -> list[VenueOut]:
    rows = db.scalars(select(Venue).order_by(Venue.created_at.desc())).all()
    return [to_venue_out(v) for v in rows]


@router.post("/venues", response_model=VenueOut, status_code=status.HTTP_201_CREATED)
def admin_create_venue(payload: VenueSaveIn, db: Session = Depends(get_db)) -> VenueOut:
    venue = Venue(
        name=payload.name.strip(),
        city=payload.city.strip(),
        address=payload.address,
        kind=payload.kind,
        timezone=payload.timezone,
        capacity=payload.capacity,
        active=payload.active,
    )
    db.add(venue)
    db.commit()
    db.refresh(venue)
    return to_venue_out(venue)


@router.put("/venues/{venue_id}", response_model=VenueOut)
def admin_update_venue(
    venue_id: uuid.UUID, payload: VenueSaveIn, db: Session = Depends(get_db)
) -> VenueOut:
    venue = db.get(Venue, venue_id)
    if not venue:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Venue not found")
    venue.name = payload.name.strip()
    venue.city = payload.city.strip()
    venue.address = payload.address
    venue.kind = payload.kind
    venue.timezone = payload.timezone
    venue.capacity = payload.capacity
    venue.active = payload.active
    db.commit()
    db.refresh(venue)
    return to_venue_out(venue)


@router.get("/events", response_model=list[EventOut])
def admin_list_events(db: Session = Depends(get_db)) -> list[EventOut]:
    rows = db.scalars(select(Event).order_by(Event.created_at.desc())).all()
    return [to_event_out(e) for e in rows]


@router.post("/events", response_model=EventOut, status_code=status.HTTP_201_CREATED)
def admin_create_event(payload: EventSaveIn, db: Session = Depends(get_db)) -> EventOut:
    event = Event(
        title=payload.title.strip(),
        category=payload.category,
        category_label=payload.categoryLabel or payload.category.capitalize(),
        image_url=payload.imageUrl,
        city=payload.city.strip(),
        venue_names=payload.venueNames,
        rating=payload.rating,
        language=payload.language.strip(),
        duration_minutes=payload.durationMinutes,
        description=payload.description,
        starts_on=payload.startsOn,
        price_from=payload.priceFrom,
        format=payload.format.strip(),
        artists=payload.artists,
        featured=payload.featured,
        status=payload.status,
    )
    db.add(event)
    db.commit()
    db.refresh(event)
    return to_event_out(event)


@router.put("/events/{event_id}", response_model=EventOut)
def admin_update_event(
    event_id: uuid.UUID, payload: EventSaveIn, db: Session = Depends(get_db)
) -> EventOut:
    event = db.get(Event, event_id)
    if not event:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")
    event.title = payload.title.strip()
    event.category = payload.category
    event.category_label = payload.categoryLabel or payload.category.capitalize()
    event.image_url = payload.imageUrl
    event.city = payload.city.strip()
    event.venue_names = payload.venueNames
    event.rating = payload.rating
    event.language = payload.language.strip()
    event.duration_minutes = payload.durationMinutes
    event.description = payload.description
    event.starts_on = payload.startsOn
    event.price_from = payload.priceFrom
    event.format = payload.format.strip()
    event.artists = payload.artists
    event.featured = payload.featured
    event.status = payload.status
    db.commit()
    db.refresh(event)
    return to_event_out(event)


@router.get("/shows", response_model=list[ShowOut])
def admin_list_shows(db: Session = Depends(get_db)) -> list[ShowOut]:
    rows = db.scalars(select(Show).order_by(Show.created_at.desc())).all()
    for s in rows:
        expire_stale_holds(db, show_id=s.id)
    db.commit()
    return [to_show_out(s) for s in rows]


@router.post("/shows", response_model=ShowOut, status_code=status.HTTP_201_CREATED)
def admin_create_show(payload: ShowSaveIn, db: Session = Depends(get_db)) -> ShowOut:
    event = db.get(Event, uuid.UUID(payload.eventId))
    venue = db.get(Venue, uuid.UUID(payload.venueId))
    if not event or not venue:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event or venue not found"
        )

    existing_shows = db.scalars(
        select(Show).where(Show.venue_id == venue.id, Show.date == payload.date)
    ).all()
    for existing in existing_shows:
        if not (payload.endTime <= existing.start_time or payload.startTime >= existing.end_time):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Overlapping showtime at this venue on the selected date.",
            )

    show = Show(
        event_id=event.id,
        venue_id=venue.id,
        date=payload.date,
        start_time=payload.startTime,
        end_time=payload.endTime,
        format=payload.format,
        inventory_model=payload.inventoryModel,
        status=payload.status,
    )
    db.add(show)
    db.flush()

    if payload.inventoryModel == "assigned":
        for seat_in in payload.seatMap:
            db.add(
                ShowSeat(
                    show_id=show.id,
                    seat_code=seat_in.id,
                    row=seat_in.row,
                    number=seat_in.number,
                    section=seat_in.section,
                    price=seat_in.price,
                    status="AVAILABLE",
                )
            )
    else:
        for tt_in in payload.ticketTypes:
            db.add(
                TicketType(
                    show_id=show.id,
                    name=tt_in.name,
                    description=tt_in.description,
                    price=tt_in.price,
                    total_quantity=tt_in.totalQuantity,
                    sold_quantity=tt_in.soldQuantity,
                    held_quantity=0,
                    per_customer_limit=tt_in.perCustomerLimit,
                )
            )

    if venue.name not in (event.venue_names or []):
        event.venue_names = [*(event.venue_names or []), venue.name]

    db.commit()
    db.refresh(show)
    return to_show_out(show)


@router.put("/shows/{show_id}", response_model=ShowOut)
def admin_update_show(
    show_id: uuid.UUID, payload: ShowSaveIn, db: Session = Depends(get_db)
) -> ShowOut:
    show = db.get(Show, show_id)
    if not show:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Show not found")
    show.date = payload.date
    show.start_time = payload.startTime
    show.end_time = payload.endTime
    show.format = payload.format
    show.status = payload.status
    db.commit()
    db.refresh(show)
    return to_show_out(show)


@router.get("/bookings", response_model=list[BookingOut])
def admin_list_bookings(
    search: str | None = None,
    city: str | None = None,
    status: str | None = None,
    status_filter: str | None = None,
    db: Session = Depends(get_db),
) -> list[BookingOut]:
    rows = db.scalars(select(Booking).order_by(Booking.created_at.desc())).all()
    if city and city.strip().lower() != "all":
        normalized_city = city.strip().lower()
        rows = [b for b in rows if b.city.strip().lower() == normalized_city]
    effective_status = status_filter or status
    if effective_status and effective_status.strip().lower() != "all":
        normalized_status = effective_status.strip().lower()
        rows = [b for b in rows if b.status.lower() == normalized_status]
    if search:
        q = search.strip().lower()
        rows = [
            b
            for b in rows
            if q in b.reference.lower()
            or q in b.event_title.lower()
            or q in b.venue_name.lower()
            or q in b.city.lower()
            or q in str(b.user_id).lower()
        ]
    return [to_booking_out(b) for b in rows]
