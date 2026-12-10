"""Offline tests for the inbox watcher with invented emails. Run: python -m unittest"""
import tempfile
import unittest
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path
from unittest.mock import patch

import applications
import database
import gmail
import inbox
from collectors.common import Job
from drafts import claude_runner

SAMPLES = {
    "confirmation": ("Deine Bewerbung", "Vielen Dank für deine Bewerbung!"),
    "rejection": ("Ihre Bewerbung", "Leider müssen wir Ihnen absagen."),
    "interview": ("Deine Bewerbung", "Wir würden dich gerne zu einem Gespräch einladen."),
}


def fake_sort(mails):
    """Stands in for Claude, so the tests stay offline."""
    return [next((kind for kind, (_, text) in SAMPLES.items() if text in mail["text"]), "other") for mail in mails]


def raw(subject, text, sender="HR <jobs@firm-tech.de>", date="Sat, 02 Jan 2027 10:00:00 +0100", html=False, bulk=False):
    message = EmailMessage()
    message["From"], message["To"], message["Subject"], message["Date"] = sender, "sam@example.com", subject, date
    if bulk:
        message["List-Unsubscribe"] = "<https://x.de>"
    message.set_content(text, subtype="html" if html else "plain")
    return message.as_bytes()


class Sorting(unittest.TestCase):
    def test_only_valid_answers_count(self):
        mails = [{"subject": "A", "text": "x"}, {"subject": "B", "text": "y"}, {"subject": "C", "text": "z"}]
        answer = {"replies": [{"number": 1, "kind": "rejection"}, {"number": 0, "kind": "hired"}, {"number": 9, "kind": "other"}]}
        with patch.object(claude_runner, "run", return_value=(answer, {})) as run:
            self.assertEqual(inbox.sort_emails(mails), [None, "rejection", None])
        self.assertEqual(len(run.call_args.args), 4)  # no tools
        with patch.object(claude_runner, "run", side_effect=claude_runner.ClaudeUnavailable("limit")):
            self.assertEqual(inbox.sort_emails(mails), [None, None, None])
        with patch.object(claude_runner, "run") as run:
            self.assertEqual(inbox.sort_emails([]), [])
        run.assert_not_called()

    def test_quoted_email_does_not_count(self):
        text = "Hallo,\n\nvielen Dank für Ihre Bewerbung.\n\nAm 1. Januar 2027 schrieb Sam Example:\n> Leider nicht möglich"
        self.assertNotIn("Leider", inbox.own_text(text))

    def test_html_email(self):
        mail = inbox.read_email(raw("Über uns", "<p>Vielen Dank für <b>deine</b> Bewerbung</p><script>x</script>", html=True))
        self.assertEqual((mail["text"], mail["address"]), ("Vielen Dank für deine Bewerbung", "jobs@firm-tech.de"))

    def test_company_names(self):
        for company, name in (("Sample Consult Gmbh", "sample consult"), ("ABC Gruppe", "abc"), ("1. FC Köln", "1 fc köln"),
                              ("Verlag Max Mustermann Bücher + Medien", "max mustermann")):
            self.assertEqual(inbox.company_name(company), name)


class Checking(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        connect, path = database.connect, Path(folder.name) / "jobs.db"
        self.emails, self.queries = {}, []
        test = self

        class Mailbox:
            def search(self, query):
                test.queries.append(query)
                return [{"id": name, "threadId": "t" + name} for name in test.emails]

            def read(self, name):
                return test.emails[name]

        for target, name, value in [(applications, "SENT_FOLDER", Path(folder.name) / "sent"), (gmail, "Mailbox", Mailbox),
                                    (inbox, "sort_emails", fake_sort),
                                    (gmail, "connected", lambda: "sam@example.com"), (database, "connect", lambda: connect(path))]:
            replaced = patch.object(target, name, value)
            replaced.start()
            self.addCleanup(replaced.stop)
        self.db = connect(path)
        self.addCleanup(self.db.close)

    def apply(self, title="Werkstudent Python", company="Firm Tech GmbH", email="", day=1):
        with self.db:
            database.save_job(self.db, Job("x", title + company, title, company, "https://x.de", "Berlin"))
        job = dict(self.db.execute("SELECT * FROM jobs ORDER BY id DESC").fetchone())
        route = {"route": "email", "target": "https://x.de"}
        applications.record(self.db, job, route, now=datetime(2027, 1, day, 12))
        with self.db:
            self.db.execute("INSERT INTO routes VALUES (?, 'email', 'https://x.de', ?, '', '2027-01-01')", (job["id"], email))
        return job["id"]

    def status(self, job_id=1):
        return self.db.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()[0]

    def check(self, **emails):
        self.emails = emails
        return [(reply["job_id"], reply["kind"], reply["certain"]) for reply in inbox.check(datetime(2027, 1, 3))]

    def test_status_follows_and_nothing_is_counted_twice(self):
        self.apply()
        self.assertEqual(self.check(a=raw(*SAMPLES["confirmation"])), [(1, "confirmation", True)])
        self.assertEqual(self.status(), "applied")
        later = raw(*SAMPLES["interview"])
        self.assertEqual(self.check(a=raw(*SAMPLES["confirmation"]), b=later), [(1, "interview", True)])
        self.assertEqual(self.status(), "interview")
        self.assertEqual(self.check(b=later), [])
        self.check(c=raw(*SAMPLES["confirmation"]))
        self.assertEqual(self.status(), "interview")  # a late confirmation changes nothing
        self.check(d=raw(*SAMPLES["rejection"]))
        self.assertEqual(self.status(), "rejected")

    def test_only_searches_for_companies(self):
        self.assertEqual(self.check(), [])
        self.assertEqual(self.queries, [])  # without applications Gmail is not opened
        self.apply(email="hr@homepage.de")
        self.apply(company="Other Name", email="other@gmail.com")
        self.check()
        self.assertIn('{"firm tech" "other name" from:homepage.de}', self.queries[0])

    def test_unrelated_emails_are_ignored(self):
        self.apply()
        self.assertEqual(self.check(
            own=raw("[TEST] Bewerbung Firm Tech", "Bewerbung erhalten", "Sam <sam@example.com>"),
            news=raw("Firm Tech News", "Unsere neuen Produkte", "Firm Tech <news@firm-tech.de>", bulk=True),
            other=raw("Absage", SAMPLES["rejection"][1], "Shop <a@shop.de>"),
            old=raw(*SAMPLES["rejection"], date="Tue, 01 Dec 2026 10:00:00 +0100")), [])
        self.assertEqual(self.status(), "applied")

    def test_uncertain_match_changes_nothing(self):
        self.apply()
        text = SAMPLES["rejection"][1] + "\n\nFirm Tech"
        self.assertEqual(self.check(a=raw("Ihre Bewerbung", text, "Portal <no-reply@portal.de>")), [(1, "rejection", False)])
        self.assertEqual(self.status(), "applied")
        inbox.correct(self.db, "a", "rejection")
        self.assertEqual(self.status(), "rejected")
        inbox.correct(self.db, "a", "confirmation")
        self.assertEqual(self.status(), "applied")

    def test_without_claude_the_user_decides(self):
        self.apply()
        with patch.object(inbox, "sort_emails", return_value=[None]):
            self.assertEqual(self.check(a=raw(*SAMPLES["rejection"])), [(1, "other", False)])
        self.assertEqual(self.status(), "applied")

    def test_two_applications_at_one_company(self):
        self.apply("Werkstudent Python Backend")
        self.apply("Werkstudent Embedded Systems", day=2)
        self.assertEqual(self.check(a=raw("Werkstudent Python Backend", SAMPLES["rejection"][1])), [(1, "rejection", True)])
        self.assertEqual((self.status(1), self.status(2)), ("rejected", "applied"))
        self.assertEqual(self.check(b=raw(*SAMPLES["rejection"])), [(2, "rejection", False)])
        self.assertEqual(self.status(2), "applied")

    def test_notification_gets_text_only_as_data(self):
        reply = {"kind": "rejection", "company": "'; calc #"}
        with patch("subprocess.run") as run:
            inbox.notify([])
            run.assert_not_called()
            inbox.notify([reply])
        self.assertNotIn("calc", " ".join(run.call_args.args[0]))
        self.assertIn("calc", run.call_args.kwargs["env"]["JOBRADAR_TEXT"])


if __name__ == "__main__":
    unittest.main()
