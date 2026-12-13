"""Offline tests for LinkedIn jobs: the JSearch API and LinkedIn job alert emails.

All answers are invented. No request is sent and Gmail is never opened. Run: python -m unittest
"""
import io
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from datetime import date
from email.message import EmailMessage
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import apply_routes
import collect
import config
import database
import gmail
from collectors import jsearch, linkedin_alerts
from collectors.common import Job
from config import load_profile, load_watchlist
from drafts import store
from ranking.ranker import rank_jobs

PROFILE = load_profile()
PROFILE["watchlist"] = load_watchlist()
TEXT = ("You build REST APIs with Python and FastAPI, use Git and SQL, and analyse data with pandas. "
        "English-speaking team in Berlin, 15 to 20 hours per week. ") * 3


def offer(**changes):
    """A JSearch result."""
    base = {"job_id": "abc1", "job_title": "Working Student Python Backend (f/m/d)", "employer_name": "Example Robotics GmbH",
            "job_publisher": "LinkedIn", "job_apply_link": "https://de.linkedin.com/jobs/view/working-student-4011112222?trk=x",
            "job_apply_is_direct": False, "apply_options": [], "job_description": TEXT, "job_is_remote": False,
            "job_city": "Berlin", "job_state": "Berlin", "job_location": "Berlin, Germany",
            "job_employment_types": ["PARTTIME"], "job_posted_at_datetime_utc": "2026-12-12T09:00:00.000Z"}
    return {**base, **changes}


def answer(*offers, status=200, remaining=None):
    response = Mock(status_code=status, headers={"x-ratelimit-requests-remaining": remaining} if remaining else {})
    response.json.return_value = {"status": "OK", "data": list(offers)}
    response.raise_for_status.side_effect = None if status < 400 else jsearch.requests.HTTPError(str(status))
    return response


class TempDatabase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path, connect = Path(folder.name) / "jobs.db", database.connect
        replaced = patch.object(database, "connect", lambda: connect(path))
        replaced.start()
        self.addCleanup(replaced.stop)
        self.db = connect(path)
        self.addCleanup(self.db.close)


class JSearchJobs(unittest.TestCase):
    def test_linkedin_job(self):
        job = jsearch.to_job(offer(), PROFILE)
        self.assertEqual((job.source, job.source_id, job.location, job.job_type, job.working_time),
                         ("LinkedIn (API)", "abc1", "Berlin", "Werkstudent", "part-time"))
        self.assertEqual(job.url, "https://www.linkedin.com/jobs/view/4011112222/")  # without tracking
        self.assertEqual(job.posted_at, "2026-12-12")
        self.assertNotIn(jsearch.COMPANY_LINK, job.description)  # Easy Apply: only LinkedIn

    def test_untidy_titles_and_places(self):
        job = jsearch.to_job(offer(job_title="Werkstudent *in\n            IT Softwareentwicklung",
                                   job_city="Hamburg  (+ 1 weiterer Standort)      •  über Talent.com", job_state="", job_location="Hamburg",
                                   job_is_remote=True), PROFILE)
        self.assertEqual((job.title, job.location), ("Werkstudent *in IT Softwareentwicklung", "Hamburg"))
        self.assertEqual(jsearch._place("Berlin     •  über Stepstone"), "Berlin")

    def test_other_job_boards_are_kept(self):
        job = jsearch.to_job(offer(job_publisher="Indeed", job_apply_link="https://de.indeed.com/viewjob?jk=9"), PROFILE)
        self.assertEqual((job.source, job.url), ("JSearch (Indeed)", "https://de.indeed.com/viewjob?jk=9"))

    def test_company_website_is_found(self):
        options = [{"publisher": "LinkedIn", "apply_link": "https://www.linkedin.com/jobs/view/4011112222", "is_direct": False},
                   {"publisher": "Click", "apply_link": "https://jobspreader.com/x", "is_direct": True},
                   {"publisher": "Example Robotics", "apply_link": "https://example-robotics.jobs.personio.de/job/7", "is_direct": True}]
        job = jsearch.to_job(offer(apply_options=options), PROFILE)
        self.assertTrue(job.description.endswith("Apply on the company website: https://example-robotics.jobs.personio.de/job/7"))
        self.assertEqual(apply_routes.company_links(job.description), ["https://example-robotics.jobs.personio.de/job/7"])

    def test_same_rules_as_the_other_sources(self):
        for changes in ({"job_title": "Senior Python Developer"}, {"job_title": "Werkstudent Marketing"},
                        {"job_city": "München", "job_state": "Bayern", "job_location": "München, Germany"},
                        {"job_apply_link": "", "job_google_link": ""}, {"employer_name": ""}):
            self.assertIsNone(jsearch.to_job(offer(**changes), PROFILE), changes)
        remote = jsearch.to_job(offer(job_city="Hamburg", job_state="", job_location="Hamburg", job_is_remote=True), PROFILE)
        self.assertEqual((remote.location, remote.work_mode), ("Hamburg", "remote"))


class JSearchBudget(TempDatabase):
    def collect(self, *answers, key="key", today=date(2026, 12, 13), searches=("Werkstudent Python Berlin", "Working Student remote"),
                limit=180):
        profile = {**PROFILE, "jsearch": {"searches": list(searches), "monthly_limit": limit}}
        values = {"JSEARCH_API_KEY": key, "JSEARCH_PROVIDER": ""}
        with patch.object(jsearch, "env_value", values.get), patch.object(jsearch.requests, "get", side_effect=list(answers)) as get, \
                redirect_stdout(io.StringIO()) as printed:
            jobs = jsearch.collect(profile, set(), today)
        self.printed = printed.getvalue()
        return jobs, get

    def used(self):
        return jsearch.usage(self.db, date(2026, 12, 13))["used"]

    def test_no_key_sends_nothing(self):
        jobs, get = self.collect(key="")
        self.assertEqual((jobs, get.call_count), ([], 0))
        self.assertIn("JSEARCH_API_KEY", self.printed)

    def test_one_request_per_search_once_a_day(self):
        jobs, get = self.collect(answer(offer()), answer(offer(job_id="abc2", job_title="Working Student Data AI", job_is_remote=True)))
        self.assertEqual(([job.source_id for job in jobs], get.call_count, self.used()), (["abc1", "abc2"], 2, 2))
        first = get.call_args_list[0]
        self.assertEqual(first.kwargs["headers"], {"x-api-key": "key"})
        self.assertEqual(first.kwargs["params"]["num_pages"], 1)  # more pages would cost more requests
        self.assertNotIn("work_from_home", first.kwargs["params"])
        self.assertEqual(get.call_args_list[1].kwargs["params"]["work_from_home"], "true")
        _, again = self.collect()  # the dashboard button later the same day
        self.assertEqual((again.call_count, self.used()), (0, 2))
        _, tomorrow = self.collect(answer(), answer(), today=date(2026, 12, 14))
        self.assertEqual(tomorrow.call_count, 2)

    def test_monthly_limit(self):
        _, get = self.collect(answer(), limit=1)
        self.assertEqual((get.call_count, self.used()), (1, 1))
        self.assertIn("stopped", self.printed)
        _, next_month = self.collect(answer(), answer(), today=date(2027, 1, 1), limit=1)
        self.assertEqual(next_month.call_count, 1)  # a new month starts at 0

    def test_api_reports_nothing_left(self):
        _, get = self.collect(answer(remaining="0"), answer())
        self.assertEqual(get.call_count, 1)

    def test_problems(self):
        with self.assertRaisesRegex(ValueError, "JSEARCH_API_KEY"):
            self.collect(answer(status=403))
        self.db.execute("DELETE FROM settings")
        self.db.commit()
        jobs, get = self.collect(answer(status=429), answer())
        self.assertEqual((jobs, get.call_count, self.used()), ([], 1, 1))  # no retries: every retry costs a request

    def test_usage_in_the_dashboard(self):
        self.assertEqual(jsearch.usage_text(self.db, 180), "")
        self.collect(answer(), answer())
        with patch.object(jsearch, "date", Mock(today=lambda: date(2026, 12, 13))):
            self.assertEqual(jsearch.usage_text(self.db, 180), "LinkedIn (API): 2 of 200 requests this month · JobRadar stops at 180")


def alert(*cards, sender="LinkedIn Job Alerts <jobalerts-noreply@linkedin.com>"):
    """An invented LinkedIn job alert email."""
    rows = "".join(
        f'<tr><td><a href="https://www.linkedin.com/comm/jobs/view/{number}/?trackingId=x"><img src="logo.png"></a></td>'
        f'<td><a href="https://www.linkedin.com/comm/jobs/view/{number}/?trackingId=x">{title}</a>'
        f'<p>{company} · {place}</p><p>Easy Apply</p><p>2 days ago</p></td></tr>'
        for number, title, company, place in cards)
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = sender, "sam@example.com", "Working Student Python: 3 new jobs"
    message.set_content("<html><head><style>td{}</style></head><body><p>Your job alert for Working Student Python</p>"
                        f"<table>{rows}</table><a href='https://www.linkedin.com/comm/jobs/search'>See all jobs</a></body></html>",
                        subtype="html")
    return message.as_bytes()


CARDS = [("4022223333", "Werkstudent Data Analytics (m/w/d)", "Example Data GmbH", "Berlin, Berlin, Germany (Hybrid)"),
         ("4022224444", "Working Student Software Engineering", "Demo Cloud Labs", "Germany (Remote)"),
         ("4022225555", "Werkstudent Embedded Software", "Musterwerk", "München, Bayern, Germany (On-site)"),
         ("4022226666", "Sales Manager", "Fictional Retail AG", "Berlin, Berlin, Germany")]


class AlertEmails(unittest.TestCase):
    def test_jobs_from_an_email(self):
        jobs = linkedin_alerts.jobs_in_email(alert(*CARDS), PROFILE)
        self.assertEqual([(job.source_id, job.company, job.location, job.work_mode) for job in jobs],
                         [("4022223333", "Example Data GmbH", "Berlin", "hybrid"),
                          ("4022224444", "Demo Cloud Labs", "Germany", "remote")])  # not Berlin and not remote, not IT
        self.assertEqual(jobs[0].url, "https://www.linkedin.com/jobs/view/4022223333/")
        self.assertEqual((jobs[0].source, jobs[0].job_type, jobs[0].field), ("LinkedIn (alert email)", "Werkstudent", "data/AI"))
        self.assertIn("Add a job by hand", jobs[0].description)

    def test_strange_emails_give_no_jobs(self):
        message = EmailMessage()
        message.set_content("plain text only")
        self.assertEqual(linkedin_alerts.jobs_in_email(message.as_bytes(), PROFILE), [])
        self.assertEqual(linkedin_alerts.cards('<a href="https://www.linkedin.com/comm/jobs/view/123/">View job</a>'), [])

    def test_gmail(self):
        with patch.object(gmail, "can_read", return_value=False), patch.object(gmail, "Mailbox") as mailbox, \
                redirect_stdout(io.StringIO()):
            self.assertEqual(linkedin_alerts.collect(PROFILE, set()), [])
        mailbox.assert_not_called()
        box = Mock()
        box.search.return_value = [{"id": "1"}, {"id": "2"}]
        box.read.side_effect = [alert(CARDS[0]), alert(CARDS[0], CARDS[1])]
        with patch.object(gmail, "can_read", return_value=True), patch.object(gmail, "Mailbox", return_value=box):
            self.assertEqual(len(linkedin_alerts.collect(PROFILE, set())), 2)  # the same job in two emails counts once
        self.assertIn("jobalerts-noreply@linkedin.com", box.search.call_args.args[0])
        box.search.side_effect = gmail.GmailError("Gmail cannot be reached.")
        with patch.object(gmail, "can_read", return_value=True), patch.object(gmail, "Mailbox", return_value=box):
            self.assertRaises(ValueError, linkedin_alerts.collect, PROFILE, set())  # collect.py reports it and goes on


class Pipeline(TempDatabase):
    def save(self, *jobs):
        with self.db:
            return [database.save_job(self.db, job) for job in jobs]

    def test_duplicates_across_all_sources(self):
        api = jsearch.to_job(offer(job_title="Werkstudent Data Analytics (m/w/d)", employer_name="Example Data GmbH"), PROFILE)
        email = linkedin_alerts.jobs_in_email(alert(CARDS[0]), PROFILE)[0]
        agency = Job("bundesagentur", "10001-1", "Werkstudent:in Data Analytics", "Example Data", "https://example.com/1",
                     "Berlin", job_type="Werkstudent", field="data/AI", description="short")
        self.assertEqual(self.save(agency, email, api), ["new", "duplicate", "duplicate"])
        jobs = database.all_jobs(self.db)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(set(jobs[0]["sources"].split(" + ")), {"bundesagentur", "LinkedIn (alert email)", "LinkedIn (API)"})
        self.assertEqual(jobs[0]["description"], api.description)  # the fullest text wins
        self.assertEqual(self.save(api), ["known"])

    def test_ranked_and_drafted_like_every_job(self):
        api = jsearch.to_job(offer(), PROFILE)
        email = linkedin_alerts.jobs_in_email(alert(CARDS[1]), PROFILE)[0]
        self.save(api, email)
        ranked = {job["source_id"] if "source_id" in job.keys() else job["title"]: job for job in rank_jobs(database.all_jobs(self.db), PROFILE)[0]}
        stars = {job["title"]: job["stars"] for job in ranked.values()}
        self.assertGreaterEqual(stars[api.title], 3)
        self.assertEqual(store.queue_automatic(self.db, list(ranked.values()), 3, 15), 1)  # the alert job has no ad text yet
        queued = {row["job_id"] for row in self.db.execute("SELECT job_id FROM drafts")}
        self.assertEqual(queued, {1})

    def test_how_to_apply(self):
        easy = jsearch.to_job(offer(), PROFILE)
        options = [{"apply_link": "https://example-robotics.jobs.personio.de/job/7", "is_direct": True}]
        company = jsearch.to_job(offer(job_id="abc2", job_title="Working Student Data AI", apply_options=options), PROFILE)
        self.save(easy, company)
        with patch("collectors.page.download") as download, patch("time.sleep"), redirect_stdout(io.StringIO()):
            apply_routes.check_new_jobs(self.db)
        download.assert_not_called()  # LinkedIn is never opened, and a Personio link needs no download
        routes = apply_routes.all_routes(self.db)
        self.assertEqual((routes[1]["route"], routes[1]["target"]), ("LinkedIn (manual)", easy.url))
        self.assertEqual((routes[2]["route"], routes[2]["target"]), ("Personio", "https://example-robotics.jobs.personio.de/job/7"))
        self.assertEqual(apply_routes.label(routes[1]), "LinkedIn (manual)")

    def test_old_linkedin_routes_are_renamed(self):
        self.save(Job("manual (LinkedIn)", "1", "Werkstudent Python", "Firm", "https://www.linkedin.com/jobs/view/1/", "Berlin"))
        with self.db:
            self.db.execute("INSERT INTO routes VALUES (1, 'LinkedIn', 'https://www.linkedin.com/jobs/view/1/', '', '', '2026-12-01')")
        with closing(database.connect()) as db:
            self.assertEqual(apply_routes.all_routes(db)[1]["route"], "LinkedIn (manual)")


class Collecting(TempDatabase):
    def test_a_broken_source_does_not_stop_the_others(self):
        good = SimpleNamespace(SOURCE="arbeitnow", collect=lambda profile, known: [
            Job("arbeitnow", "1", "Werkstudent Python", "Firm", "https://firm.de/1", "Berlin", job_type="Werkstudent")])
        broken = SimpleNamespace(SOURCE=jsearch.SOURCE, collect=Mock(side_effect=ValueError("JSearch refused the key")))
        alerts = SimpleNamespace(SOURCE=linkedin_alerts.SOURCE, collect=Mock(side_effect=jsearch.requests.ConnectionError()))
        with patch.object(collect, "COLLECTORS", [broken, good, alerts]), redirect_stdout(io.StringIO()):
            failed = collect.run_collectors(self.db, PROFILE)
        self.assertEqual(failed, ["LinkedIn (API)", "LinkedIn (alert email)"])
        self.assertEqual(len(database.all_jobs(self.db)), 1)

    def test_new_sources_come_after_the_old_ones(self):
        self.assertEqual([module.__name__.split(".")[-1] for module in collect.COLLECTORS],
                         ["watchlist", "bundesagentur", "arbeitnow", "jsearch", "linkedin_alerts"])


class Settings(unittest.TestCase):
    def test_profile(self):
        self.assertEqual(PROFILE["jsearch"]["monthly_limit"], 180)
        self.assertLessEqual(len(PROFILE["jsearch"]["searches"]), 6)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "profile.yaml"
            text = Path(config.PROFILE_PATH).read_text(encoding="utf-8")
            path.write_text(text.replace("monthly_limit: 180", "monthly_limit: 500"), encoding="utf-8")
            self.assertRaisesRegex(ValueError, "monthly_limit", load_profile, path)
            path.write_text(text.split("# LinkedIn and other job boards")[0] + "applications:\n  daily_limit: 20\n", encoding="utf-8")
            self.assertEqual(load_profile(path)["jsearch"], {"monthly_limit": 180, "searches": []})  # optional

    def test_env(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / ".env"
            self.assertEqual(config.env_value("JSEARCH_API_KEY", path), "")
            path.write_text("JSEARCH_API_KEY=' abc '\n", encoding="utf-8")
            self.assertEqual(config.env_value("JSEARCH_API_KEY", path), "abc")


if __name__ == "__main__":
    unittest.main()
