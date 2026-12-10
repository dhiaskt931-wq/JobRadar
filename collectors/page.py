"""Read one job page that the user pasted as a link.

Most job pages carry their data as JSON for search engines ("JobPosting"); otherwise
the visible text is used. LinkedIn is never opened, and a site's robots.txt is respected.
"""
import html
import ipaddress
import json
import re
import socket
from datetime import date
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import requests

from collectors.common import html_to_text

TIMEOUT = 20
MAX_SIZE = 5_000_000
MAX_REDIRECTS = 5
MIN_TEXT = 300
PASTE = " Please paste the job text as well."


class PageError(Exception):
    """The page cannot be read. The message is shown to the user."""


def read_page(url):
    """Return {title, company, location, work_mode, working_time, description, complete, expired}."""
    page, final_url = _download(url)
    posting = find_posting(page)
    if posting and len(posting["description"]) >= MIN_TEXT:
        return {**posting, "complete": bool(posting["title"] and posting["company"])}
    text, title = visible_text(page)
    if len(text) < MIN_TEXT:
        raise PageError("This page shows no job text without a login or a browser." + PASTE)
    known = posting or {"company": "", "location": "", "work_mode": "", "working_time": "", "expired": False}
    return {**known, "title": known.get("title") or title, "description": text, "complete": False}


# ---------------------------------------------------------------- download

def _is_linkedin(host):
    return re.search(r"(^|\.)(linkedin\.com|lnkd\.in)$", host or "") is not None


def _check_address(url):
    parts = urlsplit(url)
    if _is_linkedin(parts.hostname):
        raise PageError("LinkedIn does not allow programs to read its pages." + PASTE)
    if parts.scheme not in ("http", "https"):
        raise PageError("This link cannot be opened." + PASTE)
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(parts.hostname, parts.port or 443)}
    except (OSError, UnicodeError) as error:
        raise PageError("This website was not found. Please check the link.") from error
    if not all(ipaddress.ip_address(address).is_global for address in addresses):
        raise PageError("This link does not lead to a public website.")


def _download(url):
    """Return (HTML, final address). Every redirect is checked again."""
    session = requests.Session()
    try:
        for _ in range(MAX_REDIRECTS + 1):
            _check_address(url)
            if not _robots_allow(session, url):
                raise PageError("This website does not allow programs to read this page." + PASTE)
            with session.get(url, timeout=TIMEOUT, allow_redirects=False, stream=True) as response:
                if response.is_redirect:
                    url = urljoin(url, response.headers["location"])
                    continue
                if response.status_code in (404, 410):
                    raise PageError("This job page does not exist any more.")
                if response.status_code != 200:
                    raise PageError(f"The website refused to show the page (code {response.status_code})." + PASTE)
                if "html" not in response.headers.get("content-type", "html"):
                    raise PageError("This link is not a web page." + PASTE)
                content = b""
                for chunk in response.iter_content(65536):
                    content += chunk
                    if len(content) > MAX_SIZE:
                        raise PageError("This page is too large." + PASTE)
                return _decode(content, response.headers.get("content-type", "")), url
    except requests.RequestException as error:
        raise PageError("The page could not be loaded." + PASTE) from error
    raise PageError("This link redirects too often." + PASTE)


def _robots_allow(session, url):
    parts = urlsplit(url)
    response = session.get(f"{parts.scheme}://{parts.netloc}/robots.txt", timeout=TIMEOUT, allow_redirects=False)
    if response.status_code != 200 or "html" in response.headers.get("content-type", ""):
        return True  # no rules; a real refusal shows up when the page itself is loaded
    rules = RobotFileParser()
    rules.parse(response.content.decode("utf-8", "replace").splitlines())
    return rules.can_fetch(session.headers["User-Agent"], url)


def _decode(content, content_type):
    match = re.search(r"charset=[\"']?([\w-]+)", content_type) or re.search(
        r"<meta[^>]+charset=[\"']?([\w-]+)", content[:3000].decode("ascii", "replace"), re.IGNORECASE)
    try:
        return content.decode(match[1] if match else "utf-8", "replace")
    except LookupError:
        return content.decode("utf-8", "replace")


# ---------------------------------------------------------------- reading

def find_posting(page):
    """Return the data of the JobPosting on the page, or None."""
    for block in re.findall(r"<script[^>]*application/ld\+json[^>]*>(.*?)</script>", page, re.DOTALL | re.IGNORECASE):
        try:
            data = json.loads(block, strict=False)
        except ValueError:
            continue
        for item in _all_items(data):
            kind = item.get("@type")
            if kind == "JobPosting" or isinstance(kind, list) and "JobPosting" in kind:
                return _read_posting(item)
    return None


def _all_items(data):
    if isinstance(data, list):
        return [found for item in data for found in _all_items(item)]
    if isinstance(data, dict):
        return [data, *_all_items(data.get("@graph") or [])]
    return []


def _read_posting(item):
    company = item.get("hiringOrganization")
    company = company.get("name") if isinstance(company, dict) else company
    kinds = item.get("employmentType") or ""
    kinds = (" ".join(map(str, kinds)) if isinstance(kinds, list) else str(kinds)).upper()
    description = str(item.get("description") or "")
    if "<" not in description and "&lt;" in description:
        description = html.unescape(description)  # some sites encode the text twice
    until = str(item.get("validThrough") or "")[:10]
    return {
        "title": _plain(item.get("title")), "company": _plain(company),
        "location": _places(item.get("jobLocation")),
        "work_mode": "remote" if "TELECOMMUTE" in str(item.get("jobLocationType")) else "",
        "working_time": "/".join(["part-time"] * ("PART" in kinds) + ["full-time"] * ("FULL" in kinds)),
        "description": html_to_text(description),
        "expired": bool(re.fullmatch(r"\d{4}-\d\d-\d\d", until)) and until < date.today().isoformat(),
    }


def _places(locations):
    """Berlin if it is one of the places, otherwise the first place."""
    places = []
    for location in locations if isinstance(locations, list) else [locations]:
        address = location.get("address") if isinstance(location, dict) else location
        if isinstance(address, dict):
            address = address.get("addressLocality") or address.get("addressRegion")
        if address:
            places.append(_plain(address))
    return next((place for place in places if "berlin" in place.lower()), places[0] if places else "")


def _plain(value):
    if isinstance(value, list):
        value = value[0] if value else ""
    return " ".join(html.unescape(str(value or "")).split())


class _VisibleText(HTMLParser):
    """Collects the HTML without menus and scripts, plus the main heading."""
    SKIP = {"script", "style", "noscript", "nav", "header", "footer", "svg", "form", "template"}

    def __init__(self):
        super().__init__()
        self.skipping = []
        self.in_heading = False
        self.heading = ""
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skipping.append(tag)
        elif tag == "h1" and not self.heading:
            self.in_heading = True
        if not self.skipping:
            self.parts.append(f"<{tag}>")

    def handle_endtag(self, tag):
        if tag in self.skipping:
            while self.skipping.pop() != tag:
                pass
        elif tag == "h1":
            self.in_heading = False

    def handle_data(self, data):
        if self.in_heading:
            self.heading += data
        if not self.skipping:
            self.parts.append(html.escape(data, quote=False))


def visible_text(page):
    """Return (text, main heading) of a page without job data."""
    parser = _VisibleText()
    parser.feed(page)
    parser.close()
    return html_to_text("".join(parser.parts)), " ".join(parser.heading.split())[:150]
