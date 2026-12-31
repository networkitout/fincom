import os
import re
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from datetime import date, datetime, timedelta
from json import dumps, loads
from uuid import uuid4

from .planning import (budget_offer, covered_cycles, decorate, estimate, funding_offers, payday, period_index, recurrence,
                       saved_payment_rows, schedule, scheduled_date)


# What pays for something: the paycheck, another account of the person's own, something FinCom doesn't count, or payroll.
SCOPES = ('paycheck', 'other', 'external', 'payroll')
KINDS = ('revolving', 'installment', 'secured', 'other')
INCOME_KINDS = ('contract', 'bonus')


class Conflict(ValueError):
    pass


def uid(prefix):
    return prefix + uuid4().hex[:16]


def empty_future_income():
    return {'salary': None, 'sources': []}


def empty_new_place():
    return {'rent': None, 'costs': [], 'choices': {}}


def empty(today):
    return {
        'settings': {
            'anchor': today.isoformat(), 'cadence': 14, 'income': None, 'other_income': None,
            'withheld': None, 'floor': None, 'cash': None, 'cash_as_of': None, 'extra': None,
            'account': 'Spending account', 'overrides': {}, 'fresh_start': None,
        },
        'bills': [], 'debts': [], 'cash_accounts': [], 'items': [], 'actions': [], 'import': None,
        'future_income': empty_future_income(), 'deposits': [], 'new_place': empty_new_place(),
    }


BACKUP_FORMAT = 'fincom-backup-v1'
HISTORY_LIMIT = 50
TRIES_LIMIT = 10     # how many of those can be changes to the New place plan
DAILY_BACKUP_LIMIT = 30
DAILY_PREFIX = 'fincom-auto-'
PAYOFF_DAYS = 62        # far enough past a payoff to reach the next monthly due date


def backup_document(workspace, saved_on):
    return {'format': BACKUP_FORMAT, 'saved_on': saved_on,
            'workspace': {key: value for key, value in workspace.items() if key != 'revision'}}


def migrate(state):
    state.setdefault('cash_accounts', [])
    state.setdefault('future_income', empty_future_income())
    state.setdefault('deposits', [])
    state.setdefault('new_place', empty_new_place())
    state['settings'].setdefault('fresh_start', None)
    return state


class Store:
    def __init__(self, path, today, backup_dir=None):
        self.path = path
        self.backup_dir = backup_dir
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as connection, connection:
            connection.execute('CREATE TABLE IF NOT EXISTS fincom (id INTEGER PRIMARY KEY, revision INTEGER, data TEXT)')
            connection.execute('INSERT OR IGNORE INTO fincom VALUES (1, 0, ?)', (dumps(empty(today)),))
            connection.execute('CREATE TABLE IF NOT EXISTS recovery (id INTEGER PRIMARY KEY, saved_on TEXT, data TEXT)')
            # Each row keeps a workspace exactly as it was before the change that replaced it.
            connection.execute('CREATE TABLE IF NOT EXISTS history (revision INTEGER PRIMARY KEY, saved_at TEXT, '
                               'action TEXT, subject TEXT, data TEXT)')
            # Facts about the database rather than the workspace, so restores and reverts leave them alone.
            connection.execute('CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)')

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    def read(self):
        with closing(self.connect()) as connection:
            revision, data = connection.execute('SELECT revision, data FROM fincom WHERE id = 1').fetchone()
        return {**migrate(loads(data)), 'revision': revision}

    def write(self, revision, state, *, action='', subject='', now=None, merge=False):
        """With merge, a change right after another of the same action shares its history entry, so a daily
        bank sync doesn't push people's own changes out of the version history."""
        return self._replace(revision, state, action=action, subject=subject, now=now, merge=merge)

    def restore(self, revision, state, today, now=None):
        return self._replace(revision, state, recovery_date=today.isoformat(), action='restore', now=now)

    def history(self):
        with closing(self.connect()) as connection:
            rows = connection.execute('SELECT revision, saved_at, action, subject FROM history '
                                      'ORDER BY revision DESC').fetchall()
        return [{'revision': revision, 'saved_at': saved_at, 'action': action, 'subject': subject}
                for revision, saved_at, action, subject in rows]

    def version(self, revision):
        """The workspace as it was at `revision`, before the change recorded with it, or None."""
        with closing(self.connect()) as connection:
            row = connection.execute('SELECT subject, data FROM history WHERE revision = ?', (revision,)).fetchone()
        return (row[0], migrate(loads(row[1]))) if row else None

    def recovery(self):
        with closing(self.connect()) as connection:
            backup = connection.execute('SELECT saved_on, data FROM recovery WHERE id = 1').fetchone()
        return (backup[0], loads(backup[1])) if backup else None

    def note_backup(self, when):
        with closing(self.connect()) as connection, connection:
            connection.execute("INSERT OR REPLACE INTO meta VALUES ('last_backup', ?)", (when,))

    def last_backup(self):
        with closing(self.connect()) as connection:
            row = connection.execute("SELECT value FROM meta WHERE key = 'last_backup'").fetchone()
        return row[0] if row else None

    def has_recovery(self):
        with closing(self.connect()) as connection:
            return connection.execute('SELECT 1 FROM recovery WHERE id = 1').fetchone() is not None

    def _replace(self, revision, state, recovery_date=None, action='', subject='', now=None, merge=False):
        content = {key: value for key, value in state.items() if key != 'revision'}
        now = now or datetime.now().astimezone()
        with closing(self.connect()) as connection, connection:
            connection.execute('BEGIN IMMEDIATE')
            prior = connection.execute('SELECT data FROM fincom WHERE id = 1 AND revision = ?', (revision,)).fetchone()
            if prior is None:
                raise Conflict('FinCom changed in another session. Reload and try again.')
            if recovery_date:
                connection.execute('INSERT OR REPLACE INTO recovery VALUES (1, ?, ?)', (recovery_date, prior[0]))
            last = connection.execute('SELECT revision, action FROM history ORDER BY revision DESC LIMIT 1').fetchone()
            # Every other change adds its own entry, so a matching latest entry means nothing came in between.
            if merge and last and last[1] == action:
                connection.execute('UPDATE history SET saved_at = ?, subject = ? WHERE revision = ?',
                                   (now.isoformat(timespec='seconds'), subject[:120], last[0]))
            elif revision > 0:
                connection.execute('INSERT OR REPLACE INTO history VALUES (?, ?, ?, ?, ?)',
                                   (revision, now.isoformat(timespec='seconds'), action, subject[:120], prior[0]))
                # Trying amounts on New place saves often, so it can't push changes to real bills out of the history.
                # Reverting one can take back other changes too, so reverts aren't counted.
                tries = "FROM history WHERE action IN ('new-place', 'new-place-cost', 'remove-new-place-cost')"
                connection.execute(f'DELETE {tries} AND revision NOT IN (SELECT revision {tries} ORDER BY revision DESC LIMIT ?)', (TRIES_LIMIT,))
                connection.execute('DELETE FROM history WHERE revision NOT IN (SELECT revision FROM history ORDER BY revision DESC LIMIT ?)',
                                   (HISTORY_LIMIT,))
            connection.execute('UPDATE fincom SET revision = revision + 1, data = ? WHERE id = 1 AND revision = ?',
                               (dumps(content, ensure_ascii=False, separators=(',', ':')), revision))
        if revision > 0:
            self._daily_backup(now.date(), prior[0])
        return {**content, 'revision': revision + 1}

    def _daily_backup(self, day_, prior_data):
        """Before the first change of each day, keep the workspace as it stood in a restorable JSON file."""
        if self.backup_dir is None:
            return
        target = self.backup_dir / f'{DAILY_PREFIX}{day_.isoformat()}.json'
        try:
            if target.exists():
                return
            self.backup_dir.mkdir(parents=True, exist_ok=True)
            partial = target.with_suffix('.tmp')
            partial.write_text(dumps(backup_document(loads(prior_data), day_.isoformat()), ensure_ascii=False),
                               encoding='utf-8')
            os.replace(partial, target)
            for old in sorted(self.backup_dir.glob(DAILY_PREFIX + '*.json'))[:-DAILY_BACKUP_LIMIT]:
                old.unlink()
        except OSError:
            # A failed copy must not block the save that has already committed.
            print('FinCom could not write its daily backup file.', file=sys.stderr, flush=True)


def string(value, label, default='', limit=4000):
    if value is None:
        return default
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(f'Enter a valid {label.lower()}.')
    return value.strip()


def name(value, label='name'):
    if not (value := string(value, label, limit=120)):
        raise ValueError(f'Enter a {label}.')
    return value


def integer(value, label, minimum=0, maximum=1_000_000_000_00, optional=True):
    if value is None and optional:
        return None
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f'Enter a valid {label.lower()}.')
    return value


def day(value, label, optional=True):
    if value is None and optional:
        return None
    try:
        result = date.fromisoformat(value)
        if result.isoformat() != value or not 1900 <= result.year <= 2200:
            raise ValueError
    except (TypeError, ValueError):
        raise ValueError(f'Enter a valid {label.lower()}.') from None
    return value


def choice(value, options, label):
    if value not in options:
        raise ValueError(f'Choose a valid {label.lower()}.')
    return value


def boolean(value, label):
    if type(value) is not bool:
        raise ValueError(f'Choose a valid value for {label.lower()}.')
    return value


def find(records, identifier):
    for record in records:
        if record['id'] == identifier:
            return record
    raise ValueError('That record could not be found. Reload and try again.')


def replace(records, record):
    for index, existing in enumerate(records):
        if existing['id'] == record['id']:
            records[index] = record
            return
    records.append(record)


def income_range(payload, prefix, label, required=False, minimum=0, maximum=100_000_000_000):
    low = integer(payload.get(prefix + '_low'), label, minimum, maximum, optional=not required)
    high = integer(payload.get(prefix + '_high'), label, minimum, maximum)
    if high is None:
        high = low
    if high is not None and (low is None or low > high):
        raise ValueError(f'Enter a low and high {label.lower()}, with the low value first.')
    return low, high


def income_source(payload, identifier):
    kind = choice(payload.get('kind'), INCOME_KINDS, 'income type')
    gross = income_range(payload, 'gross', 'gross payment', required=True) if kind == 'contract' else (None, None)
    count = income_range(payload, 'count', 'payments per year', True, maximum=366) if kind == 'contract' else (1, 1)
    available = income_range(payload, 'available', 'cash available per payment')
    if kind == 'contract' and available[0] is not None and any(net > total for net, total in zip(available, gross)):
        raise ValueError('Cash available per payment must fit within the matching gross estimate.')
    return {
        'id': identifier, 'name': name(payload.get('name'), 'income source name'), 'kind': kind,
        'gross_low': gross[0], 'gross_high': gross[1], 'count_low': count[0], 'count_high': count[1],
        'bonus_rate': integer(payload.get('bonus_rate'), 'bonus percentage', 0, 10000, optional=False)
        if kind == 'bonus' else None,
        'available_low': available[0], 'available_high': available[1],
        'debt_share': integer(payload.get('debt_share'), 'share for debt', 0, 10000),
        'active': boolean(payload.get('active'), 'active status'),
    }


def save_income_source(state, payload):
    sources = state['future_income']['sources']
    identifier = payload.get('id')
    original = find(sources, identifier) if identifier else {}
    source = income_source(payload, identifier or uid('f'))
    if 'dates' in original:
        source['dates'] = original['dates']
    replace(sources, source)


def expected_dates(values):
    if not isinstance(values, list):
        raise ValueError('Enter an expected date for each payment.')
    return sorted(day(value, 'expected payment date', optional=False) for value in values)


def balance_goal(payload):
    return {'balance': integer(payload.get('balance'), 'target balance', optional=False),
            'date': day(payload.get('date'), 'target date', optional=False)}


def save_bill(state, payload, today, expense=False):
    identifier = payload.get('id')
    old = find(state['bills'], identifier) if identifier else {}
    values = {
        'id': identifier or uid('b'), 'name': name(payload.get('name')),
        'category': name(payload.get('category'), 'category'),
        'scope': choice(payload.get('scope'), SCOPES, 'funding source'),
        'due_day': integer(payload.get('due_day'), 'due day', 1, 31),
        'planned_day': integer(payload.get('planned_day'), 'planned day', 1, 31),
        'minimum': integer(payload.get('minimum'), 'minimum amount'),
        'typical': integer(payload.get('typical'), 'typical amount'),
        'autopay': 'no' if expense else choice(payload.get('autopay'), ('yes', 'no', 'unknown'), 'autopay status'),
        'movable': False if expense else boolean(payload.get('movable'), 'due date flexibility'),
        'active': boolean(payload.get('active'), 'active status'),
        'starts_on': old.get('starts_on', today.isoformat()),
        'notes': string(payload.get('notes'), 'notes'),
    }
    if bool(old.get('expense')) != expense and old:
        raise ValueError('Open this record from its bill or recurring expense list.')
    if expense:
        repeats = choice(payload.get('frequency'), ('monthly', 'biweekly', 'quarterly'), 'frequency')
        values.update(
            expense=True, due_day=None, minimum=None,
            typical=integer(payload.get('typical'), 'budgeted amount', minimum=1, optional=False),
            planned_day=integer(payload.get('planned_day'), 'monthly day', 1, 31, optional=False)
            if repeats == 'monthly' else None,
            every_two_weeks_from=day(payload.get('every_two_weeks_from'), 'first planned date', optional=False)
            if repeats == 'biweekly' else None,
            quarterly_from=day(payload.get('quarterly_from'), 'first planned date', optional=False)
            if repeats == 'quarterly' else None,
        )
    current = payday(state['settings'], period_index(state['settings'], today))
    for key in ('every_two_weeks_from', 'quarterly_from'):
        if values.get(key) and values[key] != old.get(key):
            # A first planned date from earlier in this pay period counts.
            values['starts_on'] = min(values['starts_on'], max(values[key], current.isoformat()))
    schedule_fields = ('scope', 'due_day', 'planned_day', 'minimum', 'typical', 'active',
                       'every_two_weeks_from', 'quarterly_from')
    if old and any(old.get(key) != values.get(key) for key in schedule_fields):
        closed_before = current
        if old['active'] and not values['active']:
            closed_before = today
        saved_ids = {item['id'] for item in state['items']}
        for row in schedule(state, date.fromisoformat(old['starts_on']), closed_before):
            if row['bill_id'] == identifier and row['id'] not in saved_ids:
                freeze_item(state, row, 'Estimate')
        if values['active']:
            keep_finished_periods(state, values, current)
    if old and old['active'] != values['active']:
        if values['active']:
            values['starts_on'] = max(values['starts_on'], today.isoformat())
        for item in state['items']:
            if item['bill_id'] != identifier or scheduled_date(item) < today.isoformat():
                continue
            if not values['active'] and not item.get('plan_removed'):
                item.update(plan_removed=True, paused_by_archive=True)
            elif values['active'] and item.pop('paused_by_archive', False):
                item.pop('plan_removed', None)
    replace(state['bills'], values)
    if old:
        follow_bill(state, old, values, today)
    for debt in state['debts']:
        if debt['bill_id'] == values['id']:
            debt['scope'] = values['scope']
            if old and old['typical'] != values['typical']:
                debt['regular'] = None


def keep_finished_periods(state, new, current):
    """Start a bill's new dates in the current pay period. Earlier payments are saved by now."""
    month_ago = current - timedelta(days=31)
    # When this month's new date has already gone by in a finished pay period, the payment still to come keeps its old one.
    passed = {f"{new['id']}@{cycle}" for cycle, _ in recurrence({**new, 'starts_on': month_ago.isoformat()}, month_ago, current)}
    saved_ids = {item['id'] for item in state['items']}
    for row in schedule(state, current, current + timedelta(days=31)):
        if row['id'] in passed - saved_ids:
            freeze_item(state, row, 'Estimate')
    covered = covered_cycles(state['items'], {new['id']: new})
    if any((new['id'], cycle) not in covered for cycle, _ in recurrence(new, date.min, current)):
        new['starts_on'] = max(new['starts_on'], current.isoformat())
    for item in state['items']:
        # Without its payment, a saved entry gives way to the schedule, which no longer has that date.
        if item['bill_id'] == new['id'] and (scheduled_date(item) < current.isoformat() or item['id'] in passed):
            item.pop('quick_snapshot', None)


def follow_bill(state, old, new, today):
    """Move upcoming payments along with their bill, except amounts the person set for one payment."""
    settings = state['settings']
    start = payday(settings, period_index(settings, today)).isoformat()
    changes = {'planned': (estimate(old), estimate(new)), 'minimum': (old['minimum'], new['minimum'])}
    # A payment split into several entries was divided by hand.
    entries = Counter(item['due_on'] for item in state['items'] if item['bill_id'] == new['id'] and not item.get('plan_removed'))
    for item in state['items']:
        if item['bill_id'] != new['id']:
            continue
        # Which account pays has nothing to do with the amounts, so a payment that keeps its own still follows.
        if old['scope'] != new['scope']:
            follow_funding(settings, item, old['scope'], new['scope'], start, today)
        if (scheduled_date(item) < start or item['payments'] or item.get('own_amounts') or item['due_on'] and entries[item['due_on']] > 1
                or item.get('plan_removed') or item.get('expense_closed')):
            continue
        for field, (before, after) in changes.items():
            if before != after and item[field] == before:
                item[field] = after
                item.pop('verified_on', None)


def follow_funding(settings, item, before, scope, start, today):
    # An imported entry can have its own payer, such as someone else's half of the rent.
    if item['scope'] != before and '@' not in item['id']:
        item['own_funding'] = True
    # A paycheck payment is placed by the earlier of its dates. Any other one is upcoming until it's due.
    when = scheduled_date(item) if item['scope'] == 'paycheck' else item['due_on'] or item['planned_on']
    if when >= start and not item.get('own_funding'):
        change_funding(settings, item, scope, start, today)


def rejoin_bill(state, item, today):
    """A paid entry stays behind when its bill's funding changes. Without that payment, it follows after all."""
    bill = next((bill for bill in state['bills'] if bill['id'] == item['bill_id']), None)
    if bill and item['scope'] != bill['scope'] and '@' in item['id']:
        settings = state['settings']
        start = payday(settings, period_index(settings, today)).isoformat()
        follow_funding(settings, item, item['scope'], bill['scope'], start, today)


def change_funding(settings, item, scope, start, today):
    """Move what's still unpaid to another source. Payments already made keep the account they came from."""
    if item['payments']:
        if decorate({**item, 'duplicate': False}, today)['settled']:
            return
        if item['scope'] == 'other':
            for payment in item['payments']:
                payment.update(elsewhere_on=payment.get('elsewhere_on') or today.isoformat(), keep_funding=True)
        # A payment from the spending account has to stay in its totals, and the rest can't be split off.
        elif not all(payment.get('elsewhere_on') for payment in item['payments']):
            return
    item['scope'] = scope
    if scope == 'paycheck' and item['due_on'] and item['planned_on'] < start:
        # The same date a payment gets when nothing was saved for it.
        item['planned_on'] = payday(settings, period_index(settings, date.fromisoformat(item['due_on']))).isoformat()


def frequency(bill):
    return 'biweekly' if bill.get('every_two_weeks_from') else 'quarterly' if bill.get('quarterly_from') else 'monthly'


def move_choice(state, debt_id, old, new, only=None):
    """Keep a New place choice with its payment when a debt is linked to a bill, or no longer is.

    Before they're linked, a debt and its bill can both be listed. `only` says which one was, if it was just one of them.
    """
    choices = state['new_place']['choices']
    debt = dict(choices.get(f'bill:{old}' if old else f'debt:{debt_id}', {}))
    if not new:
        if debt:
            choices[f'debt:{debt_id}'] = debt
        return
    choices.pop(f'debt:{debt_id}', None)
    bill = choices.get(f'bill:{new}', {})
    kept = {'debt': debt, 'bill': bill}.get(only)
    if kept is None:
        # One of the two may be left behind only because it was listed twice, so the payment comes along if either did.
        usually = find(state['bills'], new)['scope'] != 'external'
        comes = [chosen for chosen in (debt, bill) if chosen.get('comes', usually)] or [debt, bill]
        kept = next(filter(None, comes), {})
    choices[f'bill:{new}'] = kept
    if not kept:
        del choices[f'bill:{new}']


def delete_recurring(state, identifier, today):
    bill = find(state['bills'], identifier)
    cutoff = today.isoformat()
    kept = []
    for item in state['items']:
        if item['bill_id'] == identifier:
            upcoming = scheduled_date(item) >= cutoff
            if upcoming and not item['payments']:
                continue
            if upcoming:
                item.pop('removed_on', None)
            item.pop('paused_by_archive', None)
            item.update(bill_id=None, name=bill['name'], category=bill['category'],
                        expense=bool(bill.get('expense')), covers_cycle=False, plan_removed=upcoming or bool(item.get('plan_removed')))
        kept.append(item)
    state['items'] = kept
    for debt in state['debts']:
        if debt['bill_id'] == identifier:
            cadence = 'Every 2 weeks' if bill.get('every_two_weeks_from') else 'Every quarter' if bill.get('quarterly_from') else 'Monthly'
            debt.update(bill_id=None, minimum=bill['minimum'], regular=bill['typical'], cadence=cadence)
            move_choice(state, debt['id'], identifier, None)
    state['bills'].remove(bill)
    state['new_place']['choices'].pop(f'bill:{identifier}', None)


def balance_history(history, payload, today):
    amount = integer(payload.get('balance'), 'balance', minimum=-1_000_000_000_00)
    observed = payload.get('balance_date')
    if not observed and amount is None:
        return history
    observed = today.isoformat() if observed is None else day(observed, 'balance date', optional=False)
    if observed > today.isoformat():
        raise ValueError('Choose today or an earlier date for a balance snapshot.')
    existing = next((point for point in history if point['date'] == observed), None)
    if existing is not None and existing['amount'] == amount:
        return history
    return sorted(
        [point for point in history if point['date'] != observed] +
        [{'date': observed, 'amount': amount, 'source': 'Manual update', 'notes': ''}],
        key=lambda point: point['date'],
    )


def save_cash_account(state, payload, today):
    identifier = payload.get('id')
    old = find(state['cash_accounts'], identifier) if identifier else {}
    replace(state['cash_accounts'], {
        'id': identifier or uid('c'), 'name': name(payload.get('name'), 'account name'),
        'active': boolean(payload.get('active'), 'active status'),
        'history': balance_history(old.get('history', []), payload, today),
    })


def save_debt(state, payload, today, settle=False):
    """A linked debt keeps its minimum and regular payment on its bill, so each has one value.

    Older workspaces can hold a second regular payment on the debt. It stays until the person picks one, which `settle`
    says they did.
    """
    identifier = payload.get('id')
    old = find(state['debts'], identifier) if identifier else {}
    linked = payload.get('bill_id')
    minimum = integer(payload.get('minimum'), 'statement minimum')
    regular = integer(payload.get('regular'), 'regular payment')
    if linked:
        bill = find(state['bills'], linked)
        if bill.get('expense'):
            raise ValueError('Choose a recurring bill for the debt minimum.')
        scope = bill['scope']
        if any(debt['id'] != identifier and debt['bill_id'] == linked for debt in state['debts']):
            raise ValueError('That bill already has a linked debt.')
        if old.get('bill_id') != linked:
            # A blank box says nothing about a bill that was only just linked.
            minimum = bill['minimum'] if minimum is None else minimum
            regular = bill['typical'] if regular is None else regular
        differs = old.get('bill_id') == linked and old['regular'] not in {None, bill['typical']}
        unsettled = old['regular'] if differs and regular == bill['typical'] and not settle else None
        if (minimum, regular) != (bill['minimum'], bill['typical']):
            save_bill(state, {**bill, 'minimum': minimum, 'typical': regular}, today)
        regular = unsettled
    else:
        scope = choice(payload.get('scope'), SCOPES, 'funding source')
    history = balance_history(old.get('history', []), payload, today)
    apr = integer(payload.get('apr'), 'APR', maximum=100_000)
    values = {
        'id': identifier or uid('d'), 'name': name(payload.get('name')),
        'kind': choice(payload.get('kind'), KINDS, 'debt type'), 'scope': scope,
        'bill_id': linked or None, 'apr': apr,
        'apr_verified': boolean(payload.get('apr_verified'), 'APR verification') and apr is not None,
        'regular': regular, 'minimum': None if linked else minimum,
        'cadence': name(payload.get('cadence'), 'payment cadence'),
        'active': boolean(payload.get('active'), 'active status'),
        'notes': string(payload.get('notes'), 'notes'), 'history': history, 'promos': old.get('promos', []),
    }
    replace(state['debts'], values)
    if old.get('bill_id') != values['bill_id']:
        move_choice(state, values['id'], old.get('bill_id'), values['bill_id'], None if old.get('active') else 'bill')


def save_promotion(state, payload):
    debt = find(state['debts'], payload.get('debt_id'))
    identifier = payload.get('id')
    old = find(debt['promos'], identifier) if identifier else {}
    apr = integer(payload.get('apr'), 'promotional APR', maximum=100_000)
    expires = day(payload.get('expires'), 'expiration date')
    status = choice(payload.get('status'), ('unverified', 'confirmed', 'closed'), 'promo status')
    if status == 'confirmed' and (apr is None or expires is None):
        raise ValueError('Enter the promotional APR and expiration date to confirm the offer.')
    promotion = {
        'id': identifier or uid('p'), 'label': name(payload.get('label'), 'promo name'),
        'apr': apr, 'expires': expires, 'remaining': integer(payload.get('remaining'), 'promo balance'),
        'status': status, 'deferred': choice(payload.get('deferred'), ('yes', 'no', 'unknown'), 'deferred interest'),
        'original': old.get('original'),
        'notes': string(payload.get('notes'), 'notes'),
    }
    alert_terms = ('apr', 'expires', 'remaining', 'status', 'deferred')
    if old.get('alert_dismissed') and all(old[key] == promotion[key] for key in alert_terms):
        promotion['alert_dismissed'] = True
    replace(debt['promos'], promotion)


# Fields that can be changed in place on the Bill directory and Debt tracker. Dialogs handle the rest.
QUICK_FIELDS = {
    'bill': ('due_day', 'planned_day', 'minimum', 'typical', 'autopay', 'scope'),
    'expense': ('planned_day', 'every_two_weeks_from', 'quarterly_from', 'typical', 'scope'),
    'debt': ('minimum', 'apr', 'apr_verified', 'regular'),
    'promo': ('apr', 'expires', 'remaining', 'status'),
}


def quick_edit(state, payload, today):
    """Change one field of a saved record, with the same checks as its dialog."""
    kind = choice(payload.get('kind'), tuple(QUICK_FIELDS), 'record type')
    field = choice(payload.get('field'), QUICK_FIELDS[kind], 'field')
    change = {field: payload.get('value')}
    if kind == 'promo':
        debt = find(state['debts'], payload.get('debt_id'))
        offer = find(debt['promos'], payload.get('id'))
        save_promotion(state, {**offer, **change, 'debt_id': debt['id']})
    elif kind == 'debt':
        debt = find(state['debts'], payload.get('id'))
        bill = find(state['bills'], debt['bill_id']) if debt['bill_id'] else {}
        amounts = {'minimum': bill.get('minimum', debt.get('minimum')), 'regular': bill.get('typical', debt['regular'])}
        if field == 'apr' and change['apr'] != debt['apr']:
            change['apr_verified'] = False
        save_debt(state, {**debt, **amounts, **change}, today, settle=field == 'regular')
    else:
        bill = find(state['bills'], payload.get('id'))
        repeats = frequency(bill)
        dates = {'planned_day': 'monthly', 'every_two_weeks_from': 'biweekly', 'quarterly_from': 'quarterly'}
        if kind == 'expense' and dates.get(field, repeats) != repeats:
            raise ValueError('Open Details to change how often this repeats.')
        save_bill(state, {**bill, **change, 'frequency': repeats}, today, expense=kind == 'expense')


def save_balance(state, payload, today):
    debt = find(state['debts'], payload.get('id'))
    amount = integer(payload.get('amount'), 'balance', minimum=-1_000_000_000_00, optional=False)
    debt['history'] = balance_history(debt['history'], {'balance': amount, 'balance_date': payload.get('date')}, today)


def get_item(state, identifier, generated_status='Planned'):
    item = next((item for item in state['items'] if item['id'] == identifier), None)
    if item:
        return item
    if not isinstance(identifier, str) or '@' not in identifier:
        raise ValueError('That payment item could not be found.')
    bill_id, cycle = identifier.split('@', 1)
    find(state['bills'], bill_id)
    if len(cycle) == 10:
        start = date.fromisoformat(day(cycle, 'expense date', optional=False))
        end = start + timedelta(days=1)
    else:
        start = date.fromisoformat(day(cycle + '-01', 'payment month', optional=False))
        end = (start + timedelta(days=32)).replace(day=1)
    for row in schedule(state, start, end):
        if row['id'] == identifier:
            return freeze_item(state, row, generated_status)
    raise ValueError('This payment item changed. Reload to see the updated schedule.')


def freeze_item(state, row, status):
    frozen = {key: row[key] for key in (
        'id', 'bill_id', 'name', 'category', 'scope', 'due_on', 'planned_on',
        'planned', 'minimum', 'notes', 'payments', 'covers_cycle',
    )}
    frozen['source_status'] = status
    frozen['cycle'] = row['id'].split('@', 1)[1]
    frozen['expense'] = row.get('expense', False)
    state['items'].append(frozen)
    return frozen


def save_item(state, payload):
    identifier = payload.get('id')
    if identifier:
        item = get_item(state, identifier)
        if item.get('plan_removed'):
            raise ValueError('Restore this plan before editing it.')
        updated = {
            'planned_on': day(payload.get('planned_on'), 'payment date', optional=False),
            'due_on': day(payload.get('due_on'), 'due date'),
            'planned': integer(payload.get('planned'), 'planned amount'),
            'minimum': integer(payload.get('minimum'), 'minimum amount'),
            'source_status': choice(payload.get('source_status'),
                                    ('Planned', 'Draft', 'Needs verification', 'Unconfirmed'), 'plan status'),
            'notes': string(payload.get('notes'), 'notes'),
        }
        if updated['due_on'] and updated['planned_on'] > updated['due_on'] and item['scope'] == 'paycheck':
            raise ValueError('Plan the payment on or before the contractual due date.')
        if any(item[key] != updated[key] for key in ('planned_on', 'due_on', 'planned', 'minimum', 'source_status')):
            item.pop('verified_on', None)
        if any(item[key] != updated[key] for key in ('planned', 'minimum')):
            item.pop('skipped_on', None)
            for event in item['payments']:
                event.pop('settles', None)
            if item['bill_id']:
                item['own_amounts'] = True
        item.pop('quick_snapshot', None)
        item.setdefault('cycle', (item['due_on'] or item['planned_on'])[:7])
        item.update(updated)
        return
    planned = integer(payload.get('planned'), 'planned amount', minimum=1, optional=False)
    scope = choice(payload.get('scope'), SCOPES, 'funding source')
    due_on = day(payload.get('due_on'), 'due date')
    planned_on = day(payload.get('planned_on'), 'payment date', optional=False)
    if due_on and planned_on > due_on and scope == 'paycheck':
        raise ValueError('Plan the payment on or before the contractual due date.')
    state['items'].append({
        'id': uid('i'), 'bill_id': None, 'name': name(payload.get('name')),
        'category': 'One-time item', 'scope': scope,
        'due_on': due_on, 'planned_on': planned_on,
        'planned': planned, 'minimum': integer(payload.get('minimum'), 'minimum amount'), 'source_status': 'Planned',
        'notes': string(payload.get('notes'), 'notes'), 'payments': [], 'covers_cycle': False,
    })


def remove_plan(state, identifier, today):
    generated = not any(item['id'] == identifier for item in state['items'])
    item = get_item(state, identifier, generated_status='Estimate')
    if item.get('plan_removed'):
        return
    if generated:
        item['quick_snapshot'] = True
    item.update(plan_removed=True, removed_on=today.isoformat())


def restore_plan(state, identifier):
    item = find(state['items'], identifier)
    if item['bill_id'] and not find(state['bills'], item['bill_id'])['active']:
        raise ValueError('Reactivate the recurring bill before restoring its plan.')
    if not item.pop('removed_on', None):
        raise ValueError('Choose a removed payment plan to restore.')
    item.pop('plan_removed', None)
    drop_unused_quick_item(state, item)


def bank_reference(state, value):
    """Marks a payment as one the bank showed, so the same transaction is never recorded twice."""
    if not isinstance(value, str) or not re.fullmatch('[0-9a-f]{16}', value):
        raise ValueError('That bank payment isn’t valid. Reload and try again.')
    for item in state['items']:
        if any(payment.get('bank') == value for payment in item['payments']):
            raise ValueError(f"That bank payment is already recorded for {item['name']}.")
    return value


def change_deposit(state, payload, today):
    """Count money beyond the paycheck, such as a transfer from savings, in the pay period it arrived in."""
    if choice(payload.get('operation'), ('count', 'remove'), 'deposit action') == 'remove':
        state['deposits'].remove(find(state['deposits'], payload.get('id')))
        return
    arrived = day(payload.get('date'), 'deposit date', optional=False)
    if arrived > today.isoformat():
        raise ValueError('Choose a deposit that has already arrived.')
    ref = bank_reference(state, payload.get('bank'))
    if any(row['bank'] == ref for row in state['deposits']):
        raise ValueError('That deposit is already counted.')
    state['deposits'].append({'id': uid('p'), 'date': arrived, 'bank': ref,
                              'amount': integer(payload.get('amount'), 'deposit amount', minimum=1, optional=False)})


def set_source(payment, source, today):
    """Record whether a payment came from the spending account or from another one."""
    payment.pop('elsewhere_on', None)
    payment.pop('keep_funding', None)
    if choice(source, ('spending', 'other'), 'payment source') == 'other':
        payment['elsewhere_on'] = today.isoformat()
        payment.pop('cleared', None)


def change_source(state, payload, today):
    item = get_item(state, payload.get('id'))
    payment = find(item['payments'], payload.get('payment_id'))
    if item['scope'] != 'paycheck' or bool(payment.get('elsewhere_on')) == (payload.get('source') == 'other'):
        raise ValueError('That payment changed. Reload to see the latest.')
    set_source(payment, payload.get('source'), today)


def answer_funding_offer(state, payload, today):
    """After a payment from another account: the bill always comes from there, or it was only this once."""
    operation = choice(payload.get('operation'), ('always', 'once'), 'funding choice')
    offer = next((offer for offer in funding_offers(state, today) if offer['id'] == payload.get('id')), None)
    if not offer:
        raise ValueError('That question was already answered. Reload to see the latest.')
    if operation == 'always':
        save_bill(state, {**find(state['bills'], offer['bill_id']), 'scope': 'other'}, today)
    for item in state['items']:
        for payment in item['payments']:
            if item['bill_id'] == offer['bill_id'] and payment.get('elsewhere_on'):
                payment['keep_funding'] = True


def log_payment(state, payload, today, quick=False, settles=False):
    item = get_item(state, payload.get('id'))
    if item.get('plan_removed'):
        raise ValueError('Restore this plan before logging a payment.')
    if item.get('expense_closed'):
        raise ValueError('Reopen this expense before adding spending.')
    payment_date = day(payload.get('date'), 'payment date', optional=False)
    if payment_date > today.isoformat():
        raise ValueError('Choose today or an earlier date for a completed payment.')
    event = {
        'id': uid('t'), 'date': payment_date,
        'amount': integer(payload.get('amount'), 'payment amount', minimum=1, optional=False),
        'notes': string(payload.get('notes'), 'notes'),
    }
    if quick:
        event['quick'] = True
    if settles:
        event['settles'] = True
    set_source(event, payload.get('source') or 'spending', today)
    if payload.get('bank') is not None:
        event['bank'] = bank_reference(state, payload['bank'])
    item.pop('skipped_on', None)
    item['payments'].append(event)


def quick_item(state, payload, today):
    request = choice(payload.get('operation'), ('verify', 'unverify', 'paid', 'undo-paid', 'skip', 'unskip'), 'row action')
    identifier = payload.get('id')
    created = not any(item['id'] == identifier for item in state['items'])
    item = get_item(state, identifier, generated_status='Estimate')
    if created:
        item['quick_snapshot'] = True
    duplicate = bool(item['bill_id'] and item['due_on'] and any(
        not other.get('plan_removed') and other['id'] != identifier and other['bill_id'] == item['bill_id'] and other['due_on'] == item['due_on']
        for other in state['items']
    ))
    bill = next((bill for bill in state['bills'] if bill['id'] == item['bill_id']), {})
    row = decorate({**item, 'duplicate': duplicate, 'autopay': bill.get('autopay', 'unknown')}, today)
    if request == 'verify':
        if not row.get('can_verify'):
            raise ValueError('Open Details to review the recorded dates and amounts.')
        item['verified_on'] = today.isoformat()
    elif request == 'unverify':
        if not item.pop('verified_on', None):
            raise ValueError('This item has no verification to undo.')
    elif request == 'paid':
        # Spending can go past its budget, so only a closed expense is finished.
        finished = row.get('expense_closed') if item.get('expense') else row['settled']
        if finished and not row['assumed'] and not row['skipped']:
            raise ValueError('This item is already marked paid. Open Details to log another payment.')
        amount = integer(payload.get('amount'), 'payment amount', minimum=1, optional=False)
        covers_minimum = row['paid'] + amount >= (item['minimum'] or 0)
        log_payment(state, {'id': identifier, 'amount': amount, 'date': payload.get('date') or today.isoformat(),
                            'bank': payload.get('bank'), 'source': payload.get('source')},
                    today, quick=True, settles=covers_minimum and not item.get('expense'))
    elif request == 'skip':
        if item.get('expense'):
            raise ValueError('Choose Done spending to release an expense budget.')
        if row['settled']:
            raise ValueError('This item is already settled.')
        item['skipped_on'] = today.isoformat()
    elif request == 'unskip':
        if not item.pop('skipped_on', None):
            raise ValueError('This item has no skip to undo.')
    else:
        event = item['payments'][-1] if item['payments'] else {}
        if not event.get('quick') or event['id'] != payload.get('payment_id'):
            raise ValueError('Open Details to review the latest payment.')
        item['payments'].pop()
        rejoin_bill(state, item, today)
    drop_unused_quick_item(state, item)


def match_bill(state, payload):
    """Settle a payment whose amounts differ from its bill: take the bill's, or keep its own."""
    item = find(state['items'], payload.get('id'))
    if choice(payload.get('operation'), ('use', 'keep'), 'amount choice') == 'keep':
        item['own_amounts'] = True
        return
    if item['payments'] or item.get('plan_removed'):
        raise ValueError('This payment changed. Reload to see the latest.')
    bill = find(state['bills'], item['bill_id'])
    item.update(planned=estimate(bill), minimum=bill['minimum'])
    for key in ('own_amounts', 'verified_on'):
        item.pop(key, None)


def plan_payoff(state, payload, today):
    """Put a debt's payoff on its next bill payment, so it counts in that pay period and the bank can match it."""
    debt = find(state['debts'], payload.get('id'))
    amount = integer(payload.get('amount'), 'payoff amount', minimum=1, optional=False)
    when = day(payload.get('date'), 'payment date', optional=False)
    if when < today.isoformat():
        raise ValueError('Choose today or a later date for the payoff.')
    rows = schedule(state, today, date.fromisoformat(when) + timedelta(days=PAYOFF_DAYS))
    row = next((row for row in rows if debt['bill_id'] and row['bill_id'] == debt['bill_id'] and not row['payments']
                and not row.get('plan_removed') and (row['due_on'] or row['scheduled_on']) >= when), None)
    if row is None:
        raise ValueError('This debt has no upcoming bill payment to plan. Check its linked bill in Debt tracker.')
    item = get_item(state, row['id'])
    for key in ('skipped_on', 'verified_on', 'quick_snapshot'):
        item.pop(key, None)
    item.update(planned=amount, planned_on=when, own_amounts=True)


def answer_budget_offer(state, payload, today):
    operation = choice(payload.get('operation'), ('update', 'keep'), 'budget choice')
    item = find(state['items'], payload.get('id'))
    bills = {bill['id']: bill for bill in state['bills']}
    rows = {row['id']: row for row in saved_payment_rows(state, bills)}
    offer = budget_offer(state, decorate(rows[item['id']], today), today)
    if not offer or (operation == 'update' and payload.get('amount') != offer['amount']):
        raise ValueError('This budget changed. Reload to see the latest amount.')
    if operation == 'keep':
        item['payments'][-1]['keep_budget'] = True
        return
    bill = bills[item['bill_id']]
    expense = bool(bill.get('expense'))
    save_bill(state, {**bill, 'typical': offer['amount'], 'frequency': frequency(bill)}, today, expense=expense)
    # Upcoming plans saved for this bill carry their own amounts, so move the unpaid ones along with it.
    after = max(scheduled_date(item), today.isoformat())
    for other in state['items']:
        if (other['bill_id'] == bill['id'] and other is not item and scheduled_date(other) > after
                and not other['payments'] and not other.get('own_amounts') and not other.get('plan_removed')
                and not other.get('expense_closed')
                and not rows.get(other['id'], {}).get('duplicate')):
            other['planned'] = max(offer['amount'], other['minimum'] or 0)


def drop_unused_quick_item(state, item):
    changed = item.get('plan_removed') or item['payments'] or item.get('verified_on') or item.get('skipped_on')
    if item.get('quick_snapshot') and item['bill_id'] and not changed:
        state['items'].remove(item)


def save_settings(state, payload, today):
    settings = state['settings']
    if settings['overrides'] and (payload.get('anchor') != settings['anchor'] or payload.get('cadence') != settings['cadence']):
        raise ValueError('Clear individual payday overrides before changing the recurring schedule.')
    cash = integer(payload.get('cash'), 'cash balance', minimum=-1_000_000_000_00)
    cash_as_of = day(payload.get('cash_as_of'), 'cash snapshot date')
    if cash is not None and cash_as_of is None:
        cash_as_of = today.isoformat()
    if cash_as_of and cash_as_of > today.isoformat():
        raise ValueError('Choose today or an earlier date for a cash snapshot.')
    settings.update({
        'anchor': day(payload.get('anchor'), 'payday anchor', optional=False),
        'cadence': integer(payload.get('cadence'), 'days between paychecks', 1, 60, optional=False),
        'account': name(payload.get('account'), 'spending account name'),
        'income': integer(payload.get('income'), 'paycheck deposit'),
        'other_income': integer(payload.get('other_income'), 'other deposit'),
        'withheld': integer(payload.get('withheld'), 'payroll deduction'),
        'floor': integer(payload.get('floor'), 'cash floor'),
        'cash': cash, 'cash_as_of': cash_as_of,
        'extra': integer(payload.get('extra'), 'extra debt budget'),
        # A page opened before this setting existed doesn't send it, and mustn't clear it.
        'fresh_start': day(payload.get('fresh_start', settings.get('fresh_start')), 'date to start spending trends fresh'),
    })


def save_payday(state, payload):
    settings = state['settings']
    nominal = date.fromisoformat(day(payload.get('nominal'), 'scheduled payday', optional=False))
    offset, remainder = divmod((nominal - date.fromisoformat(settings['anchor'])).days, settings['cadence'])
    if remainder:
        raise ValueError('Choose a payday from the recurring schedule.')
    actual = day(payload.get('date'), 'deposit date') or nominal.isoformat()
    income = integer(payload.get('income'), 'paycheck deposit')
    if not payday(settings, offset - 1) < date.fromisoformat(actual) < payday(settings, offset + 1):
        raise ValueError('Keep the deposit date between the previous and following paydays.')
    if abs((date.fromisoformat(actual) - nominal).days) >= settings['cadence']:
        raise ValueError('Keep the deposit change within one pay interval of the scheduled date.')
    if actual == nominal.isoformat() and income is None:
        settings['overrides'].pop(nominal.isoformat(), None)
    else:
        override = {'date': actual}
        if income is not None:
            override['income'] = income
        settings['overrides'][nominal.isoformat()] = override


def subject(state, payload):
    """A short name for the record a change touches, for the version history list."""
    if not isinstance(payload, dict):
        return ''
    if isinstance(payload.get('name'), str) and payload['name'].strip():
        return payload['name'].strip()[:120]
    identifier = payload.get('debt_id') or payload.get('id')
    if not isinstance(identifier, str):
        return ''
    # New place names its rows "bill:id" and "debt:id".
    bill_part = identifier.split('@', 1)[0].rpartition(':')[2]
    groups = (state['bills'], state['debts'], state['items'], state['actions'], state['cash_accounts'],
              state['future_income']['sources'], state['new_place']['costs'])
    for records in groups:
        for record in records:
            if record['id'] in {identifier, bill_part}:
                return record['name'][:120]
    return ''


def mutate(state, action, payload, today):
    if not isinstance(payload, dict):
        raise ValueError('Send a valid FinCom record.')
    match action:
        case 'consolidate':
            from .consolidation import consolidate
            consolidate(state, payload, today)
        case 'bill': save_bill(state, payload, today)
        case 'expense': save_bill(state, payload, today, expense=True)
        case 'delete-recurring': delete_recurring(state, payload.get('id'), today)
        case 'debt': save_debt(state, payload, today)
        case 'quick-edit': quick_edit(state, payload, today)
        case 'balance': save_balance(state, payload, today)
        case 'cash-account': save_cash_account(state, payload, today)
        case 'income-source': save_income_source(state, payload)
        case 'income-dates':
            source = find(state['future_income']['sources'], payload.get('id'))
            source['dates'] = expected_dates(payload.get('dates'))
        case 'income-goal':
            if payload.get('balance') is None and payload.get('date') is None:
                state['future_income'].pop('goal', None)
            else:
                goal = balance_goal(payload)
                if goal['date'] < today.isoformat():
                    raise ValueError('Choose today or a future target date.')
                state['future_income']['goal'] = goal
        case 'paycheck-extra':
            state['settings']['extra'] = integer(payload.get('extra'), 'extra debt budget')
        case 'salary':
            state['future_income']['salary'] = integer(payload.get('salary'), 'annual gross salary', minimum=1)
        case 'promo': save_promotion(state, payload)
        case 'promo-alert':
            debt = find(state['debts'], payload.get('debt_id'))
            promo = find(debt['promos'], payload.get('id'))
            promo['alert_dismissed'] = boolean(payload.get('dismissed'), 'alert status')
        case 'item': save_item(state, payload)
        case 'remove-plan': remove_plan(state, payload.get('id'), today)
        case 'restore-plan': restore_plan(state, payload.get('id'))
        case 'payment': log_payment(state, payload, today)
        case 'quick-item': quick_item(state, payload, today)
        case 'budget-offer': answer_budget_offer(state, payload, today)
        case 'match-bill': match_bill(state, payload)
        case 'payoff': plan_payoff(state, payload, today)
        case 'deposit': change_deposit(state, payload, today)
        case 'payment-cleared':
            # For money that left some other way, so Cash until payday stops waiting for it.
            payment = find(get_item(state, payload.get('id'))['payments'], payload.get('payment_id'))
            # A payment the card shows arriving has a reference, but it can still be on its way out of the spending account.
            if payment.get('cleared') or payment.get('elsewhere_on') or payment.get('bank') and payload.get('bank') is not None:
                raise ValueError('That payment already cleared. Reload to see the latest.')
            if payload.get('bank') is None:
                payment['cleared'] = True
            else:
                # The bank showed it under another name. Keeping the reference teaches FinCom that name.
                payment['bank'] = bank_reference(state, payload['bank'])
        case 'payment-source': change_source(state, payload, today)
        case 'funding-offer': answer_funding_offer(state, payload, today)
        case 'undo-payment':
            item = get_item(state, payload.get('id'))
            event = find(item['payments'], payload.get('payment_id'))
            item['payments'].remove(event)
            rejoin_bill(state, item, today)
            drop_unused_quick_item(state, item)
        case 'expense-close':
            item = get_item(state, payload.get('id'))
            if not item.get('expense') or item.get('plan_removed'):
                raise ValueError('Choose a recurring expense occurrence.')
            item['expense_closed'] = boolean(payload.get('closed'), 'closed status')
        case 'action':
            record = find(state['actions'], payload.get('id'))
            record['status'] = choice(payload.get('status'), ('Open', 'Needs verification', 'Done'), 'review status')
            record['updated'] = today.isoformat()
        case 'new-place' | 'new-place-cost' | 'remove-new-place-cost':
            from .newplace import edit_new_place, remove_cost, save_cost
            if action == 'new-place':
                edit_new_place(state, payload)
            elif action == 'new-place-cost':
                save_cost(state, payload)
            else:
                remove_cost(state, payload.get('id'))
        case 'settings': save_settings(state, payload, today)
        case 'payday': save_payday(state, payload)
        case _: raise ValueError('That action is unavailable.')
    return state
