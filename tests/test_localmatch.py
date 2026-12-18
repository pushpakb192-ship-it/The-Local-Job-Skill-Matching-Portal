"""Run with: python -m unittest discover -s tests -v"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import app, init_db, haversine_km, match_percentage, monthly_salary, split_skills


class LocalMatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        app.config.update(TESTING=True, DATABASE=str(Path(cls.tmp.name) / 'test.db'))
        with app.app_context():
            init_db(seed=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.client = app.test_client()

    def token(self):
        self.client.get('/login')
        with self.client.session_transaction() as session:
            return session['_csrf']

    def login_as(self, email, password='Demo@1234'):
        return self.client.post('/login', data={'_csrf': self.token(), 'email': email, 'password': password}, follow_redirects=True)

    def logout(self):
        with self.client.session_transaction() as session:
            csrf = session['_csrf']
        self.client.post('/logout', data={'_csrf': csrf})

    def test_pages_and_health(self):
        self.assertEqual(self.client.get('/').status_code, 200)
        self.assertEqual(self.client.get('/login').status_code, 200)
        self.assertEqual(self.client.get('/register').status_code, 200)
        self.assertEqual(self.client.get('/api/health').json['status'], 'ok')

    def test_jobs_api_and_offline_location(self):
        jobs = self.client.get('/api/jobs').json
        self.assertGreaterEqual(jobs['count'], 15)
        self.assertTrue(all('salary_display' in job for job in jobs['jobs']))
        geo = self.client.get('/api/geocode?place=Tiptur').json
        self.assertAlmostEqual(geo['latitude'], 13.2580, places=2)
        result = self.client.get('/api/jobs?lat=13.258&lon=76.478&max_distance=10')
        self.assertEqual(result.status_code, 200)
        self.assertGreaterEqual(result.json['count'], 1)
        self.assertTrue(all(job['distance_km'] <= 10 for job in result.json['jobs']))

    def test_matching_and_salary(self):
        self.assertEqual(match_percentage(['Python','SQL'], ['HTML'], ['python','HTML']), 58)
        self.assertEqual(match_percentage(['Python','SQL'], [], ['Python','SQL']), 100)
        self.assertIsNone(match_percentage(['Python'], [], []))
        self.assertEqual(monthly_salary(120000, 'Yearly'), 10000)
        self.assertEqual(monthly_salary(500, 'Daily'), 13000)
        self.assertEqual(split_skills('SQL, sql; Python\nJavaScript'), ['SQL','Python','JavaScript'])
        self.assertEqual(haversine_km(13.258, 76.478, 13.258, 76.478), 0)

    def test_login_and_seeker_dashboard(self):
        response = self.login_as('student@localmatch.demo')
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'My applications', response.data)
        response = self.client.get('/jobs/new')
        self.assertEqual(response.status_code, 403)

    def test_employer_job_creation_application_and_status(self):
        self.login_as('employer@localmatch.demo')
        csrf = self.token()
        response = self.client.post('/jobs/new', data={
            '_csrf': csrf, 'title': 'Unit Test Role',
            'description': 'This is a long enough job description for the test role.',
            'city': 'Mysuru', 'job_type': 'Internship', 'work_mode': 'Hybrid',
            'salary_min': '10000', 'salary_max': '18000', 'salary_period': 'Monthly',
            'required_skills': 'Python, SQL', 'bonus_skills': 'Flask',
        }, follow_redirects=False)
        self.assertEqual(response.status_code, 302)
        self.assertIn('/jobs/', response.location)
        new_job_id = int(response.location.split('/jobs/')[-1])
        self.logout()
        self.login_as('student@localmatch.demo')
        csrf = self.token()
        application = self.client.post(f'/jobs/{new_job_id}/apply', data={
            '_csrf': csrf, 'cover_note': 'I am ready to learn and contribute.'
        }, follow_redirects=True)
        self.assertEqual(application.status_code, 200)
        self.assertIn(b'Unit Test Role', application.data)
        duplicate = self.client.post(f'/jobs/{new_job_id}/apply', data={
            '_csrf': csrf, 'cover_note': 'Duplicate.'
        }, follow_redirects=True)
        self.assertIn(b'already applied', duplicate.data)
        self.logout()
        self.login_as('employer@localmatch.demo')
        from app import get_db
        with app.app_context():
            app_id = get_db().execute('SELECT id FROM applications WHERE job_id=?', (new_job_id,)).fetchone()[0]
        update = self.client.post(f'/applications/{app_id}/status', data={
            '_csrf': self.token(), 'status': 'Shortlisted'
        }, follow_redirects=True)
        self.assertEqual(update.status_code, 200)
        self.assertIn(b'Shortlisted', update.data)

    def test_csrf_is_required(self):
        self.login_as('student@localmatch.demo')
        response = self.client.post('/jobs/1/apply', data={'cover_note': 'missing token'})
        self.assertEqual(response.status_code, 400)


if __name__ == '__main__':
    unittest.main()
