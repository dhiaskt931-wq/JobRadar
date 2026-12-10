"""Fill in a Personio, Greenhouse or Lever form in a visible browser, then stop.

The program has no code that clicks anything: checking, the "I'm not a robot" test and
the final click on "send" always belong to the user. Personal questions such as gender,
date of birth or consent are never answered, only listed.

    python form_filler.py JOB_ID     (started by the "Apply" window)
"""
import json
import re
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

import apply_routes
import applications
import database
from config import cv_builder_path, load_applicant, load_profile
from drafts import pdfs, store

ROOT = Path(__file__).parent
REPORTS = ROOT / "data" / "forms"
LOG = ROOT / "data" / "forms.log"
EXACT = {"first_name": "first_name", "last_name": "last_name", "name": "full_name", "email": "email", "phone": "phone",
         "available_from": "start", "salary_expectations": "pay", "urls[GitHub]": "github"}
# The first matching line decides. "" means: leave it to the user.
LABELS = [
    (r"geburt|birth|geschlecht|gender|führerschein|driving|staatsang|citizen|national|arbeitserlaubnis|work permit|"
     r"visa|eligible|empfohlen|referr|linkedin|xing|einwillig|consent|datenschutz|privacy", ""),
    (r"(straße|strasse).*(hausnummer|nr)|street.*(number|address)|^address$|^adresse$", "street"),
    (r"^(straße|strasse|street)$", "street_name"), (r"^(hausnummer|house number|hausnr\.?)$", "house_number"),
    (r"(plz|postleitzahl).*(ort|stadt)|zip.*city", "zip_city"), (r"^(plz|postleitzahl|zip( code)?|post(al )?code)$", "zip"),
    (r"^(ort|wohnort|stadt|city|place of residence)$", "city"), (r"^github( (url|profile?))?$", "github"),
    (r"(jahr|year|annual|monat|month)", ""),
    (r"wochenstunden|stunden (pro|in der) woche|hours per week|weekly hours", "hours"),
    (r"^(verfügbar ab|frühest\w+ (eintritt|start)\w*|eintrittsdatum|available from|earliest start( date)?|start date)$", "start"),
    (r"^(gehaltsvorstellung\w*|gehaltswunsch|salary expectations?|expected salary|desired salary)$", "pay"),
    (r"^(vorname|first name)$", "first_name"), (r"^(nachname|last name|surname)$", "last_name"),
    (r"^(full name|vollständiger name)$", "full_name"), (r"^(telefon\w*|phone( number)?|handy\w*)$", "phone"),
    (r"^(e-?mail)( address|-adresse)?$", "email"),
]
LANGUAGES = {"german": r"deutsch|german", "english": r"englisch|english"}
SCAN = """() => [...document.querySelectorAll('input, textarea, select')].map((e, number) => {
    e.setAttribute('data-jobradar', number);
    const group = e.closest('.application-question');
    const label = (e.labels && e.labels[0] && e.labels[0].innerText) || '';
    const question = group && group.querySelector('.application-label');
    const choice = ['radio', 'checkbox'].includes(e.type);
    const text = (question && (choice || !label) ? question.innerText : label) || e.getAttribute('aria-label') || '';
    return {number, kind: e.tagName === 'INPUT' ? e.type : e.tagName.toLowerCase(), name: e.name || e.id || '',
            id: e.id || '', label: text, combobox: e.getAttribute('role') === 'combobox',
            required: e.required || e.getAttribute('aria-required') === 'true' || /[*✱]|erforderlich|required/i.test(text),
            visible: !!e.offsetParent, options: e.tagName === 'SELECT' ? [...e.options].map(o => o.text) : []};
})"""
NOTE = """([title, lines]) => {
    document.getElementById('jobradar-note')?.remove();
    const box = document.createElement('div');
    box.id = 'jobradar-note';
    box.style.cssText = 'position:fixed;top:12px;right:12px;width:300px;max-height:80vh;overflow:auto;z-index:2147483647;'
        + 'background:#fff8e1;color:#222;border:2px solid #f0a000;border-radius:8px;padding:12px;font:14px sans-serif';
    const add = (tag, text) => { const e = document.createElement(tag); e.textContent = text; box.append(e); return e; };
    add('b', title);
    for (const line of lines) add('div', line).style.marginTop = '6px';
    const close = add('button', 'Hide'); close.type = 'button'; close.style.marginTop = '8px';
    close.onclick = () => box.remove();
    document.body.append(box);
}"""


class FormError(Exception):
    """The form cannot be filled in. The message is shown to the user."""


# ---------------------------------------------------------------- deciding (no browser needed)

def supported(url):
    """Personal data is only typed into the real websites of these systems.

    Links come from job ads, so a company website that only looks like Greenhouse does not count.
    """
    parts = urlsplit(url or "")
    return parts.scheme == "https" and any(re.search(pattern, parts.hostname or "")
                                           for pattern in apply_routes.FORMS.values())


def form_url(url, german):
    """The address of the form itself."""
    personio = re.match(r"https://([\w.-]+)/job/(\d+)", url)
    route = apply_routes.route_of(url)
    if route == "Personio" and personio:
        return f"https://{personio[1]}/job/{personio[2]}/apply?language={'de' if german else 'en'}"
    if route == "Lever":
        return url.split("?")[0].rstrip("/").removesuffix("/apply") + "/apply"
    return url


def clean_label(text):
    text = re.sub(r"\((erforderlich|required)\)|[*✱]", " ", text or "")
    return " ".join(text.split()).rstrip(":")


def prepare_answers(job, applicant, profile, german):
    language = "de" if german else "en"
    street = re.match(r"(.+?)\s+(\d+\s*\w?)$", applicant["street"])
    return {
        **{name: str(applicant[name]) for name in ("first_name", "last_name", "email", "phone", "street", "zip",
                                                   "city", "github")},
        "full_name": f"{applicant['first_name']} {applicant['last_name']}",
        "street_name": street[1] if street else "", "house_number": street[2] if street else "",
        "zip_city": f"{applicant['zip']} {applicant['city']}".strip(),
        "start": applicant["answers"]["start"][language], "hours": applicant["answers"]["hours"][language],
        "start_iso": str(profile["availability"]["earliest_start"]),
        "pay": applications.pay_answer(job, applicant, german),
        "languages": {name.lower(): str(level) for name, level in profile["languages"].items()},
    }


def answer_for(field, answers):
    """Return the text or option for a field, or "" if the user has to decide."""
    label = clean_label(field["label"])
    if field["kind"] == "select":
        return _language_option(label, field["options"], answers["languages"])
    if field["combobox"] or field["kind"] not in ("text", "email", "tel", "date", "url", "textarea"):
        return ""
    key = EXACT.get(field["name"])
    if not key:
        key = next((name for pattern, name in LABELS if re.search(pattern, label, re.IGNORECASE)), "")
    if field["kind"] == "date":
        return answers["start_iso"] if key == "start" else ""
    return answers.get(key, "")


def _language_option(label, options, levels):
    """Choose a language level, if the question is clearly about one language and one option fits."""
    text = label + " " + " ".join(options)
    asked = [name for name, pattern in LANGUAGES.items() if re.search(pattern, text, re.IGNORECASE)]
    if len(asked) != 1 or not re.search(r"sprach|kenntnis|niveau|level|language|skills|deutsch|german|english", label, re.I):
        return ""
    level = re.match(r"[ABC][12]", levels.get(asked[0], ""))
    fitting = [option for option in options if level and re.search(rf"\b{level[0]}\b", option)]
    return fitting[0] if len(fitting) == 1 else ""


def file_for(field, has_letter_field):
    """Return "cv", "letter" or "" for an upload field."""
    name = f"{field['name']} {field['id']}".lower()
    if re.search(r"cover.?letter|anschreiben", name):
        return "letter"
    if re.search(r"documents\.cv|resume|doc-input-cv|lebenslauf", name):
        return "cv"
    return "letter" if not has_letter_field and "documents.other" in name else ""


# ---------------------------------------------------------------- filling

def fill(page, answers, files, letter_text=""):
    """Fill in the form on the page. Returns {"filled": [...], "missing": [...], "optional": [...]}."""
    fields = page.evaluate(SCAN)
    uploads = [field for field in fields if field["kind"] == "file"]
    has_letter_field = any(file_for(field, True) == "letter" for field in uploads)
    filled, missing, optional, done = [], [], [], set()

    for field in uploads:  # first, because some forms read the CV and write into other fields
        kind = file_for(field, has_letter_field)
        if kind and kind not in done:
            page.locator(f"[data-jobradar='{field['number']}']").set_input_files(str(files[kind]))
            done.add(kind)
            filled.append("CV" if kind == "cv" else "Cover letter")
            page.wait_for_timeout(2500)
    if done:
        fields = page.evaluate(SCAN)  # the page may have changed

    for field in fields:
        label = clean_label(field["label"]) or field["name"]
        if not field["visible"] or field["kind"] in ("file", "hidden", "submit", "button", "search") or not field["label"]:
            continue
        answer = answer_for(field, answers)
        if not answer and field["kind"] == "textarea" and "letter" not in done \
                and re.search(r"cover letter|anschreiben|additional information", label, re.IGNORECASE):
            answer = letter_text
            done.add("letter")
        if answer:
            place = page.locator(f"[data-jobradar='{field['number']}']")
            try:
                if field["kind"] == "select":
                    place.select_option(label=answer, timeout=5000)
                else:
                    place.fill(answer, timeout=5000)
                filled.append(label)
                continue
            except Exception:  # an unusual field must not stop the others
                pass
        (missing if field["required"] else optional).append(label)
    if "cv" not in done:
        missing.append("CV upload")
    if "letter" not in done:
        optional.append("Cover letter (no field found)")
    return {"filled": _unique(filled), "missing": _unique(missing), "optional": _unique(optional)}


def _unique(names):
    return list(dict.fromkeys(name[:90] for name in names))


def open_and_fill(url, answers, files, letter_text, report):
    """Open a visible browser, fill in the form and wait until the user closes the window."""
    from playwright.sync_api import Error, sync_playwright
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(channel="msedge", headless=False, args=["--start-maximized"])
        except Error as error:
            raise FormError("Microsoft Edge could not be started.") from error
        page = browser.new_context(no_viewport=True).new_page()
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=45000)
            page.wait_for_selector("input[type=email], input[id=email]", timeout=20000)
        except Error:
            report({"error": "No application form was found on this page. The job may be offline. "
                             "You can continue in the browser window by hand."})
            _wait_until_closed(page)
            return
        page.wait_for_timeout(1500)
        # Personal data may only go to the expected system, also after a redirect
        if not supported(page.url):
            browser.close()
            raise FormError("The link led to an unexpected website, so nothing was filled in.")
        result = fill(page, answers, files, letter_text)
        lines = ["Check every field. JobRadar never sends the form."]
        if result["missing"]:
            lines += ["Still required:"] + [f"• {name}" for name in result["missing"]]
        if result["optional"]:
            lines += ["Optional, left empty:"] + [f"• {name}" for name in result["optional"]]
        lines += ["After sending, click \"I applied\" in JobRadar."]
        page.evaluate(NOTE, ["JobRadar filled in this form", lines])
        report(result)
        _wait_until_closed(page)


def _wait_until_closed(page):
    from playwright.sync_api import Error
    try:
        page.wait_for_event("close", timeout=0)
    except Error:
        pass  # the whole browser was closed


# ---------------------------------------------------------------- starting

def report_path(job_id):
    return REPORTS / f"{int(job_id)}.json"


def start(job_id, wait=90):
    """Start the browser for a job and return the report, or an error message in it."""
    path = report_path(job_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    with open(LOG, "a", encoding="utf-8") as log:
        process = subprocess.Popen([sys.executable, "-X", "utf8", "form_filler.py", str(int(job_id))], cwd=ROOT,
                                   stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                   creationflags=subprocess.CREATE_NO_WINDOW)
    end = time.monotonic() + wait
    while time.monotonic() < end:
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8"))
        if process.poll() is not None:
            break
        time.sleep(0.5)
    return {"error": "The browser did not finish filling in the form. Please use the answers below by hand."}


def main(job_id):
    path = report_path(job_id)
    path.parent.mkdir(parents=True, exist_ok=True)

    def report(result):
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        temporary.replace(path)  # the dashboard never sees a half-written file

    try:
        with closing(database.connect()) as db:
            row = db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            draft, route = store.all_drafts(db).get(job_id), apply_routes.all_routes(db).get(job_id)
        if not row or not draft or draft["state"] != "ready":
            raise FormError("This job has no finished CV.")
        if not route or not supported(route["target"]):
            raise FormError("This form cannot be filled in automatically.")
        job, german = dict(row), draft["language"] == "de"
        files = {"cv": Path(draft["cv_path"]), "letter": Path(draft["letter_path"])}
        if not all(file.is_file() for file in files.values()):
            raise FormError("The CV or the letter is missing. Please create them again.")
        answers = prepare_answers(job, load_applicant(), load_profile(), german)
        open_and_fill(form_url(route["target"], german), answers, files,
                      pdfs.letter_text(job, cv_builder_path()), report)
    except (FormError, ValueError, OSError) as error:
        report({"error": str(error)})


if __name__ == "__main__":
    main(int(sys.argv[1]))
