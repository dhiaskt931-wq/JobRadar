"""The application log, the safety checks and the answers for application forms.

Nothing is sent here. An entry is written when the user says "I applied".
"""
import json
import re
import shutil
from datetime import date, datetime
from pathlib import Path

import database

SENT_FOLDER = Path(__file__).parent / "data" / "sent"
SCHEMA = """
CREATE TABLE IF NOT EXISTS applications (
    id INTEGER PRIMARY KEY,
    job_id INTEGER NOT NULL UNIQUE REFERENCES jobs (id),
    applied_at TEXT NOT NULL,
    title TEXT NOT NULL, company TEXT NOT NULL,
    route TEXT NOT NULL, target TEXT NOT NULL,
    files TEXT NOT NULL
);
"""
EXTRA_DOCUMENTS = {
    "enrolment certificate (Immatrikulationsbescheinigung)": r"immatrikulation|studienbescheinigung|enrol?lment|proof of study",
    "grades": r"notenspiegel|notenübersicht|leistungs(?:übersicht|nachweis)|transcript|\bgrades\b",
    "certificates (Zeugnisse)": r"zeugnis|\bcertificates\b",
}


# ---------------------------------------------------------------- log

def all_applications(db):
    """{job id: application}, newest first."""
    rows = db.execute("SELECT * FROM applications ORDER BY applied_at DESC, id DESC")
    return {row["job_id"]: {**dict(row), "files": json.loads(row["files"])} for row in rows}


def record(db, job, route, files=(), now=None):
    """Write one application to the log and keep a copy of the files. A job is never logged twice."""
    now = now or datetime.now()
    copies = []
    for file in map(Path, files):
        if file.is_file():
            folder = SENT_FOLDER / str(job["id"])
            folder.mkdir(parents=True, exist_ok=True)
            copies.append(str(shutil.copy2(file, folder / file.name)))
    with db:
        new = db.execute(
            "INSERT OR IGNORE INTO applications (job_id, applied_at, title, company, route, target, files) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (job["id"], now.isoformat(timespec="seconds"), job["title"], job["company"],
             route["route"] if route else "unknown", route["target"] if route else job["url"],
             json.dumps(copies))).rowcount
        db.execute("UPDATE jobs SET status = 'applied' WHERE id = ?", (job["id"],))
    return bool(new)


def remove(db, job_id):
    """Undo a wrong click. The job becomes "interested" again."""
    with db:
        db.execute("DELETE FROM applications WHERE job_id = ?", (job_id,))
        db.execute("UPDATE jobs SET status = 'interested' WHERE id = ?", (job_id,))


# ---------------------------------------------------------------- safety checks

def sent_today(applications, today=None):
    today = (today or date.today()).isoformat()
    return sum(entry["applied_at"].startswith(today) for entry in applications.values())


def earlier_applications(job, applications):
    """Return (same role, other roles at this company) from the log, without this job itself."""
    others = [entry for job_id, entry in applications.items() if job_id != job["id"]
              and database.simplify(entry["company"]) == database.simplify(job["company"])]
    same = [entry for entry in others if database.simplify(entry["title"]) == database.simplify(job["title"])]
    return same, [entry for entry in others if entry not in same]


# ---------------------------------------------------------------- answers

def requested_documents(text):
    """Documents besides CV and letter that the ad mentions."""
    return [name for name, pattern in EXTRA_DOCUMENTS.items() if re.search(pattern, text or "", re.IGNORECASE)]


def pay_answer(job, applicant, german):
    if job["pay"]:
        return f"Wie in der Anzeige angegeben ({job['pay']})" if german else f"As stated in your ad ({job['pay']})"
    if job["job_type"] == "Werkstudent" and applicant["hourly_pay"]:
        return (f"Verhandelbar, etwa {applicant['hourly_pay']} € pro Stunde" if german
                else f"Negotiable, around {applicant['hourly_pay']} € per hour")
    return "Verhandelbar" if german else "Negotiable"


def form_answers(job, applicant, german):
    """[(question, answer)] for typical form fields. Empty answers are left out."""
    language = "de" if german else "en"
    answers = applicant["answers"]
    fields = [("First name", applicant["first_name"]), ("Last name", applicant["last_name"]),
              ("Email", applicant["email"]), ("Phone", applicant["phone"]), ("Street", applicant["street"]),
              ("Zip code", applicant["zip"]), ("City", applicant["city"]), ("GitHub", applicant["github"]),
              ("Earliest start", answers["start"][language]), ("Hours per week", answers["hours"][language]),
              ("Expected pay", pay_answer(job, applicant, german)),
              ("Work permit", answers["work_permit"][language])]
    return [(name, str(value)) for name, value in fields if value]


def email_text(job, applicant, german):
    """Return (subject, text) for an application by email."""
    name = f"{applicant['first_name']} {applicant['last_name']}"
    if german:
        return (f"Bewerbung: {job['title']}",
                f"Guten Tag,\n\nhiermit bewerbe ich mich auf die Stelle \"{job['title']}\". Meinen Lebenslauf und "
                f"mein Anschreiben finden Sie im Anhang.\n\nÜber eine Rückmeldung freue ich mich.\n\n"
                f"Mit freundlichen Grüßen\n{name}\n{applicant['phone']}")
    return (f"Application: {job['title']}",
            f"Dear Hiring Team,\n\nI would like to apply for the position \"{job['title']}\". My CV and cover letter "
            f"are attached.\n\nI look forward to your reply.\n\nKind regards\n{name}\n{applicant['phone']}")
