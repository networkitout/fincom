import json
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
from zoneinfo import ZoneInfo

from fincom.__main__ import Handler
from fincom.auth import Auth
from fincom.data import Store, empty
from datetime import date


TODAY = date(2026, 12, 6)


class ServerTest(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.server.store = Store(Path(self.temp.name) / 'fincom.sqlite3', TODAY, backup_dir=Path(self.temp.name) / 'b')
        self.server.zone = ZoneInfo('America/New_York')
        self.server.allowed_hosts = {'127.0.0.1', 'localhost', '::1'}
        self.server.auth = Auth(Path(self.temp.name) / 'auth.sqlite3')
        self.server.auth.set_password('Sample-password-1')
        self.cookie = 'fincom_session=' + self.server.auth.sign_in('Sample-password-1')
        seeded = empty(TODAY)
        seeded['settings'].update(anchor='2026-12-11', income=180000, extra=10000)
        self.server.store.write(0, seeded, action='import')
        Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.temp.cleanup()

    def request(self, method, path, body=None, headers=None):
        connection = HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        connection.request(method, path, body=json.dumps(body) if body is not None else None, headers={'Cookie': self.cookie, **(headers or {})})
        response = connection.getresponse()
        data = json.loads(response.read() or b'null')
        connection.close()
        return response.status, data

    def mutate(self, action, payload, revision, headers=None):
        base = {'Content-Type': 'application/json', 'X-FinCom-Request': '1'}
        return self.request('POST', '/api/mutate', {'action': action, 'payload': payload, 'revision': revision},
                            {**base, **(headers or {})})

    def test_mutations_need_the_app_header_and_same_origin(self):
        payload = {'extra': 5000}
        self.assertEqual(self.mutate('paycheck-extra', payload, 1, {'X-FinCom-Request': ''})[0], 403)
        self.assertEqual(self.mutate('paycheck-extra', payload, 1, {'Origin': 'https://example.com'})[0], 403)
        self.assertEqual(self.request('GET', '/health', headers={'Host': 'attacker.example'})[0], 403)
        self.assertEqual(self.mutate('paycheck-extra', payload, 0)[0], 409)
        self.assertEqual(self.mutate('paycheck-extra', payload, 1)[0], 200)

    def test_undo_reverts_the_latest_change_and_history_lists_it(self):
        status, result = self.mutate('bill', {'name': 'Water', 'category': 'Utilities', 'scope': 'paycheck',
                                              'due_day': 5, 'planned_day': 5, 'typical': 4000, 'autopay': 'yes',
                                              'movable': False, 'active': True}, 1)
        self.assertEqual((status, result['revision']), (200, 2))
        status, view = self.request('GET', '/api/view?history=1')
        self.assertEqual([(row['revision'], row['action'], row['subject']) for row in view['history']],
                         [(1, 'bill', 'Water')])
        status, result = self.mutate('revert', {'to': 1}, 2)
        self.assertEqual(status, 200)
        status, view = self.request('GET', '/api/view?history=1')
        self.assertEqual(view['state']['bills'], [])
        self.assertEqual(view['history'][0]['action'], 'revert:bill')
        self.assertEqual(self.mutate('revert', {'to': 99}, 3)[0], 400)
        self.assertEqual(len(list((Path(self.temp.name) / 'b').iterdir())), 1)

    def test_view_returns_payoff_and_review_backlog(self):
        status, view = self.request('GET', '/api/view?payoff=1&payoff_extra=25000&bill_reviews=1')
        self.assertEqual(status, 200)
        self.assertEqual(view['payoff']['extra'], 25000)
        self.assertEqual(view['bill_reviews_aged'], {'count': 0, 'window_days': 45})
        self.assertEqual(self.request('GET', '/api/view?payoff=1&payoff_extra=-1')[0], 400)
        self.assertEqual(self.request('GET', '/api/view?payoff=1&payoff_extra=abc')[0], 400)
        self.assertEqual(self.request('GET', '/api/view?payoff=1&payoff_income=high&payoff_income_repeat=1')[0], 200)
        self.assertEqual(self.request('GET', '/api/view?payoff=1&payoff_income=most')[0], 400)

    def test_consolidation_preview_is_read_only_and_save_reverts_as_one_change(self):
        from test_consolidation import TODAY as posted, workspace, batch
        from unittest.mock import patch
        self.enterContext(patch.object(Handler, 'today', return_value=posted))
        state = workspace()
        self.server.store.write(1, state)
        payload = batch(state)
        status, preview = self.mutate('preview-consolidation', payload, 2)
        self.assertEqual(status, 200)
        self.assertEqual(len(preview['periods']), 4)
        self.assertEqual(self.server.store.read(), {**state, 'revision': 2})
        self.assertEqual(self.mutate('consolidate', payload, 2)[0], 200)
        self.assertEqual(self.mutate('consolidate', payload, 2)[0], 409)
        self.assertEqual(self.server.store.read()['consolidations'][0]['payments'], preview['payments'])
        self.assertEqual(self.mutate('revert', {'to': 2}, 3)[0], 200)
        self.assertEqual(self.server.store.read(), {**state, 'revision': 4})
