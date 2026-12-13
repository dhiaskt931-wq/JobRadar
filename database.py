"""SQLite storage with deduplication.

jobs        one row per real job
job_sources every place where that job was found (one job can have several)
"""
import re
import sqlite3
from dataclasses import asdict
from datetime import datetime, timedelta
from pathlib import Path

import applications
import inbox
from drafts import store

DB_PATH = Path(__file__).parent / "data" / "jobs.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY,
    fingerprint TEXT NOT NULL,
    title TEXT NOT NULL,
    company TEXT NOT NULL,
    url TEXT NOT NULL,
    location TEXT, work_mode TEXT, job_type TEXT, field TEXT, occupation TEXT,
    description TEXT, working_time TEXT, pay TEXT, start_date TEXT, duration TEXT,
    posted_at TEXT,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'new',
    sports INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_jobs_fingerprint ON jobs (fingerprint);
CREATE TABLE IF NOT EXISTS job_sources (
    source TEXT NOT NULL,
    source_id TEXT NOT NULL,
    job_id INTEGER NOT NULL REFERENCES jobs (id),
    url TEXT NOT NULL,
    PRIMARY KEY (source, source_id)
);
CREATE TABLE IF NOT EXISTS routes (  -- how to apply, see apply_routes.py
    job_id INTEGER PRIMARY KEY REFERENCES jobs (id),
    route TEXT NOT NULL, target TEXT NOT NULL, email TEXT NOT NULL, contact TEXT NOT NULL,
    checked_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
# Job fields copied straight into the jobs table
JOB_COLUMNS = ["title", "company", "url", "location", "work_mode", "job_type", "field",
               "occupation", "description", "working_time", "pay", "start_date",
               "duration", "posted_at", "sports"]
VISIT_PAUSE = timedelta(minutes=30)  # a longer break starts a new dashboard visit
STATUSES = ["new", "interested", "applied", "interview", "rejected", "not available", "problem", "not interested"]
ARCHIVED = ["not available", "problem", "not interested"]  # out of every list, in "Archived" on the dashboard
GENERIC_WORDS = {"werkstudent", "working", "student", "praktikum", "praktikant",
                 "pflichtpraktikum", "intern", "internship", "it", "im", "bereich", "in", "und"}


def connect(path=DB_PATH):
    if path != ":memory:":
        Path(path).parent.mkdir(exist_ok=True)
    db = sqlite3.connect(path, timeout=30)  # the dashboard and make_drafts.py share the file
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    store.prepare(db)
    db.executescript(applications.SCHEMA)
    db.executescript(inbox.SCHEMA)
    job_columns = [column["name"] for column in db.execute("PRAGMA table_info(jobs)")]
    if "sports" not in job_columns:
        db.execute("ALTER TABLE jobs ADD COLUMN sports INTEGER NOT NULL DEFAULT 0")  # older database
    if "status_note" not in job_columns:
        db.execute("ALTER TABLE jobs ADD COLUMN status_note TEXT NOT NULL DEFAULT ''")  # what is wrong with a "problem" job
    with db:  # the LinkedIn route was renamed in milestone 15
        db.execute("UPDATE routes SET route = 'LinkedIn (manual)' WHERE route = 'LinkedIn'")
        db.execute("UPDATE applications SET route = 'LinkedIn (manual)' WHERE route = 'LinkedIn'")
    columns = [column["name"] for column in db.execute("PRAGMA table_info(applications)")]
    for name in ("followed_up_at", "reminded_at"):
        if name not in columns:
            db.execute(f"ALTER TABLE applications ADD COLUMN {name} TEXT")
    return db


def known_ids(db, source):
    """IDs we already stored with a description, so it need not be loaded again."""
    rows = db.execute(
        "SELECT source_id FROM job_sources JOIN jobs ON jobs.id = job_id "
        "WHERE source = ? AND description != ''", (source,))
    return {row["source_id"] for row in rows}


def simplify(text):
    """'Werkstudent:in IT (m/w/d)' and 'Werkstudent IT' become the same text."""
    text = text.lower()
    text = re.sub(r"\([^()]*\b[mwfdx]\b[^()]*\)|\(all genders\)", " ", text)  # (m/w/d)
    text = re.sub(r"[:*/_]+-?in(nen)?\b|\(in\)", "", text)                    # :in, *in, /in
    text = re.sub(r"\b(gmbh|ag|se|kg|co|mbh|ug|e\.?v|inc|ltd)\b", " ", text)
    return " ".join(re.findall(r"[^\W_]+|[+#]+", text))


def make_fingerprint(job):
    return "|".join([simplify(job.company), simplify(job.title), simplify(job.location)])


def _is_generic(title):
    """True for titles like "Werkstudent (m/w/d)" that do not name the actual job."""
    words = [word for word in simplify(title).split() if word not in GENERIC_WORDS]
    return len(words) < 2


def _find_duplicate(db, job, fingerprint):
    """Same company, title and location. If the title is generic, the description
    must match too, because companies post different jobs all titled "Werkstudent"."""
    rows = db.execute("SELECT id, description FROM jobs WHERE fingerprint = ?", (fingerprint,))
    for row in rows.fetchall():
        same_text = job.description and simplify(row["description"]) == simplify(job.description)
        if same_text or not _is_generic(job.title):
            return row["id"]
    return None


def save_job(db, job):
    """Store one job. Returns 'new', 'duplicate' or 'known'."""
    now = datetime.now().isoformat(timespec="seconds")
    values = {column: asdict(job)[column] for column in JOB_COLUMNS}

    known = db.execute("SELECT job_id FROM job_sources WHERE source = ? AND source_id = ?",
                       (job.source, job.source_id)).fetchone()
    if known:
        db.execute("UPDATE jobs SET last_seen = ?, description = CASE WHEN description = '' "
                   "THEN ? ELSE description END WHERE id = ?",
                   (now, job.description, known["job_id"]))
        return "known"

    fingerprint = make_fingerprint(job)
    job_id = _find_duplicate(db, job, fingerprint)
    if job_id:
        db.execute("UPDATE jobs SET last_seen = ? WHERE id = ?", (now, job_id))
        old = db.execute("SELECT description FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if len(job.description) > len(old["description"]):  # keep the fuller posting
            columns = ", ".join(f"{column} = ?" for column in JOB_COLUMNS)
            db.execute(f"UPDATE jobs SET {columns} WHERE id = ?", [*values.values(), job_id])
        result = "duplicate"
    else:
        values.update(fingerprint=fingerprint, first_seen=now, last_seen=now)
        job_id = db.execute(
            f"INSERT INTO jobs ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})",
            list(values.values())).lastrowid
        result = "new"
    db.execute("INSERT INTO job_sources VALUES (?, ?, ?, ?)",
               (job.source, job.source_id, job_id, job.url))
    return result


def track_visit(db, now=None):
    """Remember that the dashboard is in use and return when the last visit ended.

    Jobs first seen after that time are new to the user. Reloading the page does
    not start a new visit, so the markers stay until there is a longer break.
    """
    now = now or datetime.now()
    saved = dict(db.execute("SELECT name, value FROM settings").fetchall())
    previous = saved.get("previous_visit", now.isoformat(timespec="seconds"))
    last_active = saved.get("last_active")
    if last_active and now - datetime.fromisoformat(last_active) > VISIT_PAUSE:
        previous = last_active
    save_setting(db, "previous_visit", previous)
    save_setting(db, "last_active", now.isoformat(timespec="seconds"))
    return previous


def save_setting(db, name, value):
    with db:
        db.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (name, value))


def get_setting(db, name):
    row = db.execute("SELECT value FROM settings WHERE name = ?", (name,)).fetchone()
    return row["value"] if row else ""


def add_manual_job(db, job):
    """Store a job the user added. Returns (job id, 'new', 'duplicate', 'updated' or 'known').

    Adding the same link again corrects the job, unless another source also has it.
    """
    with db:
        row = db.execute("SELECT job_id FROM job_sources WHERE url = ?", (job.url,)).fetchone()
        if row:
            job_id = row["job_id"]
            others = db.execute("SELECT 1 FROM job_sources WHERE job_id = ? AND url != ?",
                                (job_id, job.url)).fetchone()
            own = db.execute("SELECT 1 FROM job_sources WHERE url = ? AND source LIKE 'manual%'",
                             (job.url,)).fetchone()
            if others or not own:
                return job_id, "known"
            values = {column: asdict(job)[column] for column in JOB_COLUMNS}
            values.update(fingerprint=make_fingerprint(job), last_seen=datetime.now().isoformat(timespec="seconds"))
            db.execute(f"UPDATE jobs SET {', '.join(f'{name} = ?' for name in values)} WHERE id = ?",
                       [*values.values(), job_id])
            return job_id, "updated"
        result = save_job(db, job)
        return db.execute("SELECT job_id FROM job_sources WHERE url = ?", (job.url,)).fetchone()[0], result


def set_status(db, job_id, status):
    if status not in STATUSES:
        raise ValueError(f"unknown status '{status}'")
    with db:
        db.execute("UPDATE jobs SET status = ? WHERE id = ?", (status, job_id))


def set_note(db, job_id, note):
    with db:
        db.execute("UPDATE jobs SET status_note = ? WHERE id = ?", (" ".join(note.split())[:300], job_id))


def all_jobs(db):
    return db.execute(
        "SELECT jobs.*, (SELECT group_concat(source, ' + ') FROM "
        "(SELECT DISTINCT source FROM job_sources WHERE job_id = jobs.id)) AS sources "
        "FROM jobs ORDER BY posted_at DESC, id").fetchall()
