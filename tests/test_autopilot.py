"""Offline tests for the morning run. The Windows task is never really changed. Run: python -m unittest"""
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

import autopilot
import database
import gmail
import inbox
import notifications
from collectors.common import Job


class Autopilot(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        connect, path = database.connect, Path(folder.name) / "jobs.db"
        self.programs, self.toast, self.powershell = [], Mock(), Mock()
        for target, name, value in [(database, "connect", lambda: connect(path)), (autopilot, "wait_for_internet", lambda: True),
                                    (autopilot, "_program", self.program), (autopilot, "_powershell", self.powershell),
                                    (notifications, "show", self.toast), (gmail, "can_read", lambda: False)]:
            replaced = patch.object(target, name, value)
            replaced.start()
            self.addCleanup(replaced.stop)
        self.db = connect(path)
        self.addCleanup(self.db.close)
        self.works = True

    def program(self, name, *_):
        self.programs.append(name)
        if name == "collect.py":
            with self.db:
                database.save_job(self.db, Job("x", "1", "Werkstudent Python Entwickler", "Firm", "https://f.de", "Berlin",
                                               job_type="Werkstudent", field="software development"))
        return self.works

    def test_on_and_off(self):
        self.assertFalse(autopilot.settings(self.db)["on"])
        autopilot.turn_on(self.db, "07:30", False)
        self.assertEqual(self.powershell.call_args.kwargs["JR_TIME"], "07:30")
        self.assertEqual(autopilot.settings(self.db), {"on": True, "time": "07:30", "cvs": False})
        autopilot.turn_off(self.db)
        self.assertEqual(autopilot.settings(self.db), {"on": False, "time": "07:30", "cvs": False})

    def test_refused_change_is_not_saved(self):
        self.powershell.side_effect = autopilot.AutopilotError("no")
        self.assertRaises(autopilot.AutopilotError, autopilot.turn_on, self.db, "08:00", True)
        self.assertRaises(autopilot.AutopilotError, autopilot.turn_on, self.db, "8 o'clock; calc", True)
        self.assertFalse(autopilot.settings(self.db)["on"])

    def test_cvs_only_if_wanted(self):
        report = autopilot.run(datetime(2027, 1, 2, 8))
        self.assertEqual(self.programs, ["collect.py"])
        self.assertIn("1 new job", report["text"])
        self.assertEqual(autopilot.last_run(self.db), report)
        autopilot.turn_on(self.db, "08:00", True)
        self.assertIn("0 new jobs", autopilot.run()["text"])
        self.assertEqual(self.programs, ["collect.py", "collect.py", "make_drafts.py"])

    def test_problems_do_not_stop_the_rest(self):
        self.works = False
        with patch.object(gmail, "can_read", return_value=True), \
                patch.object(inbox, "check", return_value=[{"company": "Firm", "kind": "interview"}]):
            report = autopilot.run()
        self.assertFalse(report["ok"])
        self.assertIn("Firm (interview)", report["text"])
        self.assertIn("some job sources failed", report["text"])
        self.assertEqual(self.toast.call_count, 1)

    def test_without_internet(self):
        with patch.object(autopilot, "wait_for_internet", return_value=False):
            self.assertIn("no internet", autopilot.run()["text"])
        self.assertEqual(self.programs, [])

    def test_it_never_applies(self):
        code = Path(autopilot.__file__).read_text(encoding="utf-8")
        for word in ("send_application", "send_test", "form_filler", "applications."):
            self.assertNotIn(word, code)


if __name__ == "__main__":
    unittest.main()
