"""Collector for the career pages of the companies in watchlist.yaml.

Companies use different job systems. Each has a small reader below that turns
its feed into the same kind of Posting; the filters are then shared.
"""
import html
import json
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone

import requests

from collectors.common import Job, detect_job_type, detect_sports_field, html_to_text, make_session

SOURCE = "watchlist"

# Feeds describe locations differently, so the clearest non-European ones are listed here
OUTSIDE_EUROPE = re.compile(
    r"united states|\busa?\b|canada|mexico|brazil|brasil|colombia|argentin|chile|uruguay|\bindia\b|china|"
    r"japan|korea|singapore|philippines|indonesia|thailand|vietnam|australia|new zealand|saudi|emirates|\buae\b|"
    r"dubai|qatar|south africa|kenya|nigeria|egypt|\b(?:latam|apac)\b|americas|"
    r"(?-i:, (?:A[LKZR]|C[AOT]|FL|GA|HI|I[DLNA]|K[SY]|LA|M[EDAINSOT]|N[EVHJMYCD]|O[HKR]|PA|RI|S[CD]|T[NX]|UT|V[TA]|W[AVIY])\b)",
    re.IGNORECASE)


@dataclass
class Posting:
    id: str
    title: str
    url: str
    places: list              # all locations as text
    employment: str = ""      # everything the feed says about the type of contract
    work_mode: str = "unknown"
    posted_at: str = ""
    description: str = ""     # HTML or text
    load: object = None       # function returning (description, posted_at), if the feed has none


def collect(profile, known_ids):
    """Return the matching jobs of all companies. One broken feed does not stop the rest."""
    session = make_session()
    jobs = []
    failed = []
    for company in profile["watchlist"]["companies"]:
        try:
            jobs += _collect_company(session, company, profile, known_ids)
        except (requests.RequestException, KeyError, ValueError, TypeError, AttributeError) as error:
            failed.append(company["name"])
            print(f"  {company['name']}: feed could not be read ({type(error).__name__})")
        time.sleep(0.2)
    if failed and len(failed) == len(profile["watchlist"]["companies"]):
        raise ValueError("no feed could be read")
    return jobs


def _collect_company(session, company, profile, known_ids):
    jobs = []
    for posting in READERS[company["feed"]](session, company["id"]):
        job = _to_job(posting, company["name"], profile)
        if job:
            if posting.load and job.source_id not in known_ids:
                description, posted_at = posting.load()
                job.description = html_to_text(description)
                job.posted_at = job.posted_at or posted_at[:10]
            jobs.append(job)
    return jobs


def _to_job(posting, company, profile):
    """Turn a Posting into a Job, or None if it does not fit."""
    job_type = detect_job_type(posting.title) or _type_from_contract(posting.employment)
    field = detect_sports_field(posting.title, profile)
    places = [place for place in posting.places if place and not OUTSIDE_EUROPE.search(place)]
    if not job_type or not field or (posting.places and not places):
        return None
    in_berlin = any("Berlin" in place for place in places)
    return Job(
        source=SOURCE,
        source_id=f"{company}:{posting.id}",
        title=posting.title.strip(),
        company=company,
        url=posting.url,
        location="Berlin" if in_berlin else (places[0] if places else ""),
        work_mode=posting.work_mode,
        job_type=job_type,
        field=field,
        description=html_to_text(posting.description),
        working_time=_time_from_contract(posting.employment),
        posted_at=posting.posted_at[:10],
        sports=True,
    )


def _type_from_contract(text):
    if re.search(r"working.?student|werkstud", text, re.IGNORECASE):
        return "Werkstudent"
    if re.search(r"\bintern\b|internship|praktik", text, re.IGNORECASE):
        return "Praktikum"
    return None


def _time_from_contract(text):
    part = re.search(r"part.?time|teilzeit", text, re.IGNORECASE)
    full = re.search(r"full.?time|vollzeit", text, re.IGNORECASE)
    return "/".join(["part-time"] * bool(part) + ["full-time"] * bool(full))


def _work_mode(text):
    text = (text or "").lower().replace("-", "").replace("_", "")
    return {"onsite": "on-site", "hybrid": "hybrid", "remote": "remote"}.get(text, "unknown")


def _get(session, url, **params):
    response = session.get(url, params=params, timeout=30)
    response.raise_for_status()
    return response


def _load_job_page(session, url):
    """Job pages carry their data as JSON for search engines. Use that."""
    page = _get(session, url)
    page.encoding = "utf-8"
    for block in re.findall(r"<script[^>]*application/ld\+json[^>]*>(.*?)</script>", page.text, re.DOTALL):
        data = json.loads(block, strict=False)
        if isinstance(data, dict) and data.get("@type") == "JobPosting":
            return data.get("description") or "", data.get("datePosted") or ""
    return "", ""


# One reader per job system ---------------------------------------------------

def _personio(session, host):
    for item in _get(session, f"https://{host}/search.json").json():
        url = f"https://{host}/job/{item['id']}"
        yield Posting(str(item["id"]), item["name"], url, item.get("offices") or [item.get("office")],
                      f"{item.get('employment_type')} {item.get('schedule')}",
                      load=lambda url=url: _load_job_page(session, url))


def _greenhouse(session, board):
    url = f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs"
    for item in _get(session, url, content="true").json()["jobs"]:
        place = item["location"]["name"]
        yield Posting(str(item["id"]), item["title"], item["absolute_url"], [place],
                      work_mode="remote" if "remote" in place.lower() else "unknown",
                      posted_at=item.get("first_published") or "",
                      description=html.unescape(item.get("content") or ""))


def _lever(session, company):
    for item in _get(session, f"https://api.lever.co/v0/postings/{company}", mode="json").json():
        groups = item["categories"]
        sections = [item.get("description") or ""]
        sections += [f"<h3>{part['text']}</h3>{part['content']}" for part in item.get("lists", [])]
        yield Posting(item["id"], item["text"], item["hostedUrl"],
                      groups.get("allLocations") or [groups.get("location")],
                      groups.get("commitment") or "", _work_mode(item.get("workplaceType")),
                      datetime.fromtimestamp(item["createdAt"] / 1000, timezone.utc).isoformat(),
                      "".join(sections + [item.get("additional") or ""]))


def _ashby(session, board):
    for item in _get(session, f"https://api.ashbyhq.com/posting-api/job-board/{board}").json()["jobs"]:
        country = ((item.get("address") or {}).get("postalAddress") or {}).get("addressCountry") or ""
        places = [f"{item.get('location') or ''}, {country}".strip(", ")]
        places += [place.get("location") for place in item.get("secondaryLocations") or []]
        yield Posting(item["id"], item["title"], item["jobUrl"], places, item.get("employmentType") or "",
                      _work_mode(item.get("workplaceType")), item.get("publishedAt") or "",
                      item.get("descriptionHtml") or "")


def _softgarden(session, company):
    url = f"https://{company}.career.softgarden.de/jobs.feed.json"
    for element in _get(session, url).json()["dataFeedElement"]:
        item = element["item"]
        address = (item.get("jobLocation") or {}).get("address") or {}
        yield Posting(str(item["identifier"]["value"]), item["title"], item["url"],
                      [address.get("addressLocality")], str(item.get("employmentType") or ""),
                      posted_at=item.get("datePosted") or "", description=item.get("description") or "")


def _jazzhr(session, company):
    page = _get(session, f"https://{company}.applytojob.com/apply").text
    pattern = r'<a href="(https://[^"]+/apply/(\w+)/[^"]*)">\s*(.*?)\s*</a>.*?fa-map-marker\'></i>(.*?)</li>'
    for url, job_id, title, place in re.findall(pattern, page, re.DOTALL):
        yield Posting(job_id, html_to_text(title), url, [html_to_text(place)],
                      load=lambda url=url: _load_job_page(session, url))


def _smartrecruiters(session, company):
    base = f"https://api.smartrecruiters.com/v1/companies/{company}/postings"
    offset = 0
    while True:
        page = _get(session, base, limit=100, offset=offset).json()
        for item in page["content"]:
            place = item["location"]
            mode = "remote" if place.get("remote") else "hybrid" if place.get("hybrid") else "unknown"
            yield Posting(item["id"], item["name"],
                          f"https://jobs.smartrecruiters.com/{item['company']['identifier']}/{item['id']}",
                          [place.get("fullLocation") or place.get("city")],
                          (item.get("typeOfEmployment") or {}).get("label") or "", mode,
                          item.get("releasedDate") or "",
                          load=lambda ref=f"{base}/{item['id']}": _smartrecruiters_text(session, ref))
        offset += 100
        if offset >= page["totalFound"]:
            return


def _smartrecruiters_text(session, url):
    sections = _get(session, url).json()["jobAd"]["sections"]
    return "".join(f"<h3>{part.get('title')}</h3>{part.get('text')}"
                   for part in sections.values() if part.get("text")), ""


def _bamboohr(session, company):
    base = f"https://{company}.bamboohr.com/careers"
    for item in _get(session, f"{base}/list").json()["result"]:
        place = (item.get("location") or {}).get("city") or (item.get("atsLocation") or {}).get("country")
        url = f"{base}/{item['id']}"
        yield Posting(str(item["id"]), item["jobOpeningName"], url, [place],
                      item.get("employmentStatusLabel") or "",
                      load=lambda url=url: _bamboohr_text(session, url))


def _bamboohr_text(session, url):
    job = _get(session, f"{url}/detail").json()["result"]["jobOpening"]
    return job.get("description") or "", job.get("datePosted") or ""


def _pinpoint(session, host):
    for item in _get(session, f"https://{host}/postings.json").json()["data"]:
        text = "".join(item.get(part) or "" for part in
                       ("description", "key_responsibilities", "skills_knowledge_expertise", "benefits"))
        yield Posting(str(item["id"]), item["title"], item["url"],
                      [(item.get("location") or {}).get("name")], item.get("employment_type_text") or "",
                      _work_mode(item.get("workplace_type")), description=text)


READERS = {
    "personio": _personio, "greenhouse": _greenhouse, "lever": _lever, "ashby": _ashby,
    "softgarden": _softgarden, "jazzhr": _jazzhr, "smartrecruiters": _smartrecruiters,
    "bamboohr": _bamboohr, "pinpoint": _pinpoint,
}
