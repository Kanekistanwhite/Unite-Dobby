from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import aliased

from database.database import SessionLocal
from models.member import Member
from services.unite_birthday_roster import annual_birthdays


@dataclass(frozen=True)
class BirthdayPlanningMember:
    """Birthday and assigned-planner information."""

    display_name: str
    birthday_day: int
    birthday_month: int
    planner_name: str
    planner_username: str | None


@dataclass(frozen=True)
class BirthdayPlanningReminder:
    """A birthday reminder that is due on a specific date."""

    member: BirthdayPlanningMember
    birthday_date: date
    reminder_type: str


def create_birthday_date(
    year: int,
    month: int,
    day: int,
) -> date:
    """
    Create a birthday date safely.

    A 29 February birthday falls on 28 February
    during a non-leap year.
    """

    maximum_day = monthrange(
        year,
        month,
    )[1]

    safe_day = min(
        day,
        maximum_day,
    )

    return date(
        year,
        month,
        safe_day,
    )


def subtract_one_calendar_month(
    value: date,
) -> date:
    """Return the date one calendar month before a date."""

    year = value.year
    month = value.month - 1

    if month == 0:
        year -= 1
        month = 12

    maximum_day = monthrange(
        year,
        month,
    )[1]

    return date(
        year,
        month,
        min(value.day, maximum_day),
    )


def get_next_planned_birthday(
    display_name: str,
    today: date,
) -> tuple[BirthdayPlanningMember, date] | None:
    """Resolve the planner for the next occurrence, including January in December."""
    key = display_name.strip().casefold()
    for year in (today.year, today.year + 1):
        for member in get_all_birthday_planning_members(year):
            if member.display_name.casefold() != key:
                continue
            birthday = create_birthday_date(year, member.birthday_month, member.birthday_day)
            if birthday >= today:
                return member, birthday
    return None


def get_all_birthday_planning_members(
    year: int,
) -> list[BirthdayPlanningMember]:
    """Return active members with assigned planners for a birthday year."""
    roster = annual_birthdays(year)
    if roster is not None:
        return [
            BirthdayPlanningMember(
                display_name=row.member.display_name,
                birthday_day=row.day,
                birthday_month=row.month,
                planner_name=row.planner.display_name,
                planner_username=row.planner.telegram_username,
            )
            for row in roster if row.planner.is_active
        ]

    planner = aliased(Member)

    with SessionLocal() as session:
        rows = session.execute(
            select(
                Member.display_name,
                Member.birthday_day,
                Member.birthday_month,
                planner.display_name,
                planner.telegram_username,
            )
            .join(
                planner,
                Member.birthday_planner_id == planner.id,
            )
            .where(
                Member.is_active.is_(True),
                planner.is_active.is_(True),
                Member.birthday_day.is_not(None),
                Member.birthday_month.is_not(None),
            )
            .order_by(
                Member.birthday_month,
                Member.birthday_day,
                Member.display_name,
            )
        ).all()

        return [
            BirthdayPlanningMember(
                display_name=row[0],
                birthday_day=int(row[1]),
                birthday_month=int(row[2]),
                planner_name=row[3],
                planner_username=row[4],
            )
            for row in rows
        ]


def get_birthday_planning_reminders_for_date(
    reference_date: date,
) -> list[BirthdayPlanningReminder]:
    """Return one-month and two-week reminders due today."""

    reminders: list[BirthdayPlanningReminder] = []

    # December may have reminders for birthdays on either side of New Year.
    years = [reference_date.year]
    if reference_date.month == 12:
        years.append(reference_date.year + 1)
    for year in years:
        for member in get_all_birthday_planning_members(year):
            birthday = create_birthday_date(year, member.birthday_month, member.birthday_day)
            if reference_date == subtract_one_calendar_month(birthday):
                reminders.append(BirthdayPlanningReminder(member, birthday, "month"))
            if reference_date == birthday - timedelta(days=14):
                reminders.append(BirthdayPlanningReminder(member, birthday, "fortnight"))

    return reminders
