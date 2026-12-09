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

## Structure

| Path | Purpose |
|---|---|
| `profile.yaml` | My skills, preferences and star rules |
| `config.py` | Loads and checks `profile.yaml` |
| `collectors/` | Fetch jobs from each source |
| `ranking/` | Star score and reason for each job |
| `app/` | Streamlit dashboard |
| `data/` | Local SQLite database (not committed) |

## Status

- [x] 1. Project setup and `profile.yaml`
- [ ] 2. Collectors: Bundesagentur + Arbeitnow
- [ ] 3. Football / sports-tech watchlist
- [ ] 4. Rule-based ranking
- [ ] 5. Dashboard
- [ ] 6. Add job manually
- [ ] 7. Prepare CV button
