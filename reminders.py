"""Reminders for applications without an answer, and the text for a polite follow-up.

Nothing is sent here: the follow-up opens in Gmail and the user sends it.
"""
import re
from datetime import date, datetime
from urllib.parse import urlencode

import apply_routes
import database

NO_REPLY = re.compile(r"no-?_?reply|do-?_?not-?_?reply|nicht-?antworten|noreply|notification|mailer", re.IGNORECASE)
ADDRESS = re.compile(r"<([^<>\s]+@[^<>\s]+)>$")


def due(db, days, today=None):
    """Applications still waiting after this many days, longest first.

    The days count from the last thing that happened: application, reply or follow-up.
    """
    today = today or date.today()
    rows = db.execute("""
        SELECT applications.*, jobs.url, drafts.language,
               (SELECT max(received_at) FROM replies WHERE replies.job_id = applications.job_id) AS last_reply
        FROM applications JOIN jobs ON jobs.id = applications.job_id
        LEFT JOIN drafts ON drafts.job_id = applications.job_id
        WHERE jobs.status = 'applied'""").fetchall()
    found = []
    for row in rows:
        entry = dict(row)
        entry["last"] = max(filter(None, (entry["applied_at"], entry["last_reply"], entry["followed_up_at"])))
        entry["days"] = (today - datetime.fromisoformat(entry["last"]).date()).days
        if entry["days"] >= days:
            found.append(entry)
    return sorted(found, key=lambda entry: entry["days"], reverse=True)


def announce(db, days, now=None):
    """Due applications the user was not told about yet. Each one is announced only once."""
    now = now or datetime.now()
    new = [entry for entry in due(db, days, now.date()) if (entry["reminded_at"] or "") < entry["last"]]
    with db:
        db.executemany("UPDATE applications SET reminded_at = ? WHERE job_id = ?",
                       [(now.isoformat(timespec="seconds"), entry["job_id"]) for entry in new])
    return new


def followed_up(db, job_id, now=None):
    with db:
        db.execute("UPDATE applications SET followed_up_at = ? WHERE job_id = ?",
                   ((now or datetime.now()).isoformat(timespec="seconds"), job_id))


def close(db, job_id):
    """The user gives up waiting."""
    with db:
        database.set_status(db, job_id, "rejected")


def address(db, job_id):
    """Where to ask: the person who replied, else the application or contact address, else ""."""
    for row in db.execute("SELECT sender FROM replies WHERE job_id = ? AND certain = 1 ORDER BY received_at DESC", (job_id,)):
        match = ADDRESS.search(row["sender"])
        if match and not NO_REPLY.search(match[1]):
            return match[1]
    route = apply_routes.all_routes(db).get(job_id)
    return (route["email"] or route["contact"] or "") if route else ""


def text(entry, applicant):
    """Return (subject, text) of the follow-up in the language of the application."""
    name = f"{applicant['first_name']} {applicant['last_name']}"
    day = datetime.fromisoformat(entry["applied_at"])
    if entry["language"] == "en":
        return (f"My application: {entry['title']}",
                f"Dear Hiring Team,\n\nI applied for the position \"{entry['title']}\" on {day.day} {day:%B %Y} and am still very "
                f"interested. Could you tell me the current status of my application?\n\nIf you need anything else from me, I am "
                f"happy to send it.\n\nKind regards\n{name}\n{applicant['phone']}")
    return (f"Nachfrage zu meiner Bewerbung: {entry['title']}",
            f"Guten Tag,\n\nam {day:%d.%m.%Y} habe ich mich auf die Stelle \"{entry['title']}\" beworben und bin weiterhin sehr "
            f"interessiert. Können Sie mir sagen, wie der aktuelle Stand meiner Bewerbung ist?\n\nFalls Sie noch etwas von mir "
            f"benötigen, sende ich es Ihnen gerne zu.\n\nMit freundlichen Grüßen\n{name}\n{applicant['phone']}")


def gmail_link(account, to, subject, body):
    """Opens a new, filled-in email in Gmail. Nothing is sent before the user clicks there."""
    return "https://mail.google.com/mail/?" + urlencode(
        {"authuser": account, "view": "cm", "fs": 1, "to": to, "su": subject, "body": body})
