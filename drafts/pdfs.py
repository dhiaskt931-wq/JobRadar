"""Turn Claude's answer into PDFs with CV-Builder's own scripts, and check the result."""
import html
import json
import re
import shutil
import subprocess
from pathlib import Path
from xml.sax.saxutils import escape

SMALLEST_SCALE = 0.86  # CV-Builder's own rule: below this the text is too small
# Technologies that job ads often ask for. If one is in the CV, it must be in the master profile.
TECHNOLOGIES = """typescript java kotlin swift c++ c# .net php ruby rust golang scala matlab angular vue svelte
next.js node.js django flask spring laravel docker kubernetes terraform ansible jenkins aws azure gcp linux bash
powershell postgresql mysql mongodb redis kafka spark hadoop airflow dbt snowflake tableau power bi excel sap
tensorflow pytorch scikit-learn keras numpy opencv langchain supabase firebase graphql freertos fpga vhdl verilog
stm32 esp32 can-bus selenium playwright cypress jira confluence scrum figma wordpress shopify""".split()
TECHNOLOGIES = [word for word in TECHNOLOGIES if word not in ("power", "bi")] + ["power bi"]

LEVELS = {"grundkenntnisse", "grundlagen", "kenntnisse", "basics", "basic", "gut", "good", "sehr gut", "erfahrung"}


def folder_name(job):
    """Every job gets its own folder, also when a company has several jobs."""
    umlauts = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})
    name = re.sub(r"[^a-z0-9]+", "-", job["company"].lower().translate(umlauts)).strip("-")[:30].strip("-")
    return f"{name or 'job'}-{job['id']}"


def safe(value, profile_text):
    """CV-Builder reads HTML-like marks, so make all text plain. Only links from the profile stay clickable."""
    if isinstance(value, dict):
        return {key: safe(item, profile_text) for key, item in value.items()}
    if isinstance(value, list):
        return [safe(item, profile_text) for item in value]
    if not isinstance(value, str):
        return value

    def link(match):
        address = match[0].rstrip(".,;")
        if address.removeprefix("https://") not in profile_text:
            return match[0]
        url = "https://" + address.removeprefix("https://")
        return f'<a href="{url}" color="#000000">{address}</a>' + match[0][len(address):]
    return re.sub(r"(?:https://)?github\.com/[\w./-]+", link, escape(value))


def check_facts(cv, profile_text, ad_text):
    """Return warnings about things in the CV that are not in the master profile."""
    profile = profile_text.lower()
    digits = re.sub(r"\D", "", profile_text)
    warnings = []
    if cv["name"].lower() not in profile:
        warnings.append(f"The name \"{cv['name']}\" is not in your master profile")
    if cv["contact"]["email"].lower() not in profile:
        warnings.append("The email address is not the one in your master profile")
    if re.sub(r"\D", "", cv["contact"]["phone"]).removeprefix("49").lstrip("0") not in digits:
        warnings.append("The phone number is not the one in your master profile")
    text = json.dumps(cv, ensure_ascii=False).lower()
    found = [word for word in TECHNOLOGIES if _contains(text, word) and not _contains(profile, word)]
    # A skill copied from the ad. Translated skills are not in the profile word for word, so they are no reason to warn
    plain_profile, plain_ad = profile.replace("-", " "), ad_text.lower().replace("-", " ")
    for skill in cv["skills"]:
        for item in re.split(r"[,;·()]", skill["value"]):
            item = item.strip()
            word = item.lower().replace("-", " ")
            if word and word not in LEVELS and _contains(plain_ad, word) and word.rstrip("s") not in plain_profile:
                found.append(item.lower())
    if found:
        warnings.append("Not found in your master profile, please check: " + ", ".join(dict.fromkeys(found)))

    # Skills without any project in the profile: the CV must not claim experience with them
    claims = " ".join([cv["summary"], *(bullet for job in cv.get("experience", []) for bullet in job["bullets"])])
    listed = re.findall(r"^- \*\*(.+?)\*\*: listed skill", profile_text, re.MULTILINE)
    claimed = [skill for skill in listed if _contains(claims.lower(), skill.lower())]
    if claimed:
        warnings.append(f"{', '.join(claimed)}: your master profile names no project for this. "
                        "Check that the CV does not claim experience with it")
    return warnings


def _contains(text, word):
    return re.search(rf"(?<![\w.]){re.escape(word)}(?![\w+#])", text) is not None


def create(job, answer, builder, target):
    """Create both PDFs. Returns (cv path, letter path, warnings)."""
    builder, target = Path(builder), Path(target)
    profile_text = (builder / ".claude/skills/master-profile/SKILL.md").read_text(encoding="utf-8")
    german = answer["language"] == "de"
    company = folder_name(job)
    warnings = check_facts(answer["cv"], profile_text, job["description"])
    cv = {**safe(answer["cv"], profile_text), "company": company}
    # The contact line must stay plain: CV-Builder makes its own links there
    cv["contact"] = answer["cv"]["contact"] = {key: re.sub(r"[<>&\"]", "", value)
                                               for key, value in answer["cv"]["contact"].items()}
    suffix = "Anschreiben" if german else "Cover_Letter"
    letter = {**safe(answer["letter"], profile_text), "company": company, "suffix": suffix,
              "name": cv["name"], "contact": cv["contact"]}
    letter["closing"] = letter["closing"].replace(cv["name"], "").strip()  # CV-Builder adds the name itself

    work = builder / "output" / company
    work.mkdir(parents=True, exist_ok=True)
    cv_pdf, scale, pages = _run(builder, "cv_builder_de.py" if german else "cv_builder.py",
                                work / f"content_{company}.json", cv)
    if pages != 1:
        warnings.append(f"The CV has {pages} pages")
    elif scale < SMALLEST_SCALE:
        warnings.append("The CV text is very small because there is a lot of content")
    letter_pdf, _, pages = _run(builder, "letter_builder.py", work / f"letter_{company}.json", letter)
    if pages != 1:
        warnings.append(f"The letter has {pages} pages")

    target.mkdir(parents=True, exist_ok=True)
    person = re.sub(r"\W+", "_", answer["cv"]["name"]).strip("_")
    names = (f"{'Lebenslauf' if german else 'CV'}_{person}.pdf", f"{suffix}_{person}.pdf")
    for source, name in zip((cv_pdf, letter_pdf), names):
        shutil.copyfile(source, target / name)
    return target / names[0], target / names[1], warnings


def letter_text(job, builder):
    """The letter as plain text, for forms with a text box."""
    company = folder_name(job)
    letter = json.loads((Path(builder) / "output" / company / f"letter_{company}.json").read_text(encoding="utf-8"))
    paragraphs = [letter["greeting"], *letter["paragraphs"], f"{letter['closing']}\n{letter['name']}"]
    return html.unescape(re.sub(r"<[^>]+>", "", "\n\n".join(paragraphs)))


def _run(builder, script, json_path, content):
    """Run one CV-Builder script. Returns (pdf path, scale, number of pages)."""
    json_path.write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")
    python = builder / ".venv" / "Scripts" / "python.exe"
    done = subprocess.run([str(python), "-X", "utf8", script, str(json_path)], cwd=builder, timeout=120,
                          capture_output=True, encoding="utf-8", errors="replace")
    match = re.search(r"Generated: (.+\.pdf) \((?:scale ([\d.]+), )?(\d+) page", done.stdout)
    if done.returncode or not match:
        raise RuntimeError(f"CV-Builder's {script} failed: {(done.stderr or done.stdout).strip()[-300:]}")
    return Path(match[1]), float(match[2] or 1), int(match[3])
