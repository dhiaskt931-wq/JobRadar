"""Offline tests for the dashboard. Run: python -m unittest"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

import database
from app.filters import escape, filter_jobs, readable
from collectors.common import Job

DASHBOARD = str(Path(__file__).parent.parent / "app" / "dashboard.py")


def job(**changes):
    base = dict(title="Python job", company="Firm", description="", stars=3, sports=0, sources="arbeitnow",
                work_mode="on-site", location="Berlin", job_type="Werkstudent", only_mandatory=False,
                paid="paid", working_time="part-time", status="new")
    return {**base, **changes}


class Filters(unittest.TestCase):
    def count(self, jobs, **filters):
        return len(filter_jobs(jobs, **filters))

    def test_empty_filters_show_everything(self):
        self.assertEqual(self.count([job(), job(stars=1)], places=[], pay=[]), 2)

    def test_each_filter(self):
        jobs = [job(), job(stars=5, sports=1, sources="watchlist + bundesagentur", location="Köln",
                           job_type="Praktikum", paid="unknown", working_time="part-time/full-time",
                           status="applied", title="Data job")]
        for filters in [dict(min_stars=4), dict(sports_only=True), dict(search="data"),
                        dict(sources=["bundesagentur"]), dict(places=["Outside Berlin"]),
                        dict(job_types=["Praktikum"]), dict(pay=["not stated"]),
                        dict(working_times=["full-time"]), dict(statuses=["applied"])]:
            self.assertEqual(filter_jobs(jobs, **filters), [jobs[1]], filters)

    def test_text_is_shown_safely(self):
        self.assertEqual(escape("![x](http://a) $5"), r"\!\[x\]\(http\://a\) \$5")
        self.assertIn("- Python", readable("## **Skills**\n* Python"))
        self.assertNotIn("**", readable("**bold**"))


class Page(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "test.db"
        connect = database.connect
        patcher = patch.object(database, "connect", lambda: connect(path))
        patcher.start()
        self.addCleanup(patcher.stop)

    def add(self, number, **changes):
        db = database.connect()
        with db:
            database.save_job(db, Job("arbeitnow", str(number), f"Werkstudent Python Nr {number}", "Firm",
                                      "https://example.com", "Berlin", job_type="Werkstudent",
                                      field="software development", description="Python and SQL", **changes))
        db.close()

    def status(self, job_id=1):
        db = database.connect()
        status = db.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()[0]
        db.close()
        return status

    def open(self):
        page = AppTest.from_file(DASHBOARD, default_timeout=30).run()
        self.assertFalse(page.exception)
        return page

    def test_empty_database(self):
        self.assertIn("No jobs yet", self.open().info[0].value)

    def test_status_is_saved_and_survives_a_restart(self):
        self.add(1)
        page = self.open()
        page.selectbox(key="status_1").select("applied").run()
        self.assertFalse(page.exception)
        self.assertEqual(self.status(), "applied")
        self.assertEqual(self.open().selectbox(key="status_1").value, "applied")

    def test_collecting_again_keeps_the_status(self):
        self.add(1)
        self.open().selectbox(key="status_1").select("interested").run()
        self.add(1)
        self.assertEqual(self.status(), "interested")

    def test_status_filter_and_show_more(self):
        for number in range(30):
            self.add(number)
        page = self.open()
        self.assertEqual(len(page.main.selectbox), 25)
        page.button[0].click().run()
        self.assertEqual(len(page.main.selectbox), 30)
        page.multiselect(key="statuses").select("applied").run()
        self.assertEqual(page.subheader[0].value, "0 jobs")


if __name__ == "__main__":
    unittest.main()
