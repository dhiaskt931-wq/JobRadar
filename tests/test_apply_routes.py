"""Offline tests for "how to apply". No website is opened. Run: python -m unittest"""
import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import apply_routes
import database
from collectors.common import Job
from collectors.page import PageError


class Email(unittest.TestCase):
    def test_application_address(self):
        for text in ["Anschreiben und Lebenslauf an: bewerbung@firm.de",
                     "Fragen? Ruf uns an. Ihre schriftliche Bewerbung senden Sie an: Firm, Berlin, Email: a.b@firm.de.",
                     "Please send your CV to jobs@firm.co.uk", "E-Mail-Bewerbung an: jobs.berlin@firm.de Ansprechpartner: X"]:
            self.assertTrue(apply_routes.find_email(text)[0], text)

    def test_address_for_questions_is_only_a_contact(self):
        for text in ["Wir freuen uns auf deine Bewerbung. Bei Fragen: hr@firm.de",
                     "Bei technischen Problemen oder Fragen zum Bewerbungsformular kannst du uns so erreichen: hr@firm.de",
                     "Bitte lade deine Bewerbung hoch. Bewerbungen per E-Mail können leider nicht berücksichtigt "
                     "werden. Deine Bewerbung begleitet: hr@firm.de",
                     "Wende dich an [hr@firm.de](https://mailto:hr@firm.de)"]:
            self.assertEqual(apply_routes.find_email(text), ("", "hr@firm.de"), text)

    def test_no_address(self):
        self.assertEqual(apply_routes.find_email("Follow @firm or write user@localhost"), ("", ""))


class Links(unittest.TestCase):
    def test_routes(self):
        for url, route in [("https://firm.jobs.personio.de/job/1", "Personio"), ("https://jobs.lever.co/firm/1", "Lever"),
                           ("https://job-boards.eu.greenhouse.io/firm/jobs/1", "Greenhouse"),
                           ("https://firm.com/jobs?gh_jid=12", "Greenhouse"), ("https://de.linkedin.com/jobs/1", "LinkedIn (manual)"),
                           ("https://personio.de.evil.com/job", "other portal")]:
            self.assertEqual(apply_routes.route_of(url), route, url)

    def test_apply_button(self):
        page = ('<a href="/tipps">Bewerbungstipps</a><a href="#form">Jetzt bewerben</a>'
                '<a class="x" href="/go?a=1&amp;b=2"><span>Jetzt</span> bewerben</a>')
        self.assertEqual(apply_routes.find_apply_link(page, "https://board.de/job"), "https://board.de/go?a=1&b=2")
        self.assertEqual(apply_routes.find_apply_link('<a href="javascript:x()">Apply</a>', "https://board.de"), "")

    def follow(self, *pages, url="https://board.de/job"):
        with patch("collectors.page.download", side_effect=pages) as download, patch("time.sleep"):
            return apply_routes.follow(url), download.call_count

    def test_board_leads_to_personio(self):
        board = ('<a href="https://firm.jobs.personio.de/job/1">Apply now</a>', "https://board.de/job")
        self.assertEqual(self.follow(board), (("Personio", "https://firm.jobs.personio.de/job/1", ""), 1))

    def test_apply_button_with_email(self):
        board = ('<a href="mailto:jobs@firm.de?subject=x">Jetzt bewerben</a>', "https://board.de/job")
        self.assertEqual(self.follow(board)[0], ("email", "https://board.de/job", "jobs@firm.de"))

    def test_unreadable_and_paid_links(self):
        self.assertEqual(self.follow(PageError("refused"))[0][0], "other portal")
        self.assertEqual(self.follow(url="https://jobspreader.com/x")[1], 0)
        self.assertEqual(self.follow(url="https://www.linkedin.com/jobs/view/1"),
                         (("LinkedIn (manual)", "https://www.linkedin.com/jobs/view/1", ""), 0))


class Jobs(unittest.TestCase):
    def setUp(self):
        self.db = database.connect(":memory:")
        self.addCleanup(self.db.close)

    def check(self, *jobs, follow):
        with self.db:
            for job in jobs:
                database.save_job(self.db, job)
        with patch.object(apply_routes, "follow", side_effect=follow), patch("time.sleep"), \
                redirect_stdout(io.StringIO()):
            result = apply_routes.check_new_jobs(self.db)
        return result, apply_routes.all_routes(self.db)

    def test_company_form_is_better_than_linkedin(self):
        text = "Python " * 60
        jobs = [Job("manual (LinkedIn)", "1", "Python Developer", "Firm", "https://www.linkedin.com/jobs/view/1", "Berlin",
                    description=text),
                Job("watchlist", "2", "Python Developer", "Firm", "https://firm.jobs.personio.de/job/2", "Berlin",
                    description=text)]
        result, routes = self.check(*jobs, follow=lambda url: (apply_routes.route_of(url), url, ""))
        self.assertEqual((result, routes[1]["route"]), ((1, 0), "Personio"))
        self.assertEqual(apply_routes.label(routes[1]), "Personio")

    def test_one_broken_job_does_not_stop_the_rest(self):
        jobs = [Job("watchlist", str(n), f"Python Developer {n}", "Firm", f"https://firm.de/{n}", "Berlin") for n in (1, 2)]
        result, routes = self.check(*jobs, follow=[ValueError, ("other portal", "https://firm.softgarden.io/2", "")])
        self.assertEqual((result, list(routes)), ((1, 1), [2]))
        self.assertEqual(apply_routes.label(routes[2]), "portal (softgarden)")
        self.assertEqual(apply_routes.label(None), "not checked yet")


if __name__ == "__main__":
    unittest.main()
