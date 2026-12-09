"""Things every collector shares: the Job shape, HTTP setup and basic filters."""
import re
from dataclasses import dataclass
from html.parser import HTMLParser

import requests
from requests.adapters import HTTPAdapter
from urllib3.util import Retry


@dataclass
class Job:
    source: str                     # e.g. "bundesagentur"
    source_id: str                  # the job's ID at that source
    title: str
    company: str
    url: str
    location: str = ""
    work_mode: str = "unknown"      # on-site | hybrid | remote | unknown (as claimed)
    job_type: str = "other"         # Werkstudent | Praktikum | Pflichtpraktikum | other
    field: str = ""                 # one of the fields in profile.yaml
    occupation: str = ""
    description: str = ""
    working_time: str = ""          # part-time | full-time | part-time/full-time
    pay: str = ""
    start_date: str = ""
    duration: str = ""
    posted_at: str = ""
    sports: bool = False            # football / sports-tech company (gets the ⚽ badge)


def make_session():
    """HTTP session that retries when a server is busy."""
    session = requests.Session()
    retry = Retry(total=3, backoff_factor=1, status_forcelist=[429, 500, 502, 503, 504])
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


def detect_job_type(title):
    """Return the job label, or None if this is not a student job."""
    text = title.lower()
    if re.search(r"schülerpraktik|\bdual", text):
        return None
    if "pflichtpraktik" in text or "mandatory internship" in text:
        return "Pflichtpraktikum"
    if re.search(r"werkstud|working student", text):
        return "Werkstudent"
    # "Intern" with a capital I is English; German "intern" means "internal"
    if re.search(r"praktikum|praktikant|internship", text) or re.search(r"\bIntern\b", title):
        return "Praktikum"
    if re.search(r"student|studierende", text):
        return "other"
    return None


HOURS = r"(?:-?\s*(?:stunden|std\.?|hours?|h))\s*(?:/|pro|per|a|die|work|in der)?\s*-?(?:woche|week)"
FULL_TIME = re.compile(
    r"(?:arbeitszeit|time type|format|employment type)\W*(?:vollzeit|full[- ]?time)"
    r"|full[- ]?time (?:internship|intern\b)|vollzeitpraktikum|praktikum (?:in|\() ?vollzeit(?! übernommen)"
    r"|vollzeit (?:und|oder|/|or) teilzeit"
    r"|\b(?:3[5-9]|40)\s*" + HOURS, re.IGNORECASE)
PART_TIME = re.compile(
    r"\bteilzeit|\bpart[- ]?time|\b(?:[5-9]|1\d|2\d|30)\s*" + HOURS, re.IGNORECASE)


def detect_working_time(job):
    """Return part-time, full-time, part-time/full-time or "" (not stated).

    The sources' own labels are often wrong, so the job text counts more.
    """
    if job.job_type == "Werkstudent":
        return "part-time"  # students may normally work only 20 h/week in the semester
    text = f"{job.title}\n{job.description}"
    found = ["part-time"] * bool(PART_TIME.search(text)) + ["full-time"] * bool(FULL_TIME.search(text))
    return "/".join(found) or job.working_time


def detect_field(text, field_keywords):
    """Return the first field with a matching keyword, or None."""
    for field, keywords in field_keywords.items():
        for keyword in keywords:
            pattern = r"(?<!\w)" + re.escape(keyword)
            if keyword.isupper():
                found = re.search(pattern + r"(?!\w)", text)
            else:
                found = re.search(pattern, text, re.IGNORECASE)
            if found:
                return field
    return None


def detect_sports_field(title, profile):
    """Like detect_field, but sports jobs that only partly fit count as "loose fit"."""
    loose = {"loose fit": profile["football"]["loose_fit_keywords"]}
    return detect_field(title, profile["field_keywords"]) or detect_field(title, loose)


def find_sports_company(company, watchlist):
    """'Hertha BSC GmbH & Co. KGaA' -> 'Hertha BSC'. None if it is not on the watchlist."""
    for entry in watchlist["companies"] + watchlist["links"]:
        name = re.escape(entry["name"])
        if not entry.get("feed_only") and re.search(rf"(?<!\w){name}(?!\w)", company, re.IGNORECASE):
            return entry["name"]
    return None


class _TextExtractor(HTMLParser):
    BLOCKS = {"p", "br", "li", "ul", "ol", "div", "h1", "h2", "h3", "h4", "h5", "h6"}

    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in self.BLOCKS:
            self.parts.append("\n- " if tag == "li" else "\n")

    def handle_data(self, data):
        self.parts.append(data)


def html_to_text(html):
    parser = _TextExtractor()
    parser.feed(html or "")
    parser.close()
    text = re.sub(r"[ \t\xa0]+", " ", "".join(parser.parts))
    text = re.sub(r"\n- \s*", "\n- ", text)
    return re.sub(r"\s*\n\s*\n\s*", "\n\n", text).strip()
