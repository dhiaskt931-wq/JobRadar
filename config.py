"""Load profile.yaml and check it for mistakes.

Run this file directly to see a summary of your profile.
"""
import sys
from datetime import date
from pathlib import Path

import yaml
from dotenv import dotenv_values

PROFILE_PATH = Path(__file__).parent / "profile.yaml"
WATCHLIST_PATH = Path(__file__).parent / "watchlist.yaml"
ENV_PATH = Path(__file__).parent / ".env"
APPLICANT_PATH = Path(__file__).parent / "applicant.yaml"
APPLICANT_FIELDS = ["first_name", "last_name", "email", "phone", "street", "zip", "city", "github", "hourly_pay"]
SECTIONS = [
    "student", "skills", "fields", "low_priority_roles", "languages",
    "availability", "job_types", "pflichtpraktikum", "pay", "location",
    "football", "stars", "exclusions", "field_keywords",
    "skill_aliases", "off_topic_words", "german_max_stars", "drafts", "applications",
]
SKILL_LEVELS = ["strong", "good", "basic"]


def load_profile(path=PROFILE_PATH):
    """Return the profile as a dict. Raise ValueError if something is wrong."""
    try:
        profile = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise ValueError(f"profile.yaml is not valid YAML: {error}") from error
    if not isinstance(profile, dict):
        raise ValueError("profile.yaml is empty or has the wrong structure")

    missing = [name for name in SECTIONS if profile.get(name) is None]
    if missing:
        raise ValueError(f"Missing sections: {', '.join(missing)}")

    for skill, level in profile["skills"].items():
        if level not in SKILL_LEVELS:
            raise ValueError(f"Skill '{skill}' has unknown level '{level}'")

    unknown = set(profile["skill_aliases"]) - set(profile["skills"])
    if unknown:
        raise ValueError(f"skill_aliases: {', '.join(sorted(unknown))} is not in 'skills'")

    hours = profile["availability"]["werkstudent_hours_per_week"]
    if not 0 < hours["min"] <= hours["max"]:
        raise ValueError("Werkstudent hours: min must be above 0 and not above max")

    if not isinstance(profile["availability"]["earliest_start"], date):
        raise ValueError("earliest_start must be a date like 2027-01-01")

    if not isinstance(profile["availability"]["full_time_internships"], bool):
        raise ValueError("full_time_internships must be true or false")

    if set(profile["stars"]) != {1, 2, 3, 4, 5}:
        raise ValueError("stars must describe exactly the levels 1 to 5")

    different = set(profile["field_keywords"]) ^ set(profile["fields"])
    if different:
        raise ValueError(f"{', '.join(sorted(different))}: must be in both 'fields' and "
                         "'field_keywords'. To add a search word, put it inside the [...] "
                         "of a field under 'field_keywords' only.")

    drafts = profile["drafts"]
    if not isinstance(drafts.get("automatic"), bool):
        raise ValueError("drafts: automatic must be true or false")
    if drafts.get("min_stars") not in (1, 2, 3, 4, 5):
        raise ValueError("drafts: min_stars must be a number from 1 to 5")
    if not isinstance(drafts.get("max_per_run"), int) or drafts["max_per_run"] < 0:
        raise ValueError("drafts: max_per_run must be a whole number, 0 or more")
    drafts.setdefault("model", "")

    limit = profile["applications"].get("daily_limit")
    if not isinstance(limit, int) or limit < 1:
        raise ValueError("applications: daily_limit must be a whole number, 1 or more")
    days = profile["applications"].setdefault("follow_up_days", 14)
    if not isinstance(days, int) or days < 1:
        raise ValueError("applications: follow_up_days must be a whole number, 1 or more")

    jsearch = profile.setdefault("jsearch", {})  # optional: LinkedIn and other boards through the JSearch API
    jsearch.setdefault("monthly_limit", 180)
    jsearch.setdefault("searches", [])
    if not isinstance(jsearch["monthly_limit"], int) or not 0 <= jsearch["monthly_limit"] <= 200:
        raise ValueError("jsearch: monthly_limit must be a whole number from 0 to 200 (the free plan has 200)")
    if not isinstance(jsearch["searches"], list) or not all(isinstance(text, str) and text.strip()
                                                             for text in jsearch["searches"]):
        raise ValueError("jsearch: searches must be a list of search texts")
    if len(jsearch["searches"]) > 6:
        raise ValueError("jsearch: at most 6 searches, otherwise the 200 free requests do not last a month")

    return profile


def load_watchlist(path=WATCHLIST_PATH):
    """Return the football / sports-tech companies and links."""
    try:
        watchlist = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        for company in watchlist["companies"]:
            company["name"], company["feed"], company["id"]
        for link in watchlist["links"]:
            link["name"], link["url"]
    except yaml.YAMLError as error:
        raise ValueError(f"watchlist.yaml is not valid YAML: {error}") from error
    except (KeyError, TypeError) as error:
        raise ValueError(f"watchlist.yaml: an entry is incomplete ({error})") from error
    return watchlist


def load_applicant(path=APPLICANT_PATH):
    """Return the personal answers for application forms."""
    if not Path(path).is_file():
        raise ValueError("applicant.yaml is missing. Copy applicant.example.yaml and fill it in.")
    try:
        applicant = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        missing = [name for name in APPLICANT_FIELDS if name not in applicant]
        for answer in ("start", "hours", "work_permit"):
            applicant["answers"][answer]["de"], applicant["answers"][answer]["en"]
    except yaml.YAMLError as error:
        raise ValueError(f"applicant.yaml is not valid YAML: {error}") from error
    except (KeyError, TypeError) as error:
        raise ValueError(f"applicant.yaml is incomplete ({error}). Compare it with applicant.example.yaml.") from error
    if missing:
        raise ValueError(f"applicant.yaml: {', '.join(missing)} is missing")
    return applicant


def env_value(name, path=ENV_PATH):
    """A private setting from .env, or "" if it is not there."""
    return (dotenv_values(path).get(name) or "").strip() if Path(path).is_file() else ""


def cv_builder_path(path=ENV_PATH):
    """Return the CV-Builder folder from .env."""
    folder = dotenv_values(path).get("CV_BUILDER_PATH") or ""
    if not folder or not (Path(folder) / "cv_builder.py").is_file():
        raise ValueError("CV_BUILDER_PATH in .env must be the folder that contains cv_builder.py")
    return Path(folder)


def print_summary(profile):
    student = profile["student"]
    hours = profile["availability"]["werkstudent_hours_per_week"]
    print(f"JobRadar profile: {student['degree']}, {student['university']}\n")
    print("Skills")
    for level in SKILL_LEVELS:
        names = [s for s, value in profile["skills"].items() if value == level]
        if names:
            print(f"  {level}: {', '.join(names)}")
    print(f"Fields:     {' > '.join(profile['fields'])}")
    print(f"Languages:  {', '.join(f'{k} {v}' for k, v in profile['languages'].items())}")
    print(f"Available:  from {profile['availability']['earliest_start']}, "
          f"{hours['min']}-{hours['max']} h/week")
    print("Stars")
    for stars in sorted(profile["stars"], reverse=True):
        print(f"  {'★' * stars:<5} {profile['stars'][stars]}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # so ★ prints on Windows
    try:
        print_summary(load_profile())
    except ValueError as error:
        sys.exit(f"Problem in profile.yaml: {error}")
    print("\nprofile.yaml is OK")
