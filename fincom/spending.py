"""Everyday spending and surprises in bank transactions.

People choose a category or a recurring expense for each payee once, and FinCom adds up the purchases. Like bankmatch, nothing here
changes the workspace.
"""
import re
from collections import Counter
from datetime import date, timedelta
from hashlib import sha256
from math import ceil
from statistics import median

from .bankmatch import BILL_LIKE, NOISE, PAID_WORDS, Matcher, days_apart, reference, words
from .categories import CATEGORY, IGNORE, NAMES, TRANSFER, Categorizer, automatic, is_expense
from .planning import decorate, payday, period_index, schedule

AVERAGE_DAYS = 84           # twelve weeks smooths out a big shop
LEAST_DAYS = 28
CYCLE_DAYS = {'biweekly': 14, 'monthly': 365 / 12, 'quarterly': 365 / 4}
MONTH = range(25, 37)       # days between monthly charges, with room for weekends
CURRENT_DAYS = 40           # a charge older than this has stopped
PAYDAY_DAYS = 45
PAY_DAYS = 3                # a paycheck can arrive this many days before or after payday
MOST_PERIODS = 6            # pay periods that show a habit, without going back to last season
LEAST_PERIODS = 2
TO_A_LENDER = re.compile(r'\b(CREDIT ?CARD|LOAN|LENDING|MORTGAGE)\b')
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


def trends_since(settings, first, today):
    """The first day that averages and usual spending count. A fresh start leaves out what came before it, once it arrives."""
    fresh = settings.get('fresh_start')
    return max(first, fresh) if fresh and fresh <= today.isoformat() else first


def spent_by_occurrence(state, rows, today):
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
        mine = [row for row in rows if row['to'] == bill]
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
            # Spending logged from another account isn't among these purchases.
            logged = row['paid'] - row['elsewhere']
            if seen <= logged:
                continue
            names = sorted({label(item['payee']) for item in bought})
            result[row['id']] = {'amount': seen - logged, 'seen': seen, 'count': sum(item['amount'] > 0 for item in bought),
                                 'date': min(max(item['date'] for item in bought), today.isoformat()), 'payees': names,
                                 'period': period_index(settings, date.fromisoformat(row['scheduled_on']))}
    return result


def averages(state, rows, since, synced):
    """What each recurring expense really costs per occurrence, next to its budget."""
    days = max(0, min(AVERAGE_DAYS, (synced - date.fromisoformat(since)).days + 1))
    start = (synced - timedelta(days=days - 1)).isoformat()
    result = []
    for bill in state['bills']:
        if not bill['active'] or not bill.get('expense') or all(row['to'] != bill['id'] for row in rows):
            continue
        total = sum(row['amount'] for row in rows if row['to'] == bill['id'] and row['date'] >= start)
        average = round(total / days * CYCLE_DAYS[frequency(bill)]) if days >= LEAST_DAYS else None
        # Rounded up to the next five dollars, because nobody budgets to the cent.
        suggested = ceil(average / 500) * 500 if average and average > 0 else None
        far = suggested and abs(average - bill['typical']) * 10 > bill['typical']
        result.append({'id': bill['id'], 'budget': bill['typical'], 'frequency': frequency(bill), 'average': average,
                       'suggested': suggested if far else None, 'weeks': days // 7})
    return result


def by_payee(state, rows, categorizer, synced):
    """Everyday purchases grouped by payee, and the payments that belong to bills."""
    recent = (synced - timedelta(days=29)).isoformat()
    names = {bill['id']: bill['name'] for bill in state['bills']}
    sorting = categorizer.sorting
    groups = {}
    for row in rows:
        groups.setdefault(row['payee'], []).append(row)
    result, bills = [], []

    def bill_payment(row, planned):
        bills.append({'date': row['date'], 'amount': row['amount'], 'text': row['text'], 'account': row['target'], 'to': planned['to'],
                      'name': names.get(categorizer.paid_for.get(planned['ref']), label(row['payee']))})

    for name, found in groups.items():
        # Once a payee is known to be a bill, its older payments aren't everyday spending either.
        planned = [row for row in found if row['planned']]
        for row in planned:
            bill_payment(row, row)
        if name not in sorting and 3 * len(planned) >= len(found):
            for row in found:
                if not row['planned']:
                    bill_payment(row, planned[-1])
            continue
        found = [row for row in found if not row['planned']]
        if not any(row['amount'] > 0 for row in found):
            continue
        last = [row for row in found if row['amount'] > 0][-1]
        to = sorting.get(name) or automatic(last)
        result.append({'id': name, 'name': label(name), 'to': to, 'suggestion': '' if to else categorizer.suggest(last), 'count': sum(row['amount'] > 0 for row in found),
                       'recent': sum(row['amount'] for row in found if row['date'] >= recent),
                       'total': sum(row['amount'] for row in found), 'last': found[-1]['date'],
                       'purchases': [{'date': row['date'], 'amount': row['amount'], 'text': row['text'], 'ref': row['ref'],
                                      'account': row['target'], 'to': row['to'], 'own': categorizer.exceptions.get(row['ref'], '')}
                                     for row in reversed(found)]})
    return sorted(result, key=lambda row: (-row['total'], row['id'])), [row for row in bills if row['to'] != IGNORE]


def everyday(state, payees, planned, seen):
    """Purchases from the spending account that no bill explains. Transfers, loans, and card payments aren't purchases."""
    bills = [bill['id'] for bill in state['bills'] if bill['active'] and not bill.get('expense')]
    cards = {debt['bill_id'] for debt in state['debts'] if debt['kind'] == 'revolving'}
    cards |= {bill['id'] for bill in state['bills'] if bill['category'] == 'Credit card'}
    matcher = Matcher(state, [])
    for row in planned:
        matcher.learn(seen['planned'].get(row['ref']), {'words': words(row['text'])})
    # Until the person answers, what may be a bill under another name is more likely that than shopping.
    asked = {}
    for match in seen['likely'].values():
        text = match['text'].upper()
        if BILL_LIKE.search(text) or PAID_WORDS.search(text):
            matcher.learn(match['bill'], {'words': words(text)})
            asked[match['ref']] = match

    def bill_payment(row):
        text = row['text'].upper()
        event = {'debt': None, 'words': words(text)}
        if row['ref'] in asked or TO_A_LENDER.search(text) or TRANSFER.search(text):
            return True
        like_a_bill = BILL_LIKE.search(text) or PAID_WORDS.search(text)
        # A store's card shares its name with the store, so only the wording tells a payment from shopping there.
        # So can a small bill, such as a store's membership, which leaves only the amount to go by.
        return any(strength > 0 and like_a_bill or strength > 1 and bill not in cards
                   or strength == 1 and bill not in cards and row['amount'] <= 3 * max(matcher.amounts[bill], default=0)
                   for bill in bills if (strength := matcher.strength(event, bill, '')))

    return [row for payee in payees for row in payee['purchases']
            if row['account'] == 'spending' and row['to'] != IGNORE
            and (is_expense(row['to']) or not bill_payment(row))]


def usual_spending(state, purchases, since, synced):
    """What everyday spending from the account comes to in a normal pay period, or None without enough history.

    It's the median, so one big purchase doesn't make every pay period look expensive.
    """
    settings = state['settings']
    index = period_index(settings, synced)
    starts = lambda number: payday(settings, number).isoformat()
    spent = lambda number: sum(row['amount'] for row in purchases if starts(number) <= row['date'] < starts(number + 1))
    complete = []
    while len(complete) < MOST_PERIODS and starts(index - 1 - len(complete)) >= since:
        complete.append(index - 1 - len(complete))
    if len(complete) < LEAST_PERIODS or days_apart(starts(index), starts(complete[-1])) < LEAST_DAYS:
        return None
    amount = round(median(map(spent, complete)))
    if amount <= 0:
        return None
    # A one-off, such as new tires, doesn't replace the groceries still to come.
    largest = max(row['amount'] for row in purchases if starts(complete[-1]) <= row['date'] < starts(index))
    so_far = sum(row['amount'] for row in purchases if row['date'] >= starts(index) and row['amount'] <= 2 * largest)
    return {'amount': amount, 'periods': len(complete), 'start': starts(index), 'so_far': max(0, so_far)}


def account_names(state):
    return {'spending': state['settings']['account'], **{f"debt:{debt['id']}": debt['name'] for debt in state['debts']}}


def recurring_notices(state, rows, sorting, first, synced):
    names = account_names(state)
    # A category says what a charge is for, not that it's planned.
    sorting = {name: target for name, target in sorting.items() if not target.startswith(CATEGORY)}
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


def slack(expected):
    """How far off a paycheck can be and still be what was expected."""
    return max(500, expected / 100)


def around_payday(settings, index):
    """The first and last day that a paycheck can arrive. When paydays are close together, they share the days between them."""
    before, when, after = (payday(settings, index + step) for step in (-1, 0, 1))
    return (when - timedelta(days=min(PAY_DAYS, (when - before).days // 2)),
            when + timedelta(days=min(PAY_DAYS, ((after - when).days - 1) // 2)))


def paychecks(state, deposits, since, today):
    """What arrived around each payday, latest first. The next payday is included, because pay can come early.

    Any large deposit can land near payday, such as money moved from savings, so the payer matters more than the amount.
    """
    settings = state['settings']
    counted = {row['bank'] for row in state.get('deposits', [])}
    current = period_index(settings, today)
    index, windows = current + 1, []
    while index >= current or payday(settings, index) >= since + timedelta(days=PAY_DAYS):
        nominal = date.fromisoformat(settings['anchor']) + timedelta(days=index * settings['cadence'])
        expected = settings['overrides'].get(nominal.isoformat(), {}).get('income', settings['income'])
        if expected:
            earliest, latest = (when.isoformat() for when in around_payday(settings, index))
            # A paycheck can be split into several deposits from the same employer.
            near = {}
            for row in deposits:
                if earliest <= row['date'] <= latest and row['ref'] not in counted:
                    near.setdefault((payee(row['text']), bool(TRANSFER.search(row['text'].upper()))), []).append(row)
            windows.append((index, expected, {payer: (sum(row['amount'] for row in rows), {row['ref'] for row in rows}) for payer, rows in near.items()}))
        index -= 1

    as_expected = lambda amount, expected: abs(amount - expected) <= slack(expected)
    times = Counter(payer for _, expected, near in windows for payer, (amount, _) in near.items() if as_expected(amount, expected))
    # One transfer for the right amount could be a coincidence. Twice is how someone gets paid.
    employers = {payer for payer, count in times.items() if count > 1 or not payer[1]}

    def could_be_pay(payer, amount, expected):
        transfer = payer[1]
        return payer in employers or not transfer and (not employers or as_expected(amount, expected))

    found = []
    for index, expected, near in windows:
        totals = [total for payer, total in near.items() if could_be_pay(payer, total[0], expected)]
        amount, refs = min(totals, key=lambda total: abs(total[0] - expected), default=(0, set()))
        found.append((index, payday(settings, index), expected, amount, refs))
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
            if (synced - when).days > PAY_DAYS:
                yield {**notice, 'amount': None, 'ref': sha256(f'missing {when}'.encode()).hexdigest()[:16]}
        elif expected - amount > slack(expected):
            yield {**notice, 'amount': amount, 'ref': min(refs)}


def analyze(state, transactions, links, today, synced, seen, sorting, dismissed=(), exceptions=None):
    """`seen` is what bankmatch.review() found, `sorting` maps a payee to a target (see categories), and
    `exceptions` does the same for single purchases."""
    expenses = {bill['id'] for bill in state['bills'] if bill['active'] and bill.get('expense')}
    kept = lambda targets: {key: target for key, target in targets.items() if not is_expense(target) or target in expenses}
    sorting, exceptions = kept(sorting), kept(exceptions or {})
    categorizer = Categorizer(state, Matcher(state, []), seen['planned'], sorting, exceptions)
    rows = list(charges(transactions, links, seen['planned']))
    for row in rows:
        row['to'] = categorizer.target(row)
    own = [row for row in rows if row['target'] == 'spending']
    # A payment for a bill can't also use up an expense's budget.
    bought = [row for row in own if not row['planned']]
    first = {}
    for row in transactions:
        if row['account'] in links:
            target = links[row['account']]['target']
            first[target] = min(first.get(target, row['date']), row['date'])
    deposits = list(arrivals(transactions, links))
    since = date.fromisoformat(first['spending']) if 'spending' in first else today
    arrived = paychecks(state, deposits, since, today)
    # Paydays from before the history can't be judged.
    paid = [row for row in arrived if row[1] >= since + timedelta(days=PAY_DAYS)] if 'spending' in first else []
    notices = [*paycheck_notices(paid, today, synced),
               *recurring_notices(state, rows, sorting, first, synced)]
    for notice in notices:
        notice['id'] = f"notice:{notice['kind']}:{notice['ref']}"
    notices = [notice for notice in notices if (notice['ref'], notice['id']) not in dismissed]
    # A new charge's own notice already says that its price rose.
    new = {notice['payee'] for notice in notices if notice['kind'] == 'recurring'}
    notices = [notice for notice in notices if notice['kind'] != 'increase' or notice['payee'] not in new]
    # A loan's own charges are covered by its payments, so only cards add spending of their own.
    cards = {f"debt:{debt['id']}" for debt in state['debts'] if debt['kind'] == 'revolving'}
    payees, bills = by_payee(state, [row for row in rows if row['target'] in {'spending', *cards}], categorizer, synced)
    names = account_names(state)
    trends = trends_since(state['settings'], first['spending'], today) if 'spending' in first else None
    used = {target.removeprefix(CATEGORY) for target in [*sorting.values(), *exceptions.values(), *(row['to'] for row in bills)]
            if target.startswith(CATEGORY)}
    order = {'paycheck': 0, 'increase': 1, 'recurring': 2}
    return {
        'occurrences': spent_by_occurrence(state, bought, today),
        'payees': payees, 'bills': bills, 'categories': sorted({*NAMES, *used}, key=str.casefold),
        'accounts': [{'id': target, 'name': names[target], 'since': since} for target, since in first.items() if target in {'spending', *cards}],
        'expenses': averages(state, bought, trends, synced) if trends else [],
        'notices': sorted(notices, key=lambda notice: (order[notice['kind']], -(notice['amount'] or 0))),
        'paychecks': {index: amount for index, _, expected, amount, _ in arrived if amount * 2 >= expected},
        'extras': extra_deposits(state, deposits, paid, dismissed),
        'usual': usual_spending(state, everyday(state, payees, [row for row in own if row['planned']], seen), trends, synced)
                 if trends else None,
        'since': first.get('spending'), 'period_start': payday(state['settings'], period_index(state['settings'], today)).isoformat(),
    }
