"""Everyday spending and surprises in bank transactions.

People sort payees into their recurring expenses once, and FinCom adds up the purchases. Like bankmatch, nothing here
changes the workspace.
"""
import re
from datetime import date, timedelta
from hashlib import sha256
from math import ceil

from .bankmatch import NOISE, PAID_WORDS, Matcher, days_apart, reference, words
from .planning import decorate, payday, period_index, schedule

IGNORE = 'ignore'           # a payee that isn't spending, such as a transfer to savings
AVERAGE_DAYS = 84           # twelve weeks smooths out a big shop
LEAST_DAYS = 28
CYCLE_DAYS = {'biweekly': 14, 'monthly': 365 / 12, 'quarterly': 365 / 4}
MONTH = range(25, 37)       # days between monthly charges, with room for weekends
CURRENT_DAYS = 40           # a charge older than this has stopped
PAYDAY_DAYS = 45
LEAST_DEPOSIT = 100_00      # smaller deposits, such as refunds and account checks, aren't worth asking about


def payee(text):
    """The part of a bank description that stays the same: the first few words, up to a store or reference number."""
    found = []
    for word in re.findall(r'[A-Z0-9#]+', re.sub(r"\.COM\b|[-&'’.]", '', text.upper())):
        if re.search(r'[\d#]', word):
            if found:
                break
        elif len(word) > 2 and word not in NOISE:
            found.append(word)
            if len(found) == 3:
                break
    return ' '.join(found) or ' '.join(re.findall(r'[A-Z]+', text.upper())[:3]) or 'NO DESCRIPTION'


def label(name):
    # A short word without vowels is probably initials, such as CVS.
    return ' '.join(word if len(word) <= 3 and not set(word) & set('AEIOUY') else word.capitalize() for word in name.split())


def charges(transactions, links, planned):
    """Money spent from the spending account and debts, apart from payments between them. A refund is negative."""
    for row in transactions:
        link = links.get(row['account'])
        kind = link['target'].partition(':')[0] if link else ''
        if kind not in {'spending', 'debt'}:
            continue
        ref = reference(row['account'], row['id'])
        cost = row['amount'] if link['flip'] else -row['amount']
        if kind == 'debt' and cost < 0 and (ref in planned or PAID_WORDS.search(row['text'].upper())):
            continue
        yield {'ref': ref, 'account': row['account'], 'target': link['target'], 'date': row['date'], 'amount': cost,
               'text': row['text'], 'payee': payee(row['text']), 'planned': ref in planned}


def frequency(bill):
    return 'biweekly' if bill.get('every_two_weeks_from') else 'quarterly' if bill.get('quarterly_from') else 'monthly'


def spent_by_occurrence(state, rows, sorting, today):
    """Purchases for each expense occurrence in this pay period and the last one.

    An occurrence covers the days from the start of its pay period until the next occurrence's period starts.
    """
    settings = state['settings']
    index = period_index(settings, today)
    earliest = payday(settings, index - 1)
    planned = {}
    for row in schedule(state, today - timedelta(days=130), today + timedelta(days=settings['cadence'] + 1)):
        if row.get('expense') and row['bill_id'] and row['scope'] == 'paycheck':
            planned.setdefault(row['bill_id'], []).append(decorate(row, today))
    bills = {bill['id']: bill for bill in state['bills']}
    result = {}
    for bill, occurrences in planned.items():
        mine = [row for row in rows if sorting.get(row['payee']) == bill]
        starts = []
        for row in occurrences:
            when = date.fromisoformat(row['scheduled_on'])
            start = payday(settings, period_index(settings, when))
            starts.append(when if starts and start <= starts[-1] else start)
        for number, (row, start) in enumerate(zip(occurrences, starts)):
            # A skipped occurrence mustn't stretch the one before it.
            end = start + timedelta(days=ceil(max(CYCLE_DAYS[frequency(bills[bill])], settings['cadence'])) + 3)
            end = min([end, *starts[number + 1:number + 2]])
            if start < earliest or start > today or row.get('expense_closed') or row.get('plan_removed'):
                continue
            bought = [item for item in mine if start.isoformat() <= item['date'] < end.isoformat()]
            seen = sum(item['amount'] for item in bought)
            if seen <= row['paid']:
                continue
            names = sorted({label(item['payee']) for item in bought})
            result[row['id']] = {'amount': seen - row['paid'], 'seen': seen, 'count': sum(item['amount'] > 0 for item in bought),
                                 'date': min(max(item['date'] for item in bought), today.isoformat()), 'payees': names,
                                 'period': period_index(settings, date.fromisoformat(row['scheduled_on']))}
    return result


def averages(state, rows, sorting, since, synced):
    """What each recurring expense really costs per occurrence, next to its budget."""
    days = min(AVERAGE_DAYS, (synced - date.fromisoformat(since)).days + 1)
    start = (synced - timedelta(days=days - 1)).isoformat()
    result = []
    for bill in state['bills']:
        if not bill['active'] or not bill.get('expense') or bill['id'] not in sorting.values():
            continue
        total = sum(row['amount'] for row in rows if sorting.get(row['payee']) == bill['id'] and row['date'] >= start)
        average = round(total / days * CYCLE_DAYS[frequency(bill)]) if days >= LEAST_DAYS else None
        # Rounded up to the next five dollars, because nobody budgets to the cent.
        suggested = ceil(average / 500) * 500 if average and average > 0 else None
        far = suggested and abs(average - bill['typical']) * 10 > bill['typical']
        result.append({'id': bill['id'], 'budget': bill['typical'], 'frequency': frequency(bill), 'average': average,
                       'suggested': suggested if far else None, 'weeks': days // 7})
    return result


def by_payee(rows, sorting, synced):
    recent = (synced - timedelta(days=29)).isoformat()
    groups = {}
    for row in rows:
        groups.setdefault(row['payee'], []).append(row)
    result = []
    for name, found in groups.items():
        # Once a payee is known to be a bill, its older payments aren't everyday spending either.
        if name not in sorting and 3 * sum(row['planned'] for row in found) >= len(found):
            continue
        found = [row for row in found if not row['planned']]
        if not any(row['amount'] > 0 for row in found):
            continue
        result.append({'id': name, 'name': label(name), 'to': sorting.get(name, ''), 'count': sum(row['amount'] > 0 for row in found),
                       'recent': sum(row['amount'] for row in found if row['date'] >= recent),
                       'total': sum(row['amount'] for row in found), 'last': found[-1]['date'],
                       'purchases': [{key: row[key] for key in ('date', 'amount', 'text')} for row in reversed(found)]})
    return sorted(result, key=lambda row: (-row['total'], row['id']))


def recurring_notices(state, rows, sorting, first, synced):
    names = {'spending': state['settings']['account'], **{f"debt:{debt['id']}": debt['name'] for debt in state['debts']}}
    matcher = Matcher(state, [])
    in_plan = {row['payee'] for row in rows if row['planned']}
    groups = {}
    for row in rows:
        if row['amount'] > 0:
            groups.setdefault((row['account'], row['payee']), []).append(row)
    for (_, name), found in groups.items():
        gaps = [days_apart(later['date'], earlier['date']) for earlier, later in zip(found, found[1:])]
        last = found[-1]
        if not gaps or not all(gap in MONTH for gap in gaps) or days_apart(synced.isoformat(), last['date']) > CURRENT_DAYS:
            continue
        if last['target'] != 'spending' and re.search(r'\b(INTEREST|FEES?|FINANCE CHARGE)\b', last['text'].upper()):
            continue
        amounts = [row['amount'] for row in found]
        common = {'payee': name, 'name': label(name), 'amount': last['amount'], 'date': last['date'],
                  'account': names.get(last['target'], ''), 'on_debt': last['target'] != 'spending'}
        before = amounts[:-1]
        rise = last['amount'] - before[-1]
        rose = len(before) >= 2 and max(before) - min(before) <= max(before) / 100 and rise >= max(100, before[-1] * 3 / 100)
        if rose and sorting.get(name) in {None, IGNORE}:
            yield {**common, 'kind': 'increase', 'ref': last['ref'], 'previous': before[-1]}
        event = {'debt': None, 'words': words(last['text'])}
        known = name in in_plan or sorting.get(name) or any(matcher.strength(event, bill, '') > 0 for bill in matcher.active)
        spread = max(amounts) - min(amounts)
        # Two charges prove little unless they're nearly equal.
        if not known and spread * 100 <= max(amounts) * (5 if len(amounts) == 2 else 25):
            started = found[0]['date'] if days_apart(found[0]['date'], first[last['target']]) > MONTH.stop else None
            yield {**common, 'kind': 'recurring', 'ref': sha256(name.encode()).hexdigest()[:16], 'started': started, 'previous': before[-1] if rose else None,
                   'day': date.fromisoformat(last['date']).day}


def arrivals(transactions, links):
    """Money that reached the spending account."""
    for row in transactions:
        link = links.get(row['account'])
        amount = -row['amount'] if link and link['flip'] else row['amount']
        if link and link['target'] == 'spending' and amount > 0:
            yield {'date': row['date'], 'amount': amount, 'text': row['text'], 'ref': reference(row['account'], row['id'])}


def paychecks(state, deposits, first, today):
    """What arrived around each payday since the history began, latest first. The next payday is included, because pay can
    come early."""
    settings = state['settings']
    if not settings['income'] or 'spending' not in first:
        return []
    found = []
    index = period_index(settings, today) + 1
    while (when := payday(settings, index)) >= date.fromisoformat(first['spending']) + timedelta(days=3):
        nominal = date.fromisoformat(settings['anchor']) + timedelta(days=index * settings['cadence'])
        expected = settings['overrides'].get(nominal.isoformat(), {}).get('income', settings['income'])
        if expected:
            # A paycheck can be split into several deposits from the same employer.
            near = {}
            for row in deposits:
                if -3 <= days_apart(row['date'], when.isoformat()) <= 2:
                    near.setdefault(payee(row['text']), []).append(row)
            totals = [(sum(row['amount'] for row in arrived), {row['ref'] for row in arrived}) for arrived in near.values()]
            amount, refs = min(totals, key=lambda total: abs(total[0] - expected), default=(0, set()))
            found.append((index, when, expected, amount, refs))
        index -= 1
    return found


def extra_deposits(state, deposits, found, dismissed):
    """Large deposits that aren't a paycheck and aren't counted yet."""
    if not found:
        return []
    pay = set().union(*(refs for _, _, expected, amount, refs in found if amount * 2 >= expected))
    counted = {row['bank'] for row in state.get('deposits', [])}
    # Before the first payday with enough history, a paycheck can't be told apart from anything else.
    return [{**row, 'id': f"deposit:{row['ref']}", 'period': period_index(state['settings'], date.fromisoformat(row['date']))}
            for row in deposits if row['amount'] >= LEAST_DEPOSIT and row['date'] >= found[-1][1].isoformat()
            and row['ref'] not in pay | counted and (row['ref'], f"deposit:{row['ref']}") not in dismissed]


def paycheck_notices(found, today, synced):
    slack = lambda expected: max(500, expected / 100)
    # Until one arrives as expected, the pay may go to another account, or the income in Settings may be a guess.
    if not any(abs(expected - amount) <= slack(expected) for _, _, expected, amount, _ in found):
        return
    for index, when, expected, amount, refs in found:
        if when > today:
            continue
        if when < today - timedelta(days=PAYDAY_DAYS):
            break
        notice = {'kind': 'paycheck', 'date': when.isoformat(), 'expected': expected, 'period': index}
        if amount * 2 < expected:
            if (synced - when).days >= 3:
                yield {**notice, 'amount': None, 'ref': sha256(f'missing {when}'.encode()).hexdigest()[:16]}
        elif expected - amount > slack(expected):
            yield {**notice, 'amount': amount, 'ref': min(refs)}


def analyze(state, transactions, links, today, synced, seen, sorting, dismissed=()):
    """`seen` is what bankmatch.review() found, and `sorting` maps a payee to an expense or IGNORE."""
    expenses = {bill['id'] for bill in state['bills'] if bill['active'] and bill.get('expense')}
    sorting = {name: target for name, target in sorting.items() if target == IGNORE or target in expenses}
    rows = list(charges(transactions, links, seen['planned']))
    own = [row for row in rows if row['target'] == 'spending']
    # A payment for a bill can't also use up an expense's budget.
    bought = [row for row in own if not row['planned']]
    first = {}
    for row in transactions:
        if row['account'] in links:
            target = links[row['account']]['target']
            first[target] = min(first.get(target, row['date']), row['date'])
    deposits = list(arrivals(transactions, links))
    paid = paychecks(state, deposits, first, today)
    notices = [*paycheck_notices(paid, today, synced),
               *recurring_notices(state, rows, sorting, first, synced)]
    for notice in notices:
        notice['id'] = f"notice:{notice['kind']}:{notice['ref']}"
    notices = [notice for notice in notices if (notice['ref'], notice['id']) not in dismissed]
    # A new charge's own notice already says that its price rose.
    new = {notice['payee'] for notice in notices if notice['kind'] == 'recurring'}
    notices = [notice for notice in notices if notice['kind'] != 'increase' or notice['payee'] not in new]
    order = {'paycheck': 0, 'increase': 1, 'recurring': 2}
    return {
        'occurrences': spent_by_occurrence(state, bought, sorting, today),
        'payees': by_payee(own, sorting, synced),
        'expenses': averages(state, bought, sorting, first['spending'], synced) if 'spending' in first else [],
        'notices': sorted(notices, key=lambda notice: (order[notice['kind']], -(notice['amount'] or 0))),
        'extras': extra_deposits(state, deposits, paid, dismissed),
        'since': first.get('spending'),
    }
