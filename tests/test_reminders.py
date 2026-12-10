"""Offline tests for the follow-up reminders. Run: python -m unittest"""
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import applications
import database
import inbox
import reminders
from collectors.common import Job
from config import load_applicant

APPLICANT = load_applicant(Path(__file__).parent.parent / "applicant.example.yaml")


class Reminders(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = patch.object(applications, "SENT_FOLDER", Path(folder.name))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.db = database.connect(":memory:")
        self.addCleanup(self.db.close)
        with self.db:
            database.save_job(self.db, Job("x", "1", "Werkstudent Python", "Firm", "https://firm.de", "Berlin"))
        job = dict(self.db.execute("SELECT * FROM jobs").fetchone())
        applications.record(self.db, job, None, now=datetime(2027, 1, 1, 23, 0))

    def reply(self, sender="HR <hr@firm.de>", received="2027-01-10T10:00:00", kind="confirmation"):
        name, _, address = sender.rstrip(">").partition(" <")
        inbox._store(self.db, {"message_id": received, "thread_id": "t", "sender": name, "address": address, "subject": "",
                               "text": "", "received_at": received}, 1, kind, True)

    def due(self, day, month=1):
        return [entry["days"] for entry in reminders.due(self.db, 14, date(2027, month, day))]

    def test_after_14_days(self):
        self.assertEqual((self.due(14), self.due(15)), ([], [14]))

    def test_news_starts_the_days_again(self):
        self.reply()
        self.assertEqual((self.due(23), self.due(24)), ([], [14]))
        reminders.followed_up(self.db, 1, datetime(2027, 1, 25))
        self.assertEqual((self.due(26), self.due(8, month=2)), ([], [14]))

    def test_only_waiting_applications(self):
        self.reply(kind="interview")
        self.assertEqual(self.due(28, month=2), [])

    def test_announced_once(self):
        moment = datetime(2027, 1, 20)
        self.assertEqual(len(reminders.announce(self.db, 14, moment)), 1)
        self.assertEqual(reminders.announce(self.db, 14, moment), [])
        reminders.followed_up(self.db, 1, datetime(2027, 1, 21))
        self.assertEqual(len(reminders.announce(self.db, 14, datetime(2027, 2, 10))), 1)

    def test_stop_waiting(self):
        reminders.close(self.db, 1)
        self.assertEqual(self.due(28, month=2), [])
        self.assertEqual(self.db.execute("SELECT status FROM jobs").fetchone()[0], "rejected")

    def test_address(self):
        self.assertEqual(reminders.address(self.db, 1), "")
        self.reply("Portal <no-reply@portal.de>")
        self.assertEqual(reminders.address(self.db, 1), "")
        with self.db:
            self.db.execute("INSERT INTO routes VALUES (1, 'other portal', 'https://x.de', '', 'info@firm.de', '2027-01-01')")
        self.assertEqual(reminders.address(self.db, 1), "info@firm.de")
        self.reply("Kim <kim@firm.de>", "2027-01-11T10:00:00")
        self.assertEqual(reminders.address(self.db, 1), "kim@firm.de")

    def test_text_and_link(self):
        entry = {"title": "Python & Data", "applied_at": "2027-01-01T10:00:00", "language": "de"}
        subject, text = reminders.text(entry, APPLICANT)
        self.assertIn("am 01.01.2027", text)
        self.assertIn("1 January 2027", reminders.text({**entry, "language": "en"}, APPLICANT)[1])
        link = urlsplit(reminders.gmail_link("sam@example.com", "hr@firm.de", subject, text))
        self.assertEqual(link.hostname, "mail.google.com")
        self.assertEqual(parse_qs(link.query)["su"], [subject])
        self.assertEqual(parse_qs(link.query)["body"], [text])


if __name__ == "__main__":
    unittest.main()
