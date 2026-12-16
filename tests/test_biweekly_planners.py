"""Test the Telegram poll itself with a temporary database and no live sends."""

import os
import unittest
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, create_autospec, patch

from sqlalchemy import create_engine
from telegram import Bot

os.environ.setdefault("BOT_TOKEN", "123:test")

from database.database import Base, SessionLocal
from modules import biweekly
from services import biweekly_service as service


class BiweeklyPlannerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        self.addCleanup(SessionLocal.configure, bind=SessionLocal.kw["bind"])
        SessionLocal.configure(bind=engine)
        Base.metadata.create_all(engine)
        self.bot = create_autospec(Bot, instance=True)
        self.context = SimpleNamespace(bot=self.bot, args=[])
        self.message = SimpleNamespace(reply_text=AsyncMock(), message_thread_id=33)
        self.update = SimpleNamespace(
            effective_message=self.message, effective_chat=SimpleNamespace(id=44, type="private"),
            effective_user=SimpleNamespace(id=123),
        )

    async def test_unscheduled_planner_is_omitted(self):
        service.create_biweekly_event("13-01-2028")
        await biweekly.post_biweekly_poll(self.bot, 44, "13-01-2028")
        self.assertIsNone(self.bot.send_poll.await_args.kwargs.get("description"))

    @patch("modules.biweekly.leader_is_approved", return_value=True)
    async def test_manual_poll_and_list(self, _leader):
        self.load_roster()
        self.context.args = ["13-01-2027"]
        await biweekly.send_biweekly_command(self.update, self.context)
        poll = self.bot.send_poll.await_args.kwargs
        self.assertEqual(poll["description"], f"👤 Planner: {self.expected[0]}")
        self.assertEqual((poll["chat_id"], poll["message_thread_id"]), (44, 33))
        self.assertFalse(service.get_biweekly_event_by_date("13-01-2027").poll_sent)
        with patch("services.biweekly_service.date") as clock:
            clock.today.return_value = date(2027, 1, 1)
            await biweekly.list_biweekly_command(self.update, self.context)
        text = self.message.reply_text.await_args.args[0]
        self.assertLess(len(text), 4096)
        self.assertEqual(text.count("👤 Planner:"), 24)
        self.assertIn(f"👤 Planner: {self.expected[-1]}", text)

    @patch("modules.biweekly.BIWEEKLY_CHAT_ID", -100)
    @patch("modules.biweekly.BIWEEKLY_TOPIC_ID", 11)
    @patch("modules.biweekly.datetime")
    async def test_all_scheduled_descriptions_and_no_duplicate_polls(self, clock):
        self.load_roster()
        self.assertEqual(len(set(service.BIWEEKLY_2027_DATES)), 24)
        for day, name in zip(service.BIWEEKLY_2027_DATES, self.expected, strict=True):
            with self.subTest(day=day):
                clock.now.return_value.date.return_value = day - timedelta(days=10)
                self.assertEqual(await biweekly.send_scheduled_biweekly_polls(self.context), 1)
                poll = self.bot.send_poll.await_args.kwargs
                self.assertEqual(poll["description"], f"👤 Planner: {name}")
                self.assertEqual((poll["chat_id"], poll["message_thread_id"]), (-100, 11))
                self.assertTrue(poll["allows_multiple_answers"])
                self.assertTrue(poll["allows_revoting"])
                self.assertFalse(poll["is_anonymous"])
                self.assertEqual(poll["options"], biweekly.BIWEEKLY_POLL_OPTIONS)
                self.assertEqual(await biweekly.send_scheduled_biweekly_polls(self.context), 0)
        self.assertEqual(self.bot.send_poll.await_count, 24)

    def load_roster(self):
        self.expected = [f"Test Planner {i}" for i in range(24)]
        self.lines = [
            f"{day:%d-%m} {name}"
            for day, name in zip(service.BIWEEKLY_2027_DATES, self.expected)
        ]
        service.save_2027_biweekly_planners(self.lines[::-1])

    def test_reimport_preserves_changes_and_rejects_partial_rosters(self):
        self.load_roster()
        service.deactivate_biweekly_event("13-01-2027")
        sent = service.get_biweekly_event_by_date("27-01-2027")
        service.mark_biweekly_poll_sent(sent.id)
        service.create_biweekly_event("17-02-2027")
        self.lines[0] = "13-01 New Planner"
        service.save_2027_biweekly_planners(self.lines)
        self.assertFalse(service.get_biweekly_event_by_date("13-01-2027").is_active)
        self.assertTrue(service.get_biweekly_event_by_date("27-01-2027").poll_sent)
        self.assertTrue(service.get_biweekly_event_by_date("17-02-2027").is_active)
        before = service.get_biweekly_planners()
        self.assertEqual(before[date(2027, 1, 13)], "New Planner")
        self.assertEqual(len(before), 24)
        for bad in [self.lines[1:], self.lines * 2, ["14-01 Bad"] + self.lines[1:]]:
            with self.assertRaises(ValueError):
                service.save_2027_biweekly_planners(bad)
        self.assertEqual(service.get_biweekly_planners(), before)

    @patch("modules.biweekly.leader_is_approved", return_value=False)
    async def test_import_access(self, leader):
        self.message.text = "/biweeklyplanners2027\n" + "\n".join(
            f"{day:%d-%m} Guest" for day in service.BIWEEKLY_2027_DATES
        )
        await biweekly.biweekly_planners_2027_command(self.update, self.context)
        self.assertEqual(service.get_biweekly_planners(), {})
        leader.return_value = True
        self.update.effective_chat.type = "supergroup"
        await biweekly.biweekly_planners_2027_command(self.update, self.context)
        self.assertEqual(service.get_biweekly_planners(), {})
        self.update.effective_chat.type = "private"
        await biweekly.biweekly_planners_2027_command(self.update, self.context)
        self.assertEqual(len(service.get_biweekly_planners()), 24)
        self.assertIn("Saved all 24 planners", self.message.reply_text.await_args.args[0])
