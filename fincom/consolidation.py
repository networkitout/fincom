"""Record posted loan-funded card payments as one reversible workspace change."""
from copy import deepcopy
from datetime import date

from .data import day, find, integer, move_choice, name, save_balance, save_bill, save_debt, string, uid
from .planning import decorate, estimate, latest_balance, payday, period, period_index, schedule, scheduled_date


def positive(value, label):
    return integer(value, label, minimum=1, optional=False)


def allocations(rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError('Add at least one card payment.')
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('Choose a card for each payment.')
        card = name(row.get('card_id'), 'card')
        if card in seen:
            raise ValueError('Combine payments to the same card into one amount.')
        seen.add(card)
        before = positive(row.get('before'), 'card balance before payment')
        paid = positive(row.get('paid'), 'payment amount')
        if paid > before:
            raise ValueError('A payoff exceeds its card balance. Check the balance before payment.')
        yield card, before, paid


def check_transfers(records, debt_ids):
    """Apply the same limits to imported records and new payments, including later draws."""
    terms, posted = {}, set()
    for record in records:
        loan = name(record['loan_id'])
        principal = positive(record['principal'], 'principal')
        fee = integer(record['fee'], 'fee withheld', optional=False)
        original, withheld, left = terms.get(loan, (principal, fee, principal - fee))
        if loan not in debt_ids or (principal, fee) != (original, withheld):
            raise ValueError('Use the original principal and withheld fee for this loan.')
        for card, before, paid in allocations(record['payments']):
            if card not in debt_ids or card == loan:
                raise ValueError('Choose a different credit card.')
            key = loan, card, record['date']
            if key in posted:
                raise ValueError('This loan already has a payment to that card on this date.')
            posted.add(key)
            left -= paid
        if left < 0:
            raise ValueError('Payments exceed available proceeds. Check the fee and previous allocations.')
        terms[loan] = principal, fee, left


def source_loan(state, payload, posted, today):
    loan = find(state['debts'], payload['loan_id']) if payload.get('loan_id') else None
    if loan:
        if loan['kind'] != 'installment' or not loan['active']:
            raise ValueError('Choose an active installment loan.')
        if loan['bill_id']:
            bill = find(state['bills'], loan['bill_id'])
            if not (bill['active'] and bill['scope'] == 'paycheck' and estimate(bill)
                    and (bill['due_day'] or bill['planned_day'])):
                raise ValueError('Set an active paycheck bill with a payment amount and day for this loan.')
            return loan, bill, False
    label = loan['name'] if loan else name(payload.get('name'), 'loan name')
    if not loan and any(d['name'].casefold() == label.casefold() for d in state['debts']):
        raise ValueError('That account exists. Select the existing loan or use a different name.')
    if any(b['active'] and b['name'].casefold() == label.casefold() for b in state['bills']):
        raise ValueError('A bill with this name exists. Link it in Debt tracker before recording the payoff.')
    due = day(payload.get('first_due'), 'first due date', optional=False)
    payment = positive(payload.get('monthly'), 'monthly payment')
    due_day = date.fromisoformat(due).day
    save_bill(state, {'name': label, 'category': 'Personal loan', 'scope': 'paycheck', 'active': True,
                      'typical': payment, 'minimum': payment, 'due_day': due_day, 'planned_day': due_day,
                      'autopay': 'unknown', 'movable': False}, today)
    bill = state['bills'][-1]
    bill['starts_on'] = due
    if loan:
        move_choice(state, loan['id'], loan['bill_id'], bill['id'], 'debt')
        loan.update(bill_id=bill['id'], minimum=None, regular=payment, scope='paycheck', cadence='Monthly')
    else:
        save_debt(state, {'name': label, 'kind': 'installment', 'bill_id': bill['id'], 'active': True,
                          'minimum': payment, 'regular': payment, 'cadence': 'Monthly',
                          'apr': payload.get('apr'), 'apr_verified': False,
                          'balance': payload['principal'], 'balance_date': posted}, today)
        loan = state['debts'][-1]
    return loan, bill, True


def apply_card(state, card, before, paid, posted, today):
    if card['kind'] != 'revolving' or not card['active']:
        raise ValueError('Choose an active credit card.')
    prior = latest_balance(card)
    if prior.get('date', '') > posted:
        raise ValueError(f"{card['name']} has a newer balance. Check the posting date.")
    remaining = before - paid
    save_balance(state, {'id': card['id'], 'date': posted, 'amount': remaining}, today)
    latest_balance(card)['source'] = 'Consolidation'
    bill = find(state['bills'], card['bill_id']) if card['bill_id'] else None
    budget = 0
    if bill and bill['active'] and bill['scope'] == 'paycheck' and (bill['due_day'] or bill['planned_day']):
        budget = estimate(bill) or 0
    if not remaining:
        card['regular'] = 0
        if not bill:
            card['minimum'] = 0
        else:
            save_bill(state, {**bill, 'typical': 0, 'minimum': 0}, today)
            # Clear unpaid commitments, retaining actual paycheck spending and settled plans.
            for item in state['items']:
                if item['bill_id'] != bill['id'] or item.get('plan_removed') or scheduled_date(item) < posted:
                    continue
                logged = sum(event['amount'] for event in item['payments'])
                if not logged or not decorate({**item, 'duplicate': False}, today)['settled']:
                    item.update(planned=logged, minimum=0)
    return {'card_id': card['id'], 'name': card['name'], 'before': before, 'paid': paid,
            'previous': prior.get('amount'), 'budget': budget}


def paycheck_outlook(state, today):
    settings = state['settings']
    first = period_index(settings, today)
    rows = schedule(state, payday(settings, first), payday(settings, first + 4))
    return [period(state, index, rows, today) for index in range(first, first + 4)]


def consolidate(state, payload, today):
    posted = day(payload.get('date'), 'posting date', optional=False)
    if posted > today.isoformat():
        raise ValueError('Use the date the payments posted, today or earlier.')
    principal = positive(payload.get('principal'), 'original principal')
    fee = integer(payload.get('fee', 0), 'fee withheld', optional=False)
    updated = deepcopy(state)
    loan, bill, added_bill = source_loan(updated, payload, posted, today)
    payments = [apply_card(updated, find(updated['debts'], card), before, paid, posted, today)
                for card, before, paid in allocations(payload.get('payments'))]
    record = {'id': uid('x'), 'date': posted, 'loan_id': loan['id'], 'name': loan['name'],
              'principal': principal, 'fee': fee, 'monthly': estimate(bill), 'added_bill': added_bill,
              'payments': payments, 'notes': string(payload.get('notes'), 'notes')}
    records = updated.setdefault('consolidations', [])
    records.append(record)
    check_transfers(records, {debt['id'] for debt in updated['debts']})
    record['periods'] = [{'start': old['start'], 'before': old['outflow'], 'after': new['outflow'],
                          'income': old['income']}
                         for old, new in zip(paycheck_outlook(state, today), paycheck_outlook(updated, today))]
    state.update(updated)
