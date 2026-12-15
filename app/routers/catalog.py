import uuid
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from app.database import get_db
from app.models.event import Event
from app.models.show import Show
from app.models.venue import Venue
from app.schemas import EventOut, SeatOut, ShowOut, TicketTypeOut, VenueOut
from app.services.inventory import expire_stale_holds
from app.services.serializers import (
    to_event_out,
    to_seat_out,
    to_show_out,
    to_ticket_type_out,
    to_venue_out,
)

router = APIRouter(tags=["catalog"])


@router.get("/events", response_model=list[EventOut])
def list_events(
    search: str | None = None,
    city: str | None = None,
    category: str | None = None,
    status: str | None = None,
    status_filter: str | None = None,
    db: Session = Depends(get_db),
) -> list[EventOut]:
    stmt = select(Event)
    if city and city.strip().lower() != "all":
        stmt = stmt.where(func.lower(Event.city) == city.strip().lower())
    if category and category.strip().lower() != "all":
        stmt = stmt.where(func.lower(Event.category) == category.strip().lower())
    effective_status = status_filter or status
    if effective_status and effective_status.strip().lower() != "all":
        stmt = stmt.where(Event.status == effective_status.strip().lower())
    else:
        stmt = stmt.where(Event.status == "published")
    rows = db.scalars(stmt).all()
    if search:
        q = search.strip().lower()
        tokens = [tok for tok in q.split() if tok]
        filtered = []
        for e in rows:
            haystack = " ".join(
                [
                    e.title.lower(),
                    e.description.lower(),
                    e.city.lower(),
                    e.category_label.lower(),
                    e.format.lower(),
                    " ".join(v.lower() for v in (e.venue_names or [])),
                    " ".join(a.lower() for a in (e.artists or [])),
                ]
            )
            if q in haystack or (tokens and all(tok in haystack for tok in tokens)):
                filtered.append(e)
        rows = filtered
    return [to_event_out(e) for e in rows]


@router.get("/events/{event_id}", response_model=EventOut)
def get_event(event_id: uuid.UUID, db: Session = Depends(get_db)) -> EventOut:
    event = db.get(Event, event_id)
    if not event:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")
    return to_event_out(event)


@router.get("/events/{event_id}/shows", response_model=list[ShowOut])
def get_event_shows(event_id: uuid.UUID, db: Session = Depends(get_db)) -> list[ShowOut]:
    shows = db.scalars(
        select(Show).where(Show.event_id == event_id, Show.status == "published")
    ).all()
    for s in shows:
        expire_stale_holds(db, show_id=s.id)
    db.commit()
    return [to_show_out(s) for s in shows]


@router.get("/venues", response_model=list[VenueOut])
def list_venues(
    search: str | None = None,
    city: str | None = None,
    db: Session = Depends(get_db),
) -> list[VenueOut]:
    stmt = select(Venue).where(Venue.active.is_(True))
    if city and city.strip().lower() != "all":
        stmt = stmt.where(func.lower(Venue.city) == city.strip().lower())
    rows = db.scalars(stmt).all()
    if search:
        q = search.strip().lower()
        rows = [v for v in rows if q in v.name.lower() or q in v.city.lower()]
    return [to_venue_out(v) for v in rows]


@router.get("/venues/{venue_id}", response_model=VenueOut)
def get_venue(venue_id: uuid.UUID, db: Session = Depends(get_db)) -> VenueOut:
    venue = db.get(Venue, venue_id)
    if not venue:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Venue not found")
    return to_venue_out(venue)


@router.get("/shows/{show_id}", response_model=ShowOut)
def get_show(show_id: uuid.UUID, db: Session = Depends(get_db)) -> ShowOut:
    expire_stale_holds(db, show_id=show_id)
    db.commit()
    show = db.get(Show, show_id)
    if not show:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Show not found")
    return to_show_out(show)


@router.get("/shows/{show_id}/seats", response_model=list[SeatOut])
def get_show_seats(show_id: uuid.UUID, db: Session = Depends(get_db)) -> list[SeatOut]:
    expire_stale_holds(db, show_id=show_id)
    db.commit()
    show = db.get(Show, show_id)
    if not show:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Show not found")
    sorted_seats = sorted(show.show_seats, key=lambda s: (s.row, s.number))
    return [to_seat_out(s) for s in sorted_seats]


@router.get("/shows/{show_id}/ticket-types", response_model=list[TicketTypeOut])
def get_show_ticket_types(show_id: uuid.UUID, db: Session = Depends(get_db)) -> list[TicketTypeOut]:
    expire_stale_holds(db, show_id=show_id)
    db.commit()
    show = db.get(Show, show_id)
    if not show:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Show not found")
    return [to_ticket_type_out(t) for t in show.ticket_types]
