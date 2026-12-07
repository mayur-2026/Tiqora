from datetime import date, timedelta
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.database import SessionLocal
from app.models.event import Event
from app.models.show import Show, ShowSeat, TicketType
from app.models.venue import Venue


def _build_seat_grid(rows: list[tuple[str, str, int]], cols: int) -> list[dict]:
    seats: list[dict] = []
    for row_label, section, price in rows:
        for num in range(1, cols + 1):
            seats.append(
                {
                    "seat_code": f"{row_label}{num}",
                    "row": row_label,
                    "number": num,
                    "section": section,
                    "price": price,
                }
            )
    return seats


CITY_CATALOG_SPECS = [
    {
        "city": "New York",
        "timezone": "America/New_York",
        "venues": [
            ("AMC Lincoln Square 13", "1998 Broadway, New York, NY 10023", "Cinema", 32),
            ("Shubert Theatre", "225 W 44th St, New York, NY 10036", "Theatre", 24),
            ("Brooklyn Mirage", "140 Stewart Ave, Brooklyn, NY 11237", "Open-air venue", 500),
        ],
        "events": [
            (
                "After the Rain",
                "movies",
                "Movies",
                "/images/after-the-rain.png",
                8.9,
                138,
                "An intimate storm-night drama following two strangers whose paths cross across late-night Manhattan.",
                18,
                "IMAX with Laser",
                ["Claire Bennett", "Marcus Reed"],
                True,
                0,
                "assigned",
                "19:00",
                "21:30",
                [("A", "Classic", 18), ("B", "Classic", 18), ("C", "Gold", 24), ("D", "Recliner", 32)],
            ),
            (
                "The Last Bus Home",
                "shows",
                "Theatre & Shows",
                "/images/last-bus-theatre.png",
                9.2,
                110,
                "Acclaimed two-act Broadway stage comedy about five commuters stranded at a coastal terminal.",
                45,
                "Broadway Live Stage",
                ["Hannah Brooks", "Julian Hayes"],
                True,
                1,
                "assigned",
                "19:30",
                "21:30",
                [("A", "Balcony", 45), ("B", "Mezzanine", 65), ("C", "Orchestra", 95)],
            ),
            (
                "Brooklyn Night Market & Lights",
                "events",
                "Events & Festivals",
                "/images/city-colors.png",
                8.7,
                240,
                "Artisan food pop-ups, light installations, and live DJ sets along the waterfront.",
                29,
                "Outdoor Festival",
                ["NYC Creators Collective"],
                False,
                2,
                "general",
                "17:00",
                "21:00",
                [("General Entry", "Full evening festival access", 29, 300, 6), ("VIP Tasting Pass", "Express entry + 3 tasting tokens", 59, 80, 4)],
            ),
            (
                "Echoes & Strings Live",
                "concerts",
                "Concerts",
                "/images/raag-echoes.png",
                9.4,
                150,
                "A sunset-to-midnight live concert blending orchestral strings with analog electronics in Brooklyn.",
                59,
                "Open-Air Concert",
                ["The Hudson Ensemble", "Nora Hayes"],
                True,
                2,
                "general",
                "21:30",
                "23:45",
                [("General Admission", "Main floor standing entry", 59, 250, 6), ("Pit Access", "Front-of-stage standing zone", 89, 120, 4), ("VIP Balcony", "Elevated deck with bar access", 149, 50, 4)],
            ),
        ],
    },
    {
        "city": "Los Angeles",
        "timezone": "America/Los_Angeles",
        "venues": [
            ("TCL Chinese Theatre", "6925 Hollywood Blvd, Los Angeles, CA 90028", "Cinema", 32),
            ("Ahmanson Theatre", "135 N Grand Ave, Los Angeles, CA 90012", "Theatre", 24),
            ("Greek Theatre", "2700 N Vermont Ave, Los Angeles, CA 90027", "Amphitheater", 400),
        ],
        "events": [
            (
                "After the Rain (LA Premiere)",
                "movies",
                "Movies",
                "/images/after-the-rain.png",
                8.9,
                138,
                "Special Hollywood premiere screening in luxury recliner seating with director Q&A.",
                22,
                "IMAX 2D",
                ["Claire Bennett", "Marcus Reed"],
                True,
                0,
                "assigned",
                "20:00",
                "22:30",
                [("A", "Classic", 22), ("B", "Gold", 28), ("C", "Recliner", 36)],
            ),
            (
                "Sunset Boulevard Plays",
                "shows",
                "Theatre & Shows",
                "/images/last-bus-theatre.png",
                9.0,
                120,
                "Contemporary Los Angeles stage anthology celebrating classic Hollywood stories.",
                49,
                "Mainstage Live",
                ["Elena Vance", "Devon Cole"],
                False,
                1,
                "assigned",
                "19:30",
                "21:30",
                [("A", "Balcony", 49), ("B", "Mezzanine", 69), ("C", "Orchestra", 99)],
            ),
            (
                "Pacific Coast Food & Art Fair",
                "events",
                "Events & Festivals",
                "/images/city-colors.png",
                8.8,
                300,
                "Outdoor culinary showcase, street murals, and indie acoustic sets under Griffith Park skies.",
                39,
                "Outdoor Festival",
                ["SoCal Makers Guild"],
                True,
                2,
                "general",
                "13:00",
                "18:00",
                [("Day Pass", "All-stage and market access", 39, 300, 6), ("VIP Lounge Pass", "Shaded deck + chef tasting", 85, 80, 4)],
            ),
            (
                "Pacific Nights Concert",
                "concerts",
                "Concerts",
                "/images/tiqora-live-hero.png",
                9.3,
                150,
                "Open-air indie and synth-pop showcase beneath the stars at the Greek Theatre.",
                65,
                "Open-Air Concert",
                ["Glass Harbor", "Maya Lin"],
                True,
                2,
                "general",
                "19:30",
                "22:30",
                [("Lawn / Terrace", "Reserved terrace admission", 65, 220, 6), ("Pit Standing", "Front-of-stage standing", 99, 100, 4), ("VIP Box", "Premium box seats", 165, 40, 4)],
            ),
        ],
    },
    {
        "city": "Chicago",
        "timezone": "America/Chicago",
        "venues": [
            ("Music Box Theatre", "3733 N Southport Ave, Chicago, IL 60613", "Cinema", 32),
            ("Chicago Theatre", "175 N State St, Chicago, IL 60601", "Theatre", 24),
            ("The Vic Theatre", "3145 N Sheffield Ave, Chicago, IL 60657", "Live music venue", 320),
        ],
        "events": [
            (
                "Harbor of Glass",
                "movies",
                "Movies",
                "/images/after-the-rain.png",
                8.7,
                132,
                "Critically acclaimed mystery thriller filmed across winter Chicago lakefront.",
                17,
                "35mm · Dolby",
                ["Owen Mercer", "Lydia Grant"],
                False,
                0,
                "assigned",
                "18:30",
                "20:55",
                [("A", "Classic", 17), ("B", "Classic", 17), ("C", "Balcony", 25)],
            ),
            (
                "Second City Spotlight",
                "shows",
                "Theatre & Shows",
                "/images/last-bus-theatre.png",
                9.1,
                105,
                "Sharp comedy revue and live ensemble theatre from Chicago's brightest performers.",
                38,
                "Live Stage",
                ["Chicago Ensemble"],
                True,
                1,
                "assigned",
                "20:00",
                "21:45",
                [("A", "Balcony", 38), ("B", "Mezzanine", 55), ("C", "Orchestra", 79)],
            ),
            (
                "Riverwalk Design & Taste Fest",
                "events",
                "Events & Festivals",
                "/images/city-colors.png",
                8.6,
                260,
                "Lakefront weekend market celebrating Midwest craft food, printmakers, and live sets.",
                32,
                "City Gathering",
                ["Lakefront Collective"],
                False,
                2,
                "general",
                "12:00",
                "17:00",
                [("General Pass", "Full-day festival admission", 32, 240, 6), ("VIP Tasting", "Priority entry + tastings", 68, 60, 4)],
            ),
            (
                "Midnight Rooftop Jazz",
                "concerts",
                "Concerts",
                "/images/rooftop-jazz.png",
                9.2,
                120,
                "Late-evening Chicago quartet set featuring brass, upright bass, and vinyl.",
                35,
                "Intimate Acoustic",
                ["Lakefront Jazz Quartet"],
                True,
                2,
                "general",
                "20:00",
                "22:15",
                [("Standard Seat", "Unreserved indoor seating", 35, 160, 6), ("VIP Table Seat", "Front-row table seating", 65, 40, 4)],
            ),
        ],
    },
    {
        "city": "Austin",
        "timezone": "America/Chicago",
        "venues": [
            ("Alamo Drafthouse South Lamar", "1120 S Lamar Blvd, Austin, TX 78704", "Cinema", 32),
            ("Paramount Theatre Austin", "713 Congress Ave, Austin, TX 78701", "Theatre", 24),
            ("Moody Amphitheater", "1401 Trinity St, Austin, TX 78701", "Festival grounds", 450),
        ],
        "events": [
            (
                "Desert Horizon",
                "movies",
                "Movies",
                "/images/after-the-rain.png",
                8.8,
                128,
                "Texas indie road drama screening with live score accompaniment and filmmaker talk.",
                16,
                "4K Laser",
                ["Cole Sterling", "Nadia Cruz"],
                False,
                0,
                "assigned",
                "19:15",
                "21:30",
                [("A", "Classic", 16), ("B", "Gold", 22), ("C", "Recliner", 28)],
            ),
            (
                "Congress Ave Storytelling Live",
                "shows",
                "Theatre & Shows",
                "/images/last-bus-theatre.png",
                8.9,
                100,
                "An evening of live stage monologues and folk comedy at historic Paramount Theatre.",
                36,
                "Live Stage",
                ["Austin Storytellers"],
                False,
                1,
                "assigned",
                "19:30",
                "21:15",
                [("A", "Balcony", 36), ("B", "Mezzanine", 52), ("C", "Orchestra", 72)],
            ),
            (
                "Austin Sound & Color Fest",
                "events",
                "Events & Festivals",
                "/images/city-colors.png",
                8.8,
                300,
                "A full-day indie music, culinary pop-up, and art installation festival at Waterloo Park.",
                49,
                "Outdoor Festival",
                ["Texas Indie Collective"],
                True,
                2,
                "general",
                "15:00",
                "20:00",
                [("Day Pass", "Full-day access to all stages and exhibits", 49, 300, 6), ("VIP Pass", "Fast-track entry + shaded lounge", 115, 80, 4)],
            ),
            (
                "Red River Acoustic Sessions",
                "concerts",
                "Concerts",
                "/images/raag-echoes.png",
                9.1,
                140,
                "Live Americana and indie-folk concert under the Austin skyline.",
                52,
                "Live Concert",
                ["Cedar & Strings", "Leo Garza"],
                True,
                2,
                "general",
                "20:30",
                "23:00",
                [("Lawn GA", "General lawn standing", 52, 240, 6), ("Pit Pass", "Front-stage standing", 85, 90, 4)],
            ),
        ],
    },
    {
        "city": "Miami",
        "timezone": "America/New_York",
        "venues": [
            ("Silverspot Cinema Downtown", "300 SE 3rd St, Miami, FL 33131", "Cinema", 32),
            ("Adrienne Arsht Center", "1300 Biscayne Blvd, Miami, FL 33132", "Theatre", 24),
            ("FPL Solar Amphitheater", "301 Biscayne Blvd, Miami, FL 33132", "Amphitheater", 420),
        ],
        "events": [
            (
                "Biscayne Midnight",
                "movies",
                "Movies",
                "/images/after-the-rain.png",
                8.6,
                124,
                "Sun-drenched neo-noir set in coastal Miami, screened in luxury Dolby Atmos.",
                19,
                "Dolby Cinema",
                ["Sofia Reyes", "Miles Carter"],
                False,
                0,
                "assigned",
                "19:30",
                "21:45",
                [("A", "Classic", 19), ("B", "Gold", 26), ("C", "Recliner", 34)],
            ),
            (
                "Havana Nights Stage Revue",
                "shows",
                "Theatre & Shows",
                "/images/last-bus-theatre.png",
                9.1,
                115,
                "Vibrant theatrical production blending live brass choreography and drama.",
                48,
                "Live Stage",
                ["Biscayne Players"],
                True,
                1,
                "assigned",
                "20:00",
                "22:00",
                [("A", "Balcony", 48), ("B", "Mezzanine", 68), ("C", "Orchestra", 92)],
            ),
            (
                "Wynwood Color & Sound Weekend",
                "events",
                "Events & Festivals",
                "/images/city-colors.png",
                8.9,
                320,
                "Street art showcase, coastal food trucks, and sunset vinyl stages along Biscayne Bay.",
                42,
                "Outdoor Festival",
                ["Miami Arts Collective"],
                True,
                2,
                "general",
                "14:00",
                "19:00",
                [("Weekend Day Pass", "All stages and art pavilions", 42, 280, 6), ("VIP Bay Deck", "Elevated bayfront lounge", 95, 70, 4)],
            ),
            (
                "Oceanfront Rhythm Live",
                "concerts",
                "Concerts",
                "/images/tiqora-live-hero.png",
                9.3,
                150,
                "High-energy Latin fusion and electronic concert right on Miami's bayfront.",
                64,
                "Open-Air Concert",
                ["Solis Band", "DJ Sol"],
                True,
                2,
                "general",
                "20:00",
                "22:45",
                [("General Floor", "Open-air standing access", 64, 240, 6), ("VIP Cabana", "Reserved deck seating", 139, 50, 4)],
            ),
        ],
    },
    {
        "city": "San Francisco",
        "timezone": "America/Los_Angeles",
        "venues": [
            ("Castro Theatre", "429 Castro St, San Francisco, CA 94114", "Cinema", 32),
            ("Curran Theatre", "445 Geary St, San Francisco, CA 94102", "Theatre", 24),
            ("The Warfield", "982 Market St, San Francisco, CA 94102", "Live music venue", 350),
        ],
        "events": [
            (
                "Fog Line Crossing",
                "movies",
                "Movies",
                "/images/after-the-rain.png",
                9.0,
                134,
                "Award-winning Bay Area drama presented in 4K restoration with cast introduction.",
                20,
                "4K Restoration",
                ["Clara Kim", "Noah Sterling"],
                True,
                0,
                "assigned",
                "19:00",
                "21:20",
                [("A", "Classic", 20), ("B", "Gold", 27), ("C", "Balcony VIP", 35)],
            ),
            (
                "The Golden Gate Play",
                "shows",
                "Theatre & Shows",
                "/images/last-bus-theatre.png",
                9.0,
                110,
                "Critically acclaimed contemporary play exploring ambition and friendship in SF.",
                52,
                "Broadway Touring",
                ["Bay Stage Company"],
                False,
                1,
                "assigned",
                "19:30",
                "21:30",
                [("A", "Balcony", 52), ("B", "Loge", 74), ("C", "Orchestra", 98)],
            ),
            (
                "Bayview Maker & Harvest Fair",
                "events",
                "Events & Festivals",
                "/images/city-colors.png",
                8.7,
                260,
                "Artisan roasters, indie design booths, and live acoustic performances in downtown SF.",
                34,
                "Cultural Festival",
                ["SF Indie Guild"],
                False,
                2,
                "general",
                "13:00",
                "17:30",
                [("General Entry", "Full afternoon festival access", 34, 220, 6), ("VIP Pass", "Lounge + beverage voucher", 72, 60, 4)],
            ),
            (
                "Market Street Jazz & Soul",
                "concerts",
                "Concerts",
                "/images/rooftop-jazz.png",
                9.2,
                135,
                "Velvet horns, soulful vocals, and late-night grooves on Historic Market Street.",
                48,
                "Live Concert",
                ["Golden Gate Brass"],
                True,
                2,
                "general",
                "20:00",
                "22:30",
                [("Main Floor GA", "Standing dance floor", 48, 200, 6), ("Balcony Loge", "Seated upper balcony", 79, 80, 4)],
            ),
        ],
    },
    {
        "city": "Seattle",
        "timezone": "America/Los_Angeles",
        "venues": [
            ("SIFF Cinema Egyptian", "805 E Pine St, Seattle, WA 98122", "Cinema", 32),
            ("5th Avenue Theatre", "1308 5th Ave, Seattle, WA 98101", "Theatre", 24),
            ("Showbox SoDo", "1700 1st Ave S, Seattle, WA 98134", "Live music venue", 350),
        ],
        "events": [
            (
                "Puget Sound Stories",
                "movies",
                "Movies",
                "/images/after-the-rain.png",
                8.8,
                126,
                "Northwest cinema showcase following ferry commuters across misty Puget Sound.",
                17,
                "2D Digital",
                ["Liam Brooks", "Sora Takahashi"],
                False,
                0,
                "assigned",
                "19:00",
                "21:15",
                [("A", "Classic", 17), ("B", "Gold", 23), ("C", "Recliner", 29)],
            ),
            (
                "Rain City Encore",
                "shows",
                "Theatre & Shows",
                "/images/last-bus-theatre.png",
                9.1,
                115,
                "Original musical theatre premiere celebrating Pacific Northwest stories.",
                44,
                "Musical Stage",
                ["Emerald City Cast"],
                True,
                1,
                "assigned",
                "19:30",
                "21:30",
                [("A", "Balcony", 44), ("B", "Mezzanine", 64), ("C", "Orchestra", 88)],
            ),
            (
                "Emerald City Sound & Craft Expo",
                "events",
                "Events & Festivals",
                "/images/city-colors.png",
                8.6,
                250,
                "Coffee roasters, Pacific Northwest artists, and live indie showcases in SoDo.",
                30,
                "City Festival",
                ["Cascadia Creative"],
                False,
                2,
                "general",
                "13:00",
                "17:30",
                [("Festival Pass", "All-day showcase entry", 30, 240, 6), ("VIP Pass", "Backstage lounge + tasting", 65, 60, 4)],
            ),
            (
                "Cascadia Indie Live",
                "concerts",
                "Concerts",
                "/images/raag-echoes.png",
                9.3,
                145,
                "Headline indie rock and ambient strings night at Showbox SoDo.",
                46,
                "Live Concert",
                ["Pine & Echo", "The Cascades"],
                True,
                2,
                "general",
                "20:00",
                "22:30",
                [("General Admission", "Main hall standing", 46, 220, 6), ("VIP Mezzanine", "Elevated viewing area", 84, 70, 4)],
            ),
        ],
    },
]


def seed_catalog(db: Session) -> dict[str, int]:
    today = date.today()
    dates = [(today + timedelta(days=2 + i)).isoformat() for i in range(6)]

    existing_venues = {
        (v.name, v.city): v for v in db.scalars(select(Venue)).all()
    }
    existing_events = {
        (e.title, e.city): e for e in db.scalars(select(Event)).all()
    }

    venues_added = 0
    events_added = 0
    shows_added = 0

    for city_spec in CITY_CATALOG_SPECS:
        city_name = city_spec["city"]
        tz = city_spec["timezone"]
        city_venues: list[Venue] = []

        for v_name, v_addr, v_kind, v_cap in city_spec["venues"]:
            venue_obj = existing_venues.get((v_name, city_name))
            if not venue_obj:
                venue_obj = Venue(
                    name=v_name,
                    city=city_name,
                    address=v_addr,
                    kind=v_kind,
                    timezone=tz,
                    capacity=v_cap,
                    active=True,
                )
                db.add(venue_obj)
                db.flush()
                existing_venues[(v_name, city_name)] = venue_obj
                venues_added += 1
            city_venues.append(venue_obj)

        for idx, ev_spec in enumerate(city_spec["events"]):
            (
                ev_title,
                ev_cat,
                ev_cat_label,
                ev_img,
                ev_rating,
                ev_dur,
                ev_desc,
                ev_price_from,
                ev_format,
                ev_artists,
                ev_featured,
                venue_idx,
                inv_model,
                start_t,
                end_t,
                inventory_spec,
            ) = ev_spec

            venue_obj = city_venues[venue_idx]
            event_date = dates[idx % len(dates)]

            event_obj = existing_events.get((ev_title, city_name))
            if not event_obj:
                event_obj = Event(
                    title=ev_title,
                    category=ev_cat,
                    category_label=ev_cat_label,
                    image_url=ev_img,
                    city=city_name,
                    venue_names=[venue_obj.name],
                    rating=ev_rating,
                    language="English",
                    duration_minutes=ev_dur,
                    description=ev_desc,
                    starts_on=event_date,
                    price_from=ev_price_from,
                    format=ev_format,
                    artists=ev_artists,
                    featured=ev_featured,
                    status="published",
                )
                db.add(event_obj)
                db.flush()
                existing_events[(ev_title, city_name)] = event_obj
                events_added += 1

            # Create show if event does not already have one
            has_show = db.scalar(select(Show.id).where(Show.event_id == event_obj.id).limit(1))
            if not has_show:
                show = Show(
                    event_id=event_obj.id,
                    venue_id=venue_obj.id,
                    date=event_date,
                    start_time=start_t,
                    end_time=end_t,
                    format=ev_format,
                    inventory_model=inv_model,
                    status="published",
                )
                db.add(show)
                db.flush()

                if inv_model == "assigned":
                    for seat in _build_seat_grid(inventory_spec, 8):
                        db.add(
                            ShowSeat(
                                show_id=show.id,
                                seat_code=seat["seat_code"],
                                row=seat["row"],
                                number=seat["number"],
                                section=seat["section"],
                                price=seat["price"],
                                status="AVAILABLE",
                            )
                        )
                else:
                    for tier_name, tier_desc, tier_price, total_qty, limit in inventory_spec:
                        db.add(
                            TicketType(
                                show_id=show.id,
                                name=tier_name,
                                description=tier_desc,
                                price=tier_price,
                                total_quantity=total_qty,
                                sold_quantity=0,
                                held_quantity=0,
                                per_customer_limit=limit,
                            )
                        )
                shows_added += 1

    db.commit()
    return {
        "venues": venues_added,
        "events": events_added,
        "shows": shows_added,
    }


if __name__ == "__main__":
    with SessionLocal() as session:
        result = seed_catalog(session)
        print(f"Seed complete: {result}")
