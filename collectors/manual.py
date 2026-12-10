"""Jobs added by hand: turn a pasted ad, or a page read by page.py, into a Job.

Guesses from pasted text are shown in a form and can be corrected.
"""
import re
from datetime import date
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit

from collectors.common import (Job, detect_field, detect_job_type, detect_sports_field,
                               detect_working_time, find_sports_company)

KNOWN_SITES = {"linkedin": "LinkedIn", "stepstone": "StepStone", "indeed": "Indeed", "xing": "XING",
               "glassdoor": "Glassdoor", "join.com": "JOIN", "arbeitsagentur": "Bundesagentur",
               "arbeitnow": "Arbeitnow", "studentjob": "StudentJob", "stellenwerk": "stellenwerk"}
TRACKING = re.compile(r"^(utm_.*|trk|trackingid|refid|ref|src|source|gclid|fbclid|cid|position|pagenum|ebp|lipi)$",
                      re.IGNORECASE)
LEGAL_FORM = re.compile(r"\b(G[Mm]b[Hh]|mbH|gGmbH|AG|SE|KG|KGaA|UG|e\.\s?V\.|Inc\.?|Ltd\.?|LLC|S\.A\.|B\.V\.)(?!\w)")
POSTED = re.compile(r"\bago\b|\bvor \d|applicant|bewerber|bewerbung|reposted|erneut|clicked", re.IGNORECASE)
NOISE = re.compile(r"^(share|save|apply|easy apply|show more|teilen|speichern|bewerben|einfach bewerben|"
                   r"jetzt bewerben|mehr anzeigen|on-?site|vor ort|hybrid|remote|full-?time|part-?time|"
                   r"vollzeit|teilzeit|internship|praktikum)\W*$", re.IGNORECASE)
HEADING = re.compile(r"\b(aufgaben|profil|about|über|uns|wir|we|you|your|du|deine?|ihre?|das|was|what|who|role|"
                     r"tasks|stelle|job|beschreibung|description|benefits)\b|[.!?:]$", re.IGNORECASE)
HEAD_LINES = 25  # title, company and place are near the top


def clean_url(url):
    """Remove tracking, so the same job always has the same address. ValueError if invalid."""
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or "." not in (parts.hostname or ""):
        raise ValueError("Please paste the full link, starting with https://")
    query = parse_qsl(parts.query)
    if re.search(r"(^|\.)linkedin\.com$", parts.hostname):
        job_id = dict(query).get("currentJobId") or (re.search(r"/jobs/view/(?:.*-)?(\d+)", parts.path) or [0, ""])[1]
        if job_id:
            return f"https://www.linkedin.com/jobs/view/{job_id}/"
    kept = urlencode([(name, value) for name, value in query if not TRACKING.match(name)])
    return urlunsplit((parts.scheme, parts.netloc.lower(), parts.path, kept, ""))


def source_name(url):
    host = (urlsplit(url).hostname or "").lower()
    name = next((label for part, label in KNOWN_SITES.items() if part in host), host.removeprefix("www."))
    return f"manual ({name})"


def read_ad(url, text, profile):
    """Guess the fields of the form from the pasted text."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    head = lines[:HEAD_LINES]
    title = _title(head, url)
    company = _company(head, title, profile)
    return {
        "title": title,
        "company": company,
        "location": _location(head, title, company, text),
        "work_mode": _work_mode(head, text),
        "job_type": detect_job_type(title) or "other",
        "field": _field(title, company, text, profile),
        "working_time": _working_time(head),
    }


def values_from_page(url, page, profile):
    """The form fields for a page: what the page states, and guesses for the rest."""
    title, company = page["title"], page["company"]
    text = "\n".join([title, company, page["location"], "", page["description"]])
    guess = read_ad(url, text, profile)
    title, company = title or guess["title"], company or guess["company"]
    return {
        **guess, "title": title, "company": company,
        "location": page["location"] or guess["location"],
        "work_mode": page["work_mode"] or guess["work_mode"],
        "working_time": page["working_time"] or guess["working_time"],
        "job_type": detect_job_type(title) or "other",
        "field": _field(title, company, text, profile),
    }


def build_job(url, text, values, profile):
    """Turn the corrected form into a Job."""
    url = clean_url(url)
    sports_company = find_sports_company(values["company"], profile["watchlist"])
    job = Job(source=source_name(url), source_id=url, url=url, description=text.strip(),
              posted_at=date.today().isoformat(), sports=bool(sports_company),
              **{name: value.strip() for name, value in values.items()})
    job.company = sports_company or job.company
    if re.search(r"\bberlin\b", job.location, re.IGNORECASE):
        job.location = "Berlin"  # the same spelling as the other sources
    job.working_time = detect_working_time(job)
    return job


def _title(head, url):
    for line in head:
        if detect_job_type(line) and len(line) <= 120 and not line.endswith((".", "!", "?", ":")) \
                and not NOISE.match(line):
            return line
    # StepStone: /stellenangebote--Werkstudent-Python-Berlin-Firma--123-inline.html
    slug = re.search(r"stellenangebote--(.+?)--\d+", unquote(urlsplit(url).path))
    return slug[1].replace("-", " ") if slug else ""


def _company(head, title, profile):
    for line in head:
        known = find_sports_company(line, profile["watchlist"]) if len(line) <= 60 else None
        if known:
            return known
    for line in head:
        logo = re.match(r"(?:logo (?:von|für|of) (.+)|(.+?)[- ]logo)$", line, re.IGNORECASE)
        if logo:
            return (logo[1] or logo[2]).strip()
    for line in head:  # "Firm GmbH · Berlin"
        first = line.split(" · ")[0]
        if LEGAL_FORM.search(first) and len(first) <= 70 and first != title:
            return first
    if title in head:
        place = head.index(title)
        after = head[place + 1] if place + 1 < len(head) else ""
        if " · " in after and not POSTED.search(after):
            return after.split(" · ")[0]
        for before in reversed(head[:place]):  # LinkedIn: company above the title
            if not NOISE.match(before):
                if _is_name(before):
                    return before
                break
        if _is_name(after) and not re.search(r"\bberlin\b|\d{5}", after, re.I):  # StepStone: below the title
            return after
    return ""


def _is_name(line):
    """True if a line could be a company or a city: short, no heading, no sentence."""
    return bool(line) and len(line) <= 60 and not NOISE.match(line) and not HEADING.search(line) \
        and not POSTED.search(line) and len(line.split()) <= 8


def _location(head, title, company, text):
    label = re.search(r"(?:^|\n)\W*(?:standort|arbeitsort|einsatzort|location|ort)\s*:\s*([^\n|·]{2,50})", text, re.I)
    if label and not re.search(r"remote|hybrid|home", label[1], re.I):
        return label[1].strip()
    for line in head:
        if POSTED.search(line) and " · " in line:  # LinkedIn: "Berlin, Germany · 2 days ago"
            return line.split(" · ")[0]
    if title in head and company in head and head.index(company) == head.index(title) + 1:
        below = head[head.index(company) + 1:][:1]  # StepStone: title, company, city
        if below and _is_name(below[0]) and len(below[0].split()) <= 4 and not re.search(r"berlin", below[0], re.I):
            return below[0]
    for line in head:
        if len(line) <= 80 and re.search(r"\bberlin\b", line, re.I):
            return "Berlin"
    return "Berlin" if re.search(r"\bberlin\b", text, re.I) else ""


def _work_mode(head, text):
    for line in head:
        if len(line) <= 80:
            match = re.search(r"\b(hybrid|remote|on-?site|vor ort)\b", line, re.I)
            if match:
                word = match[1].lower()
                return word if word in ("hybrid", "remote") else "on-site"
    return "hybrid" if re.search(r"\bhybrid|home-?\s?office|mobiles arbeiten", text, re.I) else "unknown"


def _working_time(head):
    labels = [line.lower() for line in head if NOISE.match(line)]
    part = any(re.match(r"part-?time|teilzeit", label) for label in labels)
    full = any(re.match(r"full-?time|vollzeit", label) for label in labels)
    return "/".join(["part-time"] * part + ["full-time"] * full)


def _field(title, company, text, profile):
    sports = find_sports_company(company, profile["watchlist"])
    field = detect_sports_field(title, profile) if sports else detect_field(title, profile["field_keywords"])
    if field:
        return field
    # Vague title: take the field with the most different keywords in the text
    hits = {name: sum(bool(detect_field(text, {name: [word]})) for word in words)
            for name, words in profile["field_keywords"].items()}
    best = max(hits, key=hits.get)
    return best if hits[best] >= 3 else "other"
