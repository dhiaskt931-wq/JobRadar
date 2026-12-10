"""The drafts table: which job has a CV, and which jobs are waiting for one.

States: waiting -> running -> ready, not_advised or failed
"""
import json
from datetime import datetime

SCHEMA = """
CREATE TABLE IF NOT EXISTS drafts (
    job_id INTEGER PRIMARY KEY REFERENCES jobs (id),
    state TEXT NOT NULL,
    priority INTEGER NOT NULL DEFAULT 0,
    anyway INTEGER NOT NULL DEFAULT 0,
    verdict TEXT, match_percent INTEGER, language TEXT,
    assessment TEXT, warnings TEXT, error TEXT, usage TEXT,
    cv_path TEXT, letter_path TEXT,
    updated_at TEXT NOT NULL
);
"""
REQUESTED = 100  # jobs the user clicked come before automatic ones (priority 1-5 = stars)
MIN_TEXT = 300   # shorter ads are not enough for a good CV


def _now():
    return datetime.now().isoformat(timespec="seconds")


def prepare(db):
    db.executescript(SCHEMA)


def all_drafts(db):
    """{job id: draft} with the assessment and warnings already unpacked."""
    drafts = {}
    for row in db.execute("SELECT * FROM drafts"):
        draft = dict(row)
        draft["assessment"] = json.loads(draft["assessment"] or "{}")
        draft["warnings"] = json.loads(draft["warnings"] or "[]")
        drafts[draft["job_id"]] = draft
    return drafts


def request(db, job_id, anyway=False):
    """The user clicked "Generate CV". A job that is being worked on stays as it is."""
    with db:
        db.execute("INSERT INTO drafts (job_id, state, priority, anyway, updated_at) VALUES (?, 'waiting', ?, ?, ?) "
                   "ON CONFLICT (job_id) DO UPDATE SET state = 'waiting', priority = excluded.priority, "
                   "anyway = excluded.anyway, error = NULL, updated_at = excluded.updated_at "
                   "WHERE state != 'running'", (job_id, REQUESTED, int(anyway), _now()))


def queue_automatic(db, ranked_jobs, min_stars, limit):
    """Let the best jobs without a draft wait for one. Returns how many were added."""
    known = all_drafts(db)
    waiting = sum(draft["state"] == "waiting" for draft in known.values())
    chosen = [job for job in ranked_jobs
              if job["stars"] >= min_stars and job["id"] not in known and job["status"] in ("new", "interested")
              and len(job["description"] or "") >= MIN_TEXT]
    chosen = sorted(chosen, key=lambda job: -job["stars"])[:max(0, limit - waiting)]
    with db:
        db.executemany("INSERT INTO drafts (job_id, state, priority, updated_at) VALUES (?, 'waiting', ?, ?)",
                       [(job["id"], job["stars"], _now()) for job in chosen])
    return len(chosen)


def cancel_waiting(db):
    """Stop after the current job. Finished drafts that were waiting to be redone come back."""
    with db:
        db.execute("UPDATE drafts SET state = 'ready' WHERE state = 'waiting' AND cv_path IS NOT NULL")
        db.execute("UPDATE drafts SET state = 'not_advised' WHERE state = 'waiting' AND verdict IS NOT NULL")
        db.execute("DELETE FROM drafts WHERE state = 'waiting'")


def recover(db):
    """Drafts left "running" by a crash or a shutdown wait again."""
    with db:
        db.execute("UPDATE drafts SET state = 'waiting' WHERE state = 'running'")


def take_next(db):
    with db:
        row = db.execute("SELECT job_id, anyway FROM drafts WHERE state = 'waiting' "
                         "ORDER BY priority DESC, updated_at, job_id LIMIT 1").fetchone()
        if row:
            update(db, row["job_id"], state="running")
    return row


def update(db, job_id, **values):
    values["updated_at"] = _now()
    for name in ("assessment", "warnings", "usage"):
        if name in values:
            values[name] = json.dumps(values[name], ensure_ascii=False)
    with db:
        db.execute(f"UPDATE drafts SET {', '.join(f'{name} = ?' for name in values)} WHERE job_id = ?",
                   [*values.values(), job_id])
