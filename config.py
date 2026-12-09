"""Load profile.yaml and check it for mistakes.

Run this file directly to see a summary of your profile.
"""
import sys
from datetime import date
from pathlib import Path

import yaml

PROFILE_PATH = Path(__file__).parent / "profile.yaml"
SECTIONS = [
    "student", "skills", "fields", "low_priority_roles", "languages",
    "availability", "job_types", "pflichtpraktikum", "pay", "location",
    "football", "stars", "exclusions", "field_keywords",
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

    hours = profile["availability"]["werkstudent_hours_per_week"]
    if not 0 < hours["min"] <= hours["max"]:
        raise ValueError("Werkstudent hours: min must be above 0 and not above max")

    if not isinstance(profile["availability"]["earliest_start"], date):
        raise ValueError("earliest_start must be a date like 2027-01-01")

    if not isinstance(profile["availability"]["full_time_internships"], bool):
        raise ValueError("full_time_internships must be true or false")

    if set(profile["stars"]) != {1, 2, 3, 4, 5}:
        raise ValueError("stars must describe exactly the levels 1 to 5")

    if set(profile["field_keywords"]) != set(profile["fields"]):
        raise ValueError("field_keywords must have one entry for each item in fields")

    return profile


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
