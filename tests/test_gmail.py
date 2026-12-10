"""Offline tests for sending with Gmail. Nothing is really sent. Run: python -m unittest"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import requests

import applications
import database
import gmail
from collectors.common import Job
from config import load_applicant, load_profile
from drafts import store

APPLICANT = load_applicant(Path(__file__).parent.parent / "applicant.example.yaml")
TO = "jobs@firm.de"


class Sending(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        connect, path = database.connect, self.folder / "jobs.db"
        self.post = Mock(return_value=Mock(status_code=200))
        for target, name, value in [(applications, "SENT_FOLDER", self.folder / "sent"),
                                    (gmail, "load_applicant", lambda: APPLICANT),
                                    (gmail, "_access", lambda: "secret"),
                                    (database, "connect", lambda: connect(path)),
                                    (requests, "post", self.post)]:
            replaced = patch.object(target, name, value)
            replaced.start()
            self.addCleanup(replaced.stop)
        self.db = connect(path)
        self.addCleanup(self.db.close)
        for number in (1, 2):
            files = [self.folder / f"CV{number}.pdf", self.folder / f"Letter{number}.pdf"]
            for file in files:
                file.write_bytes(b"pdf")
            with self.db:
                database.save_job(self.db, Job("x", str(number), f"Python {number}", "Firm", "https://firm.de", "Berlin"))
                self.db.execute("INSERT INTO routes VALUES (?, 'email', 'https://firm.de', ?, '', '2027-01-01')", (number, TO))
            store.request(self.db, number)
            store.update(self.db, number, state="ready", cv_path=str(files[0]), letter_path=str(files[1]))

    def send(self, job_id=1, to=TO):
        gmail.send_application(job_id, to, "Application", "Hello")

    def state(self):
        status = self.db.execute("SELECT status FROM jobs WHERE id = 1").fetchone()[0]
        return status, list(applications.all_applications(self.db))

    def test_sent_once(self):
        self.send()
        self.assertEqual(self.state(), ("applied", [1]))
        mail = self.post.call_args.kwargs["data"].decode()
        self.assertIn(f"To: {TO}", mail)
        self.assertIn("CV1.pdf", mail)
        self.assertIn("Letter1.pdf", mail)
        self.assertRaisesRegex(gmail.GmailError, "already applied", self.send)
        self.assertEqual(self.post.call_count, 1)

    def test_refused_email_is_not_logged(self):
        for text, message in (("", "Nothing was sent"), ("reason: accessNotConfigured", "turned off")):
            self.post.return_value = Mock(status_code=403, text=text)
            self.assertRaisesRegex(gmail.GmailError, message, self.send)
        self.assertEqual(self.state(), ("new", []))

    def test_broken_connection_is_never_sent_again(self):
        for problem in (requests.ReadTimeout(), requests.ConnectionError()):
            applications.remove(self.db, 1)
            self.post.side_effect = problem
            self.assertRaises(gmail.Uncertain, self.send)
            self.assertEqual(self.state(), ("applied", [1]))
            self.assertRaises(gmail.GmailError, self.send)

    def test_checks_before_sending(self):
        with patch.object(applications, "sent_today", return_value=load_profile()["applications"]["daily_limit"]):
            self.assertRaisesRegex(gmail.GmailError, "daily limit", self.send)
        self.assertRaisesRegex(gmail.GmailError, "address", self.send, to="other@firm.de")
        store.update(self.db, 1, state="failed")
        self.assertRaisesRegex(gmail.GmailError, "no finished CV", self.send)
        Path(self.folder, "CV2.pdf").unlink()
        self.assertRaisesRegex(gmail.GmailError, "missing", self.send, job_id=2)
        self.post.assert_not_called()
        self.assertEqual(self.state(), ("new", []))

    def test_the_test_goes_to_the_user(self):
        gmail.send_test("Application", "Hello", [self.folder / "CV1.pdf"])
        mail = self.post.call_args.kwargs["data"].decode()
        self.assertIn(f"To: {APPLICANT['email']}", mail)
        self.assertNotIn(TO, mail)
        self.assertEqual(self.state(), ("new", []))

    def test_no_hidden_recipients(self):
        message = gmail.build(APPLICANT, TO, "Job\nBcc: evil@x.de", "Hello", [])
        self.assertIsNone(message["Bcc"])
        for address in ("a@b.de, c@d.de", "a@b.de\nBcc: c@d.de", "", "firm.de"):
            self.assertRaises(gmail.GmailError, gmail.build, APPLICANT, address, "Job", "Hello", [])

    def test_login_file(self):
        client = {name: "x" for name in ("client_id", "client_secret", "auth_uri")}
        client["token_uri"] = "https://oauth2.googleapis.com/token"
        with patch.object(gmail, "FOLDER", self.folder), patch.object(gmail, "CLIENT", self.folder / "client.json"):
            for wrong in (b"hello", b"[]", json.dumps({"web": client}).encode(),
                          json.dumps({"installed": {**client, "token_uri": "https://evil.com"}}).encode()):
                self.assertRaises(gmail.GmailError, gmail.save_client, wrong)
            gmail.save_client(json.dumps({"installed": client}).encode())
            self.assertTrue((self.folder / "client.json").is_file())


if __name__ == "__main__":
    unittest.main()
