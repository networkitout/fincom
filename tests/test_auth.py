import io
import json
import sqlite3
import stat
import subprocess
import sys
from contextlib import closing
from datetime import date
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
from unittest.mock import patch
from zoneinfo import ZoneInfo

from fincom import auth
from fincom.__main__ import FILES, Handler
from fincom.auth import Auth, Locked, NotReady, WrongPassword
from fincom.backup import make_backup
from fincom.data import Store


ROOT = Path(__file__).resolve().parent.parent
TODAY = date(2026, 12, 6)
PASSWORD = 'Sample-password-1'
OTHER = 'Another-password-2'
QUICK = {'n': 2, 'r': 1, 'p': 1}


class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now


class AuthCase(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        cheap = patch.dict(auth.SCRYPT, QUICK)
        cheap.start()
        self.addCleanup(cheap.stop)
        self.clock = Clock()
        self.path = Path(self.temp.name) / 'fincom.auth.sqlite3'
        self.auth = Auth(self.path, clock=self.clock)


class PasswordTest(AuthCase):
    def test_weak_passwords_are_refused(self):
        for weak in ('', 'Short-1', 'alllowercaseletters', 'lowercase12345', ' ' * 20, 'A1-' + 'a' * 300):
            with self.subTest(password=weak), self.assertRaises(ValueError):
                self.auth.set_password(weak)
        self.assertFalse(self.auth.ready())

    def test_password_and_tokens_are_stored_hashed(self):
        self.auth.set_password(PASSWORD)
        token = self.auth.sign_in(PASSWORD)
        stored = self.path.read_bytes()
        self.assertNotIn(PASSWORD.encode(), stored)
        self.assertNotIn(token.encode(), stored)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)

    def test_the_same_password_hashes_differently_each_time(self):
        self.assertNotEqual(auth.hash_password(PASSWORD), auth.hash_password(PASSWORD))

    def test_spaces_around_a_pasted_password_are_ignored(self):
        self.auth.set_password(PASSWORD + '\n')
        self.assertTrue(self.auth.session(self.auth.sign_in(f' {PASSWORD} ')))

    def test_a_damaged_hash_never_matches(self):
        for damaged in ('', 'scrypt', 'scrypt$2$1$1$zz$zz', 'plain$' + PASSWORD, PASSWORD):
            with self.subTest(stored=damaged):
                self.assertFalse(auth.matches(PASSWORD, damaged))

    def test_nobody_signs_in_before_a_password_is_set(self):
        for guess in ('', PASSWORD, 'None'):
            with self.subTest(guess=guess), self.assertRaises(NotReady):
                self.auth.sign_in(guess)


class SessionTest(AuthCase):
    def setUp(self):
        super().setUp()
        self.auth.set_password(PASSWORD)

    def test_only_real_tokens_work(self):
        token = self.auth.sign_in(PASSWORD)
        self.assertTrue(self.auth.session(token))
        for bad in (None, '', 'x', token + 'x', token[:-1], auth.fingerprint(token)):
            with self.subTest(token=bad):
                self.assertFalse(self.auth.session(bad))

    def test_a_session_ends_after_seven_days_even_if_used(self):
        token = self.auth.sign_in(PASSWORD)
        for _ in range(6):
            self.clock.now += 86400
            self.assertTrue(self.auth.session(token))
        self.clock.now += 86400
        self.assertFalse(self.auth.session(token))

    def test_signing_out_ends_one_session(self):
        first, second = self.auth.sign_in(PASSWORD), self.auth.sign_in(PASSWORD)
        self.auth.sign_out(first)
        self.assertFalse(self.auth.session(first))
        self.assertTrue(self.auth.session(second))

    def test_signing_out_others_keeps_this_one(self):
        tokens = [self.auth.sign_in(PASSWORD) for _ in range(3)]
        self.assertEqual(self.auth.sign_out_others(tokens[1]), 2)
        self.assertEqual([self.auth.session(token) for token in tokens], [False, True, False])

    def test_changing_the_password_ends_every_old_session(self):
        mine, theirs = self.auth.sign_in(PASSWORD), self.auth.sign_in(PASSWORD)
        with self.assertRaises(WrongPassword):
            self.auth.change_password(OTHER, OTHER)
        with self.assertRaises(ValueError):
            self.auth.change_password(PASSWORD, 'weak')
        self.assertTrue(self.auth.session(theirs))
        renewed = self.auth.change_password(PASSWORD, OTHER)
        self.assertEqual([self.auth.session(token) for token in (mine, theirs, renewed)], [False, False, True])
        with self.assertRaises(WrongPassword):
            self.auth.sign_in(PASSWORD)
        self.assertTrue(self.auth.sign_in(OTHER))

    def test_resetting_on_the_server_ends_sessions_and_clears_a_lockout(self):
        token = self.auth.sign_in(PASSWORD)
        for _ in range(auth.MAX_FAILURES):
            with self.assertRaises(WrongPassword):
                self.auth.sign_in('wrong')
        self.auth.set_password(OTHER)
        self.assertFalse(self.auth.session(token))
        self.assertTrue(self.auth.sign_in(OTHER))

    def test_overview_marks_this_device_and_leaks_no_tokens(self):
        token = self.auth.sign_in(PASSWORD, 'Mac', '10.0.0.2')
        self.clock.now += 60
        other = self.auth.sign_in(PASSWORD, 'Phone', '10.0.0.3')
        shown = self.auth.overview(token)
        self.assertEqual([(row['device'], row['current']) for row in shown['devices']], [('Mac', True), ('Phone', False)])
        for secret in (token, other, auth.fingerprint(token), auth.fingerprint(other)):
            self.assertNotIn(secret, json.dumps(shown))


class LockoutTest(AuthCase):
    def setUp(self):
        super().setUp()
        self.auth.set_password(PASSWORD)

    def guess(self, times):
        for _ in range(times):
            with self.assertRaises(WrongPassword):
                self.auth.sign_in('wrong')

    def test_ten_wrong_passwords_lock_sign_in_for_fifteen_minutes(self):
        self.guess(10)
        with self.assertRaises(Locked):
            self.auth.sign_in(PASSWORD)
        self.clock.now += 15 * 60 - 1
        with self.assertRaises(Locked):
            self.auth.sign_in(PASSWORD)
        self.clock.now += 2
        self.assertTrue(self.auth.sign_in(PASSWORD))

    def test_a_correct_password_resets_the_count(self):
        self.guess(9)
        self.auth.sign_in(PASSWORD)
        self.guess(9)
        self.assertTrue(self.auth.sign_in(PASSWORD))

    def test_guesses_through_change_password_count_too(self):
        for _ in range(10):
            with self.assertRaises(WrongPassword):
                self.auth.change_password('wrong', OTHER)
        with self.assertRaises(Locked):
            self.auth.change_password(PASSWORD, OTHER)

    def test_a_lockout_keeps_people_who_are_signed_in(self):
        token = self.auth.sign_in(PASSWORD)
        self.guess(10)
        self.assertTrue(self.auth.session(token))

    def test_the_count_survives_a_restart(self):
        self.guess(10)
        with self.assertRaises(Locked):
            Auth(self.path, clock=self.clock).sign_in(PASSWORD)

    def test_guesses_at_the_same_time_are_all_counted(self):
        outcomes = []

        def guess():
            try:
                self.auth.sign_in('wrong')
            except (WrongPassword, Locked) as error:
                outcomes.append(type(error))

        threads = [Thread(target=guess) for _ in range(30)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual((outcomes.count(WrongPassword), outcomes.count(Locked)), (10, 20))

    def test_activity_is_logged_without_passwords(self):
        token = self.auth.sign_in(PASSWORD, 'Mac', '10.0.0.2')
        self.guess(10)
        for _ in range(5):
            with self.assertRaises(Locked):
                self.auth.sign_in('wrong')
        self.auth.sign_out(token, 'Mac', '10.0.0.2')
        log = self.auth.overview(None)['activity']
        self.assertEqual([row['event'] for row in log],
                         ['sign-out', 'locked', *['sign-in-failed'] * 10, 'sign-in', 'password-set'])
        self.assertNotIn('wrong', json.dumps(log))

    def test_the_log_stays_short(self):
        with patch.object(auth, 'LOG_LIMIT', 5):
            for _ in range(9):
                self.auth.sign_out(self.auth.sign_in(PASSWORD))
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM log').fetchone()[0], 5)


class ConnectorKeyTest(AuthCase):
    def test_a_key_is_shown_once_and_stored_hashed(self):
        key = self.auth.create_connector_key()
        self.assertTrue(key.startswith('fincom-key-'))
        self.assertTrue(self.auth.connector_key(key))
        self.assertNotIn(key.encode(), self.path.read_bytes())
        self.assertNotIn(key, json.dumps(self.auth.overview(None)))

    def test_only_the_newest_key_works(self):
        old = self.auth.create_connector_key()
        new = self.auth.create_connector_key()
        self.assertFalse(self.auth.connector_key(old))
        self.assertTrue(self.auth.connector_key(new))
        for guess in ('', 'fincom-key-', new[:-1], new + 'x', 'Bearer ' + new):
            self.assertFalse(self.auth.connector_key(guess))

    def test_removing_or_resetting_the_password_ends_the_key(self):
        key = self.auth.create_connector_key()
        self.auth.remove_connector_key()
        self.assertFalse(self.auth.connector_key(key))
        self.assertIsNone(self.auth.overview(None)['connector'])
        key = self.auth.create_connector_key()
        self.auth.set_password(PASSWORD)
        self.assertFalse(self.auth.connector_key(key))

    def test_the_overview_says_when_the_key_was_used(self):
        key = self.auth.create_connector_key()
        self.assertEqual(self.auth.overview(None)['connector'], {'created': self.clock.now, 'last_used': None})
        self.clock.now += 60
        self.auth.connector_key(key)
        self.assertEqual(self.auth.overview(None)['connector']['last_used'], self.clock.now)
        events = [row['event'] for row in self.auth.overview(None)['activity']]
        self.assertIn('connector-key-created', events)


class ServerAuthTest(AuthCase):
    def setUp(self):
        super().setUp()
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.server.store = Store(Path(self.temp.name) / 'fincom.sqlite3', TODAY)
        self.server.zone = ZoneInfo('America/New_York')
        self.server.allowed_hosts = {'127.0.0.1'}
        self.server.auth = self.auth
        Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.auth.set_password(PASSWORD)

    def request(self, method, path, body=None, cookie=None, headers=None, raw=None):
        base = {'X-FinCom-Request': '1', 'Content-Type': 'application/json'} if method == 'POST' else {}
        if cookie:
            base['Cookie'] = cookie
        with closing(HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)) as connection:
            connection.request(method, path, body=raw if raw is not None else json.dumps(body) if body is not None else None,
                               headers={**base, **(headers or {})})
            response = connection.getresponse()
            content = response.read()
            return response.status, content, response.headers

    def sign_in(self, password=PASSWORD, **options):
        status, _, headers = self.request('POST', '/api/sign-in', {'password': password}, **options)
        self.assertEqual(status, 200)
        return headers['Set-Cookie']

    def cookie(self):
        return self.sign_in().split(';')[0]

    def test_everything_private_needs_sign_in(self):
        reads = ['/api/view', '/api/view?history=1&security=1', '/api/export', '/api/export?names=1', '/api/backup',
                 '/api/backup/recovery', '/api/anything', '/API/view', '//api/view', '/api/view/', '/anything']
        writes = ['/api/mutate', '/api/import', '/api/backup/preview', '/api/backup/restore', '/api/sign-out',
                  '/api/connector-key', '/api/connector-key/remove', '/api/bank/connect', '/api/bank/links',
                  '/api/bank/sync', '/api/bank/disconnect', '/api/bank/create', '/api/bank/dismiss', '/api/bank/payee', '/api/bank/purchase',
                  '/api/sign-out-others', '/api/password', '/api/sign-in/', '/api/anything']
        for cookie in (None, 'fincom_session=', 'fincom_session=guess', 'other=1'):
            for method, paths in (('GET', reads), ('POST', writes)):
                for path in paths:
                    with self.subTest(method=method, path=path, cookie=cookie):
                        status, content, headers = self.request(method, path, {} if method == 'POST' else None, cookie)
                        self.assertEqual(status, 401)
                        self.assertEqual(set(json.loads(content)), {'error', 'setup'})
                        self.assertIsNone(headers['Set-Cookie'])

    def test_a_connector_key_reads_the_export_and_nothing_else(self):
        cookie = self.cookie()
        status, content, _ = self.request('POST', '/api/connector-key', {}, cookie)
        self.assertEqual(status, 200)
        bearer = {'Authorization': 'Bearer ' + json.loads(content)['key']}
        for path in ('/api/export', '/api/export?names=1'):
            self.assertEqual(self.request('GET', path, headers=bearer)[0], 200)
        for path in ('/api/view', '/api/backup', '/api/backup/recovery', '/api/view?security=1'):
            self.assertEqual(self.request('GET', path, headers=bearer)[0], 401)
        for path in ('/api/mutate', '/api/connector-key', '/api/connector-key/remove', '/api/sign-out'):
            self.assertEqual(self.request('POST', path, {}, headers=bearer)[0], 401)
        self.assertEqual(self.request('GET', '/api/export', headers={**bearer, 'Host': 'evil.example'})[0], 403)
        self.assertEqual(self.request('GET', '/api/export', headers={'Authorization': 'Basic x'})[0], 401)
        self.assertEqual(self.request('POST', '/api/connector-key/remove', {}, cookie)[0], 200)
        self.assertEqual(self.request('GET', '/api/export', headers=bearer)[0], 401)

    def test_every_address_in_the_server_is_public_on_purpose(self):
        self.assertEqual(self.request('GET', '/health')[:2], (200, b'{"status": "ok"}'))
        for path in FILES:
            self.assertEqual(self.request('GET', path)[0], 200)

    def test_signing_in_opens_the_app_and_signing_out_closes_it(self):
        cookie = self.cookie()
        for path in ('/api/view', '/api/export', '/api/backup'):
            self.assertEqual(self.request('GET', path, cookie=cookie)[0], 200)
        status, _, headers = self.request('POST', '/api/sign-out', {}, cookie)
        self.assertEqual(status, 200)
        self.assertIn('Max-Age=0', headers['Set-Cookie'])
        self.assertEqual(self.request('GET', '/api/view', cookie=cookie)[0], 401)

    def test_the_cookie_is_locked_down(self):
        cookie = self.sign_in()
        for part in ('HttpOnly', 'SameSite=Strict', 'Path=/api', 'Max-Age=604800'):
            self.assertIn(part, cookie)
        self.assertNotIn('Secure', cookie)
        self.auth.https = True
        self.assertIn('Secure', self.sign_in())

    def test_cookies_from_other_apps_on_the_server_are_ignored(self):
        cookie = self.cookie()
        self.assertEqual(self.request('GET', '/api/view', cookie='a={"b":[1]}; bad cookie; ' + cookie + '; z=1')[0], 200)
        self.assertEqual(self.request('GET', '/api/view', cookie='x' + cookie)[0], 401)

    def test_each_sign_in_gets_a_new_token_and_ends_the_old_one(self):
        first = self.cookie()
        second = self.sign_in(cookie=first).split(';')[0]
        self.assertNotEqual(first, second)
        self.assertEqual(self.request('GET', '/api/view', cookie=first)[0], 401)
        self.assertEqual(self.request('GET', '/api/view', cookie=second)[0], 200)

    def test_wrong_passwords_and_lockout(self):
        for _ in range(10):
            status, content, headers = self.request('POST', '/api/sign-in', {'password': 'wrong'})
            self.assertEqual((status, headers['Set-Cookie']), (403, None))
        status, content, _ = self.request('POST', '/api/sign-in', {'password': PASSWORD})
        self.assertEqual(status, 429)
        self.assertIn('15 minutes', json.loads(content)['error'])

    def test_bad_sign_in_requests_are_refused(self):
        for raw in ('', '[]', '"text"', '{}', '{"password": 5}', '{"password": null}', 'not json', '{"password": "\xff"}'.encode('latin-1')):
            with self.subTest(raw=raw):
                self.assertEqual(self.request('POST', '/api/sign-in', raw=raw)[0], 400)
        self.assertEqual(self.request('POST', '/api/sign-in', {'password': 'x' * 9000})[0], 400)

    def test_other_sites_cannot_use_a_session(self):
        cookie = self.cookie()
        for headers in ({'Origin': 'https://example.com'}, {'Origin': 'http://127.0.0.1:1'}, {'Origin': 'null'}, {'X-FinCom-Request': ''}):
            for path in ('/api/sign-in', '/api/sign-out', '/api/password', '/api/mutate'):
                with self.subTest(path=path, headers=headers):
                    self.assertEqual(self.request('POST', path, {'password': PASSWORD}, cookie, headers)[0], 403)
        self.assertEqual(self.request('GET', '/api/view', cookie=cookie)[0], 200)

    def test_changing_the_password_keeps_this_device(self):
        mine, theirs = self.cookie(), self.cookie()
        self.assertEqual(self.request('POST', '/api/password', {'current': 'wrong', 'new': OTHER}, mine)[0], 403)
        self.assertEqual(self.request('POST', '/api/password', {'current': PASSWORD, 'new': 'weak'}, mine)[0], 400)
        self.assertEqual(self.request('POST', '/api/password', {'current': PASSWORD}, mine)[0], 400)
        status, _, headers = self.request('POST', '/api/password', {'current': PASSWORD, 'new': OTHER}, mine)
        self.assertEqual(status, 200)
        renewed = headers['Set-Cookie'].split(';')[0]
        self.assertEqual([self.request('GET', '/api/view', cookie=item)[0] for item in (mine, theirs, renewed)], [401, 401, 200])

    def test_signing_out_other_devices(self):
        mine, theirs = self.cookie(), self.cookie()
        status, content, _ = self.request('POST', '/api/sign-out-others', {}, mine)
        self.assertEqual((status, json.loads(content)), (200, {'count': 1}))
        self.assertEqual([self.request('GET', '/api/view', cookie=item)[0] for item in (mine, theirs)], [200, 401])

    def test_the_app_says_when_no_password_is_set(self):
        self.server.auth = Auth(Path(self.temp.name) / 'new.sqlite3')
        for method, path in (('GET', '/api/view'), ('POST', '/api/sign-in')):
            status, content, _ = self.request(method, path, {'password': ''} if method == 'POST' else None)
            self.assertEqual((status, json.loads(content)['setup']), (401, True))

    def test_security_details_are_only_sent_when_asked_for(self):
        cookie = self.cookie()
        self.assertNotIn('security', json.loads(self.request('GET', '/api/view', cookie=cookie)[1]))
        security = json.loads(self.request('GET', '/api/view?security=1', cookie=cookie)[1])['security']
        self.assertEqual([row['current'] for row in security['devices']], [True])

    def test_backups_and_restores_leave_sign_in_alone(self):
        cookie = self.cookie()
        content = self.request('GET', '/api/backup', cookie=cookie)[1]
        for word in (b'scrypt', b'password', b'session'):
            self.assertNotIn(word, content.lower())
        backup = make_backup(self.server.store.read(), TODAY.isoformat())
        status, _, _ = self.request('POST', '/api/backup/restore', backup, cookie, {'X-FinCom-Revision': '0'})
        self.assertEqual(status, 200)
        self.assertEqual(self.request('GET', '/api/view', cookie=cookie)[0], 200)
        with closing(sqlite3.connect(self.server.store.path)) as db:
            self.assertNotIn('sessions', [row[0] for row in db.execute('SELECT name FROM sqlite_master')])


class SetPasswordTest(TestCase):
    def run_command(self, database, text):
        return subprocess.run([sys.executable, '-m', 'fincom', '--database', str(database), '--set-password'],
                              cwd=ROOT, input=text, capture_output=True, text=True, timeout=30)

    def test_the_command_sets_a_password_without_showing_it(self):
        with TemporaryDirectory() as folder:
            database = Path(folder) / 'sub' / 'fincom.sqlite3'
            weak = self.run_command(database, 'weak\n')
            self.assertEqual(weak.returncode, 1)
            self.assertIn('12 characters', weak.stderr)
            done = self.run_command(database, PASSWORD + '\n')
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertNotIn(PASSWORD, done.stdout + done.stderr)
            self.assertTrue(Auth(auth.auth_path(database)).sign_in(PASSWORD))
            self.assertFalse(database.exists())

    def test_the_prompt_asks_twice(self):
        with TemporaryDirectory() as folder:
            store = Auth(Path(folder) / 'a.sqlite3')
            with patch('sys.stdin.isatty', return_value=True, create=True), patch('sys.stderr', io.StringIO()) as said:
                with patch('getpass.getpass', side_effect=[PASSWORD, OTHER]):
                    self.assertEqual(auth.set_from_terminal(store), 1)
                self.assertIn('match', said.getvalue())
                self.assertFalse(store.ready())
