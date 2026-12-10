"""Offline tests for the application log and the kit. Nothing is sent. Run: python -m unittest"""
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

import applications
import database
from collectors.common import Job
from config import load_applicant

APPLICANT = load_applicant(Path(__file__).parent.parent / "applicant.example.yaml")
ROUTE = {"route": "Personio", "target": "https://firm.jobs.personio.de/job/1"}


def job(**changes):
    return {"id": 1, "title": "Werkstudent Python (m/w/d)", "company": "Firm GmbH", "url": "https://firm.de/1",
            "job_type": "Werkstudent", "pay": "", "description": "", **changes}


class Log(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        patcher = patch.object(applications, "SENT_FOLDER", self.folder / "sent")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.db = database.connect(":memory:")
        self.addCleanup(self.db.close)
        with self.db:
            for number in (1, 2, 3):
                database.save_job(self.db, Job("x", str(number), f"Python Backend {number}", "Firm", "https://firm.de", "Berlin"))

    def status(self, job_id=1):
        return self.db.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()[0]

    def test_files_are_kept_as_they_were_sent(self):
        cv = self.folder / "CV.pdf"
        cv.write_text("version 1")
        self.assertTrue(applications.record(self.db, job(), ROUTE, [cv, self.folder / "missing.pdf"]))
        cv.write_text("version 2")
        entry = applications.all_applications(self.db)[1]
        self.assertEqual([Path(file).read_text() for file in entry["files"]], ["version 1"])
        self.assertEqual((entry["route"], self.status()), ("Personio", "applied"))

    def test_a_job_is_logged_once(self):
        self.assertTrue(applications.record(self.db, job(), ROUTE, now=datetime(2027, 1, 1)))
        self.assertFalse(applications.record(self.db, job(), None, now=datetime(2027, 1, 2)))
        self.assertEqual(applications.all_applications(self.db)[1]["applied_at"][:10], "2027-01-01")

    def test_undo(self):
        applications.record(self.db, job(), ROUTE)
        applications.remove(self.db, 1)
        self.assertEqual((applications.all_applications(self.db), self.status()), ({}, "interested"))

    def test_daily_number(self):
        for job_id, day in ((1, 1), (2, 2), (3, 2)):
            applications.record(self.db, job(id=job_id), ROUTE, now=datetime(2027, 1, day, 23, 59))
        self.assertEqual(applications.sent_today(applications.all_applications(self.db), date(2027, 1, 2)), 2)

    def test_same_role_is_found(self):
        applications.record(self.db, job(), ROUTE)
        applications.record(self.db, job(id=2, title="Werkstudent Marketing"), ROUTE)
        log = applications.all_applications(self.db)
        same, others = applications.earlier_applications(job(id=3, title="Werkstudent:in Python", company="FIRM"), log)
        self.assertEqual(([entry["job_id"] for entry in same], [entry["job_id"] for entry in others]), ([1], [2]))
        self.assertEqual(applications.earlier_applications(job(id=3, company="Other"), log), ([], []))
        self.assertEqual(applications.earlier_applications(job(), log)[0], [])  # the job itself does not count


class Answers(unittest.TestCase):
    def test_pay(self):
        self.assertEqual(applications.pay_answer(job(), APPLICANT, True), "Verhandelbar, etwa 15 € pro Stunde")
        self.assertEqual(applications.pay_answer(job(job_type="Praktikum"), APPLICANT, False), "Negotiable")
        self.assertIn("17 €/hour", applications.pay_answer(job(pay="17 €/hour"), APPLICANT, False))

    def test_empty_answers_are_left_out(self):
        questions = dict(applications.form_answers(job(), APPLICANT, german=False))
        self.assertNotIn("Work permit", questions)
        self.assertEqual(questions["Earliest start"], "1 January 2027")

    def test_requested_documents(self):
        found = applications.requested_documents("Bitte mit Immatrikulationsbescheinigung und Notenspiegel")
        self.assertEqual(len(found), 2)
        self.assertEqual(applications.requested_documents("CV and cover letter"), [])

    def test_email(self):
        subject, text = applications.email_text(job(), APPLICANT, german=True)
        self.assertEqual(subject, "Bewerbung: Werkstudent Python (m/w/d)")
        self.assertIn("Sam Example", text)

    def test_missing_file(self):
        self.assertRaisesRegex(ValueError, "missing", load_applicant, "nothing.yaml")


if __name__ == "__main__":
    unittest.main()
