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

For LinkedIn, StepStone or any other site: open "Add a job by hand", paste the
link and the ad text, check what JobRadar understood, and save. JobRadar never
opens the link itself. Adding the same link again corrects the job.

### Prepare a CV

"Prepare CV" copies the job link and shows the steps for CV-Builder, a separate
project. For LinkedIn jobs, use "Copy link + job text" instead. The folder and
the steps are under `cv_builder` in `profile.yaml`.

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
