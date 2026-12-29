from calendar import monthrange
from collections import Counter
from datetime import date, timedelta
from itertools import chain
from math import sqrt


def payday(settings, number):
    nominal = date.fromisoformat(settings['anchor']) + timedelta(days=number * settings['cadence'])
    override = settings['overrides'].get(nominal.isoformat(), {})
    return date.fromisoformat(override.get('date', nominal.isoformat()))


def period_index(settings, day):
    base = date.fromisoformat(settings['anchor'])
    index = (day - base).days // settings['cadence']
    while payday(settings, index) > day:
        index -= 1
    while payday(settings, index + 1) <= day:
        index += 1
    return index


def month_day(month, day):
    return month.replace(day=min(day, monthrange(month.year, month.month)[1]))


def months_between(start, end):
    month = start.replace(day=1)
    while month < end:
        yield month
        month = (month + timedelta(days=32)).replace(day=1)


def latest_balance(debt):
    return max(debt['history'], key=lambda entry: entry['date'], default={})


def estimate(bill):
    known = [amount for amount in (bill['typical'], bill['minimum']) if amount is not None]
    return max(known, default=None)


def regular_payment(debt, bills):
    """A linked debt's regular payment is its bill's planned amount."""
    return bills[debt['bill_id']]['typical'] if debt['bill_id'] in bills else debt['regular']


def recurrence(bill, start, end, due_day=None):
    start = max(start, date.fromisoformat(bill['starts_on']))
    if start >= end:
        return
    anchor = bill.get('every_two_weeks_from')
    if anchor:
        anchor = date.fromisoformat(anchor)
        step = timedelta(days=14)
        first = max(0, ((start - anchor).days + 13) // 14)
        occurrence = anchor + first * step
        while occurrence < end:
            yield occurrence.isoformat(), occurrence
            occurrence += step
        return
    quarterly_from = bill.get('quarterly_from')
    quarter_start = date.fromisoformat(quarterly_from) if quarterly_from else None
    day = quarter_start.day if quarter_start else due_day or bill['due_day'] or bill['planned_day']
    if not day:
        return
    if quarter_start:
        start = max(start, quarter_start)
    for month in months_between(start, end):
        if quarter_start and (month.month - quarter_start.month) % 3:
            continue
        occurrence = month_day(month, day)
        if start <= occurrence < end:
            yield month.strftime('%Y-%m'), occurrence


def scheduled_date(item):
    if item['scope'] == 'paycheck' and item['due_on']:
        return min(item['due_on'], item['planned_on'])
    return item['planned_on']


ZERO_BALANCE_DAYS = 31


def linked_balances(state):
    return {debt['bill_id']: latest_balance(debt) for debt in state['debts'] if debt['bill_id']}


def linked_histories(state):
    return {debt['bill_id']: sorted(debt['history'], key=lambda point: point['date']) for debt in state['debts'] if debt['bill_id']}


def draft_could_empty(row, history):
    """Whether an autopay bill can have drafted before a zero balance was recorded, rather than having nothing due."""
    when = row['due_on'] or row['planned_on']
    if row['autopay'] != 'yes' or not history or when > history[-1]['date']:
        return False
    at_zero = lambda point: point['amount'] is not None and point['amount'] <= 0
    # A synced balance that stays the same moves forward, and `since` keeps the day it was first seen.
    before = [point for point in history if point.get('since', point['date']) < when]
    if not before or not at_zero(before[-1]):
        return True
    after = history[len(before)] if len(before) < len(history) else before[-1]
    covered = date.fromisoformat(before[-1]['date']) + timedelta(days=ZERO_BALANCE_DAYS)
    return not at_zero(after) and when > covered.isoformat()


def nothing_due(row, balances):
    """Whether a bill can be skipped: its plan is $0, or the linked account was recently at zero.

    A zero balance covers due dates up to a month after it was recorded, so an old one never hides a new bill. A $0 plan
    on an account that owes money is left open.
    """
    if row.get('expense'):
        return False
    balance = balances.get(row['bill_id'], {})
    owed = balance.get('amount')
    if owed is not None and owed > 0:
        return False
    if owed is not None:
        covered = date.fromisoformat(balance['date']) + timedelta(days=ZERO_BALANCE_DAYS)
        if (row['due_on'] or row['planned_on']) <= covered.isoformat():
            return True
    amounts = [row['planned'], row['minimum']]
    return any(amount is not None for amount in amounts) and not any(amounts)


def saved_payment_rows(state, bills):
    balances, histories = linked_balances(state), linked_histories(state)
    duplicates = Counter((item['bill_id'], item['due_on']) for item in state['items']
                         if item['bill_id'] and item['due_on'] and not item.get('plan_removed'))
    for item in state['items']:
        bill = bills.get(item['bill_id'])
        autopay = bill['autopay'] if bill else 'unknown'
        yield {**item, 'scheduled_on': scheduled_date(item),
               'name': bill['name'] if bill else item['name'],
               'category': bill['category'] if bill else item['category'],
               'autopay': autopay,
               'expense': item.get('expense', bool(bill and bill.get('expense'))),
               'nothing_due': nothing_due(item, balances),
               'may_have_drafted': draft_could_empty({**item, 'autopay': autopay}, histories.get(item['bill_id'], [])),
               'duplicate': not item.get('plan_removed') and duplicates[item['bill_id'], item['due_on']] > 1}


def covered_cycles(items, bills):
    covered = set()
    for item in items:
        bill = bills.get(item['bill_id'])
        if bill and item['covers_cycle']:
            reference = item['due_on'] or item['planned_on']
            cycle = item.get('cycle', reference)
            if bill.get('every_two_weeks_from'):
                cycle = cycle if len(cycle) == 10 else reference
            else:
                cycle = cycle[:7]
            covered.add((bill['id'], cycle))
    return covered


def generated_payment_rows(state, bills, start, end):
    settings = state['settings']
    balances, histories = linked_balances(state), linked_histories(state)
    covered = covered_cycles(state['items'], bills)
    for bill in bills.values():
        if not bill['active']:
            continue
        for cycle, scheduled in recurrence(bill, start, end):
            if (bill['id'], cycle) in covered:
                continue
            planned = scheduled
            if bill['due_day'] and bill['planned_day'] and bill['scope'] != 'payroll':
                candidate = month_day(scheduled, bill['planned_day'])
                floor = payday(settings, period_index(settings, scheduled))
                planned = max(floor, min(candidate, scheduled)) if bill['scope'] in OWN_DEBT else candidate
            row = {
                'id': f"{bill['id']}@{cycle}", 'bill_id': bill['id'], 'name': bill['name'],
                'category': bill['category'], 'scope': bill['scope'], 'autopay': bill['autopay'],
                'due_on': scheduled.isoformat() if bill['due_day'] else None,
                'planned_on': planned.isoformat(), 'scheduled_on': scheduled.isoformat(),
                'planned': estimate(bill), 'minimum': bill['minimum'], 'source_status': 'Estimate',
                'notes': '', 'payments': [], 'covers_cycle': True, 'duplicate': False,
                'expense': bill.get('expense', False),
            }
            yield {**row, 'nothing_due': nothing_due(row, balances),
                   'may_have_drafted': draft_could_empty(row, histories.get(bill['id'], []))}


def transfer_rows(state, start, end):
    # The receipt is the single source of truth. Its rows have no separate editable payment.
    for entry in state.get('consolidations', []):
        posted = entry['date']
        if start.isoformat() <= posted < end.isoformat():
            for index, payment in enumerate(entry['payments']):
                identifier = f"transfer-{entry['id']}-{index}"
                yield {'id': identifier, 'consolidation_id': entry['id'], 'name': payment['name'],
                       'bill_id': None, 'category': 'Consolidation', 'scope': 'external', 'autopay': 'no',
                       'planned_on': posted, 'scheduled_on': posted, 'due_on': posted, 'minimum': None,
                       'planned': payment['paid'], 'source_status': 'Planned', 'duplicate': False,
                       'notes': entry['name'], 'covers_cycle': False, 'expense': False,
                       'payments': [{'id': identifier, 'date': posted, 'amount': payment['paid'], 'notes': entry['name']}]}


def schedule(state, start, end):
    bills = {bill['id']: bill for bill in state['bills']}
    rows = [item for item in saved_payment_rows(state, bills)
            if (not item.get('plan_removed') or item['payments']) and start <= date.fromisoformat(item['scheduled_on']) < end]
    rows.extend(generated_payment_rows(state, bills, start, end))
    rows.extend(transfer_rows(state, start, end))

    return sorted(rows, key=lambda row: (row['scheduled_on'], row['name'].casefold(), row['id']))


def decorate(row, today):
    paid = sum(payment['amount'] for payment in row['payments'])
    row = {**row, 'elsewhere': sum(payment['amount'] for payment in row['payments'] if payment.get('elsewhere_on'))}
    if row.get('plan_removed'):
        return {**row, 'paid': paid, 'assumed': 0, 'skipped': None, 'remaining': 0, 'remaining_min': None,
                'plan_gap': 0, 'status': 'Plan removed', 'settled': True, 'needs_review': False}
    target = max(row['planned'] or 0, row['minimum'] or 0)
    closed = row.get('expense_closed', False)
    source_gap = max(0, (row['minimum'] or 0) - (row['planned'] or 0))
    verified = bool(row.get('verified_on'))
    missing_amount = row['minimum'] is None and row['planned'] is None
    flagged = row['source_status'] in {'Needs verification', 'Unconfirmed'}
    draft = row['source_status'] == 'Draft'
    blocked = bool(source_gap or row['duplicate'] or missing_amount)
    # An autopay bill with nothing logged is assumed to have drafted its planned amount once its date passes.
    # Flagging the plan (Needs verification) in Details turns the assumption off.
    drafts = (row.get('autopay') == 'yes' and not row['payments'] and not closed and not row.get('expense')
              and target > 0 and not blocked and (verified or not (flagged or draft)))
    skipped = None
    if row.get('skipped_on'):
        skipped = 'manual'
    elif row.get('nothing_due') and not row['payments'] and not closed and not (drafts and row.get('may_have_drafted')):
        skipped = 'auto'
    autopaid = drafts and not skipped and (row['due_on'] or row['planned_on']) < today.isoformat()
    assumed = target if autopaid else 0
    remaining_min = max(0, row['minimum'] - paid - assumed) if row['minimum'] is not None else None
    if skipped and remaining_min:
        remaining_min = 0
    # Marking a bill paid from its row accepts a smaller amount than planned, as long as it covers the minimum.
    marked_paid = any(payment.get('settles') for payment in row['payments']) and paid >= (row['minimum'] or 0)
    settled = closed or bool(skipped) or autopaid or marked_paid or (bool(row['payments']) and paid >= target)
    remaining = 0 if settled else max(0, target - paid)
    past_due = bool(row['due_on'] and row['due_on'] < today.isoformat() and remaining_min)
    can_verify = not settled and not blocked and not row.get('expense')
    if closed:
        status = 'Closed'
    elif skipped:
        status = 'Skipped' if skipped == 'manual' else 'No payment due'
    elif autopaid:
        status = 'Autopay assumed'
    elif settled:
        status = 'Paid'
    elif past_due:
        status = 'Past due' if verified else 'Past due · verify'
    elif row['payments']:
        status = 'Minimum met' if row['minimum'] and remaining_min == 0 else 'Partial'
    elif source_gap or row['duplicate'] or (flagged and not verified):
        status = 'Review'
    elif missing_amount:
        status = 'Amount needed'
    elif verified:
        status = 'Verified'
    elif not target:
        status = 'No payment planned'
    else:
        status = row['source_status']
    return {**row, 'paid': paid, 'assumed': assumed, 'skipped': skipped, 'remaining': remaining, 'remaining_min': remaining_min,
            'plan_gap': source_gap, 'status': status, 'settled': settled,
            'needs_review': not settled and (blocked or past_due or ((flagged or draft) and not verified)),
            'can_verify': can_verify}


# Debts the person pays off, whichever of their accounts the money comes from.
OWN_DEBT = ('paycheck', 'other')


def from_paycheck(row):
    """What a row takes from the paycheck. Money from another account pays the bill but doesn't use up the deposit."""
    return row['paid'] - row['elsewhere'] + row['assumed'] + row['remaining']


NEXT_DUE_DAYS = 62      # far enough ahead to reach the next monthly due date
PLANNED_DAYS = 62       # how long before its due date a payment can be planned


def unplanned_balances(state, today):
    """Debts that owe money while nothing is planned toward them, such as a card that was paid off and used again."""
    start = payday(state['settings'], period_index(state['settings'], today))
    rows = [decorate(row, today) for row in schedule(state, start, today + timedelta(days=NEXT_DUE_DAYS)) if row['bill_id']]
    found = []
    for debt in state['debts']:
        balance = latest_balance(debt)
        if not debt['active'] or debt['scope'] not in OWN_DEBT or not debt['bill_id'] or not balance.get('amount'):
            continue
        paid = sum(payment['amount'] for item in state['items'] if item['bill_id'] == debt['bill_id']
                   for payment in item['payments'] if payment['date'] > balance['date'])
        owed = balance['amount'] - paid
        waiting = [row for row in rows if row['bill_id'] == debt['bill_id'] and not row['payments'] and not row.get('plan_removed')]
        upcoming = [row for row in waiting if (row['due_on'] or row['planned_on']) >= today.isoformat()]
        if owed <= 0 or not upcoming or upcoming[0]['skipped'] or any(row['remaining'] or row['assumed'] for row in waiting):
            continue
        found.append({'id': debt['id'], 'name': debt['name'], 'owed': owed, 'as_of': balance['date'], 'item': upcoming[0]['id'],
                      'due': upcoming[0]['due_on'] or upcoming[0]['planned_on']})
    return found


def bill_amounts_differ(state, row, today):
    """The bill's own amounts, when an upcoming payment was saved with others and nobody has said to keep them."""
    bill = next((bill for bill in state['bills'] if bill['id'] == row['bill_id'] and bill['active']), None)
    start = payday(state['settings'], period_index(state['settings'], today)).isoformat()
    if (not bill or row['payments'] or row['settled'] or row['duplicate'] or row.get('own_amounts') or row.get('plan_removed')
            or row['scheduled_on'] < start):
        return None
    planned, minimum = estimate(bill), bill['minimum']
    if (row['planned'] or 0, row['minimum'] or 0) == (planned or 0, minimum or 0):
        return None
    return {'planned': planned, 'minimum': minimum}


OFFER_DAYS = 14


def budget_offer(state, row, today):
    """The amount to budget from now on, when a recurring item was just paid a different amount than planned."""
    bill = next((bill for bill in state['bills'] if bill['id'] == row['bill_id'] and bill['active']), None)
    if not bill or not row['payments'] or not row['settled'] or row['skipped'] or row['duplicate'] or row.get('plan_removed'):
        return None
    last = row['payments'][-1]
    if last.get('keep_budget') or last['date'] < (today - timedelta(days=OFFER_DAYS)).isoformat():
        return None
    current = estimate(bill)
    amount = max(row['paid'], bill['minimum'] or 0)
    if row['paid'] == max(row['planned'] or 0, row['minimum'] or 0) or amount == current:
        return None
    return {'amount': amount, 'current': current}


def funding_offers(state, today):
    """Bills just paid from another account, to ask whether they always are. One question for each bill."""
    recent = (today - timedelta(days=OFFER_DAYS)).isoformat()
    bills = {bill['id']: bill['name'] for bill in state['bills'] if bill['active'] and bill['scope'] == 'paycheck' and not bill.get('expense')}
    offers = {}
    for item in state['items']:
        for payment in item['payments']:
            if item['bill_id'] in bills and (payment.get('elsewhere_on') or '') >= recent and not payment.get('keep_funding'):
                offers[item['bill_id']] = {'id': item['id'], 'bill_id': item['bill_id'], 'name': bills[item['bill_id']]}
    return list(offers.values())


def period(state, index, rows, today):
    settings = state['settings']
    start = payday(settings, index)
    end = payday(settings, index + 1)
    nominal = date.fromisoformat(settings['anchor']) + timedelta(days=index * settings['cadence'])
    override = settings['overrides'].get(nominal.isoformat(), {})
    paycheck = override.get('income', settings['income'])
    deposits = [row for row in state.get('deposits', []) if start.isoformat() <= row['date'] < end.isoformat()]
    income = None if paycheck is None else paycheck + sum(row['amount'] for row in deposits)
    items = [decorate(row, today) for row in rows if start.isoformat() <= row['scheduled_on'] < end.isoformat()]
    own = [row for row in items if row['scope'] == 'paycheck']
    expenses = [row for row in own if row.get('expense')]
    accounted = sum(map(from_paycheck, own))
    return {
        'index': index, 'nominal': nominal.isoformat(), 'start': start.isoformat(),
        'end': end.isoformat(), 'income': income, 'paycheck': paycheck, 'deposits': deposits, 'outflow': accounted,
        'remaining': sum(row['remaining'] for row in own),
        'paid': sum(row['paid'] - row['elsewhere'] for row in own),
        'assumed': sum(row['assumed'] for row in own),
        'expense_budget': sum(row['planned'] or 0 for row in expenses if not row.get('plan_removed')),
        'expense_spent': sum(row['paid'] for row in expenses),
        'expense_remaining': sum(row['remaining'] for row in expenses),
        'minimum': sum(row['remaining_min'] or 0 for row in own),
        'headroom': income - accounted if income is not None else None,
        'count': sum(row['remaining'] > 0 or row['needs_review'] for row in own),
        'items': items,
    }


def tracked_cards(state):
    return [debt for debt in state['debts']
            if debt['active'] and debt['kind'] == 'revolving' and debt['scope'] in OWN_DEBT]


def debt_summary(state, today):
    revolving = tracked_cards(state)
    current = [latest_balance(debt).get('amount') for debt in revolving]
    tracked = [amount for amount in current if amount is not None]
    changes = []
    for debt, balance in zip(revolving, current):
        known = [point for point in debt['history'] if point['amount'] is not None]
        if balance is not None and len(known) > 1:
            first = min(known, key=lambda point: point['date'])
            changes.append(max(0, first['amount']) - max(0, balance))
    horizon = (today + timedelta(days=90)).isoformat()
    promos = []
    for debt in revolving:
        for promo in debt['promos']:
            if promo['status'] == 'closed' or promo.get('alert_dismissed'):
                continue
            expires = promo['expires']
            if promo['status'] == 'unverified' or not expires or expires <= horizon:
                promos.append({'debt': debt['name'], 'debt_id': debt['id'], **promo})
    promos.sort(key=lambda promo: (promo['expires'] or '9999', promo['debt']))
    return {'revolving': sum(max(0, amount) for amount in tracked), 'known': len(tracked),
            'unknown': len(revolving) - len(tracked), 'change': sum(changes),
            'comparable': len(changes), 'promos': promos}


def dashboard(state, today, index=None):
    settings = state['settings']
    active = period_index(settings, today)
    upcoming = active if payday(settings, active) == today else active + 1
    if index is None:
        index = upcoming
    if abs(index - active) > 260:
        raise ValueError('Choose a payday within ten years of today.')
    first = index - 1
    last = first + 6
    range_start = min(payday(settings, first), today - timedelta(days=45))
    range_end = max(payday(settings, last), today + timedelta(days=1))
    rows = schedule(state, range_start, range_end)
    periods = [period(state, n, rows, today) for n in range(first, last)]
    for item in periods[1]['items']:
        item['budget_offer'] = budget_offer(state, item, today)
        item['bill_amounts'] = bill_amounts_differ(state, item, today)
    overdue = []
    for row in rows:
        if row['scope'] == 'paycheck' and row['due_on'] and (
            (today - timedelta(days=45)).isoformat() <= row['due_on'] < today.isoformat()
        ):
            item = decorate(row, today)
            if item['remaining_min']:
                overdue.append(item)
    return {'selected': periods[1], 'periods': [summary(p) for p in periods],
            'upcoming_index': upcoming, 'active_index': active, 'overdue': overdue,
            'debt': debt_summary(state, today), 'unplanned': unplanned_balances(state, today),
            'funding_offers': funding_offers(state, today)}


CASH_FRESH_DAYS = 7
CLEARING_DAYS = 10      # how long a payment usually takes to leave the account
HISTORY_MARGIN = 7      # a payment logged this soon after the bank's history starts may have left before it
CARRY_DAYS = 365        # how long an unpaid one-time item keeps counting


def waits_since(history, today):
    """The oldest logged payment worth waiting for, given the first day of bank history."""
    recent = today - timedelta(days=CLEARING_DAYS)
    return min(recent, date.fromisoformat(history) + timedelta(days=HISTORY_MARGIN)).isoformat()


def left_to_pay(row, found, bought):
    """What an occurrence has yet to take from the balance, given bill payments and purchases that the bank already shows."""
    if row.get('expense'):
        return max(0, row['remaining'] - bought.get(row['id'], {}).get('amount', 0))
    # The balance already reflects a payment the bank shows, whether or not it's been confirmed.
    seen = found.get(row['id'], {}).get('amount', 0)
    return 0 if seen and seen >= (row['remaining_min'] or 0) else max(0, row['remaining'] - seen)


def cash_outlook(state, today, bank=None):
    """What the spending account should hold when the next paycheck arrives, or None without a balance.

    `bank` is what bankmatch.review() and spending.analyze() found. With it, a payment counts against the balance until the
    bank shows it. Without it, a balance is taken to include payments through its own date.
    """
    settings = state['settings']
    if settings['cash'] is None or not settings['cash_as_of']:
        return None
    as_of = settings['cash_as_of']
    index = period_index(settings, today)
    start, end = payday(settings, index), payday(settings, index + 1)
    bank = bank if bank and bank['since'] else None
    found = {key: row for key, row in (bank['found'] if bank else {}).items() if row['spent']}
    # Purchases already made have left the balance, so they no longer count as budget still to spend.
    bought = bank.get('occurrences', {}) if bank else {}
    rows = [decorate(row, today) for row in schedule(state, start - timedelta(days=45), end)]
    rows = [row for row in rows if row['scope'] == 'paycheck']
    # A one-time item, such as a check that was written, has no next bill to replace it. It counts until it's paid or removed.
    carried = [decorate(row, today) for row in schedule({**state, 'bills': [], 'consolidations': []}, start - timedelta(days=CARRY_DAYS), start)
               if row['bill_id'] is None and row['scope'] == 'paycheck']

    left = lambda row: left_to_pay(row, found, bought)
    current = [row for row in rows if row['scheduled_on'] >= start.isoformat()]
    # Once the minimum is met, or when it's $0, the rest was optional. A bill with no minimum entered is owed in full.
    earlier = [row for row in rows if row['scheduled_on'] < start.isoformat() and row['bill_id'] and not row.get('expense')
               and (row['remaining'] if row['minimum'] is None else row['remaining_min']) and left(row)]
    carried = [row for row in carried if left(row)]
    unpaid = [amount for amount in map(left, current + carried) if amount]
    recent = (today - timedelta(days=CLEARING_DAYS)).isoformat()

    # A payment someone logged counts until the bank shows it, however long that takes, as with a check that hasn't been
    # cashed. An assumed autopay draft gets a few days, and then its row asks what happened.
    since = waits_since(bank['since'], today) if bank else as_of

    def in_flight(when, seen, expense=False, oldest=since):
        # Everyday spending is often logged as one total, which the bank never shows as one transaction.
        return when > as_of if expense or not bank else when >= oldest and not seen

    waiting_for = [
        {'id': item['id'], 'payment_id': payment['id'], 'name': item['name'], 'amount': payment['amount'], 'date': payment['date']}
        for item in state['items'] if item['scope'] == 'paycheck' for payment in item['payments']
        if not payment.get('elsewhere_on') and in_flight(payment['date'], bank and payment['id'] in bank['cleared'], item.get('expense'))]
    waiting_for += [
        {'id': row['id'], 'payment_id': None, 'name': row['name'], 'amount': row['assumed'], 'date': row['due_on'] or row['planned_on']}
        for row in rows if row['assumed'] and in_flight(row['due_on'] or row['planned_on'], row['id'] in found, oldest=recent)]
    clearing = [row['amount'] for row in waiting_for]
    income = settings['overrides'].get((date.fromisoformat(settings['anchor']) + timedelta(
        days=index * settings['cadence'])).isoformat(), {}).get('income', settings['income']) or 0
    # Without a bank to show the paycheck, a balance from payday or later is taken to include it.
    waiting = as_of < start.isoformat()
    if bank:
        synced = bank.get('synced') or today
        # The same goes for a balance typed since the last sync. Otherwise, the bank gets two days to show the paycheck.
        if waiting or as_of <= synced.isoformat():
            waiting = index not in bank['paychecks'] and min(today, synced) - start <= timedelta(days=2)
    deposit = income if waiting else 0
    stale = (today - date.fromisoformat(as_of)).days > CASH_FRESH_DAYS
    remaining = None if stale else settings['cash'] + deposit - sum(unpaid) - sum(clearing)
    return {
        'index': index, 'start': start.isoformat(), 'until': end.isoformat(), 'balance': settings['cash'], 'as_of': as_of,
        'stale': stale, 'deposit': deposit, 'unpaid': sum(unpaid), 'unpaid_count': len(unpaid),
        'budgets_left': sum(left(row) for row in current if row.get('expense')),
        'clearing': sum(clearing), 'clearing_count': len(clearing), 'left': remaining, 'floor': settings['floor'],
        'uncleared': sorted(({**row, 'late': row['date'] < recent, 'match': bank['likely'].get(row['payment_id'])} for row in waiting_for), key=lambda row: row['date']) if bank else [],
        'carried': [{'id': row['id'], 'name': row['name'], 'amount': left(row), 'date': row['scheduled_on'],
                     'period': period_index(settings, date.fromisoformat(row['scheduled_on']))} for row in carried],
        'unknown': sum(row['status'] == 'Amount needed' for row in current),
        'unconfirmed': sum(row['id'] in found for row in current),
        'earlier': sum(map(left, earlier)), 'earlier_count': len(earlier),
    }


REVIEW_WINDOW_DAYS = 45


def aged_out(item, cutoff):
    """An untouched past-due minimum older than the review window is assumed handled outside FinCom.

    Rows with payments, a verification, a flagged or draft plan, or an amount problem stay listed at any age.
    """
    return bool(item['due_on'] and item['due_on'] < cutoff and item['status'] in {'Past due', 'Past due · verify'}
                and not item['payments'] and not item.get('verified_on') and not item['plan_gap']
                and not item['duplicate'] and item['source_status'] not in {'Needs verification', 'Unconfirmed', 'Draft'})


def review_backlog(state, today):
    bills = {bill['id']: bill for bill in state['bills']}
    minimum_bills = {key: bill for key, bill in bills.items()
                     if bill['scope'] == 'paycheck' and bill['due_day'] and bill['minimum'] and not bill.get('expense')}
    # Recurrence starts at each bill's own start date and skips cycles covered by saved plans.
    generated = generated_payment_rows(state, minimum_bills, date.min, today)
    cutoff = (today - timedelta(days=REVIEW_WINDOW_DAYS)).isoformat()
    reviews, aged = [], 0
    for row in chain(saved_payment_rows(state, bills), generated):
        if row['scope'] != 'paycheck' or row.get('expense'):
            continue
        item = decorate(row, today)
        if not (item['needs_review'] or (item.get('verified_on') and not item['settled'])):
            continue
        if aged_out(item, cutoff):
            aged += 1
        else:
            reviews.append(item)
    reviews.sort(key=lambda row: (row['scheduled_on'], row['name'].casefold(), row['id']))
    return {'rows': reviews, 'aged': aged, 'window_days': REVIEW_WINDOW_DAYS}


def bill_reviews(state, today):
    return review_backlog(state, today)['rows']


def summary(period_data):
    return {key: value for key, value in period_data.items() if key != 'items'}


def projected_load(state, today):
    settings = state['settings']
    first = period_index(settings, today) + 1
    size = 16
    start, end = payday(settings, first), payday(settings, first + size)
    windows = [payday(settings, first + n) for n in range(size + 1)]
    eligible = [bill for bill in state['bills'] if bill['scope'] == 'paycheck' and bill['active'] and not bill.get('expense') and
                (bill['due_day'] or bill['planned_day']) and estimate(bill)]
    bills_by_id = {bill['id']: bill for bill in eligible}
    covered = covered_cycles(state['items'], bills_by_id)

    balances = linked_balances(state)

    def pieces(bill, due_day):
        out = [0] * size
        for cycle, due in recurrence(bill, start, end, due_day):
            row = {'bill_id': bill['id'], 'due_on': due.isoformat(), 'planned': estimate(bill), 'minimum': bill['minimum']}
            if (bill['id'], cycle) not in covered and not nothing_due(row, balances):
                out[period_index(settings, due) - first] += estimate(bill)
        return out

    baseline = [0] * size
    expense_outflow = [0] * size
    for row in schedule(state, start, end):
        if row['scope'] != 'paycheck':
            continue
        slot = period_index(settings, date.fromisoformat(row['scheduled_on'])) - first
        item = decorate(row, today)
        amount = from_paycheck(item)
        baseline[slot] += amount
        if row.get('expense'):
            expense_outflow[slot] += amount

    def spread(values):
        mean = sum(values) / len(values)
        return sqrt(sum((value - mean) ** 2 for value in values) / len(values))

    original_spread = spread(baseline)
    original_peak = max(baseline)
    suggestions = []
    for bill in eligible:
        if not bill['movable'] or not bill['due_day']:
            continue
        current = pieces(bill, bill['due_day'])
        best = None
        for day in range(1, 32):
            if day == bill['due_day']:
                continue
            changed = pieces(bill, day)
            if sum(changed) != sum(current):
                continue
            projected = [old - previous + revised for old, previous, revised in zip(baseline, current, changed)]
            difference = original_spread - spread(projected)
            peak = max(projected)
            if difference < 100 or peak > original_peak:
                continue
            rank = (difference, original_peak - peak, -abs(day - bill['due_day']))
            if best is None or rank > best[0]:
                best = (rank, {'name': bill['name'], 'id': bill['id'], 'from': bill['due_day'], 'to': day,
                               'typical': estimate(bill), 'peak': peak, 'spread': round(spread(projected)),
                               'improvement': round(difference), 'projected': projected})
        if best:
            suggestions.append(best)
    suggestions.sort(key=lambda pair: pair[0], reverse=True)
    return {'suggestions': [pair[1] for pair in suggestions[:4]], 'peak': original_peak,
            'spread': round(original_spread), 'baseline': baseline,
            'expense_outflow': expense_outflow,
            'dates': [window.isoformat() for window in windows[:-1]]}


def percent_of(cents, basis_points):
    return (cents * basis_points + 5000) // 10000


def income_estimate(source, salary):
    count = source['count_low'], source['count_high']
    gross_payment = source['gross_low'], source['gross_high']
    if source['kind'] == 'bonus' and salary is not None:
        amount = percent_of(salary, source['bonus_rate'])
        gross_payment = amount, amount
    available = source['available_low'], source['available_high']
    gross = [amount * n for amount, n in zip(gross_payment, count)] if gross_payment[0] is not None else None
    opportunity = None
    per_payment = None
    needs = None
    if available[0] is None:
        needs = 'available'
    elif gross_payment[0] is not None and any(net > total for net, total in zip(available, gross_payment)):
        needs = 'review'
    elif source['debt_share'] is None:
        needs = 'share'
    else:
        per_payment = [percent_of(amount, source['debt_share']) for amount in available]
        opportunity = [amount * n for amount, n in zip(per_payment, count)]
    return {'gross': gross, 'gross_per_payment': list(gross_payment) if gross is not None else None,
            'debt_contribution': opportunity, 'per_payment': per_payment, 'needs': needs}


def paid_since_snapshot(state, today, snapshots):
    """Payments per linked bill after each balance snapshot: logged entries plus assumed autopay drafts.

    `snapshots` maps a bill id to its debt's latest snapshot. A snapshot includes payments through its own date.
    """
    today_iso = today.isoformat()
    paid = Counter()
    if not snapshots:
        return paid
    items = [item for item in state['items'] if item['bill_id'] in snapshots]
    for item in items:
        key = item['bill_id']
        paid[key] += sum(p['amount'] for p in item['payments'] if snapshots[key]['date'] < p['date'] <= today_iso)
    linked = {**state, 'items': items, 'bills': [bill for bill in state['bills'] if bill['id'] in snapshots]}
    # A saved payment is listed by its planned date, but a draft goes out on its due date.
    start = date.fromisoformat(min(point['date'] for point in snapshots.values())) - timedelta(days=PLANNED_DAYS)
    for row in schedule(linked, start, today):
        assumed = decorate(row, today)['assumed']
        if assumed and snapshots[row['bill_id']]['date'] < (row['due_on'] or row['planned_on']):
            paid[row['bill_id']] += assumed
    return paid


def regular_card_payments(state, today, annual_end, target_date):
    # Each balance snapshot includes payments made through its observation date.
    snapshots = {card['bill_id']: latest_balance(card) for card in tracked_cards(state) if card['bill_id']}
    snapshots = {key: point for key, point in snapshots.items() if point.get('amount') is not None}
    balances = {key: max(0, point['amount']) for key, point in snapshots.items()}
    annual, target = Counter(), Counter()
    if not balances:
        return 0, 0, 0

    today_iso = today.isoformat()
    items = [item for item in state['items'] if item['bill_id'] in balances]
    logged = paid_since_snapshot(state, today, snapshots)
    applied = sum(min(balance, logged[key]) for key, balance in balances.items())
    for key in balances:
        balances[key] = max(0, balances[key] - logged[key])

    linked = {**state, 'items': items, 'bills': [b for b in state['bills'] if b['id'] in balances]}
    last = max(annual_end, date.fromisoformat(target_date)) if target_date else annual_end
    # A generated monthly bill may be planned earlier in its due month. An unpaid one still counts until its due date.
    for row in schedule(linked, today - timedelta(days=PLANNED_DAYS), last + timedelta(days=32)):
        payment_date = scheduled_date(row)
        if (row['due_on'] or row['planned_on']) < today_iso or row['duplicate'] or row['scope'] not in OWN_DEBT:
            continue
        remaining = decorate(row, today)['remaining']
        if payment_date < annual_end.isoformat():
            annual[row['bill_id']] += remaining
        if target_date and payment_date <= target_date:
            target[row['bill_id']] += remaining

    def capped(payments):
        return sum(min(balance, payments[key]) for key, balance in balances.items())

    return applied, capped(annual), capped(target)


def target_plan(goal, settings, today, first_paycheck, current, deposits, regular):
    if goal is None:
        return None
    deadline = date.fromisoformat(goal['date'])
    if deadline < today:
        return {**goal, 'expired': True}
    count = max(0, period_index(settings, deadline) - first_paycheck + 1)
    eligible = [row for row in deposits if row['date'] <= goal['date']]
    lower = sum(row['for_debt'][0] for row in eligible if row['for_debt'] is not None)
    still_needed = max(0, current - goal['balance'] - regular - lower) if current is not None else None
    extra = settings['extra']
    return {**goal, 'expired': False, 'paychecks': count, 'dated_debt': lower, 'regular_payments': regular,
            'scheduled_count': len(eligible), 'incomplete': sum(row['for_debt'] is None for row in eligible),
            'required_per_paycheck': (still_needed + count - 1) // count if count and still_needed is not None else None,
            'gap': max(0, still_needed - (extra or 0) * count)
            if still_needed is not None and (extra is not None or count == 0 or still_needed == 0) else None}


def future_income_plan(state, today, debt=None):
    future = state.get('future_income', {})
    sources = [{**source, **income_estimate(source, future.get('salary'))}
               for source in future.get('sources', []) if source['active']]
    debt = debt if debt is not None else debt_summary(state, today)
    end = today.replace(year=today.year + 1, day=min(today.day, monthrange(today.year + 1, today.month)[1]))
    settings = state['settings']
    first = period_index(settings, today)
    first += payday(settings, first) < today
    last = period_index(settings, end - timedelta(days=1))
    paychecks = max(0, last - first + 1)
    extra = settings['extra']
    baseline = extra * paychecks if extra is not None else None
    current = debt['revolving'] if debt['known'] else None
    goal = future.get('goal')
    logged, annual_regular, target_regular = regular_card_payments(state, today, end, goal['date'] if goal else None)
    starting = current - logged if current is not None else None
    regular_remaining = starting - annual_regular if starting is not None else None
    deposits = []
    for source in sources:
        for expected in source.get('dates', []):
            if expected >= today.isoformat():
                index = period_index(settings, date.fromisoformat(expected))
                deposits.append({'source_id': source['id'], 'date': expected, 'for_debt': source['per_payment'],
                                 'payday': payday(settings, index).isoformat()})
    deposits.sort(key=lambda row: row['date'])

    def total(field):
        ranges = [source[field] for source in sources if source[field] is not None]
        return [sum(values) for values in zip(*ranges)] if ranges else None

    gross = total('gross')
    added = total('debt_contribution')
    remaining = max(0, regular_remaining - baseline) if regular_remaining is not None and baseline is not None else None
    return {
        'start': today.isoformat(), 'end': end.isoformat(),
        'deposits': deposits, 'goal': target_plan(goal, settings, today, first, starting, deposits, target_regular),
        'sources': sources, 'gross': gross, 'added': added, 'paychecks': paychecks,
        'gross_missing': sum(source['gross'] is None for source in sources),
        'contribution_missing': sum(source['debt_contribution'] is None for source in sources),
        'extra_per_paycheck': extra, 'baseline': baseline, 'tracked_principal': current, 'missing_balances': debt['unknown'],
        'logged_since_snapshot': logged, 'starting_balance': starting,
        'regular_payments': annual_regular, 'regular_remaining': regular_remaining,
        'baseline_remaining': remaining,
        'income_only_remaining': [max(0, regular_remaining - amount) for amount in added]
        if regular_remaining is not None and added is not None else None,
        'scenario_remaining': [max(0, remaining - amount) for amount in added]
        if remaining is not None and added is not None else None,
        'equivalent_paychecks': [round(amount / extra, 1) for amount in added] if extra and added is not None else None,
    }


def strategy_export(state, today, aliases=True):
    bills = {bill['id']: bill for bill in state['bills']}
    bill_alias = {bill['id']: f'Bill {n + 1}' for n, bill in enumerate(state['bills'])}
    debt_alias = {debt['id']: f'Debt {n + 1}' for n, debt in enumerate(state['debts'])}
    for debt in state['debts']:
        if debt['bill_id']:
            bill_alias[debt['bill_id']] = debt_alias[debt['id']]
    settings = state['settings']
    future = future_income_plan(state, today)
    source_labels = {source['id']: f'Future income {n + 1}' if aliases else source['name']
                     for n, source in enumerate(future['sources'])}
    future['deposits'] = [{'label': source_labels[row['source_id']], 'date': row['date'],
                           'payday': row['payday'], 'for_debt': row['for_debt']} for row in future['deposits']]
    future['sources'] = [
        {'label': source_labels[source['id']],
         'kind': source['kind'], 'gross': source['gross'], 'debt_contribution': source['debt_contribution']}
        for source in future['sources']
    ]
    active = period_index(settings, today)
    start, end = payday(settings, active), payday(settings, active + 9)
    rows = schedule(state, start, end)
    periods = []
    for n in range(active, active + 9):
        entry = period(state, n, rows, today)
        deposits = [{'date': row['date'], 'amount': row['amount']} for row in entry['deposits']]
        periods.append({**summary(entry), 'deposits': deposits, 'items': [
            {'label': (bill_alias.get(row['bill_id'], 'One-time item') if aliases else row['name']),
             'due_on': row['due_on'], 'planned_on': row['planned_on'], 'scope': row['scope'],
             'minimum': None if row.get('plan_removed') else row['minimum'],
             'planned': None if row.get('plan_removed') else row['planned'], 'logged_paid': row['paid'],
             'paid_from_other_account': row['elsewhere'],
             'assumed_autopay': row['assumed'],
             'remaining': row['remaining'], 'status': row['status'], 'recurring_expense': row.get('expense', False)}
            for row in entry['items']
        ]})
    return {
        'format': 'fincom-strategy-v1', 'as_of': today.isoformat(),
        'units': {'money': 'USD cents', 'apr': 'basis points', 'period_end': 'exclusive'},
        'planning_inputs': {'paycheck_income': settings['income'], 'other_paycheck_deposit': settings['other_income'],
                            'already_withheld_from_net': settings['withheld'], 'cash_floor': settings['floor'],
                            'spending_cash': settings['cash'], 'spending_cash_as_of': settings['cash_as_of'],
                            'extra_debt_budget_per_paycheck': settings['extra'], 'cadence_days': settings['cadence']},
        'future_income_scenarios': future,
        'other_cash_accounts': [
            {'label': f'Cash account {n + 1}' if aliases else account['name'],
             'balance': latest_balance(account).get('amount'),
             'balance_as_of': latest_balance(account).get('date')}
            for n, account in enumerate(state.get('cash_accounts', [])) if account['active']
        ],
        'debts': [
            {'label': debt_alias[debt['id']] if aliases else debt['name'],
             'kind': debt['kind'], 'scope': debt['scope'], 'balance': latest_balance(debt).get('amount'),
             'balance_as_of': latest_balance(debt).get('date'), 'standard_apr': debt['apr'],
             'apr_verified': debt['apr_verified'], 'regular_payment': regular_payment(debt, bills),
             'regular_payment_cadence': debt['cadence'],
             'minimum': bills[debt['bill_id']]['minimum'] if debt['bill_id'] in bills else debt.get('minimum'),
             'due_day': bills[debt['bill_id']]['due_day'] if debt['bill_id'] in bills else None,
             'promotions': [{key: promo[key] for key in ('apr', 'expires', 'remaining', 'status', 'deferred')}
                            for promo in debt['promos']],
             'balance_history': [{key: point[key] for key in ('date', 'amount')} for point in debt['history']]}
            for debt in state['debts'] if debt['active']
        ],
        'unscheduled_bills': [
            {'label': bill_alias[bill['id']] if aliases else bill['name'], 'estimate': estimate(bill)}
            for bill in state['bills'] if bill['active'] and bill['scope'] == 'paycheck'
            and not bill.get('expense') and bill['category'] not in {'Savings', 'Flex spending'}
            and not bill['due_day'] and not bill['planned_day']
        ],
        'paychecks': periods,
        'prompt': 'Compare avalanche, snowball, and a promo-deadline-first approach for my revolving debt. '
                  'Keep minimums funded and protect my cash floor. Ask for missing APRs, statement minimums, '
                  'promo portion balances and expiry terms, essential expenses, or an extra payment budget before '
                  'using them. Treat future contract and bonus contributions as optional scenarios until received. '
                  'Distinguish balance-transfer APR from regular APR, show payment amounts by payday, '
                  'and state assumptions before estimating interest or payoff dates.',
    }


# Debt payoff comparison ---------------------------------------------------------------------------------------------

ASSUMED_APR = 2499          # basis points, used when a debt's standard APR is unknown
MIN_PAYMENT_FLOOR = 3500    # cents, the smallest estimated minimum for an unknown card minimum
MAX_MONTHS = 600
PAYOFF_STRATEGIES = (
    ('avalanche', 'Avalanche', 'Extra money goes to the highest APR first.'),
    ('snowball', 'Snowball', 'Extra money goes to the smallest balance first.'),
    ('promo', 'Promo deadline', 'Sets aside enough each month to clear each promo balance before it ends, '
                                'soonest first, then sends the rest to the highest APR.'),
)


def add_months(start, months):
    month = start.month - 1 + months
    year, month = start.year + month // 12, month % 12 + 1
    return date(year, month, min(start.day, monthrange(year, month)[1]))


def monthly_interest(balance, apr):
    """One month of interest in cents on `balance` at `apr` basis points, rounded half up."""
    return (balance * apr + 60_000) // 120_000 if balance > 0 else 0


def monthly_extra(settings):
    extra = settings['extra']
    return None if extra is None else round(extra * 365.25 / settings['cadence'] / 12)


def payoff_accounts(state, today, include_installment=False):
    """Debts to compare, with their starting balances and the assumptions each one needed."""
    kinds = {'revolving', 'installment'} if include_installment else {'revolving'}
    debts = [debt for debt in state['debts'] if debt['active'] and debt['scope'] in OWN_DEBT and debt['kind'] in kinds]
    bills = {bill['id']: bill for bill in state['bills']}
    snapshots = {debt['bill_id']: latest_balance(debt) for debt in debts
                 if debt['bill_id'] and latest_balance(debt).get('amount') is not None}
    paid = paid_since_snapshot(state, today, snapshots)
    today_iso = today.isoformat()
    accounts, unknown, cleared, lapsed, undated = [], [], [], [], []
    for debt in debts:
        point = latest_balance(debt)
        if point.get('amount') is None:
            unknown.append(debt['name'])
            continue
        since = paid[debt['bill_id']] if debt['bill_id'] in snapshots else 0
        balance = max(0, point['amount']) - since
        if balance <= 0:
            cleared.append(debt['name'])
            continue
        minimum = bills[debt['bill_id']]['minimum'] if debt['bill_id'] in bills else debt.get('minimum')
        if debt['kind'] == 'installment' and not minimum:
            minimum = regular_payment(debt, bills)
        promos, assigned, open_terms = [], 0, []
        for promo in sorted(debt['promos'], key=lambda promo: promo['expires'] or '9999'):
            if promo['status'] == 'closed':
                continue
            if not promo['expires']:
                undated.append(f"{debt['name']}: {promo['label']}")
            elif promo['expires'] < today_iso:
                lapsed.append(f"{debt['name']}: {promo['label']}")
            else:
                open_terms.append(promo)
        for promo in open_terms:
            if promo['remaining'] is not None:
                portion = min(promo['remaining'], balance - assigned)
                assigned += portion
                promos.append({'promo': promo, 'balance': portion, 'balance_assumed': False})
        unknown_terms = [promo for promo in open_terms if promo['remaining'] is None]
        for index, promo in enumerate(unknown_terms):
            # An unknown promo portion shares whatever balance the known portions leave.
            left = balance - assigned
            portion = left // (len(unknown_terms) - index)
            assigned += portion
            promos.append({'promo': promo, 'balance': portion, 'balance_assumed': True})
        accounts.append({
            'id': debt['id'], 'name': debt['name'], 'kind': debt['kind'], 'balance': balance,
            'snapshot': point['amount'], 'snapshot_date': point['date'], 'paid_since_snapshot': since,
            'apr': ASSUMED_APR if debt['apr'] is None else debt['apr'], 'apr_assumed': debt['apr'] is None,
            'minimum': minimum or None, 'minimum_estimated': not minimum,
            'promos': [{'id': row['promo']['id'], 'label': row['promo']['label'],
                        'apr': row['promo']['apr'] or 0, 'apr_assumed': row['promo']['apr'] is None,
                        'expires': row['promo']['expires'], 'balance': row['balance'],
                        'balance_assumed': row['balance_assumed'], 'deferred': row['promo']['deferred']}
                       for row in promos if row['balance'] > 0],
        })
    return accounts, {'unknown_balance': unknown, 'paid_off': cleared, 'lapsed_promos': lapsed,
                      'undated_promos': undated}


def required_minimum(account, balance, interest):
    """Installments keep their fixed payment. A card minimum follows the common 1% of balance plus interest
    (at least $35), and never drops below the statement minimum on record, so it rises when a promo ends."""
    if balance <= 0:
        return 0
    if account['kind'] == 'installment' and not account['minimum_estimated']:
        return min(account['minimum'], balance)
    return min(balance, max(account['minimum'] or 0, MIN_PAYMENT_FLOOR, balance // 100 + interest))


class Card:
    def __init__(self, account):
        self.account = account
        promo_total = sum(promo['balance'] for promo in account['promos'])
        self.portions = [{'apr': account['apr'], 'balance': account['balance'] - promo_total, 'expires': None,
                          'deferred': 'no', 'shadow': 0, 'label': 'Standard balance'}]
        self.portions += [{'apr': promo['apr'], 'balance': promo['balance'], 'expires': promo['expires'],
                           'deferred': promo['deferred'], 'shadow': 0, 'label': promo['label']}
                          for promo in account['promos']]
        self.interest = 0
        self.paid_off = None

    @property
    def balance(self):
        return sum(portion['balance'] for portion in self.portions)

    def top_rate(self):
        return max((portion['apr'] for portion in self.portions if portion['balance'] > 0), default=0)

    def open_promos(self):
        return [portion for portion in self.portions if portion['expires'] and portion['balance'] > 0]

    def order(self, minimum, when):
        """The balances in the order issuers must apply a payment: the minimum may go to the lowest rate, any excess to the
        highest, except that excess goes first to a deferred-interest balance in its last two months."""
        if minimum:
            return sorted(self.portions, key=lambda portion: portion['apr'])
        soon = add_months(when, 2).isoformat()
        return sorted(self.portions, key=lambda portion: (
            not (portion['deferred'] == 'yes' and portion['expires'] and portion['expires'] <= soon),
            -portion['apr']))

    def next_balance(self, when):
        """The balance that money above the minimum reaches first."""
        return next((portion['balance'] for portion in self.order(False, when) if portion['balance'] > 0), 0)

    def pay(self, amount, minimum, when):
        left = amount
        for portion in self.order(minimum, when):
            applied = min(left, portion['balance'])
            portion['balance'] -= applied
            left -= applied
        return amount - left


def months_until(when, expires):
    """Payments left from `when` through `expires`, counting this month's."""
    count = 0
    while count < MAX_MONTHS and add_months(when, count).isoformat() <= expires:
        count += 1
    return count


def promo_reserve(card, when):
    """The monthly payment that clears this card's promo balances by their end dates.

    Extra money reaches the standard balance and any promo at a higher rate first, so those have to be cleared as well.
    """
    standard = sum(portion['balance'] for portion in card.portions if not portion['expires'])
    need = 0
    for portion in sorted(card.open_promos(), key=lambda portion: portion['expires']):
        ahead = standard + sum(other['balance'] for other in card.open_promos()
                               if other['expires'] <= portion['expires'] or other['apr'] > portion['apr'])
        months = max(1, months_until(when, portion['expires']))
        need = max(need, -(-ahead // months))
    return need


def months_apart(start, value):
    """Whole months from `start` to the ISO date `value`."""
    later = date.fromisoformat(value)
    return (later.year - start.year) * 12 + later.month - start.month - (later.day < start.day)


def income_deposits(state, today, scenario, repeat=False):
    """Dated future income for debt under the lower or higher estimate.

    Each source contributes its matching debt amount per payment, on its expected dates, keeping at most its
    matching yearly payment count in each 12-month window from today. With `repeat`, the earliest window's dates
    recur every year after the last dated window.
    """
    future = state.get('future_income', {})
    side = 0 if scenario == 'low' else 1
    today_iso = today.isoformat()
    deposits, missing = [], []
    for source in future.get('sources', []):
        if not source['active']:
            continue
        estimate = income_estimate(source, future.get('salary'))
        dates = sorted(value for value in source.get('dates', []) if value >= today_iso)
        if estimate['per_payment'] is None or not dates:
            missing.append(source['name'])
            continue
        amount = estimate['per_payment'][side]
        count = (source['count_low'], source['count_high'])[side]
        windows = {}
        for value in dates:
            windows.setdefault(months_apart(today, value) // 12, []).append(value)
        chosen = {window: values[:count] for window, values in windows.items()}
        if repeat:
            first, last = min(chosen), max(chosen)
            for window in range(last + 1, MAX_MONTHS // 12):
                chosen[window] = [add_months(date.fromisoformat(value), 12 * (window - first)).isoformat()
                                  for value in chosen[first]]
        for values in chosen.values():
            deposits += [{'date': value, 'amount': amount, 'source_id': source['id'], 'name': source['name'],
                          'repeated': value not in dates} for value in values if amount]
    deposits.sort(key=lambda row: (row['date'], row['name']))
    return deposits, missing


def deposit_month(today, value):
    """The simulated month a deposit lands in: month m covers the days after month m-1's payment through its own."""
    month = max(1, months_apart(today, value))
    return month + 1 if add_months(today, month).isoformat() < value else month


def simulate(accounts, today, extra, strategy, deposits=()):
    cards = [Card(account) for account in accounts]
    income = Counter()
    for row in deposits:
        income[deposit_month(today, row['date'])] += row['amount']
    budget = None
    interest_total = paid_total = income_used = 0
    series = [sum(card.balance for card in cards)]
    first_month, misses = [], []
    month = 0
    while month < MAX_MONTHS and any(card.balance > 0 for card in cards):
        month += 1
        when = add_months(today, month)
        when_iso = when.isoformat()
        for card in cards:
            for portion in card.portions:
                if portion['expires'] and portion['expires'] < when_iso:
                    if portion['balance'] > 0:
                        charge = portion['shadow'] if portion['deferred'] == 'yes' else 0
                        misses.append({'debt_id': card.account['id'], 'name': card.account['name'],
                                       'label': portion['label'], 'expires': portion['expires'],
                                       'left': portion['balance'], 'deferred': portion['deferred'], 'charged': charge})
                        portion['balance'] += charge
                        interest_total += charge
                    portion.update(expires=None, apr=card.account['apr'], deferred='no', shadow=0)
        month_interest = {}
        for card in cards:
            charged = 0
            for portion in card.portions:
                charged += monthly_interest(portion['balance'], portion['apr'])
                if portion['deferred'] == 'yes' and portion['expires']:
                    portion['shadow'] += monthly_interest(portion['balance'], card.account['apr'])
                portion['balance'] += monthly_interest(portion['balance'], portion['apr'])
            card.interest += charged
            interest_total += charged
            month_interest[card.account['id']] = charged
        # Promo reserves are sized on this month's balances, before any payment.
        reserves = {card.account['id']: promo_reserve(card, when) for card in cards} if strategy == 'promo' else {}
        payments = {}
        for card in cards:
            due = required_minimum(card.account, card.balance, month_interest[card.account['id']])
            payments[card.account['id']] = card.pay(due, True, when)
        minimums = dict(payments)
        if budget is None:
            # The plan keeps paying what the first month's minimums plus the extra add up to.
            budget = sum(payments.values()) + (extra or 0)
        if strategy != 'minimums':
            floor = max(budget, sum(payments.values()))
            available = floor - sum(payments.values()) + income[month]
            if strategy == 'promo':
                for card in sorted((card for card in cards if card.open_promos()),
                                   key=lambda card: min(portion['expires'] for portion in card.open_promos())):
                    wanted = max(0, reserves[card.account['id']] - payments[card.account['id']])
                    applied = card.pay(min(available, wanted), False, when)
                    payments[card.account['id']] += applied
                    available -= applied
            while available > 0 and (owing := [card for card in cards if card.balance > 0]):
                if strategy == 'snowball':
                    card = min(owing, key=lambda card: (card.balance, -card.top_rate()))
                    wanted = card.balance
                else:
                    # A card can hold a low promo rate behind its high one, so look again after each balance.
                    card = min(owing, key=lambda card: (-card.top_rate(), card.balance))
                    wanted = card.next_balance(when)
                applied = card.pay(min(available, wanted), False, when)
                payments[card.account['id']] += applied
                available -= applied
            income_used += min(income[month], max(0, sum(payments.values()) - floor))
        paid_total += sum(payments.values())
        if month == 1:
            first_month = [{'debt_id': key, 'payment': value, 'minimum': minimums[key]} for key, value in payments.items()]
        for card in cards:
            if card.balance == 0 and card.paid_off is None:
                card.paid_off = month
        series.append(sum(card.balance for card in cards))
        if month >= 12 and series[-1] > 2 * series[0]:
            break   # Payments no longer cover interest; the projection only grows from here.
    complete = all(card.balance == 0 for card in cards)
    order = sorted((card for card in cards if card.paid_off), key=lambda card: (card.paid_off, card.account['name']))
    return {
        'complete': complete, 'months': month if complete else None,
        'payoff_date': add_months(today, month).isoformat() if complete else None,
        'interest': interest_total, 'total_paid': paid_total, 'monthly_budget': budget or 0,
        'remaining': 0 if complete else series[-1],
        'order': [{'debt_id': card.account['id'], 'name': card.account['name'], 'month': card.paid_off,
                   'date': add_months(today, card.paid_off).isoformat(), 'interest': card.interest} for card in order],
        'first_month': first_month, 'promo_misses': misses, 'series': series, 'income_used': income_used,
    }


INCOME_SCENARIOS = ('low', 'high')


def payoff_plan(state, today, extra=None, include_installment=False, income=None, repeat_income=False):
    """Compare payoff strategies month by month, before new charges and fees.

    `income` adds dated future income for debt under the 'low' or 'high' estimate, on top of the monthly budget.
    """
    accounts, excluded = payoff_accounts(state, today, include_installment)
    default_extra = monthly_extra(state['settings'])
    chosen = default_extra if extra is None else extra
    deposits, missing = income_deposits(state, today, income, repeat_income) if income else ([], [])
    sources = [source for source in state.get('future_income', {}).get('sources', []) if source['active']]
    result = {'as_of': today.isoformat(), 'accounts': accounts, 'excluded': excluded,
              'include_installment': include_installment, 'assumed_apr': ASSUMED_APR,
              'minimum_floor': MIN_PAYMENT_FLOOR, 'extra': chosen, 'default_extra': default_extra,
              'extra_per_paycheck': state['settings']['extra'], 'strategies': [], 'baseline': None,
              'recommended': None,
              'income': {'scenario': income, 'repeat': repeat_income, 'active_sources': len(sources),
                         'missing': missing, 'deposits': [], 'by_month': {}}}
    if not accounts:
        return result
    result['baseline'] = simulate(accounts, today, 0, 'minimums')
    for key, label, description in PAYOFF_STRATEGIES:
        plan = {'key': key, 'label': label, 'description': description,
                **simulate(accounts, today, chosen or 0, key, deposits)}
        if income:
            without = simulate(accounts, today, chosen or 0, key)
            plan['without_income'] = {field: without[field] for field in ('complete', 'months', 'payoff_date', 'interest')}
        result['strategies'].append(plan)
    if income:
        # Deposits through the latest payoff month matter; later ones arrive after every plan is debt-free.
        horizon = max((plan['months'] or MAX_MONTHS for plan in result['strategies']), default=0)
        shown = [row for row in deposits if deposit_month(today, row['date']) <= horizon]
        result['income']['deposits'] = shown
        result['income']['after_payoff'] = sum(1 for row in deposits if deposit_month(today, row['date']) > horizon
                                               and not row['repeated'])
        by_month = Counter()
        for row in shown:
            by_month[deposit_month(today, row['date'])] += row['amount']
        result['income']['by_month'] = dict(by_month)
    finished = [plan for plan in result['strategies'] if plan['complete']]
    if finished:
        best = min(finished, key=lambda plan: (plan['interest'], plan['months']))
        result['recommended'] = best['key']
    return result
