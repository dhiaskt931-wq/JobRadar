"""Collect jobs from all sources and store them in data/jobs.db.

    python collect.py          collect, then show the 10 best jobs
    python collect.py --list   only show every stored job, best first
    python collect.py --quiet  collect without showing jobs (used by the dashboard)
    python collect.py --links  show sports companies to check yourself
"""
import sys
from collections import Counter
from datetime import datetime

import requests

import apply_routes
import database
from collectors import arbeitnow, bundesagentur, jsearch, linkedin_alerts, watchlist
from collectors.common import detect_working_time
from config import load_profile, load_watchlist
from ranking.ranker import format_hours, rank_jobs

COLLECTORS = [watchlist, bundesagentur, arbeitnow, jsearch, linkedin_alerts]


def run_collectors(db, profile):
    """Run every collector. One broken source must not stop the others."""
    failed = []
    for collector in COLLECTORS:
        print(f"{collector.SOURCE}: collecting...", flush=True)
        try:
            jobs = collector.collect(profile, database.known_ids(db, collector.SOURCE))
        except (requests.RequestException, KeyError, ValueError) as error:
            print(f"  FAILED: {error}")
            failed.append(collector.SOURCE)
            continue
        for job in jobs:
            job.working_time = detect_working_time(job)
        with db:  # save everything from this source, or nothing
            results = Counter(database.save_job(db, job) for job in jobs)
        print(f"  {len(jobs)} matching jobs: {results['new']} new, "
              f"{results['duplicate']} duplicates, {results['known']} already known")
    database.save_setting(db, "last_collected", datetime.now().isoformat(timespec="seconds"))
    return failed


def print_jobs(jobs):
    for job in jobs:
        badge = "⚽ " if job["sports"] else ""
        label = "Pflichtpraktikum only" if job["only_mandatory"] else job["job_type"]
        outside = job["location"] != "Berlin" and job["work_mode"] != "remote"
        details = [
            job["location"], "NOT IN BERLIN" if outside else "", job["work_mode"],
            job["working_time"] or "hours not stated", format_hours(job["hours"]) if job["hours"] else "",
            job["pay"] or (job["paid"] if job["paid"] != "unknown" else "pay not stated"),
            f"start: {job['start_date']}" if job["start_date"] else "", job["duration"],
        ]
        print(f"\n{'★' * job['stars']}{'☆' * (5 - job['stars'])} {badge}[{label}] {job['title']}")
        print(f"  Why: {job['reason']}")
        print(f"  {job['company']} | {' | '.join(d for d in details if d and d != 'unknown')}")
        print(f"  {job['field']} | posted {job['posted_at']} | {job['sources']}")
        print(f"  {job['url']}")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        profile = load_profile()
        profile["watchlist"] = load_watchlist()
    except ValueError as error:
        sys.exit(f"Problem in your settings: {error}")

    if "--links" in sys.argv:
        for link in profile["watchlist"]["links"]:
            print(f"{link['name']}: {link['url']}")
        return

    db = database.connect()
    only_list = "--list" in sys.argv
    failed = [] if only_list else run_collectors(db, profile)
    if not only_list:
        print("how to apply: checking new jobs...")
        print("  {} jobs checked, {} failed".format(*apply_routes.check_new_jobs(db)))
    if failed:
        print(f"These sources failed: {', '.join(failed)}")
    if "--quiet" in sys.argv:
        sys.exit(1 if failed else 0)

    jobs, hidden = rank_jobs(database.all_jobs(db), profile)
    print_jobs(jobs if only_list else jobs[:10])

    stars = Counter(job["stars"] for job in jobs)
    print(f"\n{len(jobs)} jobs for you: " + ", ".join(f"{stars[n]}x {n}★" for n in range(5, 0, -1)))
    for reason, number in Counter(job["hidden"] for job in hidden).most_common():
        print(f"{number} hidden: {reason}")
    if not only_list and len(jobs) > 10:
        print("Showing the 10 best. See all: python collect.py --list")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
