"""LocalMatch: a beginner-friendly Flask + SQLite local jobs portal.

Run: python app.py
Demo accounts are for LOCAL development only; read README.md before deploying.
"""
from __future__ import annotations

import hmac
import math
import os
import re
import secrets
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import json
from datetime import datetime, timezone
from functools import wraps
from pathlib import Path
from typing import Optional

from flask import (
    Flask, abort, flash, g, jsonify, redirect, render_template, request,
    session, url_for
)
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = Path(__file__).resolve().parent
app = Flask(__name__, instance_relative_config=True)
Path(app.instance_path).mkdir(parents=True, exist_ok=True)

secret_file = Path(app.instance_path) / '.secret_key'
if not os.getenv('SECRET_KEY') and not secret_file.exists():
    secret_file.write_text(secrets.token_hex(32), encoding='utf-8')
    try:
        secret_file.chmod(0o600)
    except OSError:
        pass
app.config.update(
    SECRET_KEY=os.getenv('SECRET_KEY') or secret_file.read_text(encoding='utf-8').strip(),
    DATABASE=os.getenv('LOCALMATCH_DB') or str(Path(app.instance_path) / 'localmatch.db'),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
    MAX_CONTENT_LENGTH=1 * 1024 * 1024,
)

JOB_TYPES = ('Full-time', 'Part-time', 'Internship', 'Contract')
WORK_MODES = ('On-site', 'Hybrid', 'Remote')
STATUSES = ('Pending', 'Reviewed', 'Shortlisted', 'Rejected', 'Hired')

# Offline lookup covers sample jobs and common student search areas.
# For other Indian towns / PIN codes, geocoding uses OSM Nominatim on demand.
KNOWN_PLACES = {
    'tiptur': (13.2580, 76.4780, 'Tiptur, Karnataka'),
    'tumakuru': (13.3392, 77.1010, 'Tumakuru, Karnataka'),
    'tumkur': (13.3392, 77.1010, 'Tumakuru, Karnataka'),
    'bengaluru': (12.9716, 77.5946, 'Bengaluru, Karnataka'),
    'bangalore': (12.9716, 77.5946, 'Bengaluru, Karnataka'),
    'mysuru': (12.2958, 76.6394, 'Mysuru, Karnataka'),
    'mysore': (12.2958, 76.6394, 'Mysuru, Karnataka'),
    'hassan': (13.0068, 76.0996, 'Hassan, Karnataka'),
    'arsikere': (13.3137, 76.2574, 'Arsikere, Karnataka'),
    'shivamogga': (13.9299, 75.5681, 'Shivamogga, Karnataka'),
    'shimoga': (13.9299, 75.5681, 'Shivamogga, Karnataka'),
    'mandya': (12.5238, 76.8958, 'Mandya, Karnataka'),
    'chikkamagaluru': (13.3161, 75.7720, 'Chikkamagaluru, Karnataka'),
    'davanagere': (14.4644, 75.9218, 'Davanagere, Karnataka'),
}
_geo_lock = threading.Lock()
_last_geo_request = 0.0


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')


def get_db() -> sqlite3.Connection:
    if 'db' not in g:
        db_path = Path(app.config['DATABASE'])
        db_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(str(db_path), timeout=15)
        connection.row_factory = sqlite3.Row
        connection.execute('PRAGMA foreign_keys=ON')
        g.db = connection
    return g.db


@app.teardown_appcontext
def close_db(error=None):
    db = g.pop('db', None)
    if db is not None:
        db.close()


def split_skills(value: str | None) -> list[str]:
    seen = set()
    result = []
    for item in re.split(r'[,;\n]+', value or ''):
        item = item.strip()
        if item and item.casefold() not in seen:
            seen.add(item.casefold())
            result.append(item[:40])
    return result[:20]


def match_percentage(required: list[str], bonus: list[str], user_skills: list[str]) -> Optional[int]:
    if not user_skills:
        return None
    owned = {s.casefold().strip() for s in user_skills}
    required_score = sum(s.casefold() in owned for s in required) / len(required) if required else 1.0
    if not bonus:
        return int(100 * required_score + 0.50000001)
    bonus_score = sum(s.casefold() in owned for s in bonus) / len(bonus)
    return int(100 * (0.85 * required_score + 0.15 * bonus_score) + 0.50000001)


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return round(2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a)), 1)


def monthly_salary(value: int, period: str) -> int:
    if period == 'Yearly':
        return round(value / 12)
    if period == 'Weekly':
        return round(value * 52 / 12)
    if period == 'Daily':
        return round(value * 26)
    return value


def format_inr(value: int | float | None) -> str:
    if value is None:
        return 'Not specified'
    n = str(int(value))
    if len(n) <= 3:
        return '₹' + n
    tail, head = n[-3:], n[:-3]
    chunks = []
    while len(head) > 2:
        chunks.insert(0, head[-2:])
        head = head[:-2]
    if head:
        chunks.insert(0, head)
    return '₹' + ','.join(chunks + [tail])


app.jinja_env.filters['inr'] = format_inr
app.jinja_env.filters['skills'] = split_skills


def init_db(seed=True):
    db = get_db()
    db.executescript('''
    CREATE TABLE IF NOT EXISTS users (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      name TEXT NOT NULL,
      email TEXT NOT NULL COLLATE NOCASE UNIQUE,
      password_hash TEXT NOT NULL,
      role TEXT NOT NULL CHECK(role IN ('seeker', 'employer')),
      company TEXT NOT NULL DEFAULT '',
      skills TEXT NOT NULL DEFAULT '',
      bio TEXT NOT NULL DEFAULT '',
      created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS jobs (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      employer_id INTEGER NOT NULL REFERENCES users(id),
      title TEXT NOT NULL,
      company TEXT NOT NULL,
      description TEXT NOT NULL,
      city TEXT NOT NULL,
      lat REAL NOT NULL,
      lon REAL NOT NULL,
      job_type TEXT NOT NULL,
      work_mode TEXT NOT NULL,
      salary_min INTEGER NOT NULL,
      salary_max INTEGER NOT NULL,
      required_skills TEXT NOT NULL DEFAULT '',
      bonus_skills TEXT NOT NULL DEFAULT '',
      active INTEGER NOT NULL DEFAULT 1,
      created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS applications (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      job_id INTEGER NOT NULL REFERENCES jobs(id),
      seeker_id INTEGER NOT NULL REFERENCES users(id),
      cover_note TEXT NOT NULL DEFAULT '',
      status TEXT NOT NULL DEFAULT 'Pending',
      created_at TEXT NOT NULL,
      UNIQUE(job_id, seeker_id)
    );
    CREATE TABLE IF NOT EXISTS geocode_cache (
      query TEXT PRIMARY KEY,
      latitude REAL NOT NULL,
      longitude REAL NOT NULL,
      display_name TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_jobs_active ON jobs(active, created_at);
    CREATE INDEX IF NOT EXISTS idx_apps_job ON applications(job_id);
    ''')
    db.commit()
    if not seed or db.execute('SELECT COUNT(*) FROM users').fetchone()[0]:
        return
    now = utc_now()
    pwd = generate_password_hash('Demo@1234')
    with db:
        employer = db.execute('''INSERT INTO users
            (name, email, password_hash, role, company, created_at)
            VALUES (?, ?, ?, 'employer', ?, ?)''',
            ('Demo Employer', 'employer@localmatch.demo', pwd, 'LocalMatch Demo Partners', now)).lastrowid
        db.execute('''INSERT INTO users
            (name, email, password_hash, role, skills, bio, created_at)
            VALUES (?, ?, ?, 'seeker', ?, ?, ?)''',
            ('Demo Student', 'student@localmatch.demo', pwd,
             'Python, HTML, CSS, JavaScript, SQL, Communication',
             'Second-year CSE student exploring local opportunities.', now))
        # All listings are fictional. This is clearly identified in the interface.
        samples = [
            ('Junior Python Developer','Tiptur','Full-time','On-site',18000,28000,'Python, SQL, Flask','Git, HTML',
             'Help build a small business management system with Python and SQLite. Beginners with projects are welcome.'),
            ('Digital Marketing Intern','Tumakuru','Internship','Hybrid',7000,12000,'Communication, Social Media','Canva, Excel',
             'Support social media campaigns, write content and track campaign performance.'),
            ('Web Development Intern','Bengaluru','Internship','Remote',12000,22000,'HTML, CSS, JavaScript','React, Git',
             'Build responsive pages and collaborate with developers on frontend enhancements.'),
            ('Customer Support Associate','Tiptur','Part-time','On-site',9000,15000,'Communication, Kannada','Excel, Customer Service',
             'Answer customer questions and maintain simple daily support records.'),
            ('Data Entry Assistant','Hassan','Part-time','On-site',10000,17000,'Typing, Excel','SQL, Communication',
             'Maintain accurate digital records and help organize routine administrative tasks.'),
            ('Cybersecurity Trainee','Bengaluru','Internship','Hybrid',13000,23000,'Networking, Linux, Python','Cybersecurity, SQL',
             'Learn incident triage, security fundamentals and log monitoring under supervision.'),
            ('UI Design Assistant','Mysuru','Part-time','Hybrid',11000,19000,'Figma, HTML','CSS, Canva',
             'Design simple page layouts and improve the usability of local business websites.'),
            ('Retail Operations Coordinator','Arsikere','Full-time','On-site',14000,23000,'Communication, Excel','Sales, Kannada',
             'Coordinate store inventory, manage records and support day-to-day operations.'),
            ('Java Developer Trainee','Shivamogga','Full-time','On-site',16000,26000,'Java, SQL','Git, HTML',
             'Assist the engineering team with small Java features and database integration.'),
            ('Content Writing Intern','Mandya','Internship','Remote',6000,11000,'Writing, Communication','SEO, Canva',
             'Prepare clear articles and short marketing copy for community-focused projects.'),
            ('Local Sales Executive','Chikkamagaluru','Full-time','On-site',15000,25000,'Sales, Communication','Excel, Kannada',
             'Connect with customers, explain services, and maintain lead follow-up notes.'),
            ('Junior Data Analyst','Mysuru','Full-time','Hybrid',22000,35000,'Excel, SQL, Python','Power BI, Statistics',
             'Clean datasets, produce weekly reports and assist with basic dashboards.'),
            ('QA Testing Intern','Davanagere','Internship','Remote',8000,15000,'Testing, Communication','Python, Git',
             'Test new web features, reproduce bugs and document results for developers.'),
            ('Community Project Assistant','Tumakuru','Part-time','On-site',9000,14000,'Communication, Kannada','Excel, Writing',
             'Help coordinate events, maintain participant information and create weekly summaries.'),
            ('Frontend Developer','Bengaluru','Full-time','Hybrid',26000,42000,'HTML, CSS, JavaScript','React, Git',
             'Develop accessible and performant web interfaces for a growing product team.'),
        ]
        for title, city, job_type, mode, salary_min, salary_max, required, bonus, desc in samples:
            lat, lon, canonical_city = KNOWN_PLACES[city.casefold()]
            db.execute('''INSERT INTO jobs
                (employer_id, title, company, description, city, lat, lon,
                 job_type, work_mode, salary_min, salary_max, required_skills,
                 bonus_skills, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                (employer, title, 'LocalMatch Demo Partners', desc, canonical_city,
                 lat, lon, job_type, mode, salary_min, salary_max,
                 required, bonus, now))


def make_csrf_token():
    if '_csrf' not in session:
        session['_csrf'] = secrets.token_urlsafe(32)
    return session['_csrf']


@app.context_processor
def inject_context():
    return {
        'csrf_token': make_csrf_token,
        'current_user': current_user(),
        'job_types': JOB_TYPES,
        'work_modes': WORK_MODES,
    }


@app.before_request
def check_csrf():
    if request.method in ('POST', 'PUT', 'PATCH', 'DELETE'):
        expected = session.get('_csrf', '')
        actual = request.form.get('_csrf', '') or request.headers.get('X-CSRF-Token', '')
        if not expected or not hmac.compare_digest(expected, actual):
            abort(400, description='Invalid security token. Refresh the page and try again.')


def current_user():
    uid = session.get('user_id')
    if not uid:
        return None
    return get_db().execute('SELECT * FROM users WHERE id=?', (uid,)).fetchone()


def login_required(role=None):
    def decorator(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            user = current_user()
            if not user:
                flash('Please sign in to continue.', 'info')
                return redirect(url_for('login'))
            if role and user['role'] != role:
                abort(403)
            return f(*args, **kwargs)
        return wrapper
    return decorator


def normalize_query(value: str):
    text = re.sub(r'\s+', ' ', value or '').strip()
    if len(text) > 90:
        raise ValueError('Please use a shorter place name or PIN code.')
    return text


def resolve_location(place: str):
    """Offline known-city lookup, then cached + throttled Nominatim query.

    No calls are made while typing; only when the user submits a location.
    """
    global _last_geo_request
    place = normalize_query(place)
    if not place:
        raise ValueError('Enter a town, city, or Indian PIN code.')
    key = place.casefold().replace(', karnataka', '').replace(', india', '').strip()
    if key in KNOWN_PLACES:
        return KNOWN_PLACES[key]
    if not re.fullmatch(r'[\w\s,.-]+', place, flags=re.UNICODE):
        raise ValueError('Enter a valid town name or PIN code.')
    db = get_db()
    cached = db.execute('SELECT * FROM geocode_cache WHERE query=?', (key,)).fetchone()
    if cached:
        return cached['latitude'], cached['longitude'], cached['display_name']
    # Public OSM service: one request/second maximum, custom application User-Agent,
    # no autocomplete or background bulk searching, and SQLite caching.
    query = place + (', India' if 'india' not in place.casefold() else '')
    url = 'https://nominatim.openstreetmap.org/search?' + urllib.parse.urlencode({
        'q': query, 'format': 'json', 'limit': 1, 'countrycodes': 'in'
    })
    with _geo_lock:
        delay = 1.1 - (time.monotonic() - _last_geo_request)
        if delay > 0:
            time.sleep(delay)
        _last_geo_request = time.monotonic()
        try:
            req = urllib.request.Request(url, headers={
                'User-Agent': 'LocalMatchStudentPortal/1.0 (educational single-user local demo)',
                'Accept': 'application/json',
            })
            with urllib.request.urlopen(req, timeout=7) as resp:
                results = json.loads(resp.read(100000).decode('utf-8'))
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            raise ValueError('Location lookup unavailable. Try Tiptur, Tumakuru, Bengaluru, Mysuru or Hassan; these work offline.') from exc
    if not results:
        raise ValueError('Location not found in India. Check the spelling or try a nearby city.')
    loc = results[0]
    lat, lon = float(loc['lat']), float(loc['lon'])
    name = ', '.join(loc.get('display_name', place).split(', ')[:3])
    with db:
        db.execute('INSERT OR REPLACE INTO geocode_cache VALUES (?, ?, ?, ?)', (key, lat, lon, name))
    return lat, lon, name


def get_job_or_404(job_id):
    job = get_db().execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
    if job is None:
        abort(404)
    return job


def to_job_dict(job, lat=None, lon=None, seeker_skills=None):
    required = split_skills(job['required_skills'])
    bonus = split_skills(job['bonus_skills'])
    result = {
        'id': job['id'], 'title': job['title'], 'company': job['company'],
        'city': job['city'], 'job_type': job['job_type'], 'work_mode': job['work_mode'],
        'salary_min': job['salary_min'], 'salary_max': job['salary_max'],
        'salary_display': f"{format_inr(job['salary_min'])}–{format_inr(job['salary_max'])} / month",
        'required_skills': required, 'bonus_skills': bonus,
        'match': match_percentage(required, bonus, seeker_skills or []),
        'distance_km': haversine_km(lat, lon, job['lat'], job['lon']) if lat is not None and lon is not None else None,
        'url': url_for('job_detail', job_id=job['id']),
        'created_at': job['created_at'],
    }
    return result


@app.route('/')
def index():
    db = get_db()
    counts = {
        'jobs': db.execute('SELECT COUNT(*) FROM jobs WHERE active=1').fetchone()[0],
        'cities': db.execute('SELECT COUNT(DISTINCT city) FROM jobs WHERE active=1').fetchone()[0],
    }
    return render_template('index.html', counts=counts)


@app.route('/api/health')
def health():
    get_db().execute('SELECT 1')
    return jsonify({'status': 'ok', 'app': 'LocalMatch'})


@app.route('/api/geocode')
def geocode():
    try:
        lat, lon, display = resolve_location(request.args.get('place', ''))
        return jsonify({'latitude': lat, 'longitude': lon, 'display_name': display})
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400


@app.route('/api/jobs')
def jobs_api():
    db = get_db()
    q = request.args.get('q', '').strip()[:100]
    job_type = request.args.get('job_type', '').strip()
    min_salary = request.args.get('min_salary', '').strip()
    max_distance = request.args.get('max_distance', '').strip()
    skills_raw = request.args.get('skills', '').strip()
    sort = request.args.get('sort', 'newest')
    try:
        lat = float(request.args['lat']) if request.args.get('lat') else None
        lon = float(request.args['lon']) if request.args.get('lon') else None
        if (lat is None) != (lon is None) or (lat is not None and not (-90 <= lat <= 90 and -180 <= lon <= 180)):
            raise ValueError()
        salary_threshold = int(min_salary) if min_salary else 0
        if not (0 <= salary_threshold <= 1000000000):
            raise ValueError()
        radius = float(max_distance) if max_distance else None
        if radius is not None and (radius < 0 or radius > 20000):
            raise ValueError()
    except ValueError:
        return jsonify({'error': 'Invalid numeric search filter.'}), 400
    sql = 'SELECT * FROM jobs WHERE active=1'
    params = []
    if q:
        sql += ' AND (title LIKE ? OR description LIKE ? OR company LIKE ? OR required_skills LIKE ? OR city LIKE ?)'
        params.extend([f'%{q}%'] * 5)
    if job_type in JOB_TYPES:
        sql += ' AND job_type=?'
        params.append(job_type)
    if salary_threshold:
        sql += ' AND salary_max>=?'
        params.append(salary_threshold)
    user = current_user()
    skills = split_skills(skills_raw) if skills_raw else (split_skills(user['skills']) if user and user['role'] == 'seeker' else [])
    jobs = [to_job_dict(job, lat, lon, skills) for job in db.execute(sql, params).fetchall()]
    if radius is not None:
        if lat is None:
            return jsonify({'error': 'Choose a town or use GPS before filtering by distance.'}), 400
        jobs = [job for job in jobs if job['distance_km'] <= radius]
    if sort == 'nearest' and lat is not None:
        jobs.sort(key=lambda j: j['distance_km'])
    elif sort == 'salary':
        jobs.sort(key=lambda j: j['salary_max'], reverse=True)
    elif sort == 'match' and skills:
        jobs.sort(key=lambda j: j['match'] if j['match'] is not None else -1, reverse=True)
    else:
        jobs.sort(key=lambda j: (j['created_at'], j['id']), reverse=True)
    return jsonify({'jobs': jobs, 'count': len(jobs), 'using_skills': skills})


@app.route('/register', methods=['GET', 'POST'])
def register():
    if current_user():
        return redirect(url_for('dashboard'))
    if request.method == 'POST':
        name = request.form.get('name', '').strip()[:100]
        email = request.form.get('email', '').strip().lower()[:254]
        password = request.form.get('password', '')
        role = request.form.get('role', '')
        company = request.form.get('company', '').strip()[:120]
        if not name or not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email):
            flash('Enter your name and a valid email address.', 'error')
        elif len(password) < 8:
            flash('Your password must have at least 8 characters.', 'error')
        elif role not in ('seeker', 'employer'):
            flash('Choose Job Seeker or Employer.', 'error')
        elif role == 'employer' and not company:
            flash('Please enter your organization name.', 'error')
        else:
            try:
                with get_db():
                    uid = get_db().execute('''INSERT INTO users
                       (name, email, password_hash, role, company, created_at)
                       VALUES (?, ?, ?, ?, ?, ?)''',
                       (name, email, generate_password_hash(password), role, company, utc_now())).lastrowid
                session.clear()
                session['user_id'] = uid
                flash('Account created successfully. Welcome!', 'success')
                return redirect(url_for('dashboard'))
            except sqlite3.IntegrityError:
                flash('That email is already registered.', 'error')
    return render_template('auth.html', mode='register')


@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user():
        return redirect(url_for('dashboard'))
    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')
        user = get_db().execute('SELECT * FROM users WHERE email=?', (email,)).fetchone()
        if user and check_password_hash(user['password_hash'], password):
            session.clear()
            session['user_id'] = user['id']
            flash(f"Welcome back, {user['name']}!", 'success')
            return redirect(url_for('dashboard'))
        flash('Incorrect email or password.', 'error')
    return render_template('auth.html', mode='login')


@app.post('/logout')
@login_required()
def logout():
    session.clear()
    flash('You have signed out.', 'info')
    return redirect(url_for('index'))


@app.route('/dashboard')
@login_required()
def dashboard():
    db = get_db()
    user = current_user()
    if user['role'] == 'employer':
        jobs = db.execute('''SELECT j.*, COUNT(a.id) AS applications_count FROM jobs j
            LEFT JOIN applications a ON a.job_id=j.id WHERE j.employer_id=?
            GROUP BY j.id ORDER BY j.created_at DESC, j.id DESC''', (user['id'],)).fetchall()
        applications = db.execute('''SELECT a.*, u.name AS seeker_name, u.email AS seeker_email,
            u.skills AS seeker_skills, j.title AS job_title, j.id AS job_id
            FROM applications a JOIN jobs j ON a.job_id=j.id
            JOIN users u ON a.seeker_id=u.id
            WHERE j.employer_id=? ORDER BY a.created_at DESC, a.id DESC''', (user['id'],)).fetchall()
        return render_template('dashboard_employer.html', jobs=jobs, applications=applications, statuses=STATUSES)
    applications = db.execute('''SELECT a.*, j.title, j.company, j.city, j.job_type,
         j.salary_min, j.salary_max, j.id AS job_id FROM applications a
         JOIN jobs j ON j.id=a.job_id WHERE a.seeker_id=?
         ORDER BY a.created_at DESC, a.id DESC''', (user['id'],)).fetchall()
    return render_template('dashboard_seeker.html', applications=applications)


@app.route('/profile', methods=['GET', 'POST'])
@login_required(role='seeker')
def profile():
    user = current_user()
    if request.method == 'POST':
        name = request.form.get('name', '').strip()[:100]
        skills = ', '.join(split_skills(request.form.get('skills', '')))
        bio = request.form.get('bio', '').strip()[:1000]
        if not name:
            flash('Name cannot be empty.', 'error')
        else:
            with get_db():
                get_db().execute('UPDATE users SET name=?, skills=?, bio=? WHERE id=?',
                                 (name, skills, bio, user['id']))
            flash('Your profile was updated.', 'success')
            return redirect(url_for('dashboard'))
    return render_template('profile.html')


def parse_job_form(form):
    title = form.get('title', '').strip()[:120]
    description = form.get('description', '').strip()[:3500]
    place = form.get('city', '').strip()
    job_type = form.get('job_type', '')
    work_mode = form.get('work_mode', '')
    period = form.get('salary_period', 'Monthly')
    if not all((title, description, place)) or job_type not in JOB_TYPES or work_mode not in WORK_MODES:
        raise ValueError('Complete all required fields and choose a valid job type and work mode.')
    if len(description) < 25:
        raise ValueError('Please write at least 25 characters in the job description.')
    if period not in ('Monthly', 'Yearly', 'Weekly', 'Daily'):
        raise ValueError('Choose a valid salary period.')
    try:
        low = int(form.get('salary_min', ''))
        high = int(form.get('salary_max', ''))
    except ValueError:
        raise ValueError('Enter valid minimum and maximum salaries.')
    if not (0 < low <= high <= 100000000):
        raise ValueError('Salary values must be positive, with maximum greater than or equal to minimum.')
    lat, lon, normalized = resolve_location(place)
    return {
        'title': title, 'description': description, 'city': normalized, 'lat': lat, 'lon': lon,
        'job_type': job_type, 'work_mode': work_mode,
        'salary_min': monthly_salary(low, period), 'salary_max': monthly_salary(high, period),
        'required_skills': ', '.join(split_skills(form.get('required_skills', ''))),
        'bonus_skills': ', '.join(split_skills(form.get('bonus_skills', ''))),
    }


@app.route('/jobs/new', methods=['GET', 'POST'])
@login_required(role='employer')
def job_new():
    if request.method == 'POST':
        try:
            data = parse_job_form(request.form)
            data['company'] = current_user()['company'] or current_user()['name']
            data['employer_id'] = current_user()['id']
            data['created_at'] = utc_now()
            fields = list(data)
            with get_db():
                job_id = get_db().execute('INSERT INTO jobs (' + ', '.join(fields) + ') VALUES (' + ', '.join(['?']*len(fields)) + ')', list(data.values())).lastrowid
            flash('Your job is now published!', 'success')
            return redirect(url_for('job_detail', job_id=job_id))
        except ValueError as exc:
            flash(str(exc), 'error')
    return render_template('job_form.html', job=None)


@app.route('/jobs/<int:job_id>/edit', methods=['GET', 'POST'])
@login_required(role='employer')
def job_edit(job_id):
    job = get_job_or_404(job_id)
    if job['employer_id'] != current_user()['id']:
        abort(403)
    if request.method == 'POST':
        try:
            data = parse_job_form(request.form)
            fields = list(data)
            with get_db():
                get_db().execute('UPDATE jobs SET ' + ', '.join(f'{k}=?' for k in fields) + ' WHERE id=?',
                                 list(data.values()) + [job_id])
            flash('Job details saved.', 'success')
            return redirect(url_for('job_detail', job_id=job_id))
        except ValueError as exc:
            flash(str(exc), 'error')
    return render_template('job_form.html', job=job)


@app.post('/jobs/<int:job_id>/toggle')
@login_required(role='employer')
def job_toggle(job_id):
    job = get_job_or_404(job_id)
    if job['employer_id'] != current_user()['id']:
        abort(403)
    with get_db():
        get_db().execute('UPDATE jobs SET active=? WHERE id=?', (1 - job['active'], job_id))
    flash('Job listing updated.', 'success')
    return redirect(url_for('dashboard'))


@app.route('/jobs/<int:job_id>')
def job_detail(job_id):
    job = get_job_or_404(job_id)
    user = current_user()
    if not job['active'] and (not user or user['id'] != job['employer_id']):
        abort(404)
    application = None
    percentage = None
    if user and user['role'] == 'seeker':
        application = get_db().execute('SELECT * FROM applications WHERE job_id=? AND seeker_id=?',
                                       (job_id, user['id'])).fetchone()
        percentage = match_percentage(split_skills(job['required_skills']),
                                      split_skills(job['bonus_skills']), split_skills(user['skills']))
    return render_template('job_detail.html', job=job, application=application, match=percentage)


@app.post('/jobs/<int:job_id>/apply')
@login_required(role='seeker')
def apply_to_job(job_id):
    job = get_job_or_404(job_id)
    if not job['active']:
        abort(404)
    note = request.form.get('cover_note', '').strip()[:1500]
    try:
        with get_db():
            get_db().execute('''INSERT INTO applications (job_id, seeker_id, cover_note, created_at)
                VALUES (?, ?, ?, ?)''', (job_id, current_user()['id'], note, utc_now()))
        flash('Application submitted successfully!', 'success')
    except sqlite3.IntegrityError:
        flash('You have already applied for this job.', 'info')
    return redirect(url_for('dashboard'))


@app.post('/applications/<int:app_id>/status')
@login_required(role='employer')
def update_application_status(app_id):
    db = get_db()
    application = db.execute('''SELECT a.*, j.employer_id FROM applications a
        JOIN jobs j ON j.id=a.job_id WHERE a.id=?''', (app_id,)).fetchone()
    if not application:
        abort(404)
    if application['employer_id'] != current_user()['id']:
        abort(403)
    status = request.form.get('status', '')
    if status not in STATUSES:
        abort(400)
    with db:
        db.execute('UPDATE applications SET status=? WHERE id=?', (status, app_id))
    flash('Application status updated.', 'success')
    return redirect(url_for('dashboard'))


@app.errorhandler(403)
@app.errorhandler(404)
def page_error(error):
    return render_template('error.html', code=error.code, message='Access denied.' if error.code == 403 else 'That page was not found.'), error.code


@app.errorhandler(400)
def bad_request(error):
    return render_template('error.html', code=400, message=getattr(error, 'description', 'Invalid request.')), 400


# Works both with `python app.py` and with `flask --app app run`.
with app.app_context():
    init_db(seed=os.getenv('LOCALMATCH_SEED', '1') == '1')

if __name__ == '__main__':
    print('\nLocalMatch running at http://127.0.0.1:5000')
    app.run(host='127.0.0.1', port=int(os.getenv('PORT', '5000')), debug=False)
