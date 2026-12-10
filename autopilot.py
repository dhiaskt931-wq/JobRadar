"""The morning run: collect jobs, make CVs (if wanted), check for replies, show one notification.

    python autopilot.py        run once now

Windows Task Scheduler starts it every day after the user turned it on in the dashboard.
It never applies anywhere and never sends an email.
"""
import json
import os
import re
import socket
import subprocess
import sys
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

import database
import gmail
import inbox
import notifications
import reminders
from config import load_profile, load_watchlist
from ranking.ranker import rank_jobs

ROOT = Path(__file__).parent
LOG = ROOT / "data" / "autopilot.log"
TASK = "JobRadar Autopilot"
DEFAULT = {"on": False, "time": "08:00", "cvs": False}
REGISTER = r"""
$ErrorActionPreference = 'Stop'
$action = New-ScheduledTaskAction -Execute $env:JR_PROGRAM -Argument '-X utf8 autopilot.py' -WorkingDirectory $env:JR_FOLDER
$trigger = New-ScheduledTaskTrigger -Daily -At $env:JR_TIME
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 2)
$null = Register-ScheduledTask -TaskName $env:JR_TASK -Action $action -Trigger $trigger -Settings $settings -Force `
    -Description 'Collects new jobs for JobRadar every morning. Turn it off in the JobRadar dashboard.'
"""
REMOVE = r"""
$ErrorActionPreference = 'Stop'
if (Get-ScheduledTask -TaskName $env:JR_TASK -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskName $env:JR_TASK -Confirm:$false
}
"""


class AutopilotError(Exception):
    """Windows refused the change. The message is shown to the user."""


# ---------------------------------------------------------------- on / off

def settings(db):
    return {**DEFAULT, **json.loads(database.get_setting(db, "autopilot") or "{}")}


def last_run(db):
    """{"at", "ok", "text"} of the last run, or None."""
    return json.loads(database.get_setting(db, "autopilot_report") or "null")


def turn_on(db, at, cvs):
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", at):
        raise AutopilotError("The time must look like 08:00.")
    _powershell(REGISTER, JR_TIME=at, JR_FOLDER=str(ROOT), JR_PROGRAM=str(_python("pythonw.exe")))
    _save(db, "autopilot", {"on": True, "time": at, "cvs": bool(cvs)})


def turn_off(db):
    _powershell(REMOVE)
    _save(db, "autopilot", {**settings(db), "on": False})


def _save(db, name, value):
    with db:
        database.save_setting(db, name, json.dumps(value))


def _python(name):
    return Path(sys.prefix) / "Scripts" / name


def _powershell(script, **values):
    """Values are passed as environment variables, so they can never become code."""
    try:
        done = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], timeout=60,
                              capture_output=True, encoding="utf-8", errors="replace",
                              creationflags=subprocess.CREATE_NO_WINDOW, env={**os.environ, "JR_TASK": TASK, **values})
    except (OSError, subprocess.TimeoutExpired) as error:
        raise AutopilotError("Windows Task Scheduler did not answer.") from error
    if done.returncode:
        raise AutopilotError(f"Windows refused the change: {done.stderr.strip()[:300]}")


# ---------------------------------------------------------------- the run

def wait_for_internet(minutes=5):
    """After starting the computer, Wi-Fi may need a moment."""
    for _ in range(minutes * 6):
        try:
            socket.create_connection(("www.arbeitnow.com", 443), timeout=5).close()
            return True
        except OSError:
            time.sleep(10)
    return False


def _program(*arguments):
    """Run one of our own programs. A crash there does not stop the autopilot."""
    try:
        return subprocess.run([str(_python("python.exe")), "-X", "utf8", *arguments], cwd=ROOT, timeout=1800,
                              stdin=subprocess.DEVNULL).returncode == 0
    except (OSError, subprocess.TimeoutExpired) as error:
        print(f"{arguments[0]}: {error}", flush=True)
        return False


def _ready(db):
    return {row[0] for row in db.execute("SELECT job_id FROM drafts WHERE state = 'ready'")}


def run(now=None):
    """Do all steps and return the report. One failed step does not stop the others."""
    now = now or datetime.now()
    parts, problems = [], []
    with closing(database.connect()) as db:
        wants_cvs, before, last_id = settings(db)["cvs"], _ready(db), db.execute("SELECT max(id) FROM jobs").fetchone()[0] or 0
    if not wait_for_internet():
        return _finish(now, [], ["no internet"])

    if not _program("collect.py", "--quiet"):
        problems.append("some job sources failed")
    if wants_cvs and not _program("make_drafts.py", "--auto"):
        problems.append("CVs could not be made")
    replies = []
    if gmail.can_read():
        try:
            replies = inbox.check()
        except gmail.GmailError as error:
            print(f"replies: {error}", flush=True)
            problems.append("Gmail could not be checked")

    profile = load_profile()
    profile["watchlist"] = load_watchlist()
    with closing(database.connect()) as db:
        new = [job for job in rank_jobs(database.all_jobs(db), profile)[0] if job["id"] > last_id]
        cvs = len(_ready(db) - before)
        silent = reminders.announce(db, profile["applications"]["follow_up_days"], now)
    if replies:
        parts.append("Replies: " + ", ".join(f"{reply['company']} ({reply['kind']})" for reply in replies[:3]))
    parts.append(f"{len(new)} new job{'s' * (len(new) != 1)}")
    if new:
        parts[-1] += f", best: {'★' * new[0]['stars']} {new[0]['title'][:60]}"
    if cvs:
        parts.append(f"{cvs} new CV{'s' * (cvs != 1)} to check")
    if silent:
        parts.append("No answer yet: " + ", ".join(entry["company"] for entry in silent[:3]))
    return _finish(now, parts, problems)


def _finish(now, parts, problems):
    text = "\n".join(parts + ([f"Problem: {', '.join(problems)}"] if problems else []))
    report = {"at": now.isoformat(timespec="seconds"), "ok": not problems, "text": text}
    with closing(database.connect()) as db:
        _save(db, "autopilot_report", report)
    notifications.show("JobRadar: SBEH NOUR NSHALLAH ZINA " if now.hour < 12 else "JobRadar", text)
    print(f"{report['at']} finished. {text}", flush=True)
    return report


def main():
    if sys.stdout is None:  # started by Task Scheduler with pythonw: run hidden and write a log
        LOG.parent.mkdir(exist_ok=True)
        if LOG.is_file() and LOG.stat().st_size > 500_000:
            LOG.unlink()
        with open(LOG, "a", encoding="utf-8") as log:
            sys.exit(subprocess.run([str(_python("python.exe")), "-X", "utf8", "autopilot.py"], cwd=ROOT, stdout=log, stderr=log,
                                    stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW).returncode)
    try:
        run()
    except Exception as error:  # the user should notice a broken autopilot
        _finish(datetime.now(), [], [f"{type(error).__name__}, see data/autopilot.log"])
        raise


if __name__ == "__main__":
    main()
