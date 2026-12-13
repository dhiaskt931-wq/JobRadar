"""Find out how to apply for a job: email, Personio, Greenhouse, Lever, LinkedIn or another portal.

1. The ad text: an email address counts only if the ad asks for applications there.
   Many ads name an address for questions, and some refuse applications by email.
2. The links: job boards are followed, at most two pages, to the company's real form.
Nothing is filled in or sent here.

Run "python apply_routes.py" to check all jobs without a route.
"""
import html
import re
import sys
import time
from contextlib import closing
from datetime import datetime
from urllib.parse import parse_qsl, unquote, urljoin, urlsplit

import requests

from collectors import bundesagentur, page

EMAIL, LINKEDIN, PORTAL = "email", "LinkedIn (manual)", "other portal"  # LinkedIn: the application kit
ROUTES = [EMAIL, "Personio", "Greenhouse", "Lever", PORTAL, LINKEDIN]
FORMS = {"Personio": r"\.jobs\.personio\.(de|com)$", "Greenhouse": r"(^|\.)greenhouse\.io$", "Lever": r"(^|\.)lever\.co$"}
PORTALS = {"softgarden": "softgarden", "ashbyhq": "Ashby", "smartrecruiters": "SmartRecruiters",
           "myworkdayjobs": "Workday", "successfactors": "SuccessFactors", "umantis": "Umantis", "onapply": "onapply",
           "join.com": "JOIN", "recruitee": "Recruitee", "teamtailor": "Teamtailor", "workable": "Workable",
           "bamboohr": "BambooHR", "applytojob": "JazzHR", "pinpointhq": "Pinpoint", "dvinci": "d.vinci",
           "rexx-systems": "rexx", "concludis": "concludis", "arbeitsagentur": "Arbeitsagentur",
           "arbeitnow": "Arbeitnow", "stepstone": "StepStone", "indeed": "Indeed", "xing": "XING"}
PAID_CLICKS = ("jobspreader.com",)  # employers pay for every click there, so it is not opened automatically
MAX_PAGES = 2
PAUSE = 0.5

ADDRESS = re.compile(r"(?<![\w.+-])[a-zA-Z0-9][\w.+-]*@[\w-]+(?:\.[\w-]+)+")
ASKS_FOR_APPLICATION = re.compile(r"bewerb(?!ungs?-?(?:formular|prozess|portal|verfahren|gespräch|tool|seite))|unterlagen|lebenslauf|anschreiben|\bcv\b|résumé|\bresume\b|\bapply\b|application(?! form| process| portal)|"
                                  r"cover letter", re.IGNORECASE)
OTHER_REASON = re.compile(r"frage|question|problem|kontakt|contact|ansprechp|datenschutz|privacy|auskunft|erreichst|"
                          r"informationen|information about", re.IGNORECASE)
NO_EMAIL = re.compile(r"(per|via|by|über) e-?mail[^.!?]{0,60}\b(nicht|leider|keine|not|cannot)\b|"
                      r"\b(keine|no) (bewerbung\w*|applications?)[^.!?]{0,30}(per|via|by) e-?mail", re.IGNORECASE)
APPLY_LINK = re.compile(r"^\W*((jetzt|hier|direkt|gleich|online|schnell|now|einfach)\s+)*"
                        r"(bewerben|bewirb dich|zur bewerbung|zum bewerbungsformular|weitere details und bewerbung|apply)\b",
                        re.IGNORECASE)


# ---------------------------------------------------------------- reading the ad

def find_email(text):
    """Return (address for applications, address for contact). Both may be ""."""
    text = re.sub(r"\(https?://mailto:[^)]*\)", "", text or "")
    contact = ""
    refused = NO_EMAIL.search(text)
    for match in ADDRESS.finditer(text):
        address = match[0].rstrip(".")
        before = text[max(0, match.start() - 350):match.start()]
        wanted = [found.end() for found in ASKS_FOR_APPLICATION.finditer(before)]
        other = [found.end() for found in OTHER_REASON.finditer(before)]
        # The closest reason before the address decides
        if wanted and not refused and (not other or wanted[-1] > other[-1]):
            return address, contact
        contact = contact or address
    return "", contact


def links_in(text):
    return [match.rstrip(".,;)") for match in re.findall(r"https?://(?!mailto)[^\s<>\"\])]+", text or "")]


def route_of(url):
    """Return the route of a web address."""
    host = urlsplit(url).hostname or ""
    if page.is_linkedin(host):
        return LINKEDIN
    if "gh_jid" in dict(parse_qsl(urlsplit(url).query)):
        return "Greenhouse"  # the company shows a Greenhouse form on its own website
    return next((name for name, pattern in FORMS.items() if re.search(pattern, host)), PORTAL)


def portal_name(url):
    """'https://firm.softgarden.io/job/1' -> 'softgarden', otherwise the website."""
    host = (urlsplit(url).hostname or "").removeprefix("www.")
    return next((name for part, name in PORTALS.items() if part in host), host)


# ---------------------------------------------------------------- following links

def follow(url):
    """Go from a job board to the company's form. Returns (route, address, email)."""
    for _ in range(MAX_PAGES):
        if route_of(url) != PORTAL or any(urlsplit(url).hostname.endswith(host) for host in PAID_CLICKS):
            break
        try:
            content, url = page.download(url)
        except page.PageError:
            break  # the user can still open the page
        if route_of(url) != PORTAL:
            break
        if re.search(r"(?:src|href)=[\"'](?:https:)?//[\w.-]*greenhouse\.io/embed", content):
            return "Greenhouse", url, ""
        link = find_apply_link(content, url)
        if link.startswith("mailto:"):
            address = ADDRESS.match(unquote(link[7:]))
            return (EMAIL, url, address[0]) if address else (PORTAL, url, "")
        if not link or link == url:
            break
        url = link
        time.sleep(PAUSE)
    return route_of(url), url, ""


def find_apply_link(content, url):
    """Return the address behind the "Apply" button, or ""."""
    for attributes, label in re.findall(r"<a\s([^>]*)>(.*?)</a>", content, re.DOTALL | re.IGNORECASE):
        target = re.search(r"href=[\"']([^\"']+)", attributes)
        if not target or not APPLY_LINK.match(html.unescape(re.sub(r"<[^>]+>|\s+", " ", label)).strip()):
            continue
        link = html.unescape(target[1]).strip()
        if link.startswith("mailto:"):
            return link
        link = urljoin(url, link).split("#")[0]
        if link.startswith(("http://", "https://")) and link != url.split("#")[0]:
            return link
    return ""


def company_links(text):
    """The company's own application page that the JSearch collector found for a LinkedIn job."""
    return [match.rstrip(".,;)") for match in re.findall(r"^Apply on the company website: (https://\S+)$", text or "", re.MULTILINE)]


def _start_link(source, source_id, url):
    """The best address to start from. Returns "" if the source has no own application page."""
    if source == "bundesagentur":
        return bundesagentur.external_url(source_id)
    if "arbeitnow.com/" in url and not url.endswith("/apply"):
        return url.split("?")[0].rstrip("/") + "/apply"  # leads to the company's portal
    return url


def detect(job, sources):
    """Return {route, target, email, contact} for a job. "sources" are its job_sources rows."""
    email, contact = find_email(job["description"])
    if email:
        return {"route": EMAIL, "target": job["url"], "email": email, "contact": contact}
    links = [link for link in links_in(job["description"]) if route_of(link) in FORMS]
    links += company_links(job["description"])
    best = None
    for start in links + [_start_link(source["source"], source["source_id"], source["url"]) for source in sources]:
        if not start:
            continue
        route, target, email = follow(start)
        found = {"route": route, "target": target, "email": email, "contact": contact}
        if route in FORMS or route == EMAIL:
            return found
        if best is None or best["route"] == LINKEDIN:
            best = found  # any portal is better than LinkedIn
    # Without its own page, e.g. Bundesagentur jobs that show the contact details only there
    return best or {"route": route_of(job["url"]), "target": job["url"], "email": "", "contact": contact}


def label(route):
    """Short text for the dashboard. "route" is a row of the routes table or None."""
    if not route:
        return "not checked yet"
    if route["route"] == EMAIL:
        return f"email to {route['email']}"
    if route["route"] == PORTAL:
        return f"portal ({portal_name(route['target'])})"
    return route["route"]


# ---------------------------------------------------------------- database

def all_routes(db):
    return {row["job_id"]: dict(row) for row in db.execute("SELECT * FROM routes")}



def save(db, job_id, found):
    with db:
        db.execute("INSERT OR REPLACE INTO routes VALUES (?, ?, ?, ?, ?, ?)",
                   (job_id, found["route"], found["target"], found["email"], found["contact"],
                    datetime.now().isoformat(timespec="seconds")))


def check_job(db, job_id):
    job = db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    sources = db.execute("SELECT * FROM job_sources WHERE job_id = ?", (job_id,)).fetchall()
    save(db, job_id, detect(job, sources))


def check_new_jobs(db):
    """Check all jobs without a route. One unreadable job does not stop the others. Returns (done, failed)."""
    rows = db.execute("SELECT id FROM jobs WHERE id NOT IN (SELECT job_id FROM routes)").fetchall()
    failed = 0
    for row in rows:
        try:
            check_job(db, row["id"])
        except (requests.RequestException, ValueError, TypeError, AttributeError) as error:
            failed += 1
            print(f"  job {row['id']}: {type(error).__name__}")
        time.sleep(PAUSE)
    return len(rows) - failed, failed


def main():
    import database
    with closing(database.connect()) as db:
        print("{} jobs checked, {} failed".format(*check_new_jobs(db)))
        for row in db.execute("SELECT route, count(*) AS number FROM routes GROUP BY route ORDER BY number DESC"):
            print(f"  {row['number']:>3}  {row['route']}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
