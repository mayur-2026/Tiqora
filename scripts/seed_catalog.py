import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select
from app.database import SessionLocal
from app.models.event import Event
from app.models.show import Show, ShowSeat, TicketType
from app.models.venue import Venue


def main() -> None:
    with SessionLocal() as db:
        if db.scalar(select(Event).limit(1)):
            print("Catalog already contains events. Skipping seed.")
            return

        cinema = Venue(
            name="Northstar Cinemas · BKC",
            city="Mumbai",
            address="Jio World Drive, Bandra East",
            kind="Cinema",
            capacity=50,
            active=True,
        )
        garden = Venue(
            name="Jio World Garden",
            city="Mumbai",
            address="BKC, Bandra East",
            kind="Open-air venue",
            capacity=1200,
            active=True,
        )
        db.add_all([cinema, garden])
        db.flush()

        movie = Event(
            title="After the Rain",
            category="movies",
            category_label="Movie",
            image_url="/images/after-the-rain.png",
            city="Mumbai",
            venue_names=[cinema.name],
            rating=8.6,
            language="Hindi",
            duration_minutes=132,
            description="Two strangers cross paths through a monsoon city.",
            starts_on="2026-12-10",
            price_from=250,
            format="2D · IMAX",
            artists=["Anaya Mehta", "Kabir Rao"],
            featured=True,
            status="published",
        )
        concert = Event(
            title="Raag Echoes — Live",
            category="concerts",
            category_label="Concert",
            image_url="/images/raag-echoes.png",
            city="Mumbai",
            venue_names=[garden.name],
            rating=9.2,
            language="Hindi · Instrumental",
            duration_minutes=150,
            description="An open-air evening of contemporary Indian music.",
            starts_on="2026-12-12",
            price_from=800,
            format="Live · Open air",
            artists=["Mira Sen", "The Echo Collective"],
            featured=True,
            status="published",
        )
        db.add_all([movie, concert])
        db.flush()

        movie_show = Show(
            event_id=movie.id,
            venue_id=cinema.id,
            date="2026-12-10",
            start_time="19:00",
            end_time="21:15",
            format="IMAX · Hindi",
            inventory_model="assigned",
            status="published",
        )
        concert_show = Show(
            event_id=concert.id,
            venue_id=garden.id,
            date="2026-12-12",
            start_time="19:30",
            end_time="22:00",
            format="Live · Open air",
            inventory_model="general",
            status="published",
        )
        db.add_all([movie_show, concert_show])
        db.flush()

        for row_idx, row in enumerate(["A", "B", "C", "D", "E"]):
            price = 450 if row_idx < 2 else 250
            section = "Recliner" if row_idx < 2 else "Classic"
            for num in range(1, 11):
                db.add(
                    ShowSeat(
                        show_id=movie_show.id,
                        seat_code=f"{row}{num}",
                        row=row,
                        number=num,
                        section=section,
                        price=price,
                        status="AVAILABLE",
                    )
                )

        db.add_all(
            [
                TicketType(
                    show_id=concert_show.id,
                    name="VIP",
                    description="Front-stage access and lounge entry",
                    price=2500,
                    total_quantity=100,
                    per_customer_limit=6,
                ),
                TicketType(
                    show_id=concert_show.id,
                    name="General",
                    description="Open-air standing admission",
                    price=800,
                    total_quantity=500,
                    per_customer_limit=6,
                ),
            ]
        )

        db.commit()
        print("Seeded initial venues, events, and shows.")


if __name__ == "__main__":
    main()
