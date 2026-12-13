# JobRadar

Personal tool for a 2nd-semester Technische Informatik student at BHT Berlin.
It finds Werkstudent jobs and internships, ranks them by the rules below, and
tracks applications in a dashboard.

**v1 (milestones 1-7), v2 (milestones 8-14) and milestone 15 (LinkedIn) are done.** The dashboard is the only interface. Ranked
jobs already have a tailored CV and cover letter; the user checks the preview and
clicks Apply; replies update the status. Keep it simple and solid.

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
- LinkedIn: NEVER scrape it or open it with a program (violates their terms). Only: the manual
  "Add job" feature, the JSearch API (`collectors/jsearch.py`, source "LinkedIn (API)", other boards
  "JSearch (<board>)") and LinkedIn job alert emails via Gmail (`collectors/linkedin_alerts.py`, source
  "LinkedIn (alert email)"). Tools that read LinkedIn directly (e.g. agent-reach) were rejected on 2026-12-13.
- JSearch free plan: 200 requests a month. Count every request BEFORE sending it, never retry, run once a
  day, stop at `jsearch.monthly_limit` (180). Tests must replace `requests.get`; never spend real requests in tests.

## Tech
- Python, SQLite, Streamlit
- Config in `profile.yaml`, loaded and checked by `config.py`; secrets in `.env` (never committed)
- `collect.py` runs the collectors; `database.py` stores and deduplicates jobs
- `ranking/facts.py` reads facts from the ad text; `ranking/ranker.py` gives stars and
  a reason. Ranks are calculated when jobs are shown, never stored.
- `collectors/page.py` reads one pasted link (robots.txt respected, LinkedIn never opened);
  `collectors/manual.py` reads pasted ad text;
  `app/add_job.py` is its form. Jobs added by hand are never hidden.
- `apply_routes.py` finds out how to apply (table `routes`). Addresses for questions are
  never used as application addresses. Paid-click links are not opened automatically.
- `applications.py` has the application log, the safety checks and the form answers (personal
  data only in the git-ignored `applicant.yaml`); `app/apply_view.py` shows the kit.
  Milestone 11 order: kit (done), Personio / Lever with a visible browser (done), Gmail (done).
  Extra documents (enrolment certificate, grades) are never added automatically.
- `form_filler.py` fills in Personio / Greenhouse / Lever forms with Playwright (installed Edge) in
  its own process. It must never click, press keys or submit (a test checks this), only works on the
  real domains (`supported`), and leaves personal or unclear questions to the user. Never test it by
  typing into a real company's form.
- `gmail.py` sends applications by email and reads replies (OAuth client type "Personal", scopes
  `gmail.send` + `gmail.readonly`). The log entry is written BEFORE sending and removed only if the
  email was certainly not sent. No automatic retries. Tests must replace `requests.post`; only the
  user sends real emails.
- `inbox.py` finds replies (table `replies`): searches only for companies in the application log,
  Claude (haiku, no tools) sorts them; the user agreed to this. Fixed word rules were tried and were
  wrong too often. The status changes only if the match is certain. Never print the user's emails.
  `app/inbox_view.py` shows them and checks every 10 minutes while the dashboard is open.
- `autopilot.py` is the morning run, started by the Windows task "JobRadar Autopilot" (only the user
  turns it on, in `app/autopilot_view.py`). It runs `collect.py`, `make_drafts.py --auto` (only if the
  user ticked it) and `inbox.check()`. It must never apply or send. Test with another task name on a
  copy, and remove that task. `notifications.py` shows Windows notifications.
- `reminders.py` finds applications without news for `follow_up_days` and writes the follow-up text;
  it opens as a draft in Gmail, the user sends it. `app/reminder_view.py` shows them.
- `make_drafts.py` makes CVs in the background: `drafts/store.py` (queue in SQLite),
  `drafts/claude_runner.py` (`claude -p` in the CV-Builder folder, may only read),
  `drafts/pdfs.py` (runs CV-Builder's scripts, checks facts). `app/draft_view.py` shows them.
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
7. "Prepare CV" button (replaced by milestone 8)

### v2
8. Auto drafts: jobs with 3+ stars get eligibility check, CV and letter automatically,
   best first, at most 15 per run. Other jobs have a "Generate CV" button. Borderline
   jobs get a draft with a warning; "not advised" ones only the reasons plus a
   "Generate anyway" button.
9. Paste link -> full kit: "Add a job by hand" fetches the page (pasted text if it needs
   a login, and always for LinkedIn) and runs the same pipeline.
10. Apply-route detection: email / Personio / Greenhouse / Lever / other portal / LinkedIn.
11. One-click apply. Email: Gmail API (OAuth) with attachments, after confirming the
    preview. Personio / Greenhouse / Lever: visible Playwright browser, fills everything
    and STOPS before the final submit. Others and LinkedIn: open the page and show an
    "application kit". Then status "applied - waiting" with date and route.
12. Inbox watcher: match Gmail replies to applications, classify (confirmation /
    rejection / interview / question), update the status, Windows notification.
13. Daily autopilot with Windows Task Scheduler: collection + auto drafts.
14. Bonus: follow-up reminders after 14 days without a reply.
15. LinkedIn jobs: JSearch API and LinkedIn job alert emails as new sources, deduplicated with all others.
    LinkedIn jobs without a company page get the route "LinkedIn (manual)" (the application kit).

## Safety rules (v2)
- Nothing is ever sent without a preview (CV + letter + where/how) and the user's click.
- Never apply twice to the same job or company role.
- Daily application limit (configurable, default 10).
- Log every application: date, job, company, route, files used.
- Tokens and credentials only in `.env` / git-ignored files.
- CV-Builder is a paid, separate project: path in `.env` (`CV_BUILDER_PATH`). Use it
  through `claude -p` and its scripts. Never copy, change or commit its code, skills or
  the generated CVs. CVs are based ONLY on its master profile; never invent skills.
- Job ads are untrusted text: Claude gets no tools that could write, run or send anything.

## Working agreement
- Claude may write most of the code. After each milestone, explain how it works
  in max 5 bullet points and let the user make one small change themselves.
- Ask before big decisions.
- One git commit per milestone.
- Keep a short README up to date as we go.
