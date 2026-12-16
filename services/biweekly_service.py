from datetime import date, datetime, timedelta

from sqlalchemy import select

from database.database import SessionLocal
from models.biweekly_event import BiweeklyEvent, BiweeklyPlanner


BIWEEKLY_2027_DATES = [
    date(2027, 1, 13),
    date(2027, 1, 27),
    date(2027, 2, 10),
    date(2027, 2, 24),
    date(2027, 3, 10),
    date(2027, 3, 31),
    date(2027, 4, 14),
    date(2027, 4, 28),
    date(2027, 5, 12),
    date(2027, 5, 26),
    date(2027, 6, 9),
    date(2027, 6, 30),
    date(2027, 7, 14),
    date(2027, 7, 28),
    date(2027, 8, 11),
    date(2027, 8, 25),
    date(2027, 9, 8),
    date(2027, 9, 29),
    date(2027, 10, 13),
    date(2027, 10, 27),
    date(2027, 11, 10),
    date(2027, 11, 24),
    date(2027, 12, 8),
    date(2027, 12, 29),
]


def parse_event_date(
    event_date_text: str,
) -> date:
    """Convert DD-MM-YYYY text into a Python date."""

    cleaned_date = event_date_text.strip()

    try:
        return datetime.strptime(
            cleaned_date,
            "%d-%m-%Y",
        ).date()

    except ValueError as error:
        raise ValueError(
            "Please enter the date in DD-MM-YYYY format."
        ) from error


def get_biweekly_planners() -> dict[date, str]:
    with SessionLocal() as session:
        rows = session.execute(select(BiweeklyPlanner.event_date, BiweeklyPlanner.name))
        return dict(rows.all())


def save_2027_biweekly_planners(lines: list[str]) -> None:
    """Validate the full roster before applying it, preserving cancellations and sent polls."""
    names = {}
    for line in lines:
        parts = line.strip().split(maxsplit=1)
        if len(parts) != 2 or len(parts[1]) > 80:
            raise ValueError("Use DD-MM followed by the planner's name on each line.")
        try:
            day = datetime.strptime(f"{parts[0]}-2027", "%d-%m-%Y").date()
        except ValueError as error:
            raise ValueError("Use DD-MM followed by the planner's name on each line.") from error
        if day not in BIWEEKLY_2027_DATES:
            raise ValueError(f"{parts[0]} is outside the 2027 bi-weekly schedule.")
        if day in names:
            raise ValueError(f"Duplicate date: {parts[0]}.")
        names[day] = parts[1]
    if len(names) != len(BIWEEKLY_2027_DATES):
        raise ValueError("Send all 24 dates and names together in one message.")

    with SessionLocal.begin() as session:
        existing_dates = set(session.scalars(
            select(BiweeklyEvent.event_date).where(BiweeklyEvent.event_date.in_(names.keys()))
        ))
        for day, name in names.items():
            if day not in existing_dates:
                session.add(BiweeklyEvent(event_date=day, poll_date=day - timedelta(days=10)))
            session.merge(BiweeklyPlanner(event_date=day, name=name))


def create_biweekly_event(
    event_date_text: str,
) -> BiweeklyEvent:
    """Create a bi-weekly event and calculate its poll date."""

    event_date = parse_event_date(
        event_date_text
    )

    poll_date = event_date - timedelta(
        days=10
    )

    with SessionLocal() as session:
        existing_event = session.scalar(
            select(BiweeklyEvent).where(
                BiweeklyEvent.event_date == event_date
            )
        )

        if existing_event is not None:

            if existing_event.is_active:
                raise ValueError(
                    "A bi-weekly event already exists on "
                    f"{event_date.strftime('%d-%m-%Y')}."
                )

            existing_event.poll_date = poll_date
            existing_event.is_active = True

            session.commit()
            session.refresh(
                existing_event
            )

            return existing_event

        event = BiweeklyEvent(
            event_date=event_date,
            poll_date=poll_date,
            poll_sent=False,
            is_active=True,
        )

        session.add(event)
        session.commit()
        session.refresh(event)

        return event


def sync_2027_biweekly_schedule() -> tuple[int, int, int]:
    """
    Sync Dobby to the confirmed 2027 UNITE Biweekly schedule.

    The official 2027 dates are the 2nd and last Wednesday
    of each month, using the exact confirmed date list above.

    Returns:
        created_count,
        reactivated_or_updated_count,
        deactivated_count
    """

    target_dates = set(
        BIWEEKLY_2027_DATES
    )

    created_count = 0
    updated_count = 0
    deactivated_count = 0

    with SessionLocal() as session:

        existing_2027 = session.scalars(
            select(BiweeklyEvent).where(
                BiweeklyEvent.event_date >= date(2027, 1, 1),
                BiweeklyEvent.event_date <= date(2027, 12, 31),
            )
        ).all()

        events_by_date = {
            event.event_date: event
            for event in existing_2027
        }

        # Add or reactivate every confirmed 2027 date.
        for event_date in BIWEEKLY_2027_DATES:

            poll_date = event_date - timedelta(
                days=10
            )

            existing = events_by_date.get(
                event_date
            )

            if existing is None:

                session.add(
                    BiweeklyEvent(
                        event_date=event_date,
                        poll_date=poll_date,
                        poll_sent=False,
                        is_active=True,
                    )
                )

                created_count += 1

            else:

                changed = False

                if existing.poll_date != poll_date:
                    existing.poll_date = poll_date
                    changed = True

                if not existing.is_active:
                    existing.is_active = True
                    changed = True

                if changed:
                    updated_count += 1

        # Deactivate any other 2027 biweekly dates.
        for event in existing_2027:

            if (
                event.event_date not in target_dates
                and event.is_active
            ):
                event.is_active = False
                deactivated_count += 1

        session.commit()

    return (
        created_count,
        updated_count,
        deactivated_count,
    )


def format_2027_biweekly_schedule() -> str:
    """Return the confirmed 2027 biweekly schedule."""

    planners = get_biweekly_planners()
    lines = [
        "🏠 UNITE BI-WEEKLY — 2027",
        "",
        "Official schedule:",
        "",
    ]

    current_month = None

    for event_date in BIWEEKLY_2027_DATES:

        if event_date.month != current_month:

            current_month = event_date.month

            lines.extend(
                [
                    "",
                    event_date.strftime("%B").upper(),
                ]
            )

        planner = planners.get(event_date)
        lines.append(
            f"• {event_date.strftime('%d %b %Y')} "
            f"({event_date.strftime('%A')})"
            + (f" — {planner}" if planner else "")
        )

    lines.extend(
        [
            "",
            f"Total gatherings: {len(BIWEEKLY_2027_DATES)}",
            "Polls are scheduled 10 days before each gathering.",
        ]
    )

    return "\n".join(
        lines
    )


def get_upcoming_biweekly_events() -> list[BiweeklyEvent]:
    """Return active bi-weekly events from today onwards."""

    current_date = date.today()

    with SessionLocal() as session:
        events = session.scalars(
            select(BiweeklyEvent)
            .where(
                BiweeklyEvent.is_active.is_(True),
                BiweeklyEvent.event_date >= current_date,
            )
            .order_by(
                BiweeklyEvent.event_date
            )
        ).all()

        return list(events)


def get_biweekly_event_by_date(
    event_date_text: str,
) -> BiweeklyEvent | None:
    """Find a bi-weekly event using DD-MM-YYYY."""

    event_date = parse_event_date(
        event_date_text
    )

    with SessionLocal() as session:
        event = session.scalar(
            select(BiweeklyEvent).where(
                BiweeklyEvent.event_date == event_date
            )
        )

        return event


def deactivate_biweekly_event(
    event_date_text: str,
) -> BiweeklyEvent:
    """Deactivate one bi-weekly event by date."""

    event_date = parse_event_date(
        event_date_text
    )

    with SessionLocal() as session:

        event = session.scalar(
            select(BiweeklyEvent).where(
                BiweeklyEvent.event_date == event_date
            )
        )

        if event is None:
            raise ValueError(
                "No bi-weekly event exists on "
                f"{event_date.strftime('%d-%m-%Y')}."
            )

        if not event.is_active:
            raise ValueError(
                "That bi-weekly event is already inactive."
            )

        event.is_active = False

        session.commit()
        session.refresh(
            event
        )

        return event


def get_pending_biweekly_events(
    current_date: date,
) -> list[BiweeklyEvent]:
    """
    Return events whose automatic poll should be sent.

    An event is pending when:
    - it is active
    - its poll has not already been sent
    - its poll date has arrived
    - its meetup date has not passed
    """

    with SessionLocal() as session:
        events = session.scalars(
            select(BiweeklyEvent)
            .where(
                BiweeklyEvent.is_active.is_(True),
                BiweeklyEvent.poll_sent.is_(False),
                BiweeklyEvent.poll_date <= current_date,
                BiweeklyEvent.event_date >= current_date,
            )
            .order_by(
                BiweeklyEvent.event_date
            )
        ).all()

        return list(events)


def mark_biweekly_poll_sent(
    event_id: int,
) -> None:
    """Mark an event's automatic poll as sent."""

    with SessionLocal() as session:
        event = session.get(
            BiweeklyEvent,
            event_id,
        )

        if event is None:
            raise ValueError(
                f"Bi-weekly event ID {event_id} was not found."
            )

        event.poll_sent = True
        session.commit()
