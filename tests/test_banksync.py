import base64
import io
import json
import stat
import urllib.error
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from fincom.banksync import (BankError, BankSync, SOURCE, apply_balances, claim_url, https_request, read_accounts,
                             record, split_access, targets)
from fincom.data import Store, empty, mutate
from test_server import ServerTest

ZONE = ZoneInfo('America/New_York')
TODAY = date(2026, 12, 22)
ACCESS = 'https://user123:pass456@bridge.example/simplefin'
TOKEN = base64.b64encode(b'https://bridge.example/simplefin/claim/abc').decode()


def stamp(day, hour=12):
    return int(datetime(day.year, day.month, day.day, hour, tzinfo=ZONE).timestamp())


def account_set(*rows, errlist=(), errors=()):
    return json.dumps({'errlist': list(errlist), 'errors': list(errors),
                       'connections': [{'conn_id': 'C1', 'name': 'Sample Bank', 'org_id': 'O1', 'sfin_url': 'https://x'}],
                       'accounts': [{'conn_id': 'C1', 'currency': 'USD', 'balance-date': stamp(TODAY), **row}
                                    for row in rows]}).encode()


class FakeBridge:
    def __init__(self):
        self.calls = []
        self.claim = (200, ACCESS.encode())
        self.accounts = (200, account_set({'id': 'card', 'name': 'Card', 'balance': '-1500.25'},
                                          {'id': 'check', 'name': 'Checking', 'balance': '2400.00'}))

    def __call__(self, url, method='GET', headers=None):
        self.calls.append((method, url, headers))
        return self.claim if method == 'POST' else self.accounts


class Clock:
    now = float(stamp(TODAY, 9))

    def __call__(self):
        return self.now


class BankCase(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'fincom.bank.sqlite3'
        self.bridge, self.clock = FakeBridge(), Clock()
        self.bank = BankSync(self.path, clock=self.clock, http=self.bridge)


class TokenTest(BankCase):
    def test_a_setup_token_is_a_base64_https_address(self):
        self.assertEqual(claim_url(f' {TOKEN[:10]}\n{TOKEN[10:]} '), 'https://bridge.example/simplefin/claim/abc')
        for bad in ('', 'not a token', base64.b64encode(b'http://bridge.example/claim').decode(),
                    base64.b64encode(b'https://a:b@bridge.example/claim').decode(), None, 42):
            with self.subTest(token=bad), self.assertRaises(ValueError):
                claim_url(bad)

    def test_the_access_address_becomes_a_basic_header(self):
        base, header = split_access(ACCESS + '/')
        self.assertEqual(base, 'https://bridge.example/simplefin')
        self.assertEqual(base64.b64decode(header.split()[1]), b'user123:pass456')
        for bad in ('http://u:p@bridge.example/simplefin', 'https://bridge.example/simplefin', 'nonsense',
                    'https://u:p@bridge.example/simplefin?x=1'):
            with self.subTest(access=bad), self.assertRaises(BankError):
                split_access(bad)

    def test_plain_http_is_never_used(self):
        with self.assertRaises(BankError):
            https_request('http://bridge.example/simplefin/accounts')

    def test_an_error_keeps_the_explanation_sent_with_it(self):
        refusal = urllib.error.HTTPError('https://bridge.example', 400, 'Bad Request', {}, io.BytesIO(b'{"errors": ["Why"]}'))
        with patch('fincom.banksync.urllib.request.build_opener') as opener:
            opener.return_value.open.side_effect = refusal
            self.assertEqual(https_request('https://bridge.example/accounts'), (400, b'{"errors": ["Why"]}'))


class ConnectionTest(BankCase):
    def test_connecting_claims_once_and_keeps_the_address_private(self):
        accounts = self.bank.connect_token(TOKEN, ZONE)
        self.assertEqual([(a['id'], a['balance'], a['connection']) for a in accounts],
                         [('card', -150025, 'Sample Bank'), ('check', 240000, 'Sample Bank')])
        (claim, _, _), (_, url, headers) = self.bridge.calls
        self.assertEqual(claim, 'POST')
        self.assertEqual(url, 'https://bridge.example/simplefin/accounts?balances-only=1&version=2')
        self.assertNotIn('user123', url)
        self.assertTrue(headers['Authorization'].startswith('Basic '))
        self.assertNotIn('pass456', json.dumps(self.bank.overview()))
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)

    def test_a_used_token_warns_that_it_may_be_compromised(self):
        self.bridge.claim = (403, b'')
        with self.assertRaisesRegex(BankError, 'someone else may have claimed it'):
            self.bank.connect_token(TOKEN, ZONE)
        self.assertFalse(self.bank.connected())

    def test_refusals_are_kept_for_settings_to_show(self):
        self.bank.connect_token(TOKEN, ZONE)
        for status, words in ((403, 'turned off'), (402, 'subscription'), (500, 'error 500')):
            self.bridge.accounts = (status, b'')
            self.clock.now += 3600
            with self.subTest(status=status), self.assertRaisesRegex(BankError, words):
                self.bank.fetch(ZONE)
            self.assertIn(words, self.bank.overview()['problem'])
        self.bridge.accounts = (200, b'{"not": "an account set"}')
        with self.assertRaises(BankError):
            self.bank.fetch(ZONE)

    def test_connecting_before_any_bank_is_linked_keeps_the_connection_and_says_why(self):
        self.bridge.accounts = (400, b'{"errlist":[{"code":"gen.","msg":"No connections available."}],"accounts":[],"connections":[]}')
        self.assertEqual(self.bank.connect_token(TOKEN, ZONE), [])
        overview = self.bank.overview()
        self.assertTrue(overview['connected'])
        self.assertIsNone(overview['last_sync'])
        self.assertIn('No connections available.', overview['problem'])
        self.bridge.accounts = FakeBridge().accounts
        self.clock.now += 301
        self.assertEqual(len(self.bank.fetch(ZONE, manual=True)), 2)
        self.assertIsNone(self.bank.overview()['problem'])

    def test_an_error_without_a_readable_explanation_shows_its_number(self):
        self.bank.connect_token(TOKEN, ZONE)
        for body in (b'', b'<html>Bad</html>', b'[]', b'{"errlist": 5, "errors": "x"}', b'\xff'):
            self.bridge.accounts = (400, body)
            with self.subTest(body=body), self.assertRaisesRegex(BankError, 'error 400'):
                self.bank.fetch(ZONE)

    def test_bank_messages_are_cleaned_and_shown(self):
        body = account_set({'id': 'a', 'name': 'A\x00\nB', 'balance': '1.005'},
                           {'id': 'b', 'name': 'B', 'balance': 'NaN'}, {'name': 'no id', 'balance': '1'},
                           errlist=[{'code': 'con.auth', 'msg': 'Sign in again\x1b[31m' + 'x' * 500}], errors=['Old style'])
        accounts, messages = read_accounts(body, ZONE)
        self.assertEqual([(a['name'], a['balance']) for a in accounts], [('A B', 100), ('B', None)])
        self.assertEqual(len(messages[0]), 300)
        self.assertNotIn('\x1b', messages[0])
        self.assertEqual(messages[1], 'Old style')

    def test_sync_now_waits_a_few_minutes_between_presses(self):
        self.bank.connect_token(TOKEN, ZONE)
        with self.assertRaisesRegex(ValueError, 'few minutes'):
            self.bank.fetch(ZONE, manual=True)
        self.clock.now += 301
        self.bank.fetch(ZONE, manual=True)

    def test_links_name_real_accounts_once_each(self):
        self.bank.connect_token(TOKEN, ZONE)
        known = {'debt:d1': 'Card', 'spending': 'Checking'}
        self.bank.set_links({'card': {'target': 'debt:d1', 'flip': False}, 'check': {'target': ''}}, known)
        self.assertEqual(self.bank.links(), {'card': {'target': 'debt:d1', 'flip': False}})
        for links in ({'gone': {'target': 'spending'}}, {'card': {'target': 'debt:other'}},
                      {'card': {'target': 'spending'}, 'check': {'target': 'spending'}}, {'card': {'target': 'spending', 'flip': 'yes'}}, []):
            with self.subTest(links=links), self.assertRaises(ValueError):
                self.bank.set_links(links, known)

    def test_disconnecting_forgets_everything(self):
        self.bank.connect_token(TOKEN, ZONE)
        self.bank.set_links({'card': {'target': 'spending'}}, {'spending': 'Checking'})
        self.bank.disconnect()
        self.assertEqual(self.bank.overview(), {'connected': False})
        self.assertEqual(self.bank.links(), {})
        self.assertNotIn(b'pass456', self.path.read_bytes())

    def test_it_syncs_once_a_morning_and_retries_later_after_a_failure(self):
        self.assertFalse(self.bank.due(datetime(2026, 12, 22, 9, tzinfo=ZONE)))
        self.bank.connect_token(TOKEN, ZONE)
        self.assertFalse(self.bank.due(datetime(2026, 12, 22, 10, tzinfo=ZONE)))
        self.assertFalse(self.bank.due(datetime(2026, 12, 23, 5, tzinfo=ZONE)))
        self.assertTrue(self.bank.due(datetime(2026, 12, 23, 6, tzinfo=ZONE)))
        self.clock.now = stamp(date(2026, 12, 23), 6)
        self.bridge.accounts = (500, b'')
        with self.assertRaises(BankError):
            self.bank.fetch(ZONE)
        self.assertFalse(self.bank.due(datetime(2026, 12, 23, 8, tzinfo=ZONE)))
        self.assertTrue(self.bank.due(datetime(2026, 12, 23, 9, 1, tzinfo=ZONE)))


class TransactionTest(BankCase):
    def setUp(self):
        super().setUp()
        self.known = {'debt:d1': 'Card', 'spending': 'Checking', 'cash:c1': 'Savings'}
        self.send(('t1', date(2026, 12, 20), '-84.12', 'DUKE\n ENERGY'))
        self.bank.connect_token(TOKEN, ZONE)

    def send(self, *rows, errlist=(), account='check'):
        listed = [{'id': identifier, 'posted': stamp(day) if day else 0, 'amount': amount, 'description': text}
                  for identifier, day, amount, text in rows]
        accounts = [{'id': name, 'name': name, 'balance': '10.00', 'transactions': listed if name == account else [
            {'id': 'other', 'posted': stamp(TODAY), 'amount': '-1.00', 'description': 'PRIVATE'}]} for name in ('check', 'card', 'save')]
        self.bridge.accounts = (200, account_set(*accounts, errlist=errlist))

    def link(self, **links):
        self.bank.set_links({account: {'target': target} for account, target in links.items()}, self.known)

    def sync(self, days=0):
        self.clock.now += days * 86400
        self.bank.fetch(ZONE)
        return self.bridge.calls[-1][1]

    def start(self, url):
        return round((self.clock.now - int(parse_qs(urlsplit(url).query)['start-date'][0])) / 86400)

    def test_nothing_is_downloaded_until_an_account_is_linked(self):
        self.assertIn('balances-only=1', self.sync())
        self.link(save='cash:c1')
        self.assertIn('balances-only=1', self.sync())
        self.assertEqual(self.bank.transactions(), [])

    def test_only_linked_spending_and_debt_accounts_are_kept(self):
        self.link(check='spending', save='cash:c1')
        self.assertNotIn('balances-only', self.sync())
        self.assertEqual(self.bank.transactions(), [
            {'account': 'check', 'id': 't1', 'date': '2026-12-20', 'amount': -8412, 'text': 'DUKE ENERGY'}])
        self.assertNotIn(b'PRIVATE', self.path.read_bytes())
        self.link(save='cash:c1')
        self.assertEqual(self.bank.transactions(), [])
        self.assertNotIn(b'DUKE', self.path.read_bytes())

    def test_the_first_sync_reaches_back_and_later_ones_overlap(self):
        self.link(check='spending')
        self.assertEqual(self.start(self.sync()), 88)
        self.assertEqual(self.start(self.sync(1)), 11)
        self.link(check='spending', card='debt:d1')
        self.assertEqual(self.start(self.sync(1)), 88, 'A newly linked account needs its history.')
        self.assertEqual(self.start(self.sync(200)), 88)

    def test_no_request_covers_more_than_45_days_and_none_are_skipped(self):
        self.link(check='spending')
        self.bridge.calls.clear()
        self.sync()
        recent, earlier = (parse_qs(urlsplit(url).query) for _, url, _ in self.bridge.calls)
        self.assertEqual(recent['start-date'], earlier['end-date'])
        self.assertNotIn('end-date', recent)
        spans = [self.clock.now - int(recent['start-date'][0]), int(earlier['end-date'][0]) - int(earlier['start-date'][0])]
        self.assertLess(max(spans), 45 * 86400)

    def test_balances_are_kept_when_the_older_part_fails(self):
        self.link(check='spending')
        good = self.bridge.accounts
        answers = [good, (500, b'')]
        self.bank.http = lambda *args: answers.pop(0)
        self.assertEqual(len(self.bank.fetch(ZONE)), 3)
        overview = self.bank.overview()
        self.assertIsNone(overview['problem'])
        self.assertIn('error 500', overview['messages'][0])
        self.assertEqual(len(self.bank.transactions()), 1)
        self.bank.http = self.bridge
        self.assertEqual(self.start(self.sync(1)), 88, 'The next sync tries the older part again.')
        self.assertEqual(self.bank.overview()['messages'], [])

    def test_only_a_banks_own_trouble_points_to_simplefin(self):
        self.link(check='spending')
        for code, expected in (('gen.api', False), ('con.auth', True), ('act.failed', False)):
            self.send(errlist=[{'code': code, 'msg': 'Something'}])
            self.sync(1)
            with self.subTest(code=code):
                self.assertEqual((self.bank.overview()['messages'], self.bank.overview()['sign_in']), (['Something'], expected))

    def test_an_account_with_trouble_is_asked_for_everything_again(self):
        self.link(check='spending')
        self.send(errlist=[{'code': 'act.failed', 'msg': 'Try later', 'account_id': 'check'}])
        self.sync()
        self.assertEqual(self.start(self.sync(1)), 88)

    def test_old_unposted_and_unreadable_transactions_are_dropped(self):
        self.link(check='spending')
        self.send(('a', date(2026, 12, 21), '5.00', ''), ('b', None, '-5.00', 'Pending'), ('c', TODAY, 'x', 'Bad'), ('d', TODAY, '0', 'Zero'),
                  ('e', date(2026, 8, 1), '-5.00', 'Old'))
        self.sync()
        self.assertEqual([(row['id'], row['text']) for row in self.bank.transactions()], [('a', 'No description')])
        self.sync(120)
        self.send()
        self.sync()
        self.assertEqual(self.bank.transactions(), [])

    def test_disconnecting_forgets_transactions(self):
        self.link(check='spending')
        self.sync()
        self.bank.dismiss('0123456789abcdef', 'b1@2026-12', TODAY)
        self.assertEqual(self.bank.dismissed(), {('0123456789abcdef', 'b1@2026-12')})
        self.bank.disconnect()
        self.assertEqual((self.bank.transactions(), self.bank.dismissed()), ([], set()))
        self.assertNotIn(b'DUKE', self.path.read_bytes())


def workspace():
    state = empty(TODAY)
    mutate(state, 'debt', dict(name='Card', kind='revolving', scope='paycheck', active=True, apr=2499, apr_verified=True, minimum=4000,
                               regular=10000, cadence='Monthly', balance=160000, balance_date='2026-12-01'), TODAY)
    mutate(state, 'cash-account', dict(name='Savings', active=True, balance=50000, balance_date='2026-12-01'), TODAY)
    return state


def bank_account(identifier, balance, day='2026-12-22', currency='USD'):
    return {'id': identifier, 'name': identifier, 'connection': 'Bank', 'currency': currency, 'balance': balance, 'date': day}


class ApplyTest(TestCase):
    def setUp(self):
        self.state = workspace()
        self.card, self.savings = self.state['debts'][0]['id'], self.state['cash_accounts'][0]['id']

    def apply(self, accounts, links, state=None):
        return apply_balances(state or self.state, accounts, links, TODAY)

    def test_a_card_reported_as_negative_is_recorded_as_owed(self):
        updated, changed = self.apply([bank_account('a', -150025)], {'a': {'target': f'debt:{self.card}', 'flip': False}})
        self.assertEqual(changed, ['Card'])
        self.assertEqual(updated['debts'][0]['history'][-1], {'date': '2026-12-22', 'amount': 150025, 'source': SOURCE, 'notes': ''})
        self.assertEqual(self.state['debts'][0]['history'][-1]['amount'], 160000, 'The original is left alone.')
        flipped, _ = self.apply([bank_account('a', 150025)], {'a': {'target': f'debt:{self.card}', 'flip': True}})
        self.assertEqual(flipped['debts'][0]['history'][-1]['amount'], 150025)

    def test_cash_and_the_spending_account(self):
        links = {'s': {'target': f'cash:{self.savings}', 'flip': False}, 'c': {'target': 'spending', 'flip': False}}
        updated, changed = self.apply([bank_account('s', 52000), bank_account('c', 240000, '2026-12-21')], links)
        self.assertEqual(sorted(changed), ['Savings', 'Spending account'])
        self.assertEqual(updated['cash_accounts'][0]['history'][-1]['amount'], 52000)
        self.assertEqual((updated['settings']['cash'], updated['settings']['cash_as_of']), (240000, '2026-12-21'))
        again, changed = self.apply([bank_account('c', 240000, '2026-12-21')], links, updated)
        self.assertEqual(changed, [])

    def test_a_newer_balance_entered_by_hand_is_kept(self):
        mutate(self.state, 'balance', {'id': self.card, 'amount': 90000, 'date': '2026-12-22'}, TODAY)
        _, changed = self.apply([bank_account('a', -150025, '2026-12-21')], {'a': {'target': f'debt:{self.card}', 'flip': False}})
        self.assertEqual(changed, [])

    def test_an_unchanged_balance_moves_forward_instead_of_piling_up(self):
        history = [{'date': '2026-12-20', 'amount': 500, 'source': SOURCE, 'notes': ''}]
        moved, changed = record(history, '2026-12-22', 500)
        self.assertEqual((moved, changed), ([{'date': '2026-12-22', 'amount': 500, 'source': SOURCE, 'notes': '', 'since': '2026-12-20'}], True))
        self.assertEqual(record(moved, '2026-12-22', 500), (moved, False))
        self.assertEqual(record(moved, '2026-12-24', 500)[0][0]['since'], '2026-12-20')
        manual = [{'date': '2026-12-20', 'amount': 500, 'source': 'Manual update', 'notes': ''}]
        self.assertEqual(len(record(manual, '2026-12-22', 500)[0]), 2, 'A typed balance stays in history.')

    def test_what_is_skipped(self):
        link = {'target': f'debt:{self.card}', 'flip': False}
        for account in (bank_account('a', None), bank_account('a', -100, None), bank_account('a', -100, currency='CAD')):
            with self.subTest(account=account):
                self.assertEqual(self.apply([account], {'a': link})[1], [])
        self.assertEqual(self.apply([bank_account('b', -100)], {'a': link})[1], [])
        self.state['debts'][0]['active'] = False
        self.assertEqual(self.apply([bank_account('a', -100)], {'a': link})[1], [])
        self.assertNotIn(f'debt:{self.card}', targets(self.state))

    def test_a_date_after_today_counts_as_today(self):
        updated, _ = self.apply([bank_account('a', -100, '2026-12-23')], {'a': {'target': f'debt:{self.card}', 'flip': False}})
        self.assertEqual(updated['debts'][0]['history'][-1]['date'], '2026-12-22')


class MergedHistoryTest(TestCase):
    def test_back_to_back_syncs_share_one_entry(self):
        with TemporaryDirectory() as folder:
            store = Store(Path(folder) / 'fincom.sqlite3', TODAY)
            state = store.write(0, workspace(), action='import')
            state = store.write(state['revision'], {**state, 'import': 'a'}, action='quick-edit')
            for change in ('b', 'c', 'd'):
                state = store.write(state['revision'], {**state, 'import': change}, action='bank-sync', subject=change, merge=True)
            history = store.history()
            self.assertEqual([(row['action'], row['subject']) for row in history], [('bank-sync', 'd'), ('quick-edit', '')])
            self.assertEqual(store.version(history[0]['revision'])[1]['import'], 'a', 'Reverting undoes every sync in the run.')
            state = store.write(state['revision'], {**state, 'import': 'e'}, action='quick-edit')
            store.write(state['revision'], {**state, 'import': 'f'}, action='bank-sync', merge=True)
            self.assertEqual([row['action'] for row in store.history()], ['bank-sync', 'quick-edit', 'bank-sync', 'quick-edit'])


class BankServerTest(ServerTest):
    # Only the tests below; ServerTest's own run in test_server.
    locals().update({name: None for name in dir(ServerTest) if name.startswith('test_')})

    def setUp(self):
        super().setUp()
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.bridge = FakeBridge()
        self.server.bank = BankSync(Path(temp.name) / 'fincom.bank.sqlite3', clock=Clock(), http=self.bridge)
        state = self.server.store.read()
        mutate(state, 'debt', dict(name='Card', kind='revolving', scope='paycheck', active=True, apr=2499, apr_verified=True, minimum=4000,
                                   regular=10000, cadence='Monthly', balance=160000, balance_date='2026-12-01'), TODAY)
        self.server.store.write(state['revision'], state)
        self.card = self.server.store.read()['debts'][0]['id']

    def post(self, path, body=None):
        return self.request('POST', path, body or {}, {'Content-Type': 'application/json', 'X-FinCom-Request': '1'})

    def test_connect_link_and_record(self):
        self.assertEqual(self.request('GET', '/api/view?bank=1')[1]['bank'], {'connected': False})
        self.assertEqual(self.post('/api/bank/connect', {'token': TOKEN})[0], 200)
        bank = self.request('GET', '/api/view?bank=1')[1]['bank']
        self.assertEqual([row['id'] for row in bank['accounts']], ['card', 'check'])
        self.assertNotIn('pass456', json.dumps(bank))
        status, body = self.post('/api/bank/links', {'links': {'card': {'target': f'debt:{self.card}', 'flip': False}}})
        self.assertEqual((status, body), (200, {'recorded': ['Card']}))
        state = self.server.store.read()
        self.assertEqual(state['debts'][0]['history'][-1]['amount'], 150025)
        self.assertEqual(self.server.store.history()[0]['action'], 'bank-sync')
        self.assertEqual(self.post('/api/bank/sync')[0], 400, 'Sync now waits a few minutes.')
        self.assertEqual(self.post('/api/bank/disconnect')[0], 200)
        self.assertNotIn('bank', json.dumps(self.server.store.read()).replace('bank-sync', ''))

    def create(self, account='card', name='New card', kind='revolving', flip=False):
        return self.post('/api/bank/create', {'account': account, 'name': name, 'kind': kind, 'flip': flip})

    def test_creating_a_debt_links_it_and_records_its_balance_in_one_change(self):
        self.post('/api/bank/connect', {'token': TOKEN})
        self.post('/api/bank/links', {'links': {'check': {'target': 'spending', 'flip': False}}})
        before = self.server.store.read()['revision']
        status, body = self.create()
        self.assertEqual((status, body), (200, {'revision': before + 1, 'name': 'New card'}))
        state = self.server.store.read()
        debt = state['debts'][-1]
        self.assertEqual((debt['name'], debt['kind'], debt['active'], debt['apr'], debt['minimum']),
                         ('New card', 'revolving', True, None, None))
        self.assertEqual(debt['history'], [{'date': '2026-12-22', 'amount': 150025, 'source': SOURCE, 'notes': ''}])
        self.assertEqual(self.server.store.history()[0]['subject'], 'New card')
        self.assertEqual(self.server.bank.links(), {'check': {'target': 'spending', 'flip': False},
                                                    'card': {'target': f"debt:{debt['id']}", 'flip': False}})
        self.assertEqual(self.request('GET', '/api/view?bank=1')[0], 200)

    def test_creating_a_cash_account_and_flipping_a_sign(self):
        self.post('/api/bank/connect', {'token': TOKEN})
        self.assertEqual(self.create('check', 'Checking', 'cash')[0], 200)
        self.assertEqual(self.server.store.read()['cash_accounts'][-1]['history'][-1]['amount'], 240000)
        self.assertEqual(self.create('card', 'Backwards', 'installment', True)[0], 200)
        self.assertEqual(self.server.store.read()['debts'][-1]['history'][-1]['amount'], -150025)

    def test_an_account_is_created_once_and_only_from_a_real_bank_account(self):
        self.post('/api/bank/connect', {'token': TOKEN})
        for change, words in (({'account': 'gone'}, 'no longer'), ({'account': ['card']}, 'no longer'), ({'name': ' '}, 'name'),
                              ({'name': 'cARD'}, 'already has'), ({'kind': 'spending'}, 'type'), ({'flip': 'yes'}, 'sign')):
            revision = self.server.store.read()['revision']
            with self.subTest(change=change):
                status, body = self.create(**change)
                self.assertEqual(status, 400)
                self.assertIn(words, body['error'])
                self.assertEqual(self.server.store.read()['revision'], revision)
                self.assertEqual(self.server.bank.links(), {})
        self.assertEqual(self.create()[0], 200)
        status, body = self.create(name='Another')
        self.assertEqual(status, 400)
        self.assertIn('already linked', body['error'])

    def test_an_account_can_be_created_again_after_an_undo(self):
        self.post('/api/bank/connect', {'token': TOKEN})
        before = self.server.store.read()
        self.create()
        state = self.server.store.read()
        self.server.store.write(state['revision'], {**state, 'debts': before['debts']})
        self.assertEqual(self.create()[0], 200)
        state = self.server.store.read()
        self.assertEqual(self.server.bank.links()['card']['target'], f"debt:{state['debts'][-1]['id']}")

    def test_other_currencies_cannot_be_created(self):
        self.bridge.accounts = (200, account_set({'id': 'euro', 'name': 'Euro', 'balance': '5.00', 'currency': 'EUR'}))
        self.post('/api/bank/connect', {'token': TOKEN})
        self.assertIn('US dollars', self.create('euro', 'Euro', 'cash')[1]['error'])

    def test_bad_tokens_and_refusals_are_explained(self):
        status, body = self.post('/api/bank/connect', {'token': 'nope'})
        self.assertEqual(status, 400)
        self.bridge.claim = (403, b'')
        status, body = self.post('/api/bank/connect', {'token': TOKEN})
        self.assertEqual(status, 502)
        self.assertIn('claimed', body['error'])
        self.assertEqual(self.post('/api/bank/links', {'links': {'unknown': {'target': 'spending'}}})[0], 400)

    def test_payees_are_sorted_into_expenses_and_surprises_are_dismissed(self):
        today = datetime.now(ZONE).date()
        state = self.server.store.read()
        mutate(state, 'expense', dict(name='Groceries', category='Groceries', scope='paycheck', typical=40000, active=True,
                                      frequency='biweekly', every_two_weeks_from=today.isoformat()), today)
        self.server.store.write(state['revision'], state)
        food = state['bills'][-1]['id']
        bought = [('t1', 0, '-61.50', 'KROGER 12'), ('t2', 2, '-15.99', 'STREAMBOX'), ('t3', 32, '-15.99', 'STREAMBOX')]
        self.bridge.accounts = (200, account_set({'id': 'check', 'name': 'Checking', 'balance': '2400.00', 'balance-date': stamp(today), 'transactions': [
            {'id': key, 'posted': stamp(today - timedelta(days=ago)), 'amount': amount, 'description': text} for key, ago, amount, text in bought]}))
        self.server.bank.clock = lambda: float(stamp(today, 9))
        self.post('/api/bank/connect', {'token': TOKEN})
        self.post('/api/bank/links', {'links': {'check': {'target': 'spending', 'flip': False}}})
        self.server.bank.fetch(ZONE)
        spending = lambda: self.request('GET', '/api/view?spending=1')[1]['spending']
        self.assertEqual({row['id']: row['to'] for row in spending()['payees']}, {'KROGER': '', 'STREAMBOX': ''})
        for bad in ({}, {'payees': {}}, {'payees': ['KROGER']}, {'payees': {'NOBODY': food}}, {'payees': {'KROGER': 'other'}}, {'payees': {'KROGER': None}},
                    {'payees': {'KROGER': food, 'STREAMBOX': 'category:'}}):
            self.assertEqual(self.post('/api/bank/payee', bad)[0], 400)
        self.assertEqual(self.post('/api/bank/payee', {'payees': {'KROGER': food}})[0], 200)
        self.assertEqual({row['id']: row['to'] for row in spending()['payees']}, {'KROGER': food, 'STREAMBOX': ''})
        view = self.request('GET', '/api/view?cash=1')[1]
        (occurrence, seen), = view['payments']['occurrences'].items()
        self.assertEqual((occurrence, seen['amount'], view['notices']), (f'{food}@{today}', 6150, 1))
        self.assertEqual(view['cash']['unpaid'], 33850)
        self.assertNotIn('KROGER', json.dumps(view['state']))
        notice, = spending()['notices']
        self.assertEqual(self.post('/api/bank/dismiss', {'id': notice['id'], 'ref': 'x'})[0], 400)
        self.assertEqual(self.post('/api/bank/dismiss', {'id': notice['id'], 'ref': notice['ref']})[0], 200)
        self.assertEqual(spending()['notices'], [])
        self.assertEqual(self.post('/api/bank/payee', {'payees': {'KROGER': ''}})[0], 200)
        self.assertEqual(self.server.bank.sorting(), {})
        self.server.bank.sort_payees({'KROGER': food})
        self.assertEqual(self.post('/api/bank/payee', {'payees': {'KROGER': 'category:Dining', 'STREAMBOX': 'category:Movie night'}})[0], 200)
        self.assertIn('Movie night', spending()['categories'])
        kroger = lambda: next(row for row in spending()['payees'] if row['id'] == 'KROGER')
        ref = kroger()['purchases'][0]['ref']
        for bad in ({'ref': 'x', 'to': food}, {'ref': ref}, {'ref': ref, 'to': 'other'}, {'ref': [ref], 'to': food}):
            self.assertEqual(self.post('/api/bank/purchase', bad)[0], 400)
        self.assertEqual(self.post('/api/bank/purchase', {'ref': ref, 'to': food})[0], 200)
        self.assertEqual([(row['to'], row['own']) for row in kroger()['purchases']], [(food, food)])
        self.assertEqual(self.post('/api/bank/purchase', {'ref': ref, 'to': ''})[0], 200)
        self.assertEqual([(row['to'], row['own']) for row in kroger()['purchases']], [('category:Dining', '')])
        self.server.bank.sort_purchase(ref, food, '2020-01-01')
        self.server.bank.fetch(ZONE)
        self.assertEqual(self.server.bank.exceptions(), {}, 'A purchase takes its category with it when it gets too old.')
        self.server.bank.sort_purchase(ref, food, today.isoformat())
        self.server.bank.disconnect()
        self.assertEqual((self.server.bank.sorting(), self.server.bank.exceptions()), ({}, {}))

    def test_an_extra_deposit_is_offered_counted_and_dismissed(self):
        today = datetime.now(ZONE).date()
        state = self.server.store.read()
        state['settings'].update(anchor=(today - timedelta(days=5)).isoformat(), income=200000)
        self.server.store.write(state['revision'], state)
        rows = [('t1', 40, '-5.00', 'CORNER CAFE'), ('t2', 5, '2000.00', 'ACME PAYROLL'), ('t3', 1, '6400.25', 'BANK TRANSFER')]
        self.bridge.accounts = (200, account_set({'id': 'check', 'name': 'Checking', 'balance': '2400.00', 'balance-date': stamp(today), 'transactions': [
            {'id': key, 'posted': stamp(today - timedelta(days=ago)), 'amount': amount, 'description': text} for key, ago, amount, text in rows]}))
        self.server.bank.clock = lambda: float(stamp(today, 9))
        self.post('/api/bank/connect', {'token': TOKEN})
        self.post('/api/bank/links', {'links': {'check': {'target': 'spending', 'flip': False}}})
        self.server.bank.fetch(ZONE)
        view = self.request('GET', '/api/view?cash=1&period=0')[1]
        extra, = view['payments']['extras']
        self.assertEqual((extra['amount'], extra['period']), (640025, 0))
        count = {'operation': 'count', 'amount': extra['amount'], 'date': extra['date'], 'bank': extra['ref']}
        self.assertEqual(self.mutate('deposit', count, view['state']['revision'])[0], 200)
        after = self.request('GET', '/api/view?cash=1&period=0')[1]
        self.assertEqual((after['payments']['extras'], after['dashboard']['selected']['income']), ([], 840025))
        self.assertNotIn('BANK TRANSFER', json.dumps(after['state']))
        self.assertEqual(self.mutate('revert', {'to': view['state']['revision']}, after['state']['revision'])[0], 200)
        self.assertEqual(self.post('/api/bank/dismiss', {'id': extra['id'], 'ref': 'x'})[0], 400)
        self.assertEqual(self.post('/api/bank/dismiss', {'id': extra['id'], 'ref': extra['ref']})[0], 200)
        self.assertEqual(self.request('GET', '/api/view?cash=1&period=0')[1]['payments']['extras'], [])

    def test_a_renamed_payee_is_offered_and_turned_down(self):
        self.assertEqual(self.post('/api/bank/dismiss', {'id': 'x', 'ref': 'y'})[0], 400, 'Nothing to dismiss without a bank.')
        today = datetime.now(ZONE).date()
        state = self.server.store.read()
        when = (today - timedelta(days=4)).isoformat()
        mutate(state, 'item', dict(name='Roof', planned=50000, scope='paycheck', planned_on=when, due_on=None, minimum=None), today)
        item = state['items'][-1]['id']
        mutate(state, 'quick-item', {'id': item, 'operation': 'paid', 'amount': 50000, 'date': when}, today)
        self.server.store.write(state['revision'], state)
        rows = [('t1', 40, '-5.00', 'CORNER CAFE'), ('t2', 2, '-499.38', 'NEWBRAND PPD')]
        self.bridge.accounts = (200, account_set({'id': 'check', 'name': 'Checking', 'balance': '2400.00', 'balance-date': stamp(today), 'transactions': [
            {'id': key, 'posted': stamp(today - timedelta(days=ago)), 'amount': amount, 'description': text} for key, ago, amount, text in rows]}))
        self.server.bank.clock = lambda: float(stamp(today, 9))
        self.post('/api/bank/connect', {'token': TOKEN})
        self.post('/api/bank/links', {'links': {'check': {'target': 'spending', 'flip': False}}})
        self.server.bank.fetch(ZONE)
        waiting = lambda: self.request('GET', '/api/view?cash=1')[1]['cash']['uncleared']
        match = waiting()[0]['match']
        self.assertEqual((match['amount'], match['text']), (49938, 'NEWBRAND PPD'))
        for bad in ({'id': item, 'ref': 'x'}, {'id': 'x', 'ref': match['ref']}, {'id': item, 'ref': [match['ref']]}):
            self.assertEqual(self.post('/api/bank/dismiss', bad)[0], 400)
        self.assertEqual(self.post('/api/bank/dismiss', {'id': item, 'ref': match['ref']})[0], 200)
        self.assertIsNone(waiting()[0]['match'])

    def test_a_shortfall_announces_itself_once(self):
        today = datetime.now(ZONE).date()
        state = self.server.store.read()
        state['settings'].update(anchor=today.isoformat(), cadence=14, income=200000, cash=50000, cash_as_of=today.isoformat())
        mutate(state, 'item', dict(name='Roof', planned=300000, scope='paycheck', planned_on=(today + timedelta(days=3)).isoformat(),
                                   due_on=None, minimum=None), today)
        self.server.store.write(state['revision'], state)
        short = lambda: self.request('GET', '/api/view?cash=1')[1]['ahead']['shortfall']
        seen = {key: short()[key] for key in ('payday', 'level', 'amount')}
        self.assertTrue(short()['announce'])
        for changed in (None, 5, [], [None], seen, [{**seen, 'amount': seen['amount'] + 1}], [{**seen, 'payday': [1]}]):
            self.assertEqual(self.post('/api/bank/shortfall', {'shown': changed})[0], 200)
            self.assertTrue(short()['announce'], 'Only the shortfall that was shown counts as seen.')
        revision = self.server.store.read()['revision']
        self.assertEqual(self.post('/api/bank/shortfall', {'shown': [seen]})[0], 200)
        self.assertFalse(short()['announce'])
        self.assertEqual(self.server.store.read()['revision'], revision, 'Seeing a warning isn’t a change to the plan.')
        self.assertNotIn('ahead', self.request('GET', '/api/view')[1])
        self.server.bank.note_shortfall((today + timedelta(days=40)).isoformat(), 'usual', 100, today + timedelta(days=30))
        self.assertEqual(len(self.server.bank.shortfalls()), 1, 'Past paydays are forgotten.')

    def test_a_bill_payment_is_offered_confirmed_and_dismissed(self):
        today = datetime.now(ZONE).date()
        self.server.bank.clock = lambda: float(stamp(today, 9))
        state = self.server.store.read()
        mutate(state, 'bill', dict(name='Duke Energy', category='Utilities', scope='paycheck', due_day=today.day, planned_day=today.day,
                                   typical=9000, autopay='no', movable=False, active=True), today)
        state['bills'][-1]['starts_on'] = today.isoformat()
        self.server.store.write(state['revision'], state)
        self.bridge.accounts = (200, account_set({'id': 'check', 'name': 'Checking', 'balance': '2400.00', 'balance-date': stamp(today),
                                                  'transactions': [{'id': 't1', 'posted': stamp(today), 'amount': '-84.12',
                                                                    'description': 'DUKE ENERGY'}]}))
        self.post('/api/bank/connect', {'token': TOKEN})
        self.post('/api/bank/links', {'links': {'check': {'target': 'spending', 'flip': False}}})
        self.server.bank.fetch(ZONE)
        self.server.bank.clock = lambda: float(stamp(today, 10))
        self.assertNotIn('payments', self.request('GET', '/api/view')[1])
        view = self.request('GET', '/api/view?cash=1')[1]
        (item, found), = view['payments']['found'].items()
        self.assertEqual((found['amount'], found['date'], found['text']), (8412, today.isoformat(), 'DUKE ENERGY'))
        self.assertEqual((view['cash']['balance'], view['cash']['unconfirmed'], view['cash']['unpaid']), (240000, 1, 0))
        paid = {'id': item, 'operation': 'paid', 'amount': 8412, 'date': found['date'], 'bank': found['ref']}
        self.assertEqual(self.mutate('quick-item', paid, view['state']['revision'])[0], 200)
        after = self.request('GET', '/api/view?cash=1')[1]
        self.assertEqual((after['payments']['found'], after['cash']['clearing']), ({}, 0))
        self.assertNotIn('DUKE ENERGY', json.dumps(after['state']))
        self.assertEqual(self.mutate('revert', {'to': view['state']['revision']}, after['state']['revision'])[0], 200)
        for bad in ({}, {'ref': found['ref'], 'id': 'other'}, {'ref': 'x', 'id': item}, {'ref': found['ref'], 'id': [item]}):
            self.assertEqual(self.post('/api/bank/dismiss', bad)[0], 400)
        self.assertEqual(self.post('/api/bank/dismiss', {'ref': found['ref'], 'id': item})[0], 200)
        view = self.request('GET', '/api/view?cash=1')[1]
        self.assertEqual((view['payments']['found'], view['cash']['unpaid']), ({}, 9000))
