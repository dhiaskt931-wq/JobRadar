# 📡 JobRadar

A personal assistant for finding student jobs. JobRadar collects Werkstudent jobs and internships,
ranks them against my profile, prepares a tailored CV and cover letter, helps me apply and tracks the replies,
all in one local dashboard.

**A human stays in control: nothing is ever sent without a preview and my click.**

I built it as a Technische Informatik student at BHT Berlin, for my own job search, with AI-assisted development
(Claude Code).

![Dashboard with ranked jobs](docs/screenshots/dashboard.png)

## Features

- **Collects jobs** from the Bundesagentur für Arbeit, [Arbeitnow](https://www.arbeitnow.com), the career pages of
  football and sports-tech companies, **LinkedIn** and other job boards (through the JSearch API) and LinkedIn job alert
  emails, and removes duplicates across all of them
- **Ranks every job** with 1 to 5 stars and a short reason, using clear rules instead of a black box
- **Reads the facts** from the ad: pay, hours per week, start date, German level, "remote" that is not really remote
- **Writes a tailored CV and cover letter** with Claude, based only on a fixed master profile, and warns about
  claims that are not in it
- **Detects how to apply**: email, Personio, Greenhouse, Lever, LinkedIn or another portal
- **Helps to apply**: sends emails with Gmail after confirmation, or fills in a form in a visible browser and stops
- **Finds replies** in Gmail, sorts them (confirmation, rejection, interview, question) and updates the status
- **Runs every day** with Windows Task Scheduler, and reminds me of applications without an answer

## Screenshots

All names, companies and addresses in the pictures are invented.

| Open jobs, summary and tabs | Important replies first | Preview before an application is sent |
|---|---|---|
| [![Dashboard](docs/screenshots/dashboard.png)](docs/screenshots/dashboard.png) | [![Replies](docs/screenshots/replies.png)](docs/screenshots/replies.png) | [![Apply window](docs/screenshots/apply.png)](docs/screenshots/apply.png) |

## How it works

```mermaid
flowchart TD
    A[Job sources] --> B[(SQLite<br>without duplicates)]
    B --> C[Rule-based<br>ranking]
    C --> D[Dashboard]
    D --> E[CV and letter<br>with Claude]
    E --> F{{I check<br>the preview}}
    F -->|my click| G[Email with Gmail]
    F -->|my click| H[Form filled in,<br>I submit it]
    G --> I[Replies and<br>reminders]
    H --> I
    I --> D
```

### Human in the loop: the safety rules

| Rule | How it is enforced |
|---|---|
| Nothing is sent without me | "Send application" works only after I tick "I checked the CV, the letter, the address and the text" |
| Forms are never submitted | The form filler contains no code that clicks, presses keys or submits, and a test checks this |
| No double applications | The same role at the same company is blocked |
| Daily limit | 20 applications per day (`daily_limit` in `profile.yaml`) |
| Everything is logged | Date, job, company, route and a copy of the files, stored only on my computer |
| No invented skills | Claude may use only the master profile. A separate check shows warnings, and I read every CV |
| Job ads are untrusted | Claude can only read files while it handles an ad: no commands, no internet, no writing |
| The autopilot only prepares | It collects, checks replies and reminds. It never applies and never sends an email |
| Websites are respected | LinkedIn is never opened or scraped: its jobs come from the JSearch API and from LinkedIn's own alert emails. robots.txt is followed for pasted links |
| Free plans stay free | JSearch requests are counted before they are sent, run once a day, never retried, and stop at 180 of the 200 free requests a month |

### Ranking

| Stars | Meaning |
|---|---|
| 5 | Football / sports-tech job that fits my degree |
| 4 | Strong skill match in Berlin, no fluent German required |
| 3 | Good match, or strong match with one weakness |
| 2 | Weak match, native-level German required, or IT support |
| 1 | Barely fits |

Skills, locations, languages and all other rules are in `profile.yaml`. Changes take effect immediately.

## Tech stack

| Area | Used |
|---|---|
| Language and storage | Python, SQLite |
| Dashboard | Streamlit |
| AI | Claude Code without a chat window (`claude -p`), with structured JSON answers |
| Email | Gmail API with OAuth 2.0 |
| More job boards | JSearch API (LinkedIn, Indeed and others through Google for Jobs) |
| Forms | Playwright with Microsoft Edge |
| Automation | Windows Task Scheduler and Windows notifications |
| Tests | `unittest`, all offline |

## Setup (Windows, PowerShell)

You need Windows 10 or 11 and Python (developed with 3.14). Microsoft Edge is needed to fill in forms, and
[Claude Code](https://claude.com/claude-code) to make CVs and sort replies.

**1. Install**

```powershell
git clone https://github.com/dhiaskt931-wq/JobRadar.git
cd JobRadar
py -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**2. Add your profile.** Change `profile.yaml` to your skills and wishes, then check it:

```powershell
.venv\Scripts\python.exe config.py
```

**3. Add your private settings.** Both new files are ignored by git:

```powershell
Copy-Item .env.example .env
Copy-Item applicant.example.yaml applicant.yaml
```

- `.env`: set `CV_BUILDER_PATH` to your CV-Builder folder (see below)
- `applicant.yaml`: your name, address and standard answers for application forms

**4. Collect jobs and open the dashboard**

```powershell
.venv\Scripts\python.exe collect.py
.venv\Scripts\python.exe -m streamlit run app/dashboard.py
```

The dashboard opens in your browser, only on your computer. Stop it with `Ctrl + C`.

### CV-Builder (optional)

CVs and letters are made by CV-Builder, a separate, paid project. **It is not part of this repository**, and
JobRadar only calls it in its own folder. Without it, collecting, ranking, filters and tracking still work, but
"Generate CV" and the "Apply" window do not.

### LinkedIn jobs (optional)

**JSearch API** (LinkedIn and other job boards, free plan with 200 requests a month):

1. Sign up at https://app.openwebninja.com and subscribe to **JSearch** with the free plan.
2. Copy your API key and add it to `.env`: `JSEARCH_API_KEY=your-key`
   (a key from RapidAPI also works: then add `JSEARCH_PROVIDER=rapidapi`).
3. The searches are under `jsearch` in `profile.yaml`: each one is one request a day, so 5 searches use about 150
   requests a month. The dashboard shows how many were used.

**LinkedIn job alert emails** (needs Gmail, see below): on LinkedIn, search for a job, turn on **Set alert** and choose
email. JobRadar reads these emails and adds the jobs as "LinkedIn (alert email)". The emails have no ad text, so these
jobs rank low at first: open the job on LinkedIn and paste the text with the link under "Add a job by hand".

LinkedIn jobs where you apply on LinkedIn get the route "LinkedIn (manual)": the Apply window shows your PDFs and answers,
and you apply on LinkedIn yourself. If the company has its own application page, JobRadar uses that one.

### Connect Gmail (optional)

Needed to send applications by email and to find replies. Use the Google account from your CV.

1. Create a project named `JobRadar`: https://console.cloud.google.com/projectcreate
2. Enable the Gmail API: https://console.cloud.google.com/apis/library/gmail.googleapis.com
3. Set up the login as **Personal**: https://console.cloud.google.com/auth/overview/personal
   (only your own account can use it, so Google needs no review)
4. Create a client with the type **Desktop app** and download the JSON file:
   https://console.cloud.google.com/auth/clients
5. In the dashboard open "Gmail: not connected", add the file and click "Connect Gmail".

Try "Send a test to myself" first. JobRadar may send and read emails, but not change or delete them.
Remove the access any time: https://myaccount.google.com/connections

## Using it

- **Summary bar:** new jobs since your last visit, jobs ready to apply, applications today and important replies.
- **Tabs:** "Open" (jobs you have not acted on), "New today", "Ready to apply" (CV and letter done), "Applied" (with
  reminders and your rejections), "Replies & interviews", "All jobs" and "Archived".
- **Statuses:** new, interested, applied (✅ "applied – confirmed" once the company confirms), interview, rejected, and
  three archive statuses: not available, problem (with a note about what is wrong) and not interested. Change the status
  in "Archived" to bring a job back.
- **Replies:** interview invitations and questions are shown first, rejections smaller below them, and confirmations
  only as a number with a closed list.

- **Add a job by hand:** paste a link, and JobRadar reads the page and makes the CV and the letter. For LinkedIn and
  sites that refuse programs (such as StepStone), paste the ad text as well.
- **CVs:** "Generate CV" makes one, "Make CVs" makes them for the best jobs. ⚠ means: look closely. This uses your normal
  Claude login and counts towards its limits. Settings are under `drafts` in `profile.yaml`.
- **Apply:** opens your PDFs, the route and answers to copy. For Personio, Greenhouse and Lever, "Fill in the form for me"
  opens Edge with your details filled in and lists what is still missing. You check it and click send.
  If you applied outside JobRadar, click "I applied" so it is logged.
- **Replies:** checked every 10 minutes while the dashboard is open. If JobRadar is not sure, it asks you.
- **Reminders:** after 14 days without an answer (`follow_up_days`), "Write in Gmail" opens a prepared follow-up email.
- **Autopilot:** choose a time in the dashboard. The computer must be on and you must be logged in; a missed run starts later.
  If you move the folder, turn it off first and on again afterwards.

## Privacy

JobRadar has no server of its own. The database, CVs, application log and Gmail token stay in `data/` on your computer;
`data/`, `.env` and `applicant.yaml` are ignored by git. JSearch gets only the search texts from `profile.yaml`.
Two things leave it for Claude: the job ad together with your
master profile when a CV is made, and the subject and text of emails that mention a company you applied to.
The rest of your inbox is not read.

## Tests

```powershell
.venv\Scripts\python.exe -m unittest
```

186 tests run offline. They never send an email, never call an API and never open a real application form.

## Project structure

| Path | Purpose |
|---|---|
| `profile.yaml`, `watchlist.yaml`, `config.py` | Skills, rules and companies, and the code that checks them |
| `collect.py`, `collectors/` | Fetch jobs from each source (`jsearch.py`, `linkedin_alerts.py` for LinkedIn) |
| `database.py` | SQLite storage and deduplication |
| `ranking/` | Facts from the ad text, stars and reasons |
| `make_drafts.py`, `drafts/` | CVs and letters with Claude and CV-Builder |
| `apply_routes.py`, `applications.py` | How to apply, application log and safety checks |
| `form_filler.py`, `gmail.py` | Fill in forms, send and read emails |
| `inbox.py`, `reminders.py`, `autopilot.py` | Replies, follow-ups and the daily run |
| `app/` | Streamlit dashboard |
| `tests/` | Offline tests |
