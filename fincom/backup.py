"""Read and validate full local workspace backups before replacing live data."""
import json
import sqlite3
from contextlib import closing

from .consolidation import check_transfers
from .data import (BACKUP_FORMAT, KINDS, SCOPES, backup_document, balance_goal, boolean, choice, day,
                   empty_future_income, empty_new_place, expected_dates, income_source, integer, name, save_payday, string)
from .newplace import check_new_place

FORMAT = BACKUP_FORMAT
MAX_BACKUP = 32 * 1024 * 1024


def make_backup(state, saved_on):
    return backup_document(state, saved_on)


def read_sqlite(raw):
    with closing(sqlite3.connect(':memory:')) as connection:
        connection.deserialize(raw)
        connection.execute('PRAGMA trusted_schema = OFF')
        connection.execute('PRAGMA query_only = ON')
        tables = connection.execute("PRAGMA table_list('fincom')").fetchall()
        if not any(row[:3] == ('main', 'fincom', 'table') for row in tables):
            raise ValueError
        row = connection.execute('SELECT data FROM main.fincom WHERE id = 1').fetchone()
        if row is None:
            raise ValueError
        return json.loads(row[0], parse_constant=reject_constant)


def reject_constant(_):
    raise ValueError


def read_backup(raw):
    if len(raw) > MAX_BACKUP:
        raise ValueError('Choose a backup smaller than 32 MB.')
    try:
        if raw.startswith(b'SQLite format 3\x00'):
            state = read_sqlite(raw)
        else:
            wrapper = json.loads(raw, parse_constant=reject_constant)
            if not isinstance(wrapper, dict) or wrapper.get('format') != FORMAT:
                raise ValueError
            state = wrapper['workspace']
        check_workspace(state)
        return state
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError, sqlite3.DatabaseError):
        raise ValueError('Choose a valid FinCom data backup. The workspace data could not be read.') from None


def validate(record, fields):
    if not isinstance(record, dict):
        raise ValueError
    for key, check in fields.items():
        check(record[key])


def records(rows, fields):
    if not isinstance(rows, list):
        raise ValueError
    ids = set()
    for row in rows:
        validate(row, fields)
        identifier = row.get('id')
        if identifier and identifier in ids:
            raise ValueError
        ids.add(identifier)
    return ids


def text(value):
    if not isinstance(value, str):
        raise ValueError
    return string(value, 'backup text')


def flag(value):
    return boolean(value, 'backup flag')


def required_day(value):
    return day(value, 'backup date', optional=False)


def optional_day(value):
    return day(value, 'backup date')


def amount(value):
    return integer(value, 'backup amount')


def signed(value):
    return integer(value, 'backup balance', minimum=-100_000_000_000)


def scope(value):
    if value not in SCOPES:
        raise ValueError


def month_day(value):
    return integer(value, 'backup day of month', 1, 31)


def history(rows):
    records(rows, {'date': required_day, 'amount': signed, 'source': text, 'notes': text})
    for row in rows:
        optional_day(row.get('since'))


def check_workspace(state):
    if not isinstance(state, dict):
        raise ValueError
    future = state.setdefault('future_income', empty_future_income())
    validate(future, {
        'salary': lambda value: integer(value, 'annual gross salary', minimum=1),
        'sources': lambda rows: records(rows, {'id': name}),
    })
    if 'goal' in future:
        future['goal'] = balance_goal(future['goal'])
    for index, row in enumerate(future['sources']):
        source = income_source(row, row['id'])
        if 'dates' in row:
            source['dates'] = expected_dates(row['dates'])
        future['sources'][index] = source
    settings = state['settings']
    settings.setdefault('fresh_start', None)
    validate(settings, {
        'anchor': required_day, 'cadence': lambda value: integer(value, 'cadence', 1, 60, optional=False),
        'income': amount, 'other_income': amount, 'withheld': amount, 'cash': signed, 'cash_as_of': optional_day,
        'floor': amount, 'extra': amount, 'account': name, 'fresh_start': optional_day,
    })
    overrides = settings['overrides']
    if not isinstance(overrides, dict):
        raise ValueError
    inputs = {'settings': {**settings, 'overrides': dict(overrides)}}
    for nominal, override in overrides.items():
        validate(override, {'date': required_day})
        save_payday(inputs, {'nominal': nominal, 'date': override['date'], 'income': override.get('income')})
    bill_ids = records(state['bills'], {
        'id': name, 'name': name, 'category': name, 'scope': scope, 'due_day': month_day, 'planned_day': month_day,
        'minimum': amount, 'typical': amount, 'active': flag, 'autopay': text, 'movable': flag,
        'starts_on': required_day, 'notes': text,
    })
    for bill in state['bills']:
        flag(bill.get('expense', False))
        biweekly = optional_day(bill.get('every_two_weeks_from'))
        quarterly = optional_day(bill.get('quarterly_from'))
        if bill.get('expense') and (not bill['typical'] or not (biweekly or quarterly or bill['planned_day'])):
            raise ValueError
        if (biweekly or quarterly) and not bill.get('expense'):
            raise ValueError
        if quarterly and (biweekly or bill['planned_day'] or bill['due_day']):
            raise ValueError
    debt_ids = records(state['debts'], {
        'id': name, 'name': name, 'kind': lambda value: choice(value, KINDS, 'debt type'),
        'scope': scope, 'active': flag, 'apr': amount, 'apr_verified': flag, 'regular': amount,
        'cadence': name, 'notes': text, 'history': history,
        'promos': lambda rows: records(rows, {'id': name, 'label': name, 'apr': amount, 'expires': optional_day,
                                              'remaining': amount, 'status': text, 'deferred': text, 'notes': text}),
    })
    transfers = state.get('consolidations', [])
    records(transfers, {'id': name, 'name': name, 'date': required_day, 'loan_id': name, 'notes': text,
                        'added_bill': flag, 'monthly': lambda v: integer(v, 'payment', minimum=1, optional=False)})
    check_transfers(transfers, debt_ids)
    for transfer in transfers:
        records(transfer['payments'], {'name': name, 'previous': signed, 'budget': amount})
        records(transfer['periods'], {'start': required_day, 'income': amount,
                                      'before': lambda v: integer(v, 'outflow', maximum=10**16, optional=False),
                                      'after': lambda v: integer(v, 'outflow', maximum=10**16, optional=False)})
    for debt in state['debts']:
        amount(debt.get('minimum'))
        for promo in debt['promos']:
            amount(promo.get('original'))
            flag(promo.get('alert_dismissed', False))
    state.setdefault('deposits', [])
    records(state['deposits'], {'id': name, 'date': required_day, 'bank': name,
                                'amount': lambda value: integer(value, 'deposit', minimum=1, optional=False)})
    check_new_place(state.setdefault('new_place', empty_new_place()))
    state.setdefault('cash_accounts', [])
    records(state['cash_accounts'], {'id': name, 'name': name, 'active': flag, 'history': history})
    records(state['items'], {
        'id': name, 'name': name, 'category': name, 'scope': scope, 'due_on': optional_day,
        'planned_on': required_day, 'minimum': amount, 'planned': amount, 'source_status': text, 'notes': text,
        'covers_cycle': flag, 'payments': lambda rows: records(rows, {'id': name, 'date': required_day,
                     'amount': lambda value: integer(value, 'payment', minimum=1, optional=False), 'notes': text}),
    })
    for row in [*state['debts'], *state['items']]:
        if row['bill_id'] is not None and row['bill_id'] not in bill_ids:
            raise ValueError
    for row in state['items']:
        flag(row.get('expense', False))
        flag(row.get('expense_closed', False))
        flag(row.get('own_amounts', False))
        flag(row.get('own_funding', False))
        flag(row.get('plan_removed', False))
        if flag(row.get('paused_by_archive', False)) and not row.get('plan_removed'):
            raise ValueError
        if optional_day(row.get('removed_on')) and not row.get('plan_removed'):
            raise ValueError
        flag(row.get('quick_snapshot', False))
        optional_day(row.get('verified_on'))
        optional_day(row.get('skipped_on'))
        for payment in row['payments']:
            flag(payment.get('quick', False))
            flag(payment.get('settles', False))
            flag(payment.get('keep_budget', False))
            text(payment.get('bank', ''))
            flag(payment.get('cleared', False))
            optional_day(payment.get('elsewhere_on'))
            flag(payment.get('keep_funding', False))
        optional_day(row.get('source_payday'))
        if 'cycle' in row:
            cycle = row['cycle']
            required_day(cycle + '-01' if len(cycle) == 7 else cycle)
    records(state['actions'], {
        'id': name, 'name': name, 'area': text, 'status': text, 'scope': scope,
        'due_on': optional_day, 'next': text, 'updated': optional_day, 'notes': text,
    })
    if state['import'] is not None:
        validate(state['import'], {'snapshot': required_day, 'bills': amount, 'debts': amount,
                                   'items': amount, 'reviews': amount})
