"""Collect jobs from all sources and store them in data/jobs.db.

    python collect.py          collect, then show the newest jobs
    python collect.py --list   only show every stored job
    python collect.py --links  show sports companies to check yourself
"""
import sys
from collections import Counter

import requests

import database
from collectors import arbeitnow, bundesagentur, watchlist
from collectors.common import detect_working_time
from config import load_profile, load_watchlist

COLLECTORS = [watchlist, bundesagentur, arbeitnow]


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
    return failed


def print_jobs(jobs, limit=None):
    for job in jobs[:limit]:
        outside = job["location"] != "Berlin" and job["work_mode"] != "remote"
        details = [job["location"], "NOT IN BERLIN" if outside else "", job["work_mode"],
                   job["working_time"] or "hours not stated", job["pay"]]
        print(f"\n{'⚽ ' if job['sports'] else ''}[{job['job_type']}] {job['title']}")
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
    jobs = database.all_jobs(db, full_time=profile["availability"]["full_time_internships"])
    hidden = len(database.all_jobs(db)) - len(jobs)
    print_jobs(jobs, limit=None if only_list else 10)
    print(f"\n{len(jobs)} jobs for you: "
          + ", ".join(f"{n} {name}" for name, n in Counter(j["job_type"] for j in jobs).most_common()))
    if hidden:
        print(f"{hidden} full-time internships hidden (full_time_internships in profile.yaml)")
    if not only_list and len(jobs) > 10:
        print("Showing the 10 newest. See all: python collect.py --list")
    if failed:
        sys.exit(f"These sources failed: {', '.join(failed)}")


if __name__ == "__main__":
    main()
