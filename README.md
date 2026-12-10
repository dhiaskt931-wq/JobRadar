# JobRadar

Finds Werkstudent jobs and internships for me, ranks them by my rules, and
tracks my applications in a dashboard.

## Setup (Windows, PowerShell)

```powershell
py -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Configure

Edit `profile.yaml` (skills, preferences, star rules), then check it:

```powershell
.venv\Scripts\python.exe config.py
```

## Collect jobs

```powershell
.venv\Scripts\python.exe collect.py          # fetch new jobs (takes 1-2 minutes)
.venv\Scripts\python.exe collect.py --list   # show every stored job, best first
.venv\Scripts\python.exe collect.py --links  # sports companies to check by hand
```

Job listings come from the Bundesagentur für Arbeit,
[Arbeitnow](https://www.arbeitnow.com) and the career pages of the football and
sports-tech companies in `watchlist.yaml`. Their jobs get a ⚽ badge.

## Dashboard

```powershell
.venv\Scripts\python.exe -m streamlit run app/dashboard.py
```

Opens in the browser, only on this computer. Filter the ranked list, read the
details and set a status per job. "Collect new jobs" fetches new ones, and ✨ marks
everything found since your last visit. Stop it with `Ctrl + C` in the terminal.

### Add a job by hand

Open "Add a job by hand", paste the link and click "Add job". JobRadar reads the
page, saves the job and makes the CV and the letter. If the page is unclear, you
check the fields first. LinkedIn is never opened, and some sites (such as
StepStone) refuse programs: paste the ad text there as well. Adding the same link
again corrects the job.

### CVs and cover letters

JobRadar uses a separate CV-Builder project (not part of this repository) and
Claude Code to write a CV and a cover letter for a job. One-time setup: copy
`.env.example` to `.env` and enter the CV-Builder folder.

- "Generate CV" makes both for one job. "Make CVs" does it for the best jobs.
- "CV ready" opens the preview, the downloads and the assessment. ⚠ means: look closely.
- `drafts` in `profile.yaml` sets the minimum stars, the limit per run and whether
  drafts start automatically after collecting.
- It uses your normal Claude login, so it counts towards your usage limits.

The files are in `data/applications/`, and `data/drafts.log` shows what happened.
Nothing is ever sent.

### How to apply

Every job shows its route: an email address, Personio, Greenhouse, Lever, LinkedIn
or another portal. New jobs are checked after collecting; `python apply_routes.py`
checks them by hand. An email address counts only if the ad asks for applications
there; other addresses are shown as "Contact" in the details.

### Apply

One-time setup: copy `applicant.example.yaml` to `applicant.yaml` and fill it in (it
stays private). "Apply" opens the application kit: your PDFs, the link to the form and
answers to copy. JobRadar sends nothing itself. After sending, click "I applied": the
date, route and a copy of the files are saved, and the list is under "My applications".

For Personio, Greenhouse and Lever there is also "Fill in the form for me": a visible
Microsoft Edge window opens with your details and PDFs filled in. A yellow note lists what
you still have to answer (e.g. date of birth, consent). You check it and click send yourself.

It stops you from applying twice for the same role and at `daily_limit` in `profile.yaml`.

### Connect Gmail (once)

Needed to send applications by email and to find replies. Use the Google account from your CV.

1. Create a project named `JobRadar`: https://console.cloud.google.com/projectcreate
2. Enable the Gmail API: https://console.cloud.google.com/apis/library/gmail.googleapis.com
3. Set up the login as **Personal**: https://console.cloud.google.com/auth/overview/personal
   (only your own account can use it, so Google needs no review)
4. Create a client with the type **Desktop app** and download the JSON file:
   https://console.cloud.google.com/auth/clients
5. In the dashboard open "Gmail: not connected", add the file and click "Connect Gmail".

Try "Send a test to myself" first. The login file and token stay in `data/gmail/` (private).
JobRadar may send and read emails, but not change or delete them. It sends only after you tick the
check box and click "Send application". Remove the access any time: https://myaccount.google.com/connections

### Replies

While the dashboard is open, JobRadar checks Gmail every 10 minutes for emails that mention a company
you applied to. Claude sorts them (confirmation, rejection, interview, question), so the subject and
text of these emails go to Claude; the rest of your inbox is not read. A clear rejection or invitation
updates the status, and Windows shows a notification. If JobRadar is not sure, it asks you. Wrong?
Choose the right kind under "Replies" and click "Save". Please check your spam folder yourself.

### Reminders

If a company has not answered for 14 days (`follow_up_days` in `profile.yaml`), the dashboard shows the
application under "No answer" and the autopilot mentions it once. "Write in Gmail" opens a prepared
follow-up email that you check and send yourself. Then click "I asked" (the days start again) or
"Stop waiting" (status "rejected").

### Autopilot

Turn it on under "Autopilot" in the dashboard and choose a time. Windows Task Scheduler then runs
`autopilot.py` every day: it collects jobs, checks for replies and shows one notification. Making CVs
is a separate check box (at most `max_per_run` per day). It never applies and never sends emails.
The computer must be on and you must be logged in; a missed run starts later. The log is in
`data/autopilot.log`. If you move the JobRadar folder, turn it off first and on again afterwards.

## Ranking

| Stars | Meaning |
|---|---|
| 5 | Football / sports-tech job that fits my degree |
| 4 | Strong skill match in Berlin, no fluent German required |
| 3 | Good match, or strong match with one weakness |
| 2 | Weak match, native-level German required, or IT support |
| 1 | Barely fits |

Every job also shows a short reason. Skills, German limits and other rules are in
`profile.yaml` and take effect immediately, without collecting again.

## Test

```powershell
.venv\Scripts\python.exe -m unittest
```

## Structure

| Path | Purpose |
|---|---|
| `profile.yaml` | My skills, preferences and star rules |
| `watchlist.yaml` | Football / sports-tech companies to check |
| `config.py` | Loads and checks `profile.yaml` |
| `collect.py` | Runs all collectors |
| `database.py` | SQLite storage and deduplication |
| `tests/` | Offline tests |
| `collectors/` | Fetch jobs from each source |
| `ranking/` | Star score and reason for each job |
| `app/` | Streamlit dashboard |
| `data/` | Local SQLite database (not committed) |

## Status

- [x] 1. Project setup and `profile.yaml`
- [x] 2. Collectors: Bundesagentur + Arbeitnow
- [x] 3. Football / sports-tech watchlist
- [x] 4. Rule-based ranking
- [x] 5. Dashboard
- [x] 6. Add job manually
- [x] 7. Prepare CV button

### v2

- [x] 8. Automatic CV and cover letter drafts
- [x] 9. Paste a link and get the full kit
- [x] 10. Detect how to apply
- [ ] 11. One-click apply, always with a preview first
- [ ] 12. Inbox watcher and notifications
- [ ] 13. Daily autopilot
- [ ] 14. Follow-up reminders
