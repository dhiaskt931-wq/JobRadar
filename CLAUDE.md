# JobRadar

Personal tool for a 2nd-semester Technische Informatik student at BHT Berlin.
It finds Werkstudent jobs and internships, ranks them by the rules below, and
tracks applications in a dashboard.

**v1 scope:** no Claude API, no Gmail, no automatic scheduling. Keep it simple
and solid so v2 can build on it.

## Job rules
- **Field:** jobs must fit the degree: software development, data/AI, embedded
  systems, IT, web, DevOps. Drop everything else.
- **Type:** show BOTH paid jobs (Werkstudent) AND internships (Praktikum,
  Pflichtpraktikum, paid or unpaid).
- **Label** each job: Werkstudent / Praktikum / Pflichtpraktikum / other.
- **Extract when available:** paid/unpaid or salary, part-time or full-time,
  hours per week, start date, duration.
- **Part-time only:** hide full-time internships (`full_time_internships: false`
  in `profile.yaml`). Source labels are unreliable: Werkstudent always counts as
  part-time, and for internships the job text beats the label. Keep jobs that
  offer both, and show "hours not stated" when unknown.
- **Football / sports-tech companies:** 5 stars if the job also fits the degree,
  ranked above the rest. If it fits badly, 4 stars at most. Always show a ⚽
  badge. Only football/sports-tech jobs can get 5 stars.
- **Loose fit:** sports-company jobs matching only `football.loose_fit_keywords`
  get the field "loose fit" (4 stars at most). Fitness tech counts as sports-tech.
- **Location:** 1) Berlin on-site/hybrid, 2) remote at a German company,
  3) remote at a European company. EXCLUDE on-site/hybrid outside Berlin.
  Watch for fake "remote" (e.g. "2 days per week in the office").
  Exception: football/sports-tech jobs may be on-site/hybrid anywhere in Germany
  or Europe, clearly labeled "NOT IN BERLIN".
- **Pflichtpraktikum:** postings that only accept mandatory internships are shown,
  labeled "Pflichtpraktikum only", and ranked normally.
- **Pay:** paid and unpaid rank the same; show the pay when mentioned.
- **IT support/helpdesk:** keep, but rank low.
- **Exclusions:** none. Show all companies and industries.
- **Language:** English preferred. German is fine for daily communication. Flag
  jobs that require fluent/native German for technical work. Limits are set in
  `german_max_stars`: fluent = 3 stars at most, native = 2.

## Sources
- Bundesagentur für Arbeit Jobsuche API
- Arbeitnow API
- Watchlist of football / sports-tech companies (clubs, leagues, sports data,
  sports-tech) whose career pages are checked directly, using Personio /
  Greenhouse / Lever / Ashby feeds where they exist. Research and propose the
  list, verify each careers URL works, and get the user's confirmation BEFORE
  using it. The list in `watchlist.yaml` was confirmed on 2026-12-10; ask before
  adding companies.
- LinkedIn: NEVER scrape it (violates their terms). v1: only the manual
  "Add job" feature. v2: import LinkedIn job alert emails via Gmail.

## Tech
- Python, SQLite, Streamlit
- Config in `profile.yaml`, loaded and checked by `config.py`; secrets in `.env` (never committed)
- `collect.py` runs the collectors; `database.py` stores and deduplicates jobs
- `ranking/facts.py` reads facts from the ad text; `ranking/ranker.py` gives stars and
  a reason. Ranks are calculated when jobs are shown, never stored.
- `collectors/manual.py` reads ads pasted by the user (no downloads);
  `app/add_job.py` is its form. Jobs added by hand are never hidden.
- `app/prepare_cv.py` is the "Prepare CV" window; folder and steps are in `profile.yaml`.
- `app/dashboard.py` is the page, `app/filters.py` its logic. Job texts come from
  strangers: always show them through `escape()` or `readable()`.
- Tests: `.venv\Scripts\python.exe -m unittest` (offline, no network)
- Folders: `collectors/`, `ranking/`, `app/`, `data/` (git-ignored)
- Windows: use `.venv\Scripts\python.exe` (create the venv with `py`)

## Milestones (one at a time, each ends with something visible)
1. Project setup + `profile.yaml` with skills, preferences and star rules
2. Job collectors (Bundesagentur + Arbeitnow), stored in SQLite, deduplicated
3. Football watchlist collector
4. Rule-based ranking: a star score plus a short reason for each job
5. Streamlit dashboard: ranked list, filters (stars, source, location, job type,
   paid/unpaid, part-time/full-time), job details, and a status per job (new /
   interested / applied / rejected / interview) saved in the database
6. "Add job manually": paste a job URL and the description text (e.g. from
   LinkedIn or StepStone). It is parsed, ranked, deduplicated and tracked like
   any other job. Source = "manual (LinkedIn)" etc.
7. "Prepare CV" button: copies the job URL and shows the steps to create the CV
   with the separate CV-Builder project (a different folder; do NOT copy any of
   its code into this repo)

## Working agreement
- Claude may write most of the code. After each milestone, explain how it works
  in max 5 bullet points and let the user make one small change themselves.
- Ask before big decisions.
- One git commit per milestone.
- Keep a short README up to date as we go.
