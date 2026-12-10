"""Create the CVs and cover letters that are waiting. The dashboard starts this in the background.

    python make_drafts.py          work through the waiting jobs
    python make_drafts.py --auto   first add the best jobs without a CV (see "drafts" in profile.yaml)
"""
import msvcrt
import subprocess
import sys
import time
from contextlib import closing
from datetime import date
from pathlib import Path

import database
from config import cv_builder_path, load_profile, load_watchlist
from drafts import claude_runner, pdfs, store
from ranking.ranker import rank_jobs

ROOT = Path(__file__).parent
APPLICATIONS = ROOT / "data" / "applications"
LOCK = ROOT / "data" / "drafts.lock"
LOG = ROOT / "data" / "drafts.log"
MAX_FAILURES = 2  # in a row: then something is wrong in general


def start_in_background():
    """Start this file as its own program, so the dashboard stays usable."""
    LOG.parent.mkdir(exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as log:
        subprocess.Popen([sys.executable, "-X", "utf8", "make_drafts.py"], cwd=ROOT, stdout=log, stderr=log,
                         stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)


def queue_best_jobs(db, profile):
    jobs, _ = rank_jobs(database.all_jobs(db), profile)
    settings = profile["drafts"]
    return store.queue_automatic(db, jobs, settings["min_stars"], settings["max_per_run"])


def make_draft(db, job, anyway, builder, model):
    answer, usage = claude_runner.ask(job, builder, model, date.today().isoformat(), anyway)
    result = {"verdict": answer["verdict"], "match_percent": answer["match_percent"], "language": answer["language"],
              "assessment": {name: answer[name] for name in ("summary", "strengths", "gaps")},
              "usage": usage, "error": None}
    if answer["verdict"] == "NOT ADVISED" and not anyway:
        store.update(db, job["id"], state="not_advised", cv_path=None, letter_path=None, warnings=[], **result)
        return "not advised"
    if not answer.get("cv") or not answer.get("letter"):
        raise claude_runner.ClaudeError("Claude returned no CV or no letter.")
    cv_path, letter_path, warnings = pdfs.create(job, answer, builder, APPLICATIONS / str(job["id"]))
    store.update(db, job["id"], state="ready", cv_path=str(cv_path), letter_path=str(letter_path),
                 warnings=warnings, **result)
    return "ready"


def work(db, builder, model):
    """Make all waiting drafts, one after the other."""
    database.save_setting(db, "drafts_problem", "")
    store.recover(db)
    failures = 0
    while failures < MAX_FAILURES:
        row = store.take_next(db)
        if not row:
            return
        job = dict(db.execute("SELECT * FROM jobs WHERE id = ?", (row["job_id"],)).fetchone())
        print(f"{time.strftime('%Y-%m-%d %H:%M')} {job['title']} ({job['company']})", end=": ", flush=True)
        try:
            print(make_draft(db, job, bool(row["anyway"]), builder, model), flush=True)
            failures = 0
        except claude_runner.ClaudeUnavailable as error:
            print(f"stopped, {error}", flush=True)
            store.update(db, job["id"], state="waiting")
            database.save_setting(db, "drafts_problem", f"Claude is not available right now: {error}")
            return
        except Exception as error:  # one bad job must not stop the others
            print(f"failed, {error}", flush=True)
            store.update(db, job["id"], state="failed", error=str(error)[:300])
            failures += 1
    database.save_setting(db, "drafts_problem", "Stopped after two failures in a row. The other jobs are still waiting.")


def main():
    try:
        profile = load_profile()
        profile["watchlist"] = load_watchlist()
        builder = cv_builder_path()
    except ValueError as error:
        sys.exit(f"Problem in your settings: {error}")
    with closing(database.connect()) as db:
        if "--auto" in sys.argv:
            print(f"{queue_best_jobs(db, profile)} jobs added")
        with open(LOCK, "a") as lock:  # only one program at a time makes drafts; Windows frees the lock after a crash
            for _ in range(5):
                try:
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    time.sleep(1)
            else:
                print("Already running, the waiting jobs will be done there")
                return
            work(db, builder, profile["drafts"]["model"])


if __name__ == "__main__":
    main()
