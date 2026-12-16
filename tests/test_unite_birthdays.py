"""Exercise the annual UNITE roster with a disposable database and no Telegram sends."""

import os
import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from sqlalchemy import create_engine, func, select

os.environ.setdefault("BOT_TOKEN", "123:test")

from database.database import Base, SessionLocal
from models.member import Member
from modules.members import birthdays_2027_command
from services.birthday_planning_service import (
    get_birthday_planning_reminders_for_date,
    get_next_planned_birthday,
)
from services.birthday_service import get_birthdays_for_date
from services.member_service import add_member, deactivate_member, set_birthday_planner
from services.unite_birthday_roster import annual_birthdays, save_2027_roster


class AnnualRosterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        self.addCleanup(SessionLocal.configure, bind=SessionLocal.kw["bind"])
        SessionLocal.configure(bind=engine)
        Base.metadata.create_all(engine)
        self.rows = [
            "Person One | 15-01 | New Planner",
            "New Planner | 25-03 | Person One",
            *[f"Guest {i} | {i:02}-07 | Person One" for i in range(1, 16)],
        ]
        add_member("Person One", 15, 1, is_leader=True)
        add_member("Old Planner", 21, 12)
        add_member("Unlisted", 9, 1)
        set_birthday_planner("Person One", "Old Planner")
        set_birthday_planner("Unlisted", "Old Planner")

    def test_birthday_year_drives_greetings_and_reminders(self):
        self.assertEqual(get_birthdays_for_date(9, 1, 2027), [("Unlisted", None)])
        save_2027_roster(self.rows)
        self.assertEqual(get_birthdays_for_date(9, 1, 2027), [])
        self.assertEqual(get_birthdays_for_date(15, 1, 2027), [("Person One", None)])
        self.assertEqual(get_birthdays_for_date(21, 12, 2026), [("Old Planner", None)])
        self.assertEqual(get_birthdays_for_date(9, 1, 2028), [("Unlisted", None)])
        self.assertEqual(get_birthday_planning_reminders_for_date(date(2026, 12, 9)), [])
        for day, kind in [(date(2026, 12, 15), "month"), (date(2027, 1, 1), "fortnight")]:
            reminder, = get_birthday_planning_reminders_for_date(day)
            self.assertEqual(reminder.member.planner_name, "New Planner")
            self.assertEqual(reminder.reminder_type, kind)
            self.assertEqual(reminder.birthday_date, date(2027, 1, 15))
        member, birthday = get_next_planned_birthday("person ONE", date(2026, 12, 1))
        self.assertEqual((member.planner_name, birthday), ("New Planner", date(2027, 1, 15)))

    def test_repeat_import_preserves_existing_members(self):
        save_2027_roster(self.rows)
        save_2027_roster(self.rows)
        self.assertEqual(len(annual_birthdays(2027)), 17)
        with SessionLocal() as session:
            self.assertEqual(session.scalar(select(func.count()).select_from(Member)), 19)
            person = session.scalar(select(Member).filter_by(display_name="Person One"))
            self.assertTrue(person.is_leader)
            self.assertEqual(session.get(Member, person.birthday_planner_id).display_name, "Old Planner")

    def test_invalid_input_leaves_saved_roster_untouched(self):
        save_2027_roster(self.rows)
        for replacement in ("", "Malformed", "New Planner | 15-01 | Guest 1",
                            "Other | 31-02 | Guest 1", "Other | 10-07 | Unknown"):
            with self.subTest(replacement=replacement), self.assertRaises(ValueError):
                save_2027_roster(([replacement] if replacement else []) + self.rows[1:])
            self.assertEqual(annual_birthdays(2027)[0].member.display_name, "Person One")

    def test_removed_member_stays_inactive(self):
        deactivate_member("Person One")
        with self.assertRaisesRegex(ValueError, "inactive"):
            save_2027_roster(self.rows)
        self.assertIsNone(annual_birthdays(2027))

    @patch("services.member_service.singapore_today", return_value=date(2026, 12, 15))
    def test_member_management_respects_annual_planners(self, _today):
        save_2027_roster(self.rows)
        with self.assertRaisesRegex(ValueError, "Reassign"):
            deactivate_member("New Planner")
        set_birthday_planner("Person One", "Guest 1")
        self.assertEqual(annual_birthdays(2027)[0].planner.display_name, "Guest 1")
        deactivate_member("New Planner")
        self.assertEqual(get_birthdays_for_date(25, 3, 2027), [])

    @patch("modules.members.is_approved_leader", return_value=False)
    async def test_only_approved_leader_in_private_chat_can_import(self, approved):
        message = SimpleNamespace(
            text="/setupbirthdays2027\n" + "\n".join(self.rows),
            reply_text=AsyncMock(),
        )
        update = SimpleNamespace(
            effective_message=message, effective_chat=SimpleNamespace(type="private"),
            effective_user=SimpleNamespace(id=10), callback_query=None,
        )
        await birthdays_2027_command(update, None)
        self.assertIsNone(annual_birthdays(2027))
        approved.return_value = True
        update.effective_chat.type = "group"
        await birthdays_2027_command(update, None)
        self.assertIsNone(annual_birthdays(2027))
        update.effective_chat.type = "private"
        await birthdays_2027_command(update, None)
        self.assertIn("Saved", message.reply_text.await_args.args[0])
        update.callback_query = object()
        await birthdays_2027_command(update, None)
        self.assertIn("2027 birthdays (17)", message.reply_text.await_args.args[0])
        self.assertNotIn("Saved", message.reply_text.await_args.args[0])
