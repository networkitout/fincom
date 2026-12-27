"""Looks ahead a few paydays for a shortfall in the spending account.

Two answers sit side by side, because they aren't equally certain: what's left if spending keeps to its budgets, and what's
left at the pace of recent pay periods. Nothing here changes the workspace.
"""
from datetime import date, timedelta

from .planning import left_to_pay, payday, period, schedule
from .spending import CYCLE_DAYS, frequency

PAYDAYS = 4             # this pay period and the next three
POSTING_DAYS = 3        # a purchase can take this long to reach the bank's list
WORSE = 100_00          # a shortfall has to grow by this much, and by a quarter, to be worth interrupting for again
LEVELS = ('usual', 'budgets', 'bills')     # from least to most certain


def budget_per_period(state):
    """Recurring expense budgets, as a share of one pay period."""
    return round(sum(bill['typical'] * state['settings']['cadence'] / CYCLE_DAYS[frequency(bill)] for bill in state['bills']
                     if bill['active'] and bill.get('expense') and bill['scope'] == 'paycheck' and bill['typical']))


def still_to_spend(cash, usual, today):
    """What usual spending has yet to take before the next payday. Late in a pay period, only the days left count."""
    if not usual:
        return None
    start, end = date.fromisoformat(cash['start']), date.fromisoformat(cash['until'])
    so_far = usual['so_far'] if usual['start'] == cash['start'] else 0
    days = (end - start).days
    pace = usual['amount'] * min(days, (end - today).days + POSTING_DAYS) // days
    return min(max(0, usual['amount'] - so_far), pace)


def paid_early(cash, paycheck, deposits):
    """Whether the next paycheck is already in the balance, because it can arrive up to three days before payday."""
    until = date.fromisoformat(cash['until'])
    earliest = max(date.fromisoformat(cash['start']) + timedelta(days=1), until - timedelta(days=3)).isoformat()
    return bool(paycheck) and any(row['amount'] * 2 >= paycheck and earliest <= row['date'] < cash['until'] for row in deposits)


def look_ahead(state, today, cash, seen, shown=None):
    """What the spending account should hold just before each of the next paydays, and the first shortfall.

    `cash` is planning.cash_outlook(), `seen` is what the bank shows, and `shown` holds the shortfalls the person has been told about.
    """
    if not cash or cash['left'] is None:
        return None
    settings, usual = state['settings'], seen.get('usual')
    habit = still_to_spend(cash, usual, today)
    # Running totals since today. The balance is lowest just before a payday, after everything due before it.
    totals = {'income': cash['deposit'], 'bills': cash['unpaid'] - cash['budgets_left'], 'budgets': cash['budgets_left']}
    available = cash['balance'] - cash['clearing']
    rows = []

    def add(end):
        without = available + totals['income'] - totals['bills']
        # Budgets are still set aside, so usual spending never looks better than the plan. Comparing the totals keeps a monthly
        # budget from being counted once in its own pay period and again as everyday spending in the others.
        spending = None if habit is None else max(totals['budgets'], habit)
        rows.append({'payday': end, **totals, 'usual': spending, 'before_spending': without, 'left_on_budget': without - totals['budgets'],
                     'left_as_usual': None if spending is None else without - spending})

    add(cash['until'])
    index = cash['index']
    last = payday(settings, index + PAYDAYS)
    found = {key: row for key, row in seen.get('found', {}).items() if row['spent']}
    scheduled = schedule(state, date.fromisoformat(cash['until']), last)
    for number in range(index + 1, index + PAYDAYS):
        ahead = period(state, number, scheduled, today)
        if ahead['income'] is None:
            break       # Without a paycheck to count, every later payday would look short.
        budgets = bills = 0
        for row in ahead['items']:
            if row['scope'] == 'paycheck':
                amount = left_to_pay(row, found, {})
                budgets, bills = (budgets + amount, bills) if row.get('expense') else (budgets, bills + amount)
        totals['income'] += ahead['income']
        if number == index + 1 and paid_early(cash, ahead['paycheck'], seen.get('deposits', [])):
            totals['income'] -= ahead['paycheck']
        totals['bills'] += bills
        totals['budgets'] += budgets
        if habit is not None:
            habit += usual['amount']
        add(ahead['end'])
    asking = [row for row in cash['uncleared'] if row['match']]
    return {'rows': rows, 'shortfall': shortfall(rows, available, asking, today, shown or {}), 'budget': budget_per_period(state),
            'usual': usual and {key: usual[key] for key in ('amount', 'periods')}}


def shortfall(rows, available, asking, today, shown):
    """The shortfall to warn about, or None: the first payday the account runs out before, unless a later one is more certain.

    Then the first one comes along as `sooner`, so neither hides the other.
    """
    worst = lambda row: row['left_on_budget'] if row['left_as_usual'] is None else row['left_as_usual']

    def describe(row):
        level = 'bills' if row['before_spending'] < 0 else 'budgets' if row['left_on_budget'] < 0 else 'usual'
        amount = -(row['left_as_usual'] if level == 'usual' else row['left_on_budget'])
        before = shown.get(row['payday'])
        # Amounts at different levels measure different things, so only the same level can grow.
        new = (not before or LEVELS.index(level) > LEVELS.index(before['level'])
               or level == before['level'] and amount - before['amount'] >= max(WORSE, before['amount'] // 4))
        return {'payday': row['payday'], 'level': level, 'amount': amount, 'available': available, 'income': row['income'], 'bills': row['bills'],
                'spending': row['usual'] if level == 'usual' else row['budgets'], 'before_spending': row['before_spending'],
                'days': (date.fromisoformat(row['payday']) - today).days, 'announce': not asking and new}

    short = [describe(row) for row in rows if worst(row) < 0]
    if not short:
        return None
    first = short[0]
    main = max(short, key=lambda found: LEVELS.index(found['level']))       # The earliest of the most certain ones.
    # Payments that may have cleared under another name are still subtracted, so they could be the whole shortfall.
    doubt = sum(payment['amount'] for payment in asking)
    return {**main, 'sooner': None if main is first else first, 'questions': len(asking),
            'likely': any(worst(row) + doubt < 0 for row in rows)}
