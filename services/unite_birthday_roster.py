from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select

from database.database import SessionLocal
from models.member import Member
from models.unite_birthday import UniteBirthday


ROSTER_YEAR = 2027
EXPECTED_SIZE = 17


def singapore_today() -> date:
    return datetime.now(ZoneInfo("Asia/Singapore")).date()


def save_2027_roster(lines: list[str]) -> None:
    """Validate the whole private import before replacing this year's roster."""
    entries = {}
    for number, line in enumerate(lines, start=1):
        parts = [part.strip() for part in line.split("|")]
        if len(parts) != 3 or not all(parts):
            raise ValueError(f"Row {number} needs Name | DD-MM | Planner.")
        name, birthday, planner = parts
        key = name.casefold()
        if key in entries:
            raise ValueError(f"Duplicate member on row {number}.")
        if len(name) > 100:
            raise ValueError(f"Name too long on row {number}.")
        try:
            day, month = map(int, birthday.split("-"))
            date(ROSTER_YEAR, month, day)
        except (ValueError, OverflowError) as error:
            raise ValueError(f"Invalid 2027 birthday on row {number}. Use DD-MM.") from error
        entries[key] = (name, day, month, planner.casefold())

    # Guard against saving a truncated paste as the entire annual schedule.
    if len(entries) != EXPECTED_SIZE:
        raise ValueError(f"Send all {EXPECTED_SIZE} rows in one message. Received {len(entries)}.")
    for name, _, _, planner in entries.values():
        if planner not in entries:
            raise ValueError(f"Use the planner's full roster name for {name}.")

    with SessionLocal.begin() as session:
        members = {}
        for member in session.scalars(select(Member)):
            key = member.display_name.strip().casefold()
            if key not in entries:
                continue
            if key in members:
                raise ValueError(f"Multiple members match {member.display_name}.")
            if not member.is_active:
                raise ValueError(f"{member.display_name} is inactive. Check /listmembers first.")
            members[key] = member

        for key, (name, _, _, _) in entries.items():
            if key not in members:
                # Do not create recurring birthdays in other years.
                members[key] = Member(display_name=name, is_active=True)
                session.add(members[key])
        session.flush()
        session.execute(delete(UniteBirthday).where(UniteBirthday.year == ROSTER_YEAR))
        for key, (_, day, month, planner) in entries.items():
            session.add(UniteBirthday(
                year=ROSTER_YEAR,
                member_id=members[key].id,
                day=day,
                month=month,
                planner_id=members[planner].id,
            ))


def annual_birthdays(year: int) -> list[UniteBirthday] | None:
    """Only a year with no imported roster should fall back to recurring birthdays."""
    with SessionLocal() as session:
        rows = session.scalars(
            select(UniteBirthday)
            .where(UniteBirthday.year == year)
            .order_by(UniteBirthday.month, UniteBirthday.day, UniteBirthday.member_id)
        ).all()
        if not rows:
            return None
        return [row for row in rows if row.member.is_active]
