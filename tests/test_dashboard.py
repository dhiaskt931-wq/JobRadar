"""Offline tests for the dashboard. Run: python -m unittest"""
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

from streamlit.testing.v1 import AppTest

import applications
import database
import gmail
import inbox
from app import apply_view, reminder_view
from app.filters import (confirmed_jobs, default_jobs, escape, filter_jobs, readable, sort_into_views, split_replies,
                         waiting_important)
from collectors.common import Job
from collectors.page import PageError
from config import load_applicant, load_profile
from drafts import store

DASHBOARD = str(Path(__file__).parent.parent / "app" / "dashboard.py")


def job(**changes):
    base = dict(title="Python job", company="Firm", description="", stars=3, sports=0, sources="arbeitnow",
                work_mode="on-site", location="Berlin", job_type="Werkstudent", only_mandatory=False,
                paid="paid", working_time="part-time", status="new", is_new=False, route=None)
    return {**base, **changes}


class Filters(unittest.TestCase):
    def count(self, jobs, **filters):
        return len(filter_jobs(jobs, **filters))

    def test_empty_filters_show_everything(self):
        self.assertEqual(self.count([job(), job(stars=1)], places=[], pay=[]), 2)

    def test_each_filter(self):
        jobs = [job(), job(stars=5, sports=1, sources="watchlist + bundesagentur", location="Köln",
                           job_type="Praktikum", paid="unknown", working_time="part-time/full-time",
                           status="applied", title="Data job", is_new=True, route={"route": "email"})]
        for filters in [dict(min_stars=4), dict(sports_only=True), dict(new_only=True), dict(search="data"),
                        dict(sources=["bundesagentur"]), dict(places=["Outside Berlin"]),
                        dict(job_types=["Praktikum"]), dict(pay=["not stated"]),
                        dict(working_times=["full-time"]), dict(statuses=["applied"]),
                        dict(routes=["email"])]:
            self.assertEqual(filter_jobs(jobs, **filters), [jobs[1]], filters)

    def test_text_is_shown_safely(self):
        self.assertEqual(escape("![x](http://a) $5"), r"\!\[x\]\(http\://a\) \$5")
        self.assertIn("- Python", readable("## **Skills**\n* Python"))
        self.assertNotIn("**", readable("**bold**"))


def reply(kind, certain=True, seen=False, job_id=1):
    return {"kind": kind, "certain": certain, "seen": seen, "job_id": job_id}


class Lists(unittest.TestCase):
    def test_default_list_only_has_open_jobs(self):
        jobs = [{"id": number, "status": status} for number, status in
                enumerate(["new", "interested", "applied", "interview", "rejected", "not available", "problem",
                           "not interested"], start=1)]
        self.assertEqual([job["id"] for job in default_jobs(jobs, [])], [1, 2])
        self.assertEqual([job["id"] for job in default_jobs(jobs, ["applied", "rejected"])], [3, 5])
        self.assertEqual(default_jobs(jobs, ["problem"]), [])  # archived jobs are only in "Archived"

    def test_confirmations_are_not_important(self):
        replies = [reply("confirmation"), reply("interview", job_id=2), reply("question", seen=True, job_id=3),
                   reply("rejection", job_id=4), reply("other"), reply("confirmation", certain=False, job_id=5)]
        important, rejections, quiet = split_replies(replies)
        self.assertEqual([r["kind"] for r in important], ["interview", "question", "confirmation"])  # unsure: you decide
        self.assertEqual([r["kind"] for r in rejections], ["rejection"])
        self.assertEqual([r["kind"] for r in quiet], ["confirmation", "other"])
        self.assertEqual(len(waiting_important(replies)), 2)  # the question is done, confirmations never count
        self.assertEqual(confirmed_jobs(replies), {1, 5})


class Views(unittest.TestCase):
    def test_each_job_in_its_view(self):
        jobs = [{"id": number, "status": status, "first_seen": seen} for number, status, seen in [
            (1, "new", "2027-01-05T08:00:00"), (2, "interested", "2027-01-01T08:00:00"), (3, "applied", "2027-01-05T08:00:00"),
            (4, "interview", "2027-01-01T08:00:00"), (5, "rejected", "2027-01-01T08:00:00"), (6, "problem", "2027-01-05T08:00:00")]]
        views = sort_into_views(jobs, {2: {"state": "ready"}, 3: {"state": "ready"}}, "2027-01-05")
        self.assertEqual({view: [job["id"] for job in found] for view, found in views.items()},
                         {"open": [1, 2], "today": [1], "ready": [2], "applied": [3], "rejected": [5], "replies": [4],
                          "all": [1, 2, 3, 4, 5], "archived": [6]})


class Page(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "test.db"
        connect = database.connect
        patcher = patch.object(database, "connect", lambda: connect(path))
        patcher.start()
        self.addCleanup(patcher.stop)
        offline = patch("apply_routes.follow", side_effect=lambda url: ("other portal", url, ""))
        offline.start()
        self.addCleanup(offline.stop)
        example = load_applicant(Path(DASHBOARD).parent.parent / "applicant.example.yaml")
        for target, name, value in [(applications, "SENT_FOLDER", Path(folder.name) / "sent"),
                                    (apply_view, "load_applicant", lambda: example),
                                    (reminder_view, "load_applicant", lambda: example),
                                    (gmail, "TOKEN", Path(folder.name) / "token.json"),
                                    (gmail, "CLIENT", Path(folder.name) / "client.json"),
                                    (apply_view, "_letter", lambda job: "Dear Hiring Team")]:
            replaced = patch.object(target, name, value)
            replaced.start()
            self.addCleanup(replaced.stop)
        self.folder = Path(folder.name)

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

    def show_view(self, page, view):
        page.segmented_control(key="view").set_value(view).run()
        self.assertFalse(page.exception)
        return page

    def show_status(self, page, *statuses):
        """Applied, interview and rejected jobs are not in the default list: find them under "All jobs"."""
        self.show_view(page, "all")
        page.multiselect(key="statuses").set_value(list(statuses)).run()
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
        self.assertEqual(self.show_status(self.open(), "applied").selectbox(key="status_1").value, "applied")

    def test_collecting_again_keeps_the_status(self):
        self.add(1)
        self.open().selectbox(key="status_1").select("interested").run()
        self.add(1)
        self.assertEqual(self.status(), "interested")

    def test_new_marker_lasts_for_the_whole_visit(self):
        db = database.connect()
        self.addCleanup(db.close)
        start = datetime(2027, 1, 1, 9, 0)
        visit = lambda **after: database.track_visit(db, start + timedelta(**after))
        self.assertEqual(visit(), "2027-01-01T09:00:00")
        self.assertEqual(visit(minutes=20), "2027-01-01T09:00:00")   # reload: same visit
        self.assertEqual(visit(days=1), "2027-01-01T09:20:00")       # next day: new visit
        self.assertEqual(visit(days=1, minutes=5), "2027-01-01T09:20:00")

    def test_collect_button(self):
        self.add(1)
        page = self.open()
        self.assertFalse(any("✨ NEW" in text.value for text in page.markdown))
        db = database.connect()
        with db:
            db.execute("UPDATE settings SET value = '2020-01-01T00:00:00' WHERE name = 'previous_visit'")
        db.close()
        result = Mock(returncode=0, stdout="arbeitnow: 1 new", stderr="")
        with patch("subprocess.run", return_value=result) as run:
            page.button(key="collect").click().run()
        self.assertFalse(page.exception)
        self.assertEqual(run.call_args.args[0][1:], ["collect.py", "--quiet"])
        self.assertEqual(page.success[0].value, "Finished collecting.")
        self.assertTrue(any("✨ NEW" in text.value for text in page.markdown))

    def test_collect_button_reports_problems(self):
        page = self.open()
        with patch("subprocess.run", return_value=Mock(returncode=1, stdout="FAILED", stderr="")):
            page.button(key="collect").click().run()
        self.assertIn("went wrong", page.warning[0].value)

    def click(self, page, label):
        next(button for button in page.button if button.label == label).click().run()
        self.assertFalse(page.exception)

    def test_generate_cv_button(self):
        self.add(1)
        page = self.open()
        with patch("make_drafts.start_in_background") as start:
            page.button(key="cv_1").click().run()
        self.assertFalse(page.exception)
        start.assert_called_once()
        self.assertTrue(any("waiting for CV" in text.value for text in page.caption))
        self.assertIn("1 waiting", page.info[0].value)

    def test_preview_of_a_draft(self):
        self.add(1)
        db = database.connect()
        store.request(db, 1)
        assessment = {"summary": "Fits.", "strengths": ["Python"], "gaps": ["Java"]}
        store.update(db, 1, state="not_advised", verdict="NOT ADVISED", match_percent=40, assessment=assessment)
        page = self.open()
        page.button(key="cv_1").click().run()
        self.assertFalse(page.exception)
        self.assertTrue(any("Java" in text.value for text in page.markdown))

        store.update(db, 1, state="ready", verdict="GREENLIT", cv_path="missing.pdf", letter_path="missing.pdf")
        db.close()
        page = self.open()
        self.assertEqual(page.button(key="cv_1").label, "📄 CV ready")
        page.button(key="cv_1").click().run()
        self.assertFalse(page.exception)
        self.assertIn("file is missing", page.warning[0].value)

    def ready(self, number):
        self.add(number)
        for name in ("cv.pdf", "letter.pdf"):
            (self.folder / name).write_bytes(b"pdf")
        db = database.connect()
        store.request(db, number)
        store.update(db, number, state="ready", verdict="GREENLIT", language="en", warnings=["Check SQL"],
                     cv_path=str(self.folder / "cv.pdf"), letter_path=str(self.folder / "letter.pdf"))
        db.close()

    def test_apply_and_undo(self):
        self.ready(1)
        page = self.open()
        page.button(key="apply_1").click().run()
        self.assertFalse(page.exception)
        self.assertIn("Check SQL", page.warning[0].value)
        self.assertIn("sam@example.com", [code.value for code in page.code])
        self.assertEqual(self.status(), "new")  # opening the kit changes nothing

        page.button(key="applied_1").click().run()
        self.assertFalse(page.exception)
        self.assertEqual(self.status(), "applied")
        self.show_status(page, "applied")
        self.assertIn("Applied", page.button(key="apply_1").label)
        self.assertEqual(len(list((self.folder / "sent" / "1").iterdir())), 2)

        page.button(key="apply_1").click().run()
        page.button(key="undo_1").click().run()
        self.assertFalse(page.exception)
        self.assertEqual(self.status(), "interested")

    def test_no_second_application_for_the_same_role(self):
        self.ready(1)
        self.ready(2)
        db = database.connect()
        job = dict(db.execute("SELECT * FROM jobs WHERE id = 2").fetchone())
        applications.record(db, {**job, "id": 1}, None)
        db.close()
        page = self.open()
        page.button(key="apply_2").click().run()
        self.assertIn("already applied", page.error[0].value)
        self.assertNotIn("applied_2", [button.key for button in page.button])

    def test_fill_button(self):
        self.ready(1)
        db = database.connect()
        with db:
            db.execute("INSERT OR REPLACE INTO routes (job_id, route, target, email, contact, checked_at) "
                       "VALUES (1, 'Personio', 'https://firm.jobs.personio.de/job/1', '', '', '2027-01-01')")
        db.close()
        page = self.open()
        page.button(key="apply_1").click().run()
        result = {"filled": ["Email"], "missing": ["Birthday"], "optional": []}
        with patch("form_filler.start", return_value=result) as start:
            page.button(key="fill_1").click().run()
        self.assertFalse(page.exception)
        start.assert_called_once_with(1)
        self.assertIn("Birthday", page.warning[-1].value)
        self.assertEqual(self.status(), "new")  # filling in is not applying

    def test_send_by_email(self):
        self.ready(1)
        db = database.connect()
        with db:
            db.execute("INSERT OR REPLACE INTO routes VALUES (1, 'email', 'https://firm.de', 'jobs@firm.de', '', '2027-01-01')")
        db.close()
        with patch("gmail.connected", return_value="sam@example.com"), patch("gmail.send_application") as send:
            page = self.open()
            page.button(key="apply_1").click().run()
            self.assertFalse(page.exception)
            self.assertTrue(page.button(key="send_1").disabled)  # first the user confirms the check
            page.checkbox(key="checked_1").check().run()
            send.assert_not_called()
            page.button(key="send_1").click().run()
            self.assertFalse(page.exception)
        self.assertEqual((send.call_count, send.call_args.args[:2]), (1, (1, "jobs@firm.de")))
        self.assertIn("was sent", page.success[0].value)

    def test_replies(self):
        self.ready(1)
        db = database.connect()
        applications.record(db, dict(db.execute("SELECT * FROM jobs WHERE id = 1").fetchone()), None)
        mail = {"message_id": "m1", "thread_id": "t1", "sender": "HR", "address": "hr@firm.de", "subject": "Hello",
                "text": "![x](http://evil.com)", "received_at": "2027-01-02T10:00:00"}

        db.close()

        def check():
            db = database.connect()
            inbox._store(db, mail, 1, "interview", True)
            database.save_setting(db, "inbox_checked", datetime.now().isoformat())
            db.commit()
            db.close()
            return [{**mail, "job_id": 1, "kind": "interview", "company": "Firm"}]

        with patch("gmail.can_read", return_value=True), patch("gmail.connected", return_value="sam@example.com"), \
                patch("inbox.check", side_effect=check) as checked, patch("inbox.notify") as notify:
            page = self.open()
            self.assertFalse(page.exception)
            self.assertEqual((checked.call_count, notify.call_count), (1, 1))
            self.assertEqual(self.show_status(page, "interview").selectbox(key="status_1").value, "interview")
            self.show_view(page, "replies")  # the reply and the interview job are in "Replies & interviews"
            self.assertEqual(page.main.selectbox(key="status_1").value, "interview")
            self.assertIn("evil.com", page.text[0].value)  # plain text, not a picture or link
            page.selectbox(key="kind_m1").select("rejection").run()
            page.button(key="correct_m1").click().run()
            self.assertFalse(page.exception)
            self.assertEqual(self.status(), "rejected")
            self.assertEqual(checked.call_count, 1)

    def test_applied_jobs_have_their_own_place(self):
        for number in (1, 2, 3, 4):
            self.add(number)
        db = database.connect()
        with db:
            db.execute("UPDATE jobs SET status = 'applied' WHERE id = 2")
            db.execute("UPDATE jobs SET status = 'rejected' WHERE id = 3")
            db.execute("UPDATE jobs SET status = 'interview' WHERE id = 4")
        db.close()
        page = self.open()
        keys = lambda: sorted(box.key for box in page.main.selectbox if box.key.startswith("status_"))
        self.assertEqual(keys(), ["status_1"])  # "Open" is the default view
        label = page.segmented_control(key="view").format_func
        self.assertEqual([label(view) for view in ("open", "applied", "replies", "all")],
                         ["Open (1)", "Applied (1)", "Replies & interviews (1)", "All jobs (4)"])
        self.show_view(page, "applied")
        self.assertEqual(keys(), ["status_2", "status_3"])  # rejected jobs are closed away below
        self.assertIn("❌ Rejected (1)", [box.label for box in page.expander])
        self.show_view(page, "replies")
        self.assertEqual(keys(), ["status_4"])
        self.show_status(page, "applied", "rejected")
        self.assertEqual(keys(), ["status_2", "status_3"])

    def test_summary_bar(self):
        self.ready(1)
        self.add(2)
        page = self.open()
        self.assertEqual([(metric.label, metric.value) for metric in page.metric],
                         [("✨ New since your last visit", "0"), ("📄 Ready to apply", "1"), ("📨 Applied today", "0 of 20"),
                          ("📬 Important replies", "0")])
        self.assertEqual(page.segmented_control(key="view").format_func("ready"), "Ready to apply (1)")
        self.show_view(page, "ready")
        self.assertEqual([box.key for box in page.main.selectbox if box.key.startswith("status_")], ["status_1"])
        self.show_view(page, "today")
        self.assertEqual(len([box for box in page.main.selectbox if box.key.startswith("status_")]), 2)
        self.show_view(page, "applied")
        self.assertIn("not applied anywhere yet", page.info[0].value)  # a friendly empty view

    def test_archive(self):
        self.add(1)
        self.add(2)
        page = self.open()
        label = page.segmented_control(key="view").format_func
        self.assertEqual(label("archived"), "🗄️ Archived (0)")
        self.assertNotIn("problem", page.multiselect(key="statuses").options)
        page.selectbox(key="status_1").select("problem").run()
        self.assertFalse(page.exception)
        self.assertEqual(self.status(), "problem")
        page = self.open()
        self.assertEqual(page.segmented_control(key="view").format_func("archived"), "🗄️ Archived (1)")
        self.assertEqual([box.key for box in page.main.selectbox if box.key.startswith("status_")], ["status_2"])
        self.show_view(page, "archived")
        self.assertEqual([box.key for box in page.main.selectbox if box.key.startswith("status_")], ["status_1"])
        page.text_input(key="note_1").input("The   link is broken").run()
        db = database.connect()
        self.assertEqual(db.execute("SELECT status_note FROM jobs WHERE id = 1").fetchone()[0], "The link is broken")
        db.close()
        page = self.show_view(self.open(), "archived")
        self.assertEqual(page.text_input(key="note_1").value, "The link is broken")
        page.selectbox(key="status_1").select("interested").run()  # back from the archive
        self.assertFalse(page.exception)
        page = self.open()
        self.assertEqual(self.status(), "interested")
        self.assertEqual(page.segmented_control(key="view").format_func("archived"), "🗄️ Archived (0)")
        for status in ("not available", "not interested"):
            page.selectbox(key="status_1").select(status).run()
            self.assertEqual(self.status(), status)
            page = self.show_view(self.open(), "archived")
            self.assertNotIn("note_1", [box.key for box in page.text_input])  # a note only for "problem"
            page.selectbox(key="status_1").select("new").run()
            page = self.open()

    def test_old_database_gets_the_note_column(self):
        db = database.connect()
        with db:
            db.execute("ALTER TABLE jobs DROP COLUMN status_note")
            database.save_job(db, Job("arbeitnow", "9", "Werkstudent Python", "Firm", "https://example.com", "Berlin"))
            db.execute("UPDATE jobs SET status = 'applied'")
        db.close()
        db = database.connect()
        self.addCleanup(db.close)
        self.assertEqual(tuple(db.execute("SELECT status, status_note FROM jobs").fetchone()), ("applied", ""))
        self.assertRaises(ValueError, database.set_status, db, 1, "gone")
        database.set_status(db, 1, "not available")

    def test_archived_jobs_get_no_automatic_cv(self):
        self.add(1)
        db = database.connect()
        self.addCleanup(db.close)
        database.set_status(db, 1, "not interested")
        job = {**dict(db.execute("SELECT * FROM jobs").fetchone()), "stars": 5, "description": "x" * 400}
        self.assertEqual(store.queue_automatic(db, [job], 3, 15), 0)

    def test_confirmations_stay_quiet(self):
        self.add(1)
        self.add(2)
        db = database.connect()
        for number in (1, 2):
            applications.record(db, dict(db.execute("SELECT * FROM jobs WHERE id = ?", (number,)).fetchone()), None)
        mail = {"thread_id": "t", "sender": "HR", "address": "hr@firm.de", "text": "Danke", "received_at": "2027-01-02T10:00:00"}
        inbox._store(db, {**mail, "message_id": "c1", "subject": "Eingangsbestätigung"}, 1, "confirmation", True)
        database.save_setting(db, "inbox_checked", datetime.now().isoformat())
        db.close()
        with patch("gmail.can_read", return_value=True), patch("gmail.connected", return_value="sam@example.com"):
            page = self.open()
            self.assertFalse(any(box.label.startswith("📬") for box in page.expander))  # replies have their own view
            self.assertEqual(page.segmented_control(key="view").format_func("replies"), "Replies & interviews (0)")
            self.assertEqual(page.metric[3].value, "0")  # confirmations do not count
            self.show_view(page, "replies")
            self.assertIn("**📬 Replies: 0 important · ✅ 1 confirmation**", [text.value for text in page.main.markdown])
            self.assertIn("Show confirmations and other emails (1)", [box.label for box in page.expander])
            self.assertTrue(any("No interview invitations" in text.value for text in page.caption))
            self.show_status(page, "applied")
            self.assertEqual(page.selectbox(key="status_1").format_func("applied"), "📨 applied – confirmed")
            self.assertEqual(page.selectbox(key="status_2").format_func("applied"), "📨 applied, waiting")
            self.assertTrue(any("applied – confirmed" in text.value for text in page.markdown))  # the green badge

            db = database.connect()
            inbox._store(db, {**mail, "message_id": "q1", "subject": "Frage"}, 2, "question", True)
            db.close()
            page = self.open()
            self.assertEqual(page.segmented_control(key="view").format_func("replies"), "Replies & interviews (0) 🔴")
            self.assertEqual((page.metric[3].label, page.metric[3].value), ("🔴 Important replies", "1"))
            self.show_view(page, "replies")
            self.assertIn("**📬 Replies: 1 important · 🔴 1 new · ✅ 1 confirmation**", [text.value for text in page.main.markdown])

    def test_autopilot(self):
        with patch("autopilot._powershell") as powershell:
            page = self.open()
            powershell.assert_not_called()
            self.assertFalse(page.checkbox(key="autopilot_cvs").value)
            page.button(key="autopilot_on").click().run()
            self.assertFalse(page.exception)
            self.assertEqual(powershell.call_args.kwargs["JR_TIME"], "08:00")
            page.button(key="autopilot_off").click().run()
            self.assertFalse(page.exception)
        self.assertEqual(powershell.call_count, 2)

    def test_reminder(self):
        self.ready(1)
        db = database.connect()
        job = dict(db.execute("SELECT * FROM jobs WHERE id = 1").fetchone())
        applications.record(db, job, None, now=datetime.now() - timedelta(days=20))
        db.close()
        page = self.show_view(self.open(), "applied")
        self.assertTrue(any("No answer for 14 days" in box.label for box in page.expander))
        page.button(key="asked_1").click().run()
        self.assertFalse(page.exception)
        self.assertFalse(any("No answer" in box.label for box in page.expander))
        self.assertEqual(self.status(), "applied")

    def test_daily_limit(self):
        self.ready(1)
        page = self.open()
        with patch.object(applications, "sent_today", return_value=load_profile()["applications"]["daily_limit"]):
            page.button(key="apply_1").click().run()
        self.assertIn("daily limit", page.error[0].value)
        self.assertNotIn("applied_1", [button.key for button in page.button])

    def test_status_set_by_hand_is_logged(self):
        self.add(1)
        self.open().selectbox(key="status_1").select("applied").run()
        db = database.connect()
        self.assertEqual(list(applications.all_applications(db)), [1])
        db.close()

    def field(self, page, label):
        return next(field for field in page.text_input if field.label == label)

    def test_add_job_from_text(self):
        page = self.open()
        self.click(page, "Add job")
        self.assertIn("https://", page.error[0].value)

        self.field(page, "Link to the job").input("https://www.linkedin.com/jobs/view/77?trk=x")
        page.text_area[0].input("Werkstudent Python Backend\nBerlin\nYou work with Python, SQL and Git in our team.")
        self.click(page, "Add job")
        self.click(page, "Save job")
        self.assertIn("company", page.error[0].value)

        self.field(page, "Company *").input("Example Labs")
        with patch("make_drafts.start_in_background") as start:
            self.click(page, "Save job")
        start.assert_called_once()
        self.assertIn("Added: ★★★★", page.success[0].value)
        self.assertEqual(self.status(), "interested")
        self.assertEqual(page.selectbox(key="status_1").value, "interested")

    FOUND = {"title": "Werkstudent Python", "company": "Example Labs", "location": "Berlin", "work_mode": "",
             "working_time": "", "description": "Python, SQL and Git. " * 20, "complete": True, "expired": False}

    def add_link(self, found, make_cv=True):
        page = self.open()
        self.field(page, "Link to the job").input("https://jobs.example.com/1")
        next(box for box in page.checkbox if box.label == "Make the CV and the letter").set_value(make_cv)
        with patch("collectors.page.read_page", **found), patch("make_drafts.start_in_background") as start:
            self.click(page, "Add job")
        return page, start

    def test_link_is_enough(self):
        page, start = self.add_link({"return_value": self.FOUND})
        self.assertIn("are being made", page.success[0].value)
        self.assertTrue(any("portal \\(jobs\\.example\\.com\\)" in text.value for text in page.markdown))
        self.assertEqual(self.status(), "interested")
        start.assert_called_once()

        db = database.connect()
        store.update(db, 1, state="ready", verdict="GREENLIT", match_percent=90)
        database.set_status(db, 1, "applied")
        db.close()
        page, start = self.add_link({"return_value": self.FOUND})  # the same link again
        start.assert_not_called()
        self.assertEqual(self.status(), "applied")

    def test_link_without_cv_and_expired_job(self):
        page, start = self.add_link({"return_value": {**self.FOUND, "expired": True}}, make_cv=False)
        start.assert_not_called()
        self.assertIn("deadline", page.warning[0].value)

    def test_unclear_page_is_checked_first(self):
        page, start = self.add_link({"return_value": {**self.FOUND, "complete": False}})
        start.assert_not_called()
        self.assertEqual(self.field(page, "Company *").value, "Example Labs")

    def test_unreadable_page(self):
        page, start = self.add_link({"side_effect": PageError("Please paste the job text as well.")})
        start.assert_not_called()
        self.assertIn("paste", page.error[0].value)

    def test_status_filter_and_show_more(self):
        for number in range(30):
            self.add(number)
        page = self.open()
        self.assertEqual(len(page.main.selectbox), 25)
        next(b for b in page.button if b.label.startswith("Show more")).click().run()
        self.assertEqual(len(page.main.selectbox), 30)
        self.show_status(page, "applied")
        self.assertEqual(page.info[0].value, "No job matches these filters.")


if __name__ == "__main__":
    unittest.main()
