"""New place: how much is left for rent after moving, from the debts and bills in the workspace.

It's a plan beside the real one. Choices here say what comes along and what it will cost, and never change a bill or debt.
"""
import re
from datetime import date, timedelta

from .data import boolean, choice, find, integer, name, replace, string, uid
from .planning import ZERO_BALANCE_DAYS, estimate, latest_balance, monthly_interest, payoff_accounts, required_minimum, simulate

HOME_CATEGORIES = {'Housing', 'Home equity', 'Utilities'}
WHEN = ('monthly', 'once')
SPENDING = 'spending'


# Saving --------------------------------------------------------------------------------------------------------------

def choice_key(state, key):
    """Where a row's choice is kept. A linked debt uses its bill's, because they're the same payment."""
    kind, _, identifier = string(key, 'cost').partition(':')
    record = find(state[choice(kind, ('bill', 'debt'), 'cost') + 's'], identifier)
    return f"bill:{record['bill_id']}" if record.get('bill_id') else f'{kind}:{identifier}'


def edit_new_place(state, payload):
    """Change one value in place. A blank amount goes back to what the bill or debt costs today."""
    place, value = state['new_place'], payload.get('value')
    field = choice(payload.get('field'), ('rent', 'comes', 'amount', 'cost', 'when', 'counts'), 'field')
    if field == 'rent':
        place['rent'] = integer(value, 'rent')
        return
    key = payload.get('id')
    if field == 'cost':
        find(place['costs'], key)['amount'] = integer(value, 'amount')
        return
    if field == 'when':
        find(place['costs'], key)['when'] = choice(value, WHEN, 'timing')
        return
    if field == 'counts':
        if key != SPENDING:
            find(state['cash_accounts'], key)
        key, field = f'cash:{key}', 'comes'
    else:
        key = choice_key(state, key)
    chosen = place['choices'].setdefault(key, {})
    if field == 'comes':
        chosen['comes'] = boolean(value, 'this choice')
    elif (amount := integer(value, 'amount')) is None:
        chosen.pop('amount', None)
    else:
        chosen['amount'] = amount
    if not chosen:
        del place['choices'][key]


def save_cost(state, payload):
    costs, identifier = state['new_place']['costs'], payload.get('id')
    if identifier:
        find(costs, identifier)
    replace(costs, {'id': identifier or uid('n'), 'name': name(payload.get('name')), 'amount': integer(payload.get('amount'), 'amount'),
                    'when': choice(payload.get('when'), WHEN, 'timing')})


def remove_cost(state, identifier):
    costs = state['new_place']['costs']
    costs.remove(find(costs, identifier))


# Working it out ------------------------------------------------------------------------------------------------------

def monthly(amount, times_a_year):
    """An amount paid some number of times a year, as cents a month, rounded half up. Takes (times, over) for a fraction."""
    times, over = times_a_year
    return (2 * amount * times + 12 * over) // (24 * over)


def paychecks_a_year(cadence):
    # 26 every two weeks and 52 weekly, which is how people count them.
    return (364 if cadence % 7 == 0 else 365, cadence)


def bill_times(bill):
    """How many times a year a bill or expense comes, and how its amount reads when that isn't monthly."""
    if bill.get('every_two_weeks_from'):
        return 26, 'every 2 weeks'
    if bill.get('quarterly_from'):
        return 4, 'every quarter'
    return 12, ''


CADENCES = (
    (12, r'^((every|each|once a) )?month'), (24, r'\btwice (a |per |each )?month|\bsemi ?monthly'),
    (26, r'\bbi ?weekly|\b(every|each) (two|2|other) weeks?\b|\bfortnight'), (52, r'\bweekly|\b(every|each|a|per) week\b'),
    (4, r'\bquarter|\b(every|each) (three|3) months'),
)


def debt_times(cadence):
    """The same for a debt with no linked bill, whose cadence is free text. Anything unclear counts as monthly."""
    text = ' '.join(re.sub(r'[-\u2010-\u2015]', ' ', cadence.casefold()).split())
    times = next((times for times, pattern in CADENCES if re.search(pattern, text)), 12)
    return times, '' if times == 12 else f'({cadence.strip()})'


def card_minimums(state, today):
    """Each card's next minimum payment, and what it would be once its promo rates end."""
    accounts, _ = payoff_accounts(state, today)
    minimums = {row['debt_id']: row['minimum'] for row in simulate(accounts, today, 0, 'minimums')['first_month']}
    result = {}
    for account in accounts:
        interest = monthly_interest(account['balance'], account['apr'])
        later = required_minimum(account, account['balance'] + interest, interest)
        ends = min((promo['expires'] for promo in account['promos']), default=None)
        amount = minimums[account['id']]
        result[account['id']] = {'amount': amount, 'estimated': amount != account['minimum'],
                                 'later': {'amount': later, 'date': ends} if ends and later > amount else None}
    return result


def debt_rows(state, today, left_out):
    bills = {bill['id']: bill for bill in state['bills']}
    # The payoff plan leaves out what someone else pays, but here it might come along.
    anyone = {**state, 'debts': [{**debt, 'scope': 'paycheck'} for debt in state['debts']]}
    minimums = card_minimums(anyone, today)
    owed = {account['id'] for account in payoff_accounts(anyone, today, include_installment=True)[0]}
    for debt in state['debts']:
        if not debt['active']:
            continue
        bill = bills.get(debt['bill_id'])
        scope = bill['scope'] if bill else debt['scope']
        source = bill or {'typical': debt['regular'], 'minimum': debt['minimum']}
        amount = estimate(source)
        times, every = bill_times(bill) if bill else debt_times(debt['cadence'])
        planned = None if amount is None else monthly(amount, (times, 1))
        point = latest_balance(debt)
        balance = point.get('amount')
        # payoff_accounts() also takes off payments made since the balance was recorded.
        cleared = balance is not None and (balance <= 0 or debt['kind'] in {'revolving', 'installment'} and debt['id'] not in owed)
        # An old balance says little about a card today, so the schedule goes back to its bill, and so does this.
        outdated = cleared and bill and date.fromisoformat(point['date']) + timedelta(days=ZERO_BALANCE_DAYS) < today
        if cleared and not (outdated and planned):
            left_out['paid_off'] += 1
            continue
        if scope == 'payroll':
            left_out['payroll'].append(debt['name'])
            continue
        cost, later, note = planned, None, ''
        if card := minimums.get(debt['id']):
            cost, later = card['amount'], card['later']
            note = 'Estimated minimum' if card['estimated'] else 'Minimum'
        elif debt['kind'] == 'revolving':
            if source['minimum']:
                cost, note = source['minimum'], 'Minimum'
            elif planned is not None:
                note = 'What you plan to pay'
        # A linked debt and its bill are one payment, so they share one choice whichever of them is listed.
        yield {'id': f"bill:{bill['id']}" if bill else f"debt:{debt['id']}", 'record': 'debt', 'record_id': debt['id'], 'name': debt['name'],
               'group': 'debts', 'kind': debt['kind'], 'category': bill['category'] if bill else '', 'scope': scope, 'today': cost, 'note': note,
               'each': {'amount': amount, 'every': every} if every and cost == planned and cost is not None else None,
               'planned': planned if planned != cost else None, 'later': later, 'times': times,
               'home': bool(bill) and bill['category'] in HOME_CATEGORIES or scope == 'external'}


def bill_rows(state, left_out):
    linked = {debt['bill_id'] for debt in state['debts'] if debt['active']}
    for bill in state['bills']:
        if not bill['active'] or bill['id'] in linked:
            continue
        amount = estimate(bill)
        times, every = bill_times(bill)
        if amount == 0:
            left_out['paid_off'] += 1
            continue
        if bill['scope'] == 'payroll':
            left_out['payroll'].append(bill['name'])
            continue
        # Flex spending with a due date is paid like any bill. Without one, it's money set aside for purchases.
        everyday = bool(bill.get('expense')) or bill['category'] == 'Flex spending' and not bill['due_day']
        yield {'id': f"bill:{bill['id']}", 'record': 'expense' if bill.get('expense') else 'bill', 'record_id': bill['id'], 'name': bill['name'],
               'group': 'everyday' if everyday else 'bills', 'kind': '', 'category': bill['category'], 'scope': bill['scope'],
               'today': None if amount is None else monthly(amount, (times, 1)), 'note': '', 'planned': None, 'later': None, 'times': times,
               'each': {'amount': amount, 'every': every} if every and amount is not None else None,
               'home': bill['category'] in HOME_CATEGORIES or bill['scope'] == 'external'}


def usual_everyday(rows, usual, cadence):
    """What everyday spending comes to in a month at the person's usual pace.

    The usual amount is the middle pay period of purchases from the spending account. It stands in for the budgets it can see,
    moved by any amounts tried here, and it never comes out below them. It can't see an expense paid from another account, or
    one that falls in fewer than half of the pay periods, so those are added.
    """
    everyday = [row for row in rows if row['group'] == 'everyday']
    days, each = paychecks_a_year(cadence)
    seen = [row for row in everyday if row['scope'] == 'paycheck' and (row['record'] != 'expense' or 2 * row['times'] * each >= days)]
    added = [row for row in everyday if row not in seen and row['comes'] and row['amount']]
    amount = monthly(usual['amount'], paychecks_a_year(cadence))
    change = sum((row['amount'] if row['comes'] else 0) - row['today'] for row in seen if row['today'] is not None and row['amount'] is not None)
    budgets = sum(row['amount'] or 0 for row in seen if row['comes'])
    return {'amount': amount, 'each': usual['amount'], 'periods': usual['periods'], 'change': change, 'budgets': budgets > amount + change,
            'added': [row['name'] for row in added], 'everyday': max(budgets, amount + change) + sum(row['amount'] for row in added)}


def new_place_plan(state, today, usual=None, cash=None):
    """What's left for rent each month, on budget and at the person's usual spending, and what moving takes.

    `usual` is what everyday spending comes to in a pay period, from spending.analyze(). `cash` is planning.cash_outlook().
    """
    settings, place = state['settings'], state['new_place']
    left_out = {'paid_off': 0, 'payroll': []}
    rows = [*debt_rows(state, today, left_out), *bill_rows(state, left_out)]
    for row in rows:
        chosen = place['choices'].get(row['id'], {})
        # What someone else pays today stays with them unless the person says otherwise.
        row['comes'] = chosen.get('comes', row['scope'] != 'external')
        row['own'] = 'amount' in chosen
        row['amount'] = chosen.get('amount', row['today'])
        row['check'] = row['home'] and not chosen
    coming = [row for row in rows if row['comes']]
    regular = [cost for cost in place['costs'] if cost['when'] == 'monthly']
    once = [cost for cost in place['costs'] if cost['when'] == 'once']
    total = lambda records: sum(record['amount'] or 0 for record in records)
    totals = {group: total(row for row in coming if row['group'] == group) for group in ('debts', 'bills', 'everyday')}
    totals['place'] = total(regular)

    income = lean = None
    if settings['income']:
        cadence = settings['cadence']
        income = monthly(settings['income'], paychecks_a_year(cadence))
        # Paydays on a weekday can bunch up, so some months have one fewer than the average suggests.
        if cadence % 7 == 0 and cadence <= 28:
            lean = {'paychecks': 28 // cadence, 'income': settings['income'] * (28 // cadence)}

    def answer(everyday):
        costs = totals['debts'] + totals['bills'] + everyday + totals['place']
        left = None if income is None else income - costs
        rent = place['rent']
        after = None if left is None or rent is None else left - rent
        return {'everyday': everyday, 'costs': costs, 'left': left, 'after': after,
                'lean': after - income + lean['income'] if after is not None and lean else None}

    habit = usual_everyday(rows, usual, settings['cadence']) if usual else None
    rising = [row for row in coming if row['later'] and not row['own']]
    return {
        'income': income, 'lean': lean, 'rent': place['rent'], 'rows': rows, 'totals': totals,
        'budget': answer(totals['everyday']), 'habit': answer(habit['everyday']) if habit else None, 'usual': habit,
        'missing': sum(record['amount'] is None for record in [*coming, *regular]), 'left_out': left_out,
        'promo_rise': {'amount': sum(row['later']['amount'] - row['amount'] for row in rising),
                       'date': min(row['later']['date'] for row in rising)} if rising else None,
        'move': moving(state, once, cash),
    }


def moving(state, costs, cash):
    """What moving takes at once, next to the money that can go toward it."""
    place = state['new_place']
    # The spending account counts by what's left after the bills due before payday, because the rest is spoken for.
    funds = [{'id': SPENDING, 'name': state['settings']['account'], 'balance': cash['left'] if cash else None,
              'as_of': cash['as_of'] if cash else None, 'until': cash['until'] if cash else None}]
    for account in state['cash_accounts']:
        if account['active']:
            latest = latest_balance(account)
            funds.append({'id': account['id'], 'name': account['name'], 'balance': latest.get('amount'), 'as_of': latest.get('date'), 'until': None})
    for fund in funds:
        fund['counts'] = place['choices'].get(f"cash:{fund['id']}", {}).get('comes', fund['id'] == SPENDING)
    needed = sum(cost['amount'] or 0 for cost in costs) + (place['rent'] or 0)
    counted = [fund['balance'] for fund in funds if fund['counts']]
    # A balance that's old or missing isn't zero, so there's no answer until it's updated or left out.
    available = None if None in counted else sum(counted)
    return {'costs': needed, 'funds': funds, 'available': available, 'left': None if available is None else available - needed,
            'missing': sum(cost['amount'] is None for cost in costs)}


def check_new_place(place):
    """Refuse a backup whose plan can't be read."""
    integer(place['rent'], 'rent')
    if not isinstance(place['costs'], list):
        raise ValueError('The new place costs can’t be read.')
    for cost in place['costs']:
        name(cost['name'])
        integer(cost['amount'], 'amount')
        choice(cost['when'], WHEN, 'timing')
    if len({name(cost['id']) for cost in place['costs']}) != len(place['costs']):
        raise ValueError('Each cost needs its own code.')
    for chosen in place['choices'].values():
        if not chosen or set(chosen) - {'comes', 'amount'}:
            raise ValueError('That choice can’t be read.')
        boolean(chosen.get('comes', True), 'this choice')
        integer(chosen.get('amount', 0), 'amount', optional=False)
