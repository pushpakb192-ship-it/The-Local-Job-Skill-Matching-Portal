# LocalMatch — Local Job & Skill Management Portal

A full working educational **Python Flask + SQLite + HTML/CSS/JavaScript** job portal for college projects. It includes employer and job seeker accounts, local searches, job posting, applications, a dashboard, and an **85% required / 15% bonus skill matching** formula.

## 1. Start the project (Windows 11)

1. Download and extract the ZIP file.
2. Install **Python 3.10 or newer** from python.org, and enable **Add Python to PATH** if asked.
3. Open the `LocalMatch` folder.
4. Double-click **`start_windows.bat`**. The first run requires internet for Flask installation.
5. In a browser open **http://127.0.0.1:5000**.
6. Keep the command window open while using the website. Press `Ctrl+C` to stop it.

If Windows blocks the script, open a Command Prompt in the folder and run:

```cmd
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe app.py
```

If `py` is unavailable, use `python` instead.

### macOS / Linux

```bash
sh start_mac_linux.sh
```

Or manually:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

## 2. Demo logins

| Role | Email | Password |
|---|---|---|
| Job seeker | `student@localmatch.demo` | `Demo@1234` |
| Employer | `employer@localmatch.demo` | `Demo@1234` |

**Important:** The starter data contains **15 fictional job listings**, not real job offers. Demo passwords are public so **do not deploy this demo publicly** without removing demo accounts and configuring a production server, HTTPS, secrets, and stronger operational controls. You can also register fresh accounts yourself.

## 3. Features

**Job seekers**
- Search by title, company, keyword, skills, salary and job type.
- Find jobs near a town/city/PIN code or use browser GPS (permission required).
- Filter jobs by radius (10–250 km) and sort by nearest, newest, salary or best match.
- Create an account, save profile skills, and submit a cover note when applying.
- Track application status: Pending, Reviewed, Shortlisted or Rejected.

**Employers**
- Create an account and publish job listings with title, city, job type, work mode, salary and required/bonus skills.
- Edit, close and reopen their own job listings.
- Review candidate names, profile skills, cover notes and change application statuses.

**Implementation**
- Flask routes, role-based authorization, session authentication, hashed passwords and CSRF-protected forms.
- SQLite database created automatically in `instance/localmatch.db`.
- Haversine straight-line distance (not road or driving distance).
- Skill matching: when bonus skills are present, `match = 85% × required-skills coverage + 15% × bonus-skills coverage`. If no bonus skills are listed, match is based entirely on required skills. Skill names are compared case-insensitively and exactly after trimming.
- Salary stored as normalized **estimated monthly INR**. Yearly is divided by 12; weekly multiplied by 52/12; daily multiplied by 26. Salary range filtering uses the maximum of the offered range, so a job remains visible if its range reaches your salary threshold.
- Built-in location coordinates for Tiptur, Tumakuru, Bengaluru, Mysuru, Hassan, Arsikere, Shivamogga, Mandya, Chikkamagaluru and Davanagere.
- Other Indian locations are requested **only on search/post** from OpenStreetMap's **Nominatim** geocoding service (requires internet); requests are cached and rate-limited to at most one per second.

### External geocoding note

This local project uses OpenStreetMap Nominatim for manual location queries. Follow its usage policy if changing or publishing the project: https://operations.osmfoundation.org/policies/nominatim/ . The application is designed for light individual demo usage, not bulk requests. Attribution appears in the website footer.

## 4. Project files

```text
LocalMatch/
├── app.py                    # Flask routes, matching, auth, database setup
├── requirements.txt
├── start_windows.bat         # One-click Windows startup
├── start_mac_linux.sh       # macOS/Linux startup
├── templates/
│   ├── base.html
│   ├── index.html
│   ├── auth.html
│   ├── job_detail.html
│   ├── job_form.html
│   ├── dashboard_employer.html
│   ├── dashboard_seeker.html
│   ├── profile.html
│   └── error.html
├── static/
│   ├── style.css
│   └── app.js
└── tests/
    └── test_localmatch.py
```

The `instance/` folder (created at first run) stores your local SQLite database and a secret key. **Do not delete it if you want to keep your accounts, listings or applications.**

## 5. API endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/health` | Basic health check |
| GET | `/api/jobs` | Search/filter/sort jobs; returns JSON |
| GET | `/api/geocode?place=Tiptur` | Convert an Indian city/PIN to coordinates |
| GET | `/jobs/<id>` | View a job |
| POST | `/jobs/<id>/apply` | Apply (logged-in seeker, CSRF form) |
| GET/POST | `/jobs/new` | Post job (employer) |
| GET/POST | `/jobs/<id>/edit` | Edit owned job (employer) |
| POST | `/jobs/<id>/toggle` | Open/close owned job (employer) |
| POST | `/applications/<id>/status` | Change owned application status (employer) |

Example: http://127.0.0.1:5000/api/jobs?q=python&job_type=Internship

## 6. Run tests

When Flask is installed:

```bash
python -m unittest discover -s tests -v
```

The tests use a temporary database, so they do **not** change your real project records.

## 7. If the website does not open

- Make sure the terminal still shows `Running on http://127.0.0.1:5000`.
- Open `http://127.0.0.1:5000` **on the same computer** (not from your phone).
- Check that you have installed Flask into the Python environment running `app.py`.
- If port 5000 is already busy, on Windows Command Prompt run `set PORT=5050` then `python app.py`; on macOS/Linux run `PORT=5050 python app.py`. Visit `http://127.0.0.1:5050`.
- If a non-sample town cannot be found, try a built-in town, or connect to the internet for new town/PIN lookups.

## 8. Security and use

This is a local prototype for learning and academic demonstration. It is **not a production hiring service**. In particular it has no email confirmation, password-reset flow, spam protection, moderation, verified employers, file uploads, or production deployment setup. Never share actual resumes, IDs, or sensitive personal details in demo applications.

**Tech stack:** Python, Flask, SQLite, Jinja2, HTML5, vanilla CSS and JavaScript. No frontend package manager or paid API key required.
