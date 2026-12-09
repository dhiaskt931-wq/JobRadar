"""Offline tests for filters and deduplication. Run: python -m unittest"""
import unittest
from unittest.mock import patch

import requests

import database
from collectors import arbeitnow, bundesagentur, watchlist
from collectors.common import (Job, detect_field, detect_job_type, detect_working_time,
                               find_sports_company, html_to_text)
from config import load_profile, load_watchlist

PROFILE = load_profile()
PROFILE["watchlist"] = load_watchlist()
KEYWORDS = PROFILE["field_keywords"]


def offer(**changes):
    """A Bundesagentur search result."""
    base = {"stellenangebotsTitel": "Werkstudent Python", "referenznummer": "1", "firma": "Test GmbH",
            "stellenlokationen": [{"adresse": {"ort": "Berlin"}}]}
    return {**base, **changes}


class Filters(unittest.TestCase):
    def test_job_type(self):
        for title, expected in {
            "Werkstudent:in IT (m/w/d)": "Werkstudent",
            "Pflichtpraktikum Informatik": "Pflichtpraktikum",
            "Machine Learning Intern": "Praktikum",
            "Vertriebsmitarbeiter intern": None,
            "Dualer Student Informatik": None,
            "Senior Developer": None,
        }.items():
            self.assertEqual(detect_job_type(title), expected, title)

    def test_field(self):
        for title, expected in {
            "Werkstudent Softwareentwicklung": "software development",
            "Werkstudent KI": "data/AI",
            "Werkstudent IT": "IT",
            "Make it happen Intern": None,
            "Werkstudent C++": "software development",
            "Werkstudent Marketing": None,
        }.items():
            self.assertEqual(detect_field(title, KEYWORDS), expected, title)

    def test_outside_berlin_only_if_fully_remote(self):
        munich = [{"adresse": {"ort": "München"}}]
        convert = bundesagentur._to_job
        self.assertIsNone(convert(offer(stellenlokationen=munich, homeofficemoeglich=True), PROFILE))
        job = convert(offer(stellenlokationen=munich, homeofficemoeglich=True, homeofficeprozent=100), PROFILE)
        self.assertEqual(job.work_mode, "remote")

    def test_vague_occupation_is_ignored(self):
        tax = offer(stellenangebotsTitel="Praktikant Tax", hauptberuf="IT-Berater/in")
        self.assertIsNone(bundesagentur._to_job(tax, PROFILE))

    def test_working_time(self):
        for job_type, label, text, expected in [
            ("Werkstudent", "full-time", "", "part-time"),
            ("Praktikum", "", "a 6-month full-time internship", "full-time"),
            ("Praktikum", "", "with a 40-hour work week", "full-time"),
            ("Praktikum", "", "Arbeitszeit: Vollzeit", "full-time"),
            ("Praktikum", "", "Vollzeit und Teilzeit möglich", "part-time/full-time"),
            ("Praktikum", "full-time", "15-20 Stunden pro Woche", "part-time"),
            ("Praktikum", "", "nach dem Praktikum in Vollzeit übernommen", ""),
            ("Praktikum", "", "eines Vollzeitstudiums", ""),
            ("Praktikum", "full-time", "no hours here", "full-time"),
        ]:
            job = Job("a", "1", "Title", "Firm", "url", job_type=job_type,
                      working_time=label, description=text)
            self.assertEqual(detect_working_time(job), expected, text or job_type)

    def test_pay(self):
        job = bundesagentur._to_job(offer(verguetungsangabe="STUNDENLOHN", gehaltsspanneVon=15,
                                          gehaltsspanneBis=17.5), PROFILE)
        self.assertEqual(job.pay, "15-17.5 €/hour")

    def test_html_to_text(self):
        self.assertEqual(html_to_text("<p>Hi &amp; hello</p><ul><li>One</li><li>Two</li></ul>"),
                         "Hi & hello\n\n- One\n- Two")


class Watchlist(unittest.TestCase):
    def convert(self, title, places, employment=""):
        return watchlist._to_job(watchlist.Posting("1", title, "url", places, employment), "Firm", PROFILE)

    def test_every_company_has_a_reader(self):
        for company in PROFILE["watchlist"]["companies"]:
            self.assertIn(company["feed"], watchlist.READERS)

    def test_on_site_in_europe_is_kept(self):
        job = self.convert("Working Student Data", ["Munich"])
        self.assertEqual((job.location, job.sports, job.field), ("Munich", True, "data/AI"))
        self.assertEqual(self.convert("Working Student Data", ["Köln", "Berlin"]).location, "Berlin")

    def test_outside_europe_is_dropped(self):
        for place in ["Boston, MA", "Remote - United States", "Sydney, Australia"]:
            self.assertIsNone(self.convert("Data Intern", [place]), place)
        self.assertIsNotNone(self.convert("Data Intern", ["Cork, Co. Cork"]))

    def test_job_type_from_contract(self):
        self.assertEqual(self.convert("Data Analyst", ["Köln"], "Intern / Student").job_type, "Praktikum")
        self.assertIsNone(self.convert("Data Analyst", ["Köln"], "Permanent employee"))

    def test_loose_fit(self):
        self.assertEqual(self.convert("Werkstudent Fandaten", ["Dortmund"]).field, "loose fit")
        self.assertIsNone(self.convert("Werkstudent Ticketing", ["Dortmund"]))

    def test_company_is_recognised_in_other_sources(self):
        find = lambda name: find_sports_company(name, PROFILE["watchlist"])
        self.assertEqual(find("Hertha BSC GmbH & Co. KGaA"), "Hertha BSC")
        self.assertIsNone(find("Infront Finanztechnologie GmbH"))
        self.assertIsNone(find("Siemens AG"))

    def test_sports_jobs_outside_berlin_from_bundesagentur(self):
        cologne = [{"adresse": {"ort": "Köln"}}]
        job = bundesagentur._to_job(offer(stellenlokationen=cologne, firma="1. FC Köln GmbH"), PROFILE)
        self.assertEqual((job.location, job.sports), ("Köln", True))


class Arbeitnow(unittest.TestCase):
    def test_keeps_loaded_pages_when_a_later_page_fails(self):
        class Page:
            def raise_for_status(self): pass
            def json(self):
                return {"data": [{"title": "Werkstudent Python", "slug": "x", "company_name": "A",
                                  "url": "u", "location": "Berlin", "created_at": 1796851838}]}

        with patch("collectors.arbeitnow.time.sleep"), \
             patch("builtins.print"), \
             patch("requests.Session.get", side_effect=[Page(), requests.ConnectionError()]):
            self.assertEqual(len(arbeitnow.collect(PROFILE, set())), 1)


class Deduplication(unittest.TestCase):
    def setUp(self):
        self.db = database.connect(":memory:")
        self.addCleanup(self.db.close)

    def save(self, source, source_id, title, description, company="Test GmbH"):
        return database.save_job(self.db, Job(source, source_id, title, company, "url", "Berlin",
                                              description=description))

    def test_same_id_is_known(self):
        self.assertEqual(self.save("a", "1", "Werkstudent Python Backend", "text"), "new")
        self.assertEqual(self.save("a", "1", "Werkstudent Python Backend", "text"), "known")

    def test_same_job_from_two_sources_keeps_fuller_text(self):
        self.save("a", "1", "Werkstudent:in Python Backend (m/w/d)", "short")
        self.assertEqual(self.save("b", "9", "Werkstudent Python Backend", "much longer text", "Test"),
                         "duplicate")
        jobs = database.all_jobs(self.db)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["description"], "much longer text")
        self.assertEqual(set(jobs[0]["sources"].split(" + ")), {"a", "b"})

    def test_full_time_jobs_can_be_hidden(self):
        for number, time in enumerate(["part-time", "full-time", "part-time/full-time", ""]):
            database.save_job(self.db, Job("a", str(number), f"Praktikum Python Nr {number}", "Firm",
                                           "url", working_time=time))
        shown = [job["working_time"] for job in database.all_jobs(self.db, full_time=False)]
        self.assertCountEqual(shown, ["part-time", "part-time/full-time", ""])

    def test_generic_titles_need_the_same_text(self):
        self.save("a", "1", "Werkstudent (m/w/d)", "Python")
        self.assertEqual(self.save("a", "2", "Werkstudent (m/w/d)", "Java"), "new")
        self.assertEqual(self.save("a", "3", "Werkstudent (m/w/d)", "Python"), "duplicate")


if __name__ == "__main__":
    unittest.main()
