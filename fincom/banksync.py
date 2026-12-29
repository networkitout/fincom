"""Read-only bank balances and transactions from SimpleFIN, following https://www.simplefin.org/protocol.html.

The access address SimpleFIN hands out works like a password to your bank data. It lives in its own file beside the
database, readable only by FinCom, and never goes into backups, exports, the version history, or the browser. Transactions live
there too, for the spending account and debts only. The browser sees one when it looks like a bill payment.
"""
import base64
import binascii
import json
import os
import re
import sqlite3
import ssl
import time
import urllib.error
import urllib.request
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from threading import Lock
from urllib.parse import unquote, urlsplit, urlunsplit

from .data import KINDS, boolean, choice, mutate, name

SOURCE = 'Bank sync'
MAX_RESPONSE = 5 * 1024 * 1024
TIMEOUT = 60
MANUAL_GAP = 5 * 60
RETRY_GAP = 3 * 60 * 60
SYNC_HOUR = 6
MESSAGE_LIMIT = 300
KEEP_DAYS = 90
# SimpleFIN warns about requests for more than 45 days, so longer stretches go in parts. It suggests asking again for the
# last few days so nothing slips through.
FIRST_DAYS, REQUEST_DAYS, OVERLAP_DAYS = 88, 44, 10
BAD_TOKEN = 'That doesn’t look like a SimpleFIN setup token. Copy the whole token from SimpleFIN Bridge and paste it again.'


class BankError(Exception):
    """SimpleFIN couldn't be reached, or it refused. The message is safe to show."""


def bank_path(database):
    return database.with_suffix('.bank.sqlite3')


class NoRedirects(urllib.request.HTTPRedirectHandler):
    # A redirect could carry the credentials somewhere else, or to plain HTTP.
    def redirect_request(self, *args, **kwargs):
        raise BankError('SimpleFIN sent FinCom somewhere unexpected, so FinCom stopped. Try again later.')


def https_request(url, method='GET', headers=None):
    """Returns (status, body). Certificates are always checked."""
    if urlsplit(url).scheme != 'https':
        raise BankError('FinCom only talks to SimpleFIN over HTTPS.')
    opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ssl.create_default_context()), NoRedirects)
    # SimpleFIN's firewall turns away Python's default user agent.
    headers = {'User-Agent': 'FinCom', 'Accept': 'application/json', **(headers or {})}
    request = urllib.request.Request(url, method=method, headers=headers, data=b'' if method == 'POST' else None)
    try:
        with opener.open(request, timeout=TIMEOUT) as response:
            body = response.read(MAX_RESPONSE + 1)
            if len(body) > MAX_RESPONSE:
                raise BankError('SimpleFIN sent more data than FinCom expects. Try again later.')
            return response.status, body
    except urllib.error.HTTPError as error:
        # SimpleFIN explains a refusal in the body, so keep it for the person to read.
        try:
            with error:
                return error.code, error.read(MAX_RESPONSE)
        except OSError:
            return error.code, b''
    except (urllib.error.URLError, OSError) as error:
        raise BankError('FinCom couldn’t reach SimpleFIN. Check the server’s internet connection, then try again.') from error


def claim_url(token):
    text = ''.join(str(token or '').split())
    url = None
    for decode in (base64.b64decode, base64.urlsafe_b64decode):
        try:
            url = decode(text + '=' * (-len(text) % 4)).decode('utf-8')
            break
        except (binascii.Error, UnicodeDecodeError, ValueError):
            continue
    parts = urlsplit(url or '')
    if not text or parts.scheme != 'https' or not parts.hostname or parts.username or parts.password:
        raise ValueError(BAD_TOKEN)
    return url


def split_access(access):
    """The address without its credentials, and the Basic header that carries them instead."""
    try:
        parts = urlsplit(access.strip())
        host, port = parts.hostname, parts.port
    except ValueError:
        host = None
    if not host or parts.scheme != 'https' or parts.username is None or parts.query or parts.fragment:
        raise BankError('SimpleFIN sent an access address FinCom can’t use. Try again with a new setup token.')
    host = f'[{host}]' if ':' in host else host
    base = urlunsplit(('https', host + (f':{port}' if port else ''), parts.path.rstrip('/'), '', ''))
    secret = f'{unquote(parts.username)}:{unquote(parts.password or "")}'.encode('utf-8')
    return base, 'Basic ' + base64.b64encode(secret).decode('ascii')


def clean(text, limit=MESSAGE_LIMIT):
    """Bank text is shown in FinCom, so keep it short and printable. The browser escapes it too."""
    text = re.sub(r'[\x00-\x1f\x7f]+', ' ', str(text or '')).strip()
    return text[:limit]


def cents(value):
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not amount.is_finite() or abs(amount) > Decimal('1000000000'):
        return None
    return int((amount * 100).to_integral_value())


def explanations(data):
    """The messages SimpleFIN put in an Account Set, in the current and the older form."""
    current, older = (data.get(key) if isinstance(data.get(key), list) else [] for key in ('errlist', 'errors'))
    messages = [clean(error.get('msg')) for error in current if isinstance(error, dict)]
    messages += [clean(error) for error in older if isinstance(error, str)]
    return [message for message in messages if message]


def needs_sign_in(data):
    """Whether a bank wants the person to do something in SimpleFIN Bridge."""
    errors = data.get('errlist') if isinstance(data.get('errlist'), list) else []
    return any(isinstance(error, dict) and str(error.get('code')).startswith('con.') for error in errors)


def refusal(status, body):
    try:
        data = json.loads(body)
    except ValueError:
        data = None
    reasons = explanations(data) if isinstance(data, dict) else []
    if reasons:
        return f'SimpleFIN couldn’t list your accounts. It says: {" ".join(reasons)}'
    return f'SimpleFIN had a problem (error {status}). FinCom will try again later.'


def read_accounts(body, zone):
    """Turn an Account Set into the few facts FinCom keeps, and the messages to show."""
    try:
        data = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise BankError('SimpleFIN sent something FinCom couldn’t read. Try again later.') from error
    if not isinstance(data, dict) or not isinstance(data.get('accounts'), list):
        raise BankError('SimpleFIN sent something FinCom couldn’t read. Try again later.')
    connections = {row.get('conn_id'): clean(row.get('name'), 120)
                   for row in data.get('connections') or [] if isinstance(row, dict)}
    accounts = []
    for row in data['accounts']:
        if not isinstance(row, dict) or not isinstance(row.get('id'), str) or not row['id']:
            continue
        org = row.get('org') if isinstance(row.get('org'), dict) else {}
        try:
            observed = datetime.fromtimestamp(int(row.get('balance-date')), zone).date().isoformat()
        except (TypeError, ValueError, OverflowError, OSError):
            observed = None
        accounts.append({
            'id': clean(row['id'], 200), 'name': clean(row.get('name'), 120) or 'Account',
            'connection': connections.get(row.get('conn_id')) or clean(row.get('conn_name') or org.get('name'), 120),
            'currency': clean(row.get('currency'), 20), 'balance': cents(row.get('balance')), 'date': observed,
        })
    return accounts, explanations(data)


def read_transactions(body, zone, accounts):
    """Posted transactions of the given accounts, and the accounts SimpleFIN had no trouble with."""
    data = json.loads(body)
    failed = {error.get('account_id') for error in data.get('errlist') or [] if isinstance(error, dict)}
    rows, complete = [], set()
    for account in data['accounts']:
        if not isinstance(account, dict) or account.get('id') not in accounts:
            continue
        if account['id'] not in failed:
            complete.add(account['id'])
        for row in account.get('transactions') or []:
            if not isinstance(row, dict) or not isinstance(row.get('id'), str) or not row['id'] or row.get('pending'):
                continue
            amount = cents(row.get('amount'))
            try:
                seconds = int(row.get('posted'))
                posted = datetime.fromtimestamp(seconds, zone).date().isoformat() if seconds > 0 else None
            except (TypeError, ValueError, OverflowError, OSError):
                posted = None
            if amount and posted:
                text = ' '.join(clean(row.get('description') or row.get('payee'), 160).split()) or 'No description'
                rows.append((account['id'], clean(row['id'], 200), posted, amount, text))
    return rows, complete


def tracked(links):
    """Bank accounts whose transactions can show a bill being paid. Savings aren't read."""
    return {account for account, link in links.items() if link['target'] == 'spending' or link['target'].startswith('debt:')}


class BankSync:
    def __init__(self, path, clock=time.time, http=https_request):
        self.path = path
        self.clock = clock
        self.http = http
        # One conversation with SimpleFIN at a time, so a press of Sync now can't overlap the morning sync.
        self.lock = Lock()
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS connection (id INTEGER PRIMARY KEY CHECK (id = 1), access TEXT, '
                       'connected REAL)')
            db.execute('CREATE TABLE IF NOT EXISTS status (id INTEGER PRIMARY KEY CHECK (id = 1), data TEXT)')
            db.execute('CREATE TABLE IF NOT EXISTS links (account TEXT PRIMARY KEY, target TEXT, flip INTEGER)')
            db.execute('CREATE TABLE IF NOT EXISTS transactions (account TEXT, id TEXT, posted TEXT, amount INTEGER, '
                       'description TEXT, PRIMARY KEY (account, id))')
            # What each payee's purchases are for, and single purchases that differ from their payee. See categories.py.
            db.execute('CREATE TABLE IF NOT EXISTS sorting (payee TEXT PRIMARY KEY, target TEXT)')
            db.execute('CREATE TABLE IF NOT EXISTS exceptions (ref TEXT PRIMARY KEY, target TEXT, saved TEXT)')
            # Suggestions the person turned down.
            db.execute('CREATE TABLE IF NOT EXISTS dismissed (ref TEXT, item TEXT, saved TEXT, PRIMARY KEY (ref, item))')
            # Shortfalls the person has been told about, so the pop-up doesn't come back until one gets worse.
            db.execute('CREATE TABLE IF NOT EXISTS shortfalls (payday TEXT PRIMARY KEY, level TEXT, amount INTEGER)')
        os.chmod(path, 0o600)

    def connect(self):
        connection = sqlite3.connect(self.path, timeout=10)
        # Deleted rows are overwritten, so disconnecting leaves no copy of the access address in the file.
        connection.execute('PRAGMA secure_delete = ON')
        return connection

    def _access(self):
        with closing(self.connect()) as db:
            row = db.execute('SELECT access, connected FROM connection').fetchone()
        return row

    def connected(self):
        return self._access() is not None

    def status(self):
        with closing(self.connect()) as db:
            row = db.execute('SELECT data FROM status').fetchone()
        return json.loads(row[0]) if row else {}

    def _save_status(self, **changes):
        status = {**self.status(), **changes}
        with closing(self.connect()) as db, db:
            db.execute('INSERT OR REPLACE INTO status VALUES (1, ?)', (json.dumps(status),))
        return status

    def links(self):
        with closing(self.connect()) as db:
            return {account: {'target': target, 'flip': bool(flip)}
                    for account, target, flip in db.execute('SELECT account, target, flip FROM links')}

    def connect_token(self, token, zone):
        """Trade a setup token for an access address, then read the accounts it opens."""
        url = claim_url(token)
        with self.lock:
            status, body = self.http(url, 'POST')
            if status == 403:
                raise BankError('SimpleFIN didn’t accept this token, so it may have been used already. If you didn’t use '
                                'it yourself, turn it off in SimpleFIN Bridge, because someone else may have claimed it.')
            if status != 200:
                raise BankError(f'SimpleFIN couldn’t finish connecting (error {status}). Try again with a new token later.')
            access = body.decode('utf-8', 'replace').strip()
            split_access(access)
            with closing(self.connect()) as db, db:
                db.execute('DELETE FROM links')
                db.execute('DELETE FROM status')
                db.execute('DELETE FROM transactions')
                db.execute('DELETE FROM dismissed')
                db.execute('INSERT OR REPLACE INTO connection VALUES (1, ?, ?)', (access, self.clock()))
            try:
                return self._fetch(zone)
            except BankError:
                # The token is spent and the connection is saved, so this isn't a failure to connect. Settings shows why.
                return []

    def disconnect(self):
        with self.lock, closing(self.connect()) as db, db:
            db.execute('DELETE FROM connection')
            db.execute('DELETE FROM links')
            db.execute('DELETE FROM status')
            db.execute('DELETE FROM transactions')
            db.execute('DELETE FROM dismissed')
            db.execute('DELETE FROM sorting')
            db.execute('DELETE FROM exceptions')
            db.execute('DELETE FROM shortfalls')

    def fetch(self, zone, manual=False):
        with self.lock:
            last = self.status().get('last_attempt')
            if manual and last and self.clock() - last < MANUAL_GAP:
                raise ValueError('FinCom checked SimpleFIN a few minutes ago. Try again in a few minutes.')
            return self._fetch(zone)

    def _fetch(self, zone):
        found = self._access()
        if found is None:
            raise ValueError('Connect SimpleFIN first.')
        base, header = split_access(found[0])
        before = self.status()
        self._save_status(last_attempt=self.clock())
        wanted = tracked(self.links())
        query, earlier = 'balances-only=1&version=2', None
        if wanted:
            # Ask for everything the first time an account is linked, then only for what's new.
            caught_up = wanted <= set(before.get('history', [])) and before.get('last_sync')
            days = (self.clock() - before['last_sync']) / 86400 + OVERLAP_DAYS if caught_up else FIRST_DAYS
            recent = int(self.clock() - min(days, REQUEST_DAYS) * 86400)
            query = f'version=2&start-date={recent}'
            if days > REQUEST_DAYS:
                earlier = f'version=2&start-date={int(self.clock() - min(days, FIRST_DAYS) * 86400)}&end-date={recent}'
        try:
            body = self._ask(base, header, query)
            accounts, messages = read_accounts(body, zone)
        except BankError as error:
            self._save_status(problem=str(error))
            raise
        sign_in = needs_sign_in(json.loads(body))
        rows, complete = read_transactions(body, zone, wanted)
        if earlier:
            try:
                body = self._ask(base, header, earlier)
                messages += read_accounts(body, zone)[1]
                older, finished = read_transactions(body, zone, wanted)
                rows, complete = older + rows, complete & finished
            except BankError as error:
                # Today's balances are still good. The next sync asks for the older part again.
                messages, complete = messages + [str(error)], set()
        oldest = (datetime.fromtimestamp(self.clock(), zone).date() - timedelta(days=KEEP_DAYS)).isoformat()
        with closing(self.connect()) as db, db:
            db.executemany('INSERT OR REPLACE INTO transactions VALUES (?, ?, ?, ?, ?)', rows)
            db.execute('DELETE FROM transactions WHERE posted < ?', (oldest,))
            db.execute('DELETE FROM exceptions WHERE saved < ?', (oldest,))
            # A subscription stays dismissed, because its next charge would bring it straight back.
            db.execute("DELETE FROM dismissed WHERE saved < ? AND item NOT LIKE 'notice:recurring:%'", (oldest,))
        self._save_status(problem=None, last_sync=self.clock(), accounts=accounts, messages=list(dict.fromkeys(messages)), sign_in=sign_in,
                          history=sorted(set(before.get('history', [])) & wanted | complete))
        return accounts

    def _ask(self, base, header, query):
        status, body = self.http(base + '/accounts?' + query, 'GET', {'Authorization': header})
        if status == 403:
            raise BankError('SimpleFIN refused FinCom. Access may have been turned off in SimpleFIN Bridge. '
                            'Disconnect, then connect again with a new setup token.')
        if status == 402:
            raise BankError('SimpleFIN Bridge says your subscription needs attention. Check it on the SimpleFIN website.')
        if status != 200:
            raise BankError(refusal(status, body))
        return body

    def transactions(self):
        with closing(self.connect()) as db:
            return [dict(zip(('account', 'id', 'date', 'amount', 'text'), row)) for row in db.execute(
                'SELECT account, id, posted, amount, description FROM transactions ORDER BY posted, account, id')]

    def dismissed(self):
        with closing(self.connect()) as db:
            return set(db.execute('SELECT ref, item FROM dismissed'))

    def dismiss(self, ref, item, today):
        with closing(self.connect()) as db, db:
            db.execute('INSERT OR REPLACE INTO dismissed VALUES (?, ?, ?)', (ref, item, today.isoformat()))

    def shortfalls(self):
        with closing(self.connect()) as db:
            return {payday: {'level': level, 'amount': amount} for payday, level, amount in db.execute('SELECT * FROM shortfalls')}

    def note_shortfall(self, payday, level, amount, today):
        with closing(self.connect()) as db, db:
            db.execute('DELETE FROM shortfalls WHERE payday < ?', (today.isoformat(),))
            db.execute('INSERT OR REPLACE INTO shortfalls VALUES (?, ?, ?)', (payday, level, amount))

    def sorting(self):
        with closing(self.connect()) as db:
            return dict(db.execute('SELECT payee, target FROM sorting'))

    def sort_payees(self, chosen):
        with closing(self.connect()) as db, db:
            for payee, target in chosen.items():
                db.execute('DELETE FROM sorting WHERE payee = ?', (payee,))
                if target:
                    db.execute('INSERT INTO sorting VALUES (?, ?)', (payee, target))

    def exceptions(self):
        with closing(self.connect()) as db:
            return dict(db.execute('SELECT ref, target FROM exceptions'))

    def sort_purchase(self, ref, target, day):
        """`day` is the purchase's own date, so its category is forgotten along with it."""
        with closing(self.connect()) as db, db:
            db.execute('DELETE FROM exceptions WHERE ref = ?', (ref,))
            if target:
                db.execute('INSERT INTO exceptions VALUES (?, ?, ?)', (ref, target, day))

    def _forget_unlinked(self, db):
        """Keep no transactions for an account once it stops feeding the spending account or a debt."""
        kept = tracked({account: {'target': target} for account, target in db.execute('SELECT account, target FROM links')})
        db.execute(f"DELETE FROM transactions WHERE account NOT IN ({', '.join('?' * len(kept))})", sorted(kept))
        return kept

    def set_links(self, links, targets):
        """`links` maps a SimpleFIN account id to {'target': ..., 'flip': ...}. An empty target unlinks it."""
        if not isinstance(links, dict):
            raise ValueError('Send a valid list of linked accounts.')
        known = {account['id'] for account in self.status().get('accounts', [])}
        chosen, rows = set(), []
        for account, link in links.items():
            if account not in known or not isinstance(link, dict):
                raise ValueError('A bank account is no longer in SimpleFIN. Sync, then link it again.')
            target, flip = link.get('target') or '', link.get('flip', False)
            if not isinstance(target, str) or not isinstance(flip, bool) or (target and target not in targets):
                raise ValueError('Choose a FinCom account that still exists.')
            if not target:
                continue
            if target in chosen:
                raise ValueError('Link each FinCom account to one bank account.')
            chosen.add(target)
            rows.append((account, target, int(flip)))
        with closing(self.connect()) as db, db:
            db.execute('DELETE FROM links')
            db.executemany('INSERT INTO links VALUES (?, ?, ?)', rows)
            kept = self._forget_unlinked(db)
        self._save_status(history=[account for account in self.status().get('history', []) if account in kept])

    def link(self, account, target, flip):
        with closing(self.connect()) as db, db:
            db.execute('INSERT OR REPLACE INTO links VALUES (?, ?, ?)', (account, target, int(flip)))

    def due(self, now):
        """Once a day, from early morning, and again a few hours later if the first try failed."""
        if not self.connected() or now.hour < SYNC_HOUR:
            return False
        status = self.status()
        synced, tried = status.get('last_sync'), status.get('last_attempt')
        if synced and datetime.fromtimestamp(synced, now.tzinfo).date() == now.date():
            return False
        return not tried or now.timestamp() - tried >= RETRY_GAP

    def overview(self):
        found = self._access()
        if found is None:
            return {'connected': False}
        status, links = self.status(), self.links()
        return {'connected': True, 'connected_at': found[1], 'last_sync': status.get('last_sync'),
                'last_attempt': status.get('last_attempt'), 'problem': status.get('problem'),
                'messages': status.get('messages', []), 'sign_in': status.get('sign_in', False), 'recorded_at': status.get('recorded_at'),
                'accounts': [{**account, 'link': links.get(account['id'])} for account in status.get('accounts', [])]}

    def note_recorded(self):
        self._save_status(recorded_at=self.clock())


def targets(state):
    """FinCom accounts a bank account can feed, keyed the way links store them."""
    found = {'spending': state['settings']['account']}
    found.update({f"debt:{debt['id']}": debt['name'] for debt in state['debts'] if debt['active']})
    found.update({f"cash:{account['id']}": account['name'] for account in state['cash_accounts'] if account['active']})
    return found


def record(history, observed, amount):
    """Add a synced balance unless FinCom already knows something newer. Returns (history, changed)."""
    latest = max(history, key=lambda point: point['date'], default=None)
    if latest and observed < latest['date']:
        return history, False
    if latest and latest['amount'] == amount:
        if latest['date'] == observed:
            return history, False
        if latest.get('source') == SOURCE:
            # The same balance seen again just moves forward, so history keeps one entry per balance. `since` is when it was first seen.
            moved = {**latest, 'date': observed, 'since': latest.get('since', latest['date'])}
            return sorted([point for point in history if point is not latest] + [moved], key=lambda point: point['date']), True
    point = {'date': observed, 'amount': amount, 'source': SOURCE, 'notes': ''}
    return sorted([p for p in history if p['date'] != observed] + [point], key=lambda p: p['date']), True


def apply_balances(state, accounts, links, today):
    """A copy of the workspace with linked balances recorded, and the names of the accounts that changed."""
    updated = deepcopy(state)
    changed = []
    for account in accounts:
        link = links.get(account['id'])
        if not link or account['balance'] is None or not account['date'] or account['currency'] not in {'USD', ''}:
            continue
        observed = min(account['date'], today.isoformat())
        balance = -account['balance'] if link['flip'] else account['balance']
        kind, _, identifier = link['target'].partition(':')
        if kind == 'spending':
            settings = updated['settings']
            if (settings['cash_as_of'] or '') > observed or (settings['cash_as_of'], settings['cash']) == (observed, balance):
                continue
            settings.update(cash=balance, cash_as_of=observed)
            changed.append(settings['account'])
            continue
        records = updated['debts'] if kind == 'debt' else updated['cash_accounts'] if kind == 'cash' else []
        target = next((row for row in records if row['id'] == identifier and row['active']), None)
        if target is None:
            continue
        # Banks report a card's debt as a negative balance. FinCom records what you owe as a positive one.
        amount = -balance if kind == 'debt' else balance
        target['history'], moved = record(target['history'], observed, amount)
        if moved:
            changed.append(target['name'])
    return updated, changed


def create_account(state, account, link, payload, today):
    """Add a debt or cash account for a bank account, with its balance. Returns (workspace, action, name, link)."""
    if link and link['target'] in targets(state):
        raise ValueError('That bank account is already linked. Reload to see it.')
    if account['currency'] not in {'USD', ''}:
        raise ValueError('FinCom only syncs accounts in US dollars.')
    title = name(payload.get('name'), 'account name')
    kind = choice(payload.get('kind'), (*KINDS, 'cash'), 'account type')
    flip = boolean(payload.get('flip'), 'flip sign')
    group = 'cash_accounts' if kind == 'cash' else 'debts'
    if any(row['active'] and row['name'].casefold() == title.casefold() for row in state['debts'] + state['cash_accounts']):
        raise ValueError(f'FinCom already has {title}. Link the bank account to it, or use another name.')
    action = 'cash-account' if kind == 'cash' else 'debt'
    details = {'name': title, 'active': True}
    if action == 'debt':
        # The bank doesn't share the APR or the minimum, so they stay empty until someone fills them in.
        details.update(kind=kind, scope='paycheck', cadence='Monthly', apr_verified=False)
    updated = mutate(deepcopy(state), action, details, today)
    link = {'target': f"{'cash' if kind == 'cash' else 'debt'}:{updated[group][-1]['id']}", 'flip': flip}
    updated, _ = apply_balances(updated, [account], {account['id']: link}, today)
    return updated, action, title, link
