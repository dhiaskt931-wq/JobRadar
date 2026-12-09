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
.venv\Scripts\python.exe collect.py --list   # show every stored job
.venv\Scripts\python.exe collect.py --links  # sports companies to check by hand
```

Job listings come from the Bundesagentur für Arbeit,
[Arbeitnow](https://www.arbeitnow.com) and the career pages of the football and
sports-tech companies in `watchlist.yaml`. Their jobs get a ⚽ badge.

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
- [ ] 4. Rule-based ranking
- [ ] 5. Dashboard
- [ ] 6. Add job manually
- [ ] 7. Prepare CV button
