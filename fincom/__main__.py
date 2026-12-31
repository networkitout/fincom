import argparse
import ipaddress
import json
import os
import sqlite3
import sys
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from .auth import COOKIE, SESSION_SECONDS, Auth, Locked, NotReady, WrongPassword, auth_path, set_from_terminal
from .bankmatch import reference, review
from .banksync import BankError, BankSync, apply_balances, bank_path, create_account, targets
from .backup import MAX_BACKUP, make_backup, read_backup
from .categories import is_expense, valid_target
from .data import Conflict, Store, mutate, subject
from .lookahead import look_ahead
from .newplace import new_place_plan
from .planning import cash_outlook, dashboard, future_income_plan, payoff_plan, projected_load, review_backlog, strategy_export
from .spending import analyze, payee
from .workbook import MAX_UPLOAD, read_workbook


STATIC = Path(__file__).resolve().parent.parent / 'static'
FILES = {'/': ('index.html', 'text/html'), '/app.js': ('app.js', 'text/javascript'), '/theme.js': ('theme.js', 'text/javascript'),
         '/tables.js': ('tables.js', 'text/javascript'), '/billpay.js': ('billpay.js', 'text/javascript'),
         '/consolidation.js': ('consolidation.js', 'text/javascript'),
         '/signin.js': ('signin.js', 'text/javascript'), '/banksync.js': ('banksync.js', 'text/javascript'),
         '/spending.js': ('spending.js', 'text/javascript'),
         '/lookahead.js': ('lookahead.js', 'text/javascript'),
         '/directory.js': ('directory.js', 'text/javascript'), '/newplace.js': ('newplace.js', 'text/javascript'),
         '/debts.js': ('debts.js', 'text/javascript'),
         '/styles.css': ('styles.css', 'text/css'), '/favicon.svg': ('favicon.svg', 'image/svg+xml'),
         '/manifest.webmanifest': ('manifest.webmanifest', 'application/manifest+json'),
         '/apple-touch-icon.png': ('apple-touch-icon.png', 'image/png'),
         '/icon-192.png': ('icon-192.png', 'image/png'), '/icon-512.png': ('icon-512.png', 'image/png')}


def allowed_hosts(names):
    return {'localhost', *(name.strip().lower() for name in names.split(',') if name.strip())}


def host_matches(header, allowed):
    """Whether a request's Host header is an address FinCom answers to.

    A hostile site can point its own domain name at this machine to get past the browser's protections, so names have to
    be listed. It can't do that with an IP address, so any address on a private network is fine.
    """
    try:
        host = urlsplit('//' + header)
        host.port
    except ValueError:
        return False
    if not host.hostname or host.username is not None or host.path or host.query or host.fragment or '#' in header or '?' in header:
        return False
    if host.hostname in allowed:
        return True
    try:
        return not ipaddress.ip_address(host.hostname).is_global
    except ValueError:
        return False


class Handler(BaseHTTPRequestHandler):
    # Drop connections that go quiet, so they can't pile up.
    timeout = 60

    def log_message(self, format, *args):
        # Keep finance activity and query parameters out of the server log.
        pass

    def reply(self, status, body, content_type='application/json', disposition=None, cookie=None):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Content-Security-Policy',
                         "default-src 'self'; script-src 'self'; style-src 'self'; "
                         "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
        if disposition:
            self.send_header('Content-Disposition', disposition)
        if cookie is not None:
            self.send_header('Set-Cookie', self.session_cookie(cookie))
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, status, content, disposition=None, cookie=None):
        self.reply(status, json.dumps(content, ensure_ascii=False, allow_nan=False).encode('utf-8'),
                   'application/json; charset=utf-8', disposition, cookie)

    def session_cookie(self, token):
        # Cookies reach every port on a machine. The path keeps this one away from most other apps on the same server.
        return (f'{COOKIE}={token}; Path=/api; Max-Age={SESSION_SECONDS if token else 0}; HttpOnly; SameSite=Strict'
                + ('; Secure' if self.server.auth.https else ''))

    def session_token(self):
        # The standard cookie parser gives up at the first malformed cookie, which another app may have set.
        for header in self.headers.get_all('Cookie', []):
            for part in header.split(';'):
                key, _, value = part.strip().partition('=')
                if key == COOKIE and value:
                    return value
        return None

    def signed_in(self):
        return self.server.auth.session(self.session_token())

    def ask_to_sign_in(self):
        setup = not self.server.auth.ready()
        self.send_json(401, {'error': 'Set a FinCom password to continue.' if setup else 'Sign in to FinCom to continue.',
                             'setup': setup})

    def host_allowed(self):
        return host_matches(self.headers.get('Host', ''), self.server.allowed_hosts)

    def reject_mutation(self):
        origin = self.headers.get('Origin')
        try:
            parsed = urlsplit(origin) if origin else None
            same_origin = not parsed or (parsed.scheme in {'http', 'https'}
                                          and parsed.netloc == self.headers.get('Host'))
        except ValueError:
            same_origin = False
        return not same_origin or self.headers.get('X-FinCom-Request') != '1'

    def now(self):
        return datetime.now(self.server.zone)

    def today(self):
        return self.now().date()

    def do_GET(self):
        if not self.host_allowed():
            self.send_json(403, {'error': 'FinCom doesn’t know this address. Use the server’s IP address, or add this name to FINCOM_ALLOWED_HOSTS.'})
            return
        url = urlsplit(self.path)
        if url.path in FILES:
            path, content_type = FILES[url.path]
            charset = '' if content_type.startswith('image/png') else '; charset=utf-8'
            self.reply(200, (STATIC / path).read_bytes(), content_type + charset)
            return
        if url.path == '/health':
            self.server.store.read()
            self.send_json(200, {'status': 'ok'})
            return
        # Everything from here down is private. A connector key opens the strategy export and nothing else.
        if url.path == '/api/export' and self.connector_allowed():
            self.send_export(url)
            return
        if not self.signed_in():
            self.ask_to_sign_in()
            return
        if url.path in {'/api/backup', '/api/backup/recovery'}:
            self.download_backup(url.path)
            return
        if url.path not in {'/api/view', '/api/export'}:
            self.send_json(404, {'error': 'That FinCom page is unavailable.'})
            return
        if url.path == '/api/export':
            self.send_export(url)
            return
        query = parse_qs(url.query)
        state = self.server.store.read()
        today = self.today()
        try:
            index = int(query['period'][0]) if 'period' in query else None
            response = {'today': today.isoformat(), 'state': state, 'dashboard': dashboard(state, today, index),
                        'has_recovery': self.server.store.has_recovery(), 'last_backup': self.server.store.last_backup(),
                        'backup_reminder_days': getattr(self.server, 'backup_reminder_days', 30)}
            if query.get('insights') == ['1']:
                response['insights'] = projected_load(state, today)
            if query.get('spending') == ['1']:
                seen, _ = compare_with_bank(self.server, state, today)
                response['spending'] = {key: seen[key] for key in SPENDING_KEYS}
            if query.get('bill_reviews') == ['1']:
                backlog = review_backlog(state, today)
                response['bill_reviews'] = backlog['rows']
                response['bill_reviews_aged'] = {'count': backlog['aged'], 'window_days': backlog['window_days']}
            if query.get('history') == ['1']:
                response['history'] = self.server.store.history()
            if query.get('bank') == ['1']:
                response['bank'] = self.server.bank.overview()
            if query.get('cash') == ['1']:
                seen, response['cash'] = compare_with_bank(self.server, state, today)
                response['payments'] = {key: seen[key] for key in ('found', 'missing', 'occurrences', 'extras')}
                response['notices'] = len(seen['notices'])
                response['ahead'] = look_ahead(state, today, response['cash'], seen, self.server.bank.shortfalls())
            if query.get('security') == ['1']:
                response['security'] = self.server.auth.overview(self.session_token())
            if query.get('payoff') == ['1']:
                extra = query.get('payoff_extra', [''])[0]
                extra = int(extra) if extra else None
                if extra is not None and not 0 <= extra <= 100_000_000_000:
                    raise ValueError
                income = query.get('payoff_income', [None])[0]
                if income not in {None, 'low', 'high'}:
                    raise ValueError
                response['payoff'] = payoff_plan(state, today, extra, query.get('payoff_installment') == ['1'],
                                                 income, query.get('payoff_income_repeat') == ['1'])
            if query.get('new_place') == ['1']:
                seen, cash = compare_with_bank(self.server, state, today)
                response['new_place'] = new_place_plan(state, today, seen['usual'], cash)
            if query.get('future_income') == ['1']:
                response['future_income'] = future_income_plan(state, today, response['dashboard']['debt'])
            self.send_json(200, response)
        except (ValueError, OverflowError):
            self.send_json(400, {'error': 'Choose a valid pay period or payoff budget.'})

    def connector_allowed(self):
        scheme, _, key = self.headers.get('Authorization', '').partition(' ')
        return scheme.lower() == 'bearer' and self.server.auth.connector_key(key.strip())

    def send_export(self, url):
        today = self.today()
        response = strategy_export(self.server.store.read(), today, aliases=parse_qs(url.query).get('names') != ['1'])
        self.send_json(200, response, f'attachment; filename="fincom-strategy-{today.isoformat()}.json"')

    def download_backup(self, path):
        label = 'fincom-backup'
        if path == '/api/backup/recovery':
            recovery = self.server.store.recovery()
            if recovery is None:
                self.send_json(404, {'error': 'There is no pre-restore backup yet.'})
                return
            saved_on, state = recovery
            label = 'fincom-before-restore'
        else:
            saved_on, state = self.today().isoformat(), self.server.store.read()
            self.server.store.note_backup(self.now().isoformat(timespec='seconds'))
        self.send_json(200, make_backup(state, saved_on),
                       f'attachment; filename="{label}-{saved_on}.json"')

    def read_payload(self, limit):
        try:
            count = int(self.headers.get('Content-Length', '0'))
        except ValueError:
            count = 0
        if not 0 < count <= limit:
            self.close_connection = True
            raise ValueError('Choose a file or record within the upload size limit.')
        return self.rfile.read(count)

    def do_POST(self):
        if not self.host_allowed() or self.reject_mutation():
            self.send_json(403, {'error': 'Open FinCom directly before saving changes.'})
            return
        path = urlsplit(self.path).path
        if path != '/api/sign-in' and not self.signed_in():
            self.ask_to_sign_in()
            return
        if path in {'/api/sign-in', '/api/sign-out', '/api/sign-out-others', '/api/password',
                    '/api/connector-key', '/api/connector-key/remove'}:
            self.handle_sign_in(path)
            return
        if path in BANK_PATHS:
            self.handle_bank(path)
            return
        if path not in {'/api/import', '/api/mutate', '/api/backup/preview', '/api/backup/restore'}:
            self.send_json(404, {'error': 'That FinCom action is unavailable.'})
            return
        try:
            state = self.server.store.read()
            revision = state['revision']
            today = self.today()
            if path in {'/api/backup/preview', '/api/backup/restore'}:
                self.handle_restore(path, revision, today)
                return
            if path == '/api/import':
                if revision != 0:
                    raise Conflict('Import is available before the first saved change in this database.')
                data = self.read_payload(MAX_UPLOAD)
                updated, action, name = read_workbook(data, today), 'import', ''
            else:
                if self.headers.get_content_type() != 'application/json':
                    raise ValueError('Send a valid FinCom request.')
                request = json.loads(self.read_payload(64 * 1024))
                if not isinstance(request, dict):
                    raise ValueError('Send a valid FinCom request.')
                if type(request.get('revision')) is not int or request['revision'] != revision:
                    raise Conflict('FinCom changed in another session. Reload and try again.')
                action, payload = request.get('action'), request.get('payload')
                if action == 'preview-consolidation':
                    mutate(state, 'consolidate', payload, today)
                    self.send_json(200, state['consolidations'][-1])
                    return
                if action == 'revert':
                    updated, action, name = self.reverted(payload)
                else:
                    name = subject(state, payload)
                    updated = mutate(state, action, payload, today)
                    if action == 'consolidate':
                        name = updated['consolidations'][-1]['name']
            written = self.server.store.write(revision, updated, action=action, subject=name, now=self.now())
            self.send_json(200, {'revision': written['revision'], 'import': written['import']})
        except Conflict as error:
            self.send_json(409, {'error': str(error)})
        except (json.JSONDecodeError, UnicodeError):
            self.send_json(400, {'error': 'Send a valid FinCom request.'})
        except ValueError as error:
            self.send_json(400, {'error': str(error)})

    def check_targets(self, chosen):
        expenses = {row['id'] for row in self.server.store.read()['bills'] if row['active'] and row.get('expense')}
        if not all(valid_target(target, expenses) for target in chosen):
            raise ValueError('Choose a category of up to 40 characters, or a recurring expense that still exists.')

    def handle_bank(self, path):
        bank, zone = self.server.bank, self.server.zone
        try:
            request = json.loads(self.read_payload(64 * 1024)) if path in BANK_FORMS else {}
            if not isinstance(request, dict):
                raise ValueError('Send a valid FinCom request.')
            if path == '/api/bank/connect':
                bank.connect_token(request.get('token'), zone)
                self.send_json(200, {'recorded': []})
            elif path == '/api/bank/create':
                self.send_json(200, create_from_bank(self.server, request, self.now()))
            elif path == '/api/bank/dismiss':
                ref, item = request.get('ref'), request.get('id')
                seen = compare_with_bank(self.server, self.server.store.read(), self.today())[0]
                shown = {*((key, row['ref']) for key, row in seen['found'].items()), *((row['id'], row['ref']) for row in [*seen['notices'], *seen['extras']]),
                         *((row['item'], row['ref']) for row in seen['likely'].values())}
                if not isinstance(item, str) or not isinstance(ref, str) or (item, ref) not in shown:
                    raise ValueError('That suggestion changed. Reload to see the latest.')
                bank.dismiss(ref, item, self.today())
                self.send_json(200, {})
            elif path == '/api/bank/shortfall':
                state, today = self.server.store.read(), self.today()
                seen, cash = compare_with_bank(self.server, state, today)
                short = (look_ahead(state, today, cash, seen) or {}).get('shortfall') or {}
                # Only what the person was shown counts as seen. One that changed since then can still announce itself.
                shown = request.get('shown')
                for found in (short, short.get('sooner')):
                    seen_now = found and {key: found[key] for key in ('payday', 'level', 'amount')}
                    if seen_now and isinstance(shown, list) and seen_now in shown:
                        bank.note_shortfall(**seen_now, today=today)
                self.send_json(200, {})
            elif path == '/api/bank/payee':
                chosen = request.get('payees')
                if not isinstance(chosen, dict) or not chosen or not set(chosen) <= {payee(row['text']) for row in bank.transactions()}:
                    raise ValueError('That payee is no longer in your transactions. Reload to see the latest.')
                self.check_targets(chosen.values())
                bank.sort_payees(chosen)
                self.send_json(200, {})
            elif path == '/api/bank/purchase':
                days = {reference(row['account'], row['id']): row['date'] for row in bank.transactions()}
                if not isinstance(request.get('ref'), str) or request['ref'] not in days:
                    raise ValueError('That purchase is no longer in your transactions. Reload to see the latest.')
                self.check_targets([request.get('to')])
                bank.sort_purchase(request['ref'], request['to'], days[request['ref']])
                self.send_json(200, {})
            elif path == '/api/bank/disconnect':
                bank.disconnect()
                self.send_json(200, {})
            else:
                if path == '/api/bank/links':
                    bank.set_links(request.get('links'), targets(self.server.store.read()))
                else:
                    bank.fetch(zone, manual=True)
                self.send_json(200, {'recorded': record_bank_balances(self.server, self.now())})
        except BankError as error:
            self.send_json(502, {'error': str(error)})
        except (json.JSONDecodeError, UnicodeError):
            self.send_json(400, {'error': 'Send a valid FinCom request.'})
        except ValueError as error:
            self.send_json(400, {'error': str(error)})

    def handle_sign_in(self, path):
        auth, token = self.server.auth, self.session_token()
        device, address = self.headers.get('User-Agent', ''), self.client_address[0]
        try:
            if path == '/api/sign-in':
                password, = self.read_passwords('password')
                self.send_json(200, {}, cookie=auth.sign_in(password, device, address, replacing=token))
            elif path == '/api/password':
                current, new = self.read_passwords('current', 'new')
                self.send_json(200, {}, cookie=auth.change_password(current, new, device, address))
            elif path == '/api/connector-key':
                self.send_json(200, {'key': auth.create_connector_key(device, address)})
            elif path == '/api/connector-key/remove':
                auth.remove_connector_key(device, address)
                self.send_json(200, {})
            elif path == '/api/sign-out':
                auth.sign_out(token, device, address)
                self.send_json(200, {}, cookie='')
            else:
                self.send_json(200, {'count': auth.sign_out_others(token, device, address)})
        except NotReady:
            self.ask_to_sign_in()
        except WrongPassword:
            self.send_json(403, {'error': 'That password isn’t right. Try again.'})
        except Locked:
            self.send_json(429, {'error': 'There were too many wrong passwords. Wait 15 minutes, then try again.'})
        except (json.JSONDecodeError, UnicodeError):
            self.send_json(400, {'error': 'Send a valid FinCom request.'})
        except ValueError as error:
            self.send_json(400, {'error': str(error)})

    def read_passwords(self, *names):
        request = json.loads(self.read_payload(4 * 1024))
        values = [request.get(name) for name in names] if isinstance(request, dict) else [None]
        if not all(isinstance(value, str) for value in values):
            raise ValueError('Send a valid FinCom request.')
        return values

    def reverted(self, payload):
        target = payload.get('to') if isinstance(payload, dict) else None
        found = self.server.store.version(target) if type(target) is int else None
        if found is None:
            raise ValueError('That version is no longer kept. Choose one from the version history.')
        undone = next((entry['action'] for entry in self.server.store.history() if entry['revision'] == target), '')
        return found[1], 'revert:' + (undone or ''), found[0]

    def handle_restore(self, path, revision, today):
        if path == '/api/backup/restore' and self.headers.get('X-FinCom-Revision') != str(revision):
            raise Conflict('FinCom changed after the backup preview. Preview the file again to continue.')
        workspace = read_backup(self.read_payload(MAX_BACKUP))
        if path == '/api/backup/preview':
            counts = {key: len(workspace[key]) for key in ('bills', 'debts', 'items', 'actions', 'cash_accounts')}
            counts['expenses'] = sum(bool(row.get('expense')) for row in workspace['bills'])
            counts['income_sources'] = len(workspace['future_income']['sources'])
            self.send_json(200, {'revision': revision, 'counts': counts})
            return
        written = self.server.store.restore(revision, workspace, today, now=self.now())
        self.send_json(200, {'revision': written['revision']})


BANK_PATHS = {'/api/bank/connect', '/api/bank/links', '/api/bank/create', '/api/bank/sync', '/api/bank/dismiss', '/api/bank/payee',
              '/api/bank/purchase', '/api/bank/shortfall', '/api/bank/disconnect'}
SPENDING_KEYS = ('payees', 'bills', 'categories', 'accounts', 'expenses', 'notices', 'since', 'period_start')
BANK_FORMS = BANK_PATHS - {'/api/bank/sync', '/api/bank/disconnect'}


def compare_with_bank(server, state, today):
    """Bill payments, spending, and surprises the bank shows, and the cash left until payday."""
    bank = server.bank
    synced = bank.status().get('last_sync') if bank.connected() else None
    if not synced:
        nothing = {'found': {}, 'missing': {}, 'likely': {}, 'occurrences': {}, 'extras': [], 'payees': [], 'bills': [],
                   'categories': [], 'accounts': [], 'expenses': [], 'notices': [], 'usual': None, 'since': None, 'period_start': None}
        return nothing, cash_outlook(state, today)
    links = {account: link for account, link in bank.links().items() if link['target'] in targets(state)}
    transactions, sorting, dismissed = bank.transactions(), bank.sorting(), bank.dismissed()
    synced = datetime.fromtimestamp(synced, server.zone).date()
    seen = review(state, transactions, links, today, synced, dismissed, lambda text: is_expense(sorting.get(payee(text))))
    seen = {**seen, **analyze(state, transactions, links, today, synced, seen, sorting, dismissed, bank.exceptions())}
    return seen, cash_outlook(state, today, seen)


def create_from_bank(server, request, now):
    """Create the FinCom account a bank account needs, link it, and record its balance as one change."""
    bank = server.bank
    account = next((row for row in bank.status().get('accounts', []) if row['id'] == request.get('account')), None)
    if account is None:
        raise ValueError('That bank account is no longer in SimpleFIN. Sync, then try again.')
    state = server.store.read()
    updated, action, name, link = create_account(state, account, bank.links().get(account['id']), request, now.date())
    try:
        written = server.store.write(state['revision'], updated, action=action, subject=name, now=now)
    except Conflict as error:
        raise ValueError('FinCom changed in another session. Try again.') from error
    bank.link(account['id'], link['target'], link['flip'])
    bank.note_recorded()
    return {'revision': written['revision'], 'name': name}


def record_bank_balances(server, now):
    """Write the latest fetched balances of linked accounts into the workspace. Returns the names that changed."""
    bank = server.bank
    accounts, links = bank.status().get('accounts', []), bank.links()
    for _ in range(3):
        state = server.store.read()
        updated, changed = apply_balances(state, accounts, links, now.date())
        if not changed:
            return []
        try:
            subject = ', '.join(changed) if len(changed) <= 3 else f'{len(changed)} accounts'
            server.store.write(state['revision'], updated, action='bank-sync', subject=subject, now=now, merge=True)
            bank.note_recorded()
            return changed
        except Conflict:
            continue
    return []


def sync_banks_daily(server):
    """Runs beside the web server. Errors are kept for Settings to show and never stop FinCom."""
    while True:
        try:
            now = datetime.now(server.zone)
            if server.bank.due(now):
                server.bank.fetch(server.zone)
                record_bank_balances(server, now)
        except (BankError, ValueError, OSError, sqlite3.Error):
            pass
        time.sleep(15 * 60)


def reminder_days(value):
    """Days between downloaded backups before FinCom reminds you. 0 turns the reminder off."""
    try:
        days = int(value) if value.strip() else 30
    except ValueError:
        days = 30
    return max(days, 0)


def main():
    parser = argparse.ArgumentParser(description='Start the FinCom local web application.')
    parser.add_argument('--host', default=os.getenv('FINCOM_HOST', '127.0.0.1'))
    parser.add_argument('--port', type=int, default=int(os.getenv('FINCOM_PORT', '8080')))
    parser.add_argument('--database', type=Path, default=Path(os.getenv('FINCOM_DB', 'data/fincom.sqlite3')))
    parser.add_argument('--import-workbook', type=Path, help='Import into a new database before serving.')
    parser.add_argument('--set-password', action='store_true',
                        help='Set or reset the sign-in password, then exit. Signs out every device.')
    args = parser.parse_args()
    os.umask(0o077)
    auth = Auth(auth_path(args.database), https=os.getenv('FINCOM_HTTPS', '').strip().lower() in {'1', 'true', 'yes', 'on'})
    if args.set_password:
        sys.exit(set_from_terminal(auth))
    zone = ZoneInfo(os.getenv('FINCOM_TIMEZONE', 'America/New_York'))
    today = datetime.now(zone).date()
    backup_dir = Path(os.getenv('FINCOM_BACKUP_DIR') or args.database.parent / 'backups')
    store = Store(args.database, today, backup_dir=backup_dir)
    if args.import_workbook:
        try:
            if store.read()['revision'] != 0:
                raise ValueError('Import is available before the first saved change.')
            with args.import_workbook.open('rb') as workbook:
                store.write(0, read_workbook(workbook.read(MAX_UPLOAD + 1), today), action='import',
                            now=datetime.now(zone))
            print('FinCom workbook imported.', flush=True)
        except (OSError, ValueError) as error:
            parser.exit(1, f'{error}\n')
    with ThreadingHTTPServer((args.host, args.port), Handler) as server:
        server.store = store
        server.auth = auth
        server.zone = zone
        server.allowed_hosts = allowed_hosts(os.getenv('FINCOM_ALLOWED_HOSTS', ''))
        server.backup_reminder_days = reminder_days(os.getenv('FINCOM_BACKUP_REMINDER_DAYS', ''))
        server.bank = BankSync(bank_path(args.database))
        Thread(target=sync_banks_daily, args=(server,), daemon=True).start()
        print(f'FinCom is listening on port {server.server_port}.', flush=True)
        if not auth.ready():
            print('Set a password to use FinCom: python -m fincom --set-password', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            sys.exit(0)


if __name__ == '__main__':
    main()
