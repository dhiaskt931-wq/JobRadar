"""Collector for LinkedIn job alert emails in Gmail.

LinkedIn sends these emails because the user set up job alerts there. JobRadar only reads the emails (read-only
Gmail access, which is already connected) and never opens LinkedIn. The emails have title, company and place,
but no ad text: paste the text under "Add a job by hand" to rank the job fully and make a CV.
"""
import re
from email import message_from_bytes, policy
from html.parser import HTMLParser

import gmail
from collectors.common import Job, detect_field, detect_job_type, detect_sports_field, find_sports_company
from collectors.manual import clean_url

SOURCE = "LinkedIn (alert email)"
QUERY = "from:(jobalerts-noreply@linkedin.com OR jobs-noreply@linkedin.com) newer_than:14d -in:sent"
MAX_EMAILS = 30
NOTE = ("From a LinkedIn job alert email, which has no ad text. Open the job on LinkedIn, copy the ad and paste it "
        "with this link under \"Add a job by hand\": JobRadar then ranks it fully and can make the CV.")
JOB_LINK = re.compile(r"linkedin\.com/(?:comm/)?jobs/view/(?:[^/?\"]*-)?(\d{6,})")
NOISE = re.compile(r"^(view job|apply( now)?|easy apply|jetzt bewerben|einfach bewerben|job ansehen|see all jobs|"
                   r"alle jobs anzeigen|actively recruiting|aktiv auf personalsuche|be an early applicant|"
                   r"promoted|gesponsert|new|neu|\d+ (connections?|kontakte?|alumni).*|.*\b(ago|vor \d+).*|"
                   r"your job alert.*|ihr jobalert.*|dein jobalert.*|unsubscribe|abmelden|help|hilfe)\W*$", re.IGNORECASE)


def collect(profile, known_ids):
    """Read the alert emails of the last 14 days. Returns the matching jobs."""
    if not gmail.can_read():
        print("  skipped: Gmail is not connected")
        return []
    try:
        mailbox = gmail.Mailbox()
        found = mailbox.search(QUERY, limit=MAX_EMAILS)
        emails = [mailbox.read(message["id"]) for message in found]
    except gmail.GmailError as error:
        raise ValueError(str(error)) from error  # collect.py reports it and goes on with the other sources
    jobs = {}
    for raw in emails:
        for job in jobs_in_email(raw, profile):
            jobs[job.source_id] = job
    return list(jobs.values())


def jobs_in_email(raw, profile):
    message = message_from_bytes(raw, policy=policy.default)
    part = message.get_body(("html",))
    if not part:
        return []
    try:
        content = part.get_content()
    except (LookupError, UnicodeError):
        return []
    return [job for job in map(lambda card: to_job(card, profile), cards(content)) if job]


def cards(content):
    """[{"id", "title", "lines"}] for every job in the email, in order."""
    parser = _Lines()
    parser.feed(content)
    parser.close()
    found = {}
    current = None
    for text, link in parser.lines:
        match = JOB_LINK.search(link or "")
        if match:
            current = found.setdefault(match[1], {"id": match[1], "title": "", "lines": []})
            if not current["title"] and text and not NOISE.match(text):
                current["title"] = text
            elif text and text != current["title"] and not NOISE.match(text):
                current["lines"].append(text)
        elif current and text and not NOISE.match(text):  # e.g. the company, also when it is a link
            current["lines"].append(text)
    return [card for card in found.values() if card["title"]]


def to_job(card, profile):
    title = card["title"]
    lines = [line for line in card["lines"] if line != title]
    if lines and " · " in lines[0]:
        company, _, place = lines[0].partition(" · ")
    else:
        company, place = (lines + ["", ""])[:2]
    company, place = company.strip(), place.strip()
    job_type = detect_job_type(title)
    sports_company = find_sports_company(company, profile["watchlist"])
    field = detect_sports_field(title, profile) if sports_company else detect_field(title, profile["field_keywords"])
    if not company or not job_type or not field:
        return None
    in_berlin = "berlin" in place.lower()
    remote = bool(re.search(r"remote|homeoffice|home office", place, re.IGNORECASE))
    if not in_berlin and not remote and not sports_company:
        return None
    return Job(
        source=SOURCE,
        source_id=card["id"],
        title=title,
        company=sports_company or company,
        url=clean_url(f"https://www.linkedin.com/jobs/view/{card['id']}/"),
        location="Berlin" if in_berlin else re.sub(r"\s*\((remote|hybrid|on-?site|vor ort)\)", "", place, flags=re.I),
        work_mode="remote" if remote and not in_berlin else ("hybrid" if "hybrid" in place.lower() else "unknown"),
        job_type=job_type,
        field=field,
        description=NOTE,
        sports=bool(sports_company),
    )


class _Lines(HTMLParser):
    """The visible lines of an email, each with the link it belongs to."""
    BLOCKS = {"p", "br", "div", "tr", "td", "table", "li", "h1", "h2", "h3", "h4"}
    SKIP = {"style", "script", "head", "title"}

    def __init__(self):
        super().__init__()
        self.lines, self.text, self.link, self.skip = [], [], None, 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif tag == "a":
            self._end()
            self.link = dict(attrs).get("href") or ""
        elif tag in self.BLOCKS:
            self._end()

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag == "a":
            self._end()
            self.link = None
        elif tag in self.BLOCKS:
            self._end()

    def handle_data(self, data):
        if not self.skip:
            self.text.append(data)

    def _end(self):
        text = re.sub(r"\s+", " ", "".join(self.text)).strip()
        if text or self.link:
            self.lines.append((text, self.link))
        self.text = []

    def close(self):
        super().close()
        self._end()
