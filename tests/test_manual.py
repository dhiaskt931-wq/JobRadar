"""Offline tests for jobs added by hand. Run: python -m unittest"""
import unittest

import database
from collectors import manual
from collectors.common import Job
from config import load_profile, load_watchlist
from ranking.ranker import rank_jobs

PROFILE = load_profile()
PROFILE["watchlist"] = load_watchlist()

LINKEDIN = """Example Labs
Share
Werkstudent Softwareentwicklung Python (m/w/d)
Berlin, Germany · 2 days ago · 45 applicants
Hybrid
Part-time
Apply
Save
About the job
You build tools with Python, SQL and Git.
15-20 hours per week. Good English skills."""

STEPSTONE = """Werkstudent (m/w/d) Data Analytics
Muster Energie GmbH
Hamburg
Teilzeit
Deine Aufgaben
Du arbeitest mit SQL und Power BI in unserem Team."""


def read(text, url="https://www.linkedin.com/jobs/view/1"):
    return manual.read_ad(url, text, PROFILE)


class Links(unittest.TestCase):
    def test_tracking_is_removed(self):
        clean = "https://www.linkedin.com/jobs/view/4012345678/"
        for url in ["https://de.linkedin.com/jobs/view/werkstudent-python-at-firm-4012345678?refId=a&trk=b",
                    "https://www.linkedin.com/jobs/search/?currentJobId=4012345678&geoId=1",
                    " https://www.linkedin.com/jobs/view/4012345678 "]:
            self.assertEqual(manual.clean_url(url), clean)
        self.assertEqual(manual.clean_url("https://firm.com/jobs?gh_jid=7&utm_source=x#top"),
                         "https://firm.com/jobs?gh_jid=7")

    def test_invalid_links(self):
        for url in ["", "linkedin.com/jobs/1", "javascript:alert(1)", "https://localhost"]:
            self.assertRaises(ValueError, manual.clean_url, url)

    def test_source_name(self):
        self.assertEqual(manual.source_name("https://www.linkedin.com/jobs/view/1/"), "manual (LinkedIn)")
        self.assertEqual(manual.source_name("https://www.stepstone.de/x"), "manual (StepStone)")
        self.assertEqual(manual.source_name("https://www.firm.de/x"), "manual (firm.de)")


class Reading(unittest.TestCase):
    def test_linkedin(self):
        self.assertEqual(read(LINKEDIN), {
            "title": "Werkstudent Softwareentwicklung Python (m/w/d)", "company": "Example Labs",
            "location": "Berlin, Germany", "work_mode": "hybrid", "job_type": "Werkstudent",
            "field": "software development", "working_time": "part-time"})

    def test_stepstone(self):
        ad = read(STEPSTONE, "https://www.stepstone.de/stellenangebote--x--1-inline.html")
        self.assertEqual((ad["title"], ad["company"], ad["location"], ad["field"], ad["working_time"]),
                         ("Werkstudent (m/w/d) Data Analytics", "Muster Energie GmbH", "Hamburg",
                          "data/AI", "part-time"))

    def test_company_without_legal_form(self):
        self.assertEqual(read("Praktikum Python\nTaktile\nBerlin\nYou build things.")["company"], "Taktile")
        self.assertEqual(read("Praktikum Python\nDeine Aufgaben\nDu baust Dinge.")["company"], "")

    def test_only_the_description(self):
        ad = read("Wir suchen dich als Werkstudent für unser Team.\nDu schreibst Texte für unsere Kunden.")
        self.assertEqual((ad["title"], ad["company"], ad["field"]), ("", "", "other"))


class Saving(unittest.TestCase):
    def setUp(self):
        self.db = database.connect(":memory:")
        self.addCleanup(self.db.close)

    def add(self, text=LINKEDIN, url="https://www.linkedin.com/jobs/view/1", **changes):
        job = manual.build_job(url, text, {**read(text, url), **changes}, PROFILE)
        return database.add_manual_job(self.db, job)

    def ranked(self):
        return rank_jobs(database.all_jobs(self.db), PROFILE)

    def test_is_ranked_like_any_other_job(self):
        self.assertEqual(self.add()[1], "new")
        shown, _ = self.ranked()
        self.assertEqual((shown[0]["stars"], shown[0]["sources"], shown[0]["location"]),
                         (4, "manual (LinkedIn)", "Berlin"))

    def test_same_link_again_corrects_the_job(self):
        job_id, _ = self.add()
        self.assertEqual(self.add(company="Other Firm"), (job_id, "updated"))
        self.assertEqual([job["company"] for job in self.ranked()[0]], ["Other Firm"])

    def test_duplicate_of_a_collected_job(self):
        database.save_job(self.db, Job("arbeitnow", "x", "Werkstudent Softwareentwicklung Python", "Example Labs",
                                       "https://arbeitnow.com/x", "Berlin", description="short"))
        job_id, result = self.add()
        self.assertEqual(result, "duplicate")
        self.assertEqual(len(self.ranked()[0]), 1)
        self.assertEqual(self.add(), (job_id, "known"))

    def test_link_of_a_collected_job(self):
        database.save_job(self.db, Job("arbeitnow", "x", "Title", "Firm", "https://arbeitnow.com/x", "Berlin"))
        self.assertEqual(self.add(url="https://arbeitnow.com/x?utm_source=a"), (1, "known"))

    def test_never_hidden_but_warns(self):
        self.add(text="Data Science Internship\nFirm GmbH\nMunich\nA 6-month full-time internship with Python and SQL.",
                 location="Munich")
        shown, hidden = self.ranked()
        self.assertEqual(hidden, [])
        self.assertIn("full-time only", shown[0]["reason"])
        self.assertIn("not in Berlin", shown[0]["reason"])

    def test_sports_company(self):
        self.add(company="Hertha BSC GmbH & Co. KGaA")
        job = self.ranked()[0][0]
        self.assertEqual((job["stars"], job["company"]), (5, "Hertha BSC"))


if __name__ == "__main__":
    unittest.main()
