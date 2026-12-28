"""Finds bill payments among bank transactions.

Nothing here changes the workspace. It suggests, and the person confirms, because two bills can have the same amount.
A confirmed payment keeps a `bank` reference, which says it was seen at the bank without saying where or what it was.
"""
import re
from collections import Counter
from datetime import date, timedelta
from hashlib import sha256

from .planning import decorate, period_index, schedule, waits_since

LOOK_BACK = 45      # days of bills to look at
EARLY, LATE = 14, 15    # days before its payment date and after its due date that a payment still belongs to a bill
AMOUNT_ONLY = 7     # days either side when nothing but the amount matches
PAIR_DAYS = 5       # days between money leaving the spending account and reaching a card
DRAFT_GRACE = 5     # days to wait before saying an autopay draft hasn't shown up
CHECK_DAYS = 90     # a check, or a payment that happens once, can take this long to clear
LIKELY_DAYS = 14    # days after someone logs a payment that an unfamiliar charge could still be it
SAME_TEXT = .6      # how much of a confirmed payment's description must come back to be the same payee

# Words that say how money moved rather than who was paid.
NOISE = set('''ACCOUNT ACH AND AUTO AUTOPAY BANK BILL BILLPAY CARD CHECK CHECKING COM CRD CREDIT DEBIT DES DIRECT ELEC EPAY FOR FROM
    GAS INC INDN INST LLC LOAN MASTERCARD MOBILE MONTHLY ONLINE PAY PAYMENT PAYMENTS PMT PMTS POS PPD PURCHASE RECURRING SERVICE
    SERVICES THANK THE TRANSFER VISA WEB WITHDRAWAL WWW YOU YOUR'''.split())
CHECK = re.compile(r'\bCHECK\b *(#|NO\.?|NUMBER)? *\d')
PAID_WORDS = re.compile(r'\b(PAYMENTS?|PYMT|PMTS?|AUTOPAY|THANK YOU|EPAY|BILL ?PAY)\b')

FEE = re.compile(r'\b(INTEREST CHARGED?|FINANCE CHARGE|FEES?)\b')

# How banks describe money sent to a lender or a card, rather than spent in a store.
BILL_LIKE = re.compile(r'\b(ACH|PPD|CCD|WEB ID|CREDIT ?CARD|LOAN|LENDING|BANK)\b')


def reference(account, transaction):
    return sha256(f'{account}\n{transaction}'.encode()).hexdigest()[:16]


def words(text):
    return {word for word in re.findall(r'[A-Z]{3,}', re.sub(r"[-&'’.]", '', text.upper())) if word not in NOISE}


def shared(wanted, found):
    """How many words appear in the bank's text, allowing for names it cuts short, such as SPECTRU."""
    return sum(any(word == other or (min(len(word), len(other)) >= 4 and (word.startswith(other) or other.startswith(word)))
                   for other in found) for word in wanted)


def days_apart(first, second):
    return (date.fromisoformat(first) - date.fromisoformat(second)).days


def bill_amounts(row):
    return {row.get(key) for key in ('planned', 'minimum', 'typical', 'remaining')} - {None, 0}


def near(amount, other):
    """Within 1%, or within $1 for amounts of $20 or more, as when someone logs $500 for a draft of $499.38."""
    return abs(amount - other) <= max(other // 100, min(100, other // 20))


def is_part(event, amount):
    """Whether a charge is only a part of that amount, or a late fee, so it can't be the payment itself."""
    return event['amount'] * 2 <= amount or is_fee(event, amount)


def is_fee(event, amount):
    """A payee can have FEES in its name, as an HOA might, so a charge close to the amount is still the payment."""
    return event['amount'] * 10 < amount * 9 and bool(FEE.search(event['text'].upper()))


def payments_seen(state, transactions, links):
    """Money that left the spending account or arrived at a debt, with both ends of one payment joined together."""
    debts = {debt['id']: debt for debt in state['debts']}
    bills = {bill['id']: bill for bill in state['bills']}
    out, arrived = [], []
    for row in transactions:
        link = links.get(row['account'])
        if not link:
            continue
        kind, _, identifier = link['target'].partition(':')
        amount = -row['amount'] if link['flip'] else row['amount']
        event = {'refs': {reference(row['account'], row['id'])}, 'date': row['date'], 'amount': abs(amount),
                 'text': row['text'], 'words': words(row['text']), 'debt': None, 'spent': kind == 'spending'}
        if kind == 'spending' and amount < 0:
            out.append(event)
        elif kind == 'debt' and amount > 0 and identifier in debts:
            # A refund also lowers what's owed, so look for payment wording or the bill's own amount.
            bill = bills.get(debts[identifier]['bill_id'], {})
            if PAID_WORDS.search(row['text'].upper()) or event['amount'] in bill_amounts(bill):
                arrived.append({**event, 'debt': identifier})
    for event in arrived:
        debt = debts[event['debt']]
        name = words(debt['name']) | words(bills.get(debt['bill_id'], {}).get('name', ''))
        near = [other for other in out if other['amount'] == event['amount']
                and abs(days_apart(other['date'], event['date'])) <= PAIR_DAYS
                and (shared(name, other['words']) or not arrived_from_elsewhere(state, bills.get(debt['bill_id']), event))]
        if near:
            other = min(near, key=lambda row: (not shared(name, row['words']), abs(days_apart(row['date'], event['date']))))
            out.remove(other)
            event.update(refs=event['refs'] | other['refs'], date=other['date'], text=other['text'], words=other['words'], spent=True)
    return sorted(out + arrived, key=lambda event: event['date'])


def arrived_from_elsewhere(state, bill, event):
    """Whether another account made this payment to a debt, so an equal charge on the spending account is a coincidence."""
    return bool(bill) and (bill['scope'] == 'other' or any(
        payment.get('elsewhere_on') and payment['amount'] == event['amount']
        and abs(days_apart(event['date'], payment['date'])) <= LIKELY_DAYS
        for item in state['items'] if item['bill_id'] == bill['id'] for payment in item['payments']))


class Matcher:
    def __init__(self, state, events):
        self.debt_bills = {debt['id']: debt['bill_id'] for debt in state['debts']}
        self.names = {bill['id']: words(bill['name']) for bill in state['bills']}
        for debt in state['debts']:
            if debt['bill_id'] in self.names:
                self.names[debt['bill_id']] |= words(debt['name'])
        self.active = [bill['id'] for bill in state['bills'] if bill['active']]
        self.amounts = {bill['id']: bill_amounts(bill) for bill in state['bills']}
        self.learned = {}
        self.events = events

    def learn(self, bill, event):
        """What the bank calls a payee, from a payment the person confirmed."""
        if bill and event['words']:
            self.learned.setdefault(bill, []).append(event['words'])

    def strength(self, event, bill, name):
        """3 when the money reached the bill's own account, 2 for a payee confirmed before, up to 1 for a name, 0 for
        nothing in common, and -1 when it was for another bill."""
        if event['debt']:
            return 3 if bill and self.debt_bills.get(event['debt']) == bill else -1
        if any(len(known & event['words']) >= SAME_TEXT * len(known) for known in self.learned.get(bill, [])):
            return 2
        wanted = self.names.get(bill) or words(name)
        return shared(wanted, event['words']) / len(wanted) if wanted else 0

    def named(self, event):
        """Whether the bank's text points at some bill, so an equal amount shouldn't give it to a different one."""
        return bool(event['debt']) or any(self.strength(event, bill, '') > 0 for bill in self.active)

    def rivals(self, event, bill):
        """Other bills whose names fit the bank's text at least as well. A learned name counts the same as a full match."""
        own = min(1, self.strength(event, bill, '')) if bill else 0
        return [other for other in self.active if other != bill and min(1, self.strength(event, other, '')) >= max(own, .01)]

    def fits_another(self, event, bill):
        """Whether a different bill has both the payee and the amount, as with two loans from one lender."""
        return any(near(event['amount'], amount) for other in self.rivals(event, bill) for amount in self.amounts[other])

    def closer_to_another(self, event, payment):
        """Whether the amount is nearer to what a different bill with that payee usually costs."""
        gap = abs(event['amount'] - payment['amount'])
        return any(abs(event['amount'] - amount) < gap for other in self.rivals(event, payment['bill']) for amount in self.amounts[other])


def recorded_payments(state):
    for item in state['items']:
        for payment in item['payments']:
            yield {'key': payment['id'], 'item': item['id'], 'scope': item['scope'], 'bill': item['bill_id'], 'name': item['name'], 'expense': bool(item.get('expense')), **payment}
    for entry in state.get('consolidations', []):
        for index, payment in enumerate(entry['payments']):
            yield {'key': f"{entry['id']}-{index}", 'bill': None, 'name': payment['name'], 'date': entry['date'],
                   'amount': payment['paid'], 'loan': True, 'expense': False}


def from_elsewhere(payment):
    """Whether another account paid, so no charge on the spending account can be this payment."""
    return bool(payment.get('elsewhere_on')) or payment.get('scope') == 'other'


def is_check(event):
    return bool(CHECK.search(event['text'].upper()))


def settle_recorded(state, matcher):
    """Set aside transactions for payments already in FinCom. Returns what's left, the payments that left the spending
    account, the bill that each transaction paid ('' for a one-time item, or None for a loan or an unlinked debt), and the
    payments the bank hasn't shown."""
    free, cleared, planned = list(matcher.events), set(), {}
    waiting = []

    def take(payment, event):
        free.remove(event)
        if not payment['expense']:
            planned.update(dict.fromkeys(event['refs'], None if payment.get('loan') else payment['bill'] or ''))
        if event['spent']:
            cleared.add(payment['key'])

    for payment in recorded_payments(state):
        event = next((event for event in free if payment.get('bank') in event['refs']), None)
        if event and event['spent'] and not event['debt'] and from_elsewhere(payment):
            continue
        if event:
            matcher.learn(payment['bill'], event)
            take(payment, event)
        elif not payment.get('bank'):
            waiting.append(payment)

    def fits(payment, event, same_amount, same_payee):
        after = days_apart(event['date'], payment['date'])
        apart = abs(after)
        if from_elsewhere(payment) and event['spent'] and not event['debt']:
            return False
        if same_amount and event['amount'] != payment['amount']:
            return False
        if payment.get('loan'):
            return same_amount and bool(event['debt']) and apart <= 12
        strength = matcher.strength(event, payment['bill'], payment['name'])
        slow = same_amount and 0 <= after <= CHECK_DAYS
        if same_payee:
            if not same_amount and (is_part(event, payment['amount']) or matcher.closer_to_another(event, payment)):
                return False
            return strength > 0 and (apart <= (12 if same_amount else 7) or slow and not payment['bill'])
        # A check never names its payee. Any other charge for the same amount could be a coincidence, so likely_matches() asks.
        return strength == 0 and (payment['expense'] and apart <= 7 or is_check(event) and (apart <= 7 or slow)) and not matcher.named(event)

    # The surest pairs go first, so a looser one can't take their transaction.
    for same_amount, same_payee in ((True, True), (True, False), (False, True)):
        for payment in list(waiting):
            fitting = [event for event in free if fits(payment, event, same_amount, same_payee)]
            if fitting:
                take(payment, min(fitting, key=lambda event: abs(days_apart(event['date'], payment['date']))))
                waiting.remove(payment)
    cleared |= {payment['key'] for payment in recorded_payments(state) if payment.get('cleared')}
    return free, cleared, planned, waiting


def likely_matches(matcher, waiting, free, rows, dismissed):
    """Charges that could be a logged payment under a name FinCom doesn't know, by payment, for the person to confirm."""
    found = {}

    def bill_like(event):
        text = event['text'].upper()
        return bool(BILL_LIKE.search(text) or PAID_WORDS.search(text))

    def belongs_to_a_bill(payment, event):
        """An unpaid bill comes first when the bank names it for a similar amount, or when only its amount is exact."""
        for row in rows:
            result = row['id'] != payment['item'] and row['scope'] == 'paycheck' and score(matcher, event, row)
            if not result:
                continue
            amounts = bill_amounts(row)
            if result[1] > 0 and any(abs(event['amount'] - amount) <= amount * .3 for amount in amounts):
                return True
            if event['amount'] in amounts and event['amount'] != payment['amount']:
                return True
        return False

    def fits(payment, event, same_amount, billed):
        amounts_fit = event['amount'] == payment['amount'] if same_amount else near(event['amount'], payment['amount'])
        if not amounts_fit or billed and not bill_like(event) or not event['spent'] or event['debt']:
            return False
        if not (-7 if billed else -3) <= days_apart(event['date'], payment['date']) <= LIKELY_DAYS:
            return False
        return (not any((ref, payment['item']) in dismissed for ref in event['refs'])
                and not matcher.fits_another(event, payment['bill']) and not belongs_to_a_bill(payment, event))

    # A store purchase has to match to the cent, and gives way to anything that looks like a bill payment.
    for same_amount, billed in ((True, True), (True, False), (False, True)):
        left = [payment for payment in waiting if payment['key'] not in found]
        options = {payment['key']: [number for number, event in enumerate(free)
                                    if event not in found.values() and fits(payment, event, same_amount, billed)] for payment in left}
        wanted = Counter(number for numbers in options.values() for number in numbers)
        # Only when it points one way.
        found.update({key: free[numbers[0]] for key, numbers in options.items() if len(numbers) == 1 and wanted[numbers[0]] == 1})
        # Equal parts of one bill and as many identical charges go together in date order, because any pairing adds up the same.
        for item in {payment['item'] for payment in left}:
            parts = sorted((payment for payment in left if payment['item'] == item and payment['key'] not in found), key=lambda payment: payment['date'])
            numbers = sorted({number for part in parts for number in options[part['key']]}, key=lambda number: free[number]['date'])
            alike = len({part['amount'] for part in parts}) == len({(free[number]['amount'], free[number]['text']) for number in numbers}) == 1
            if alike and len(parts) == len(numbers) > 1 and all(wanted[number] <= len(parts) for number in numbers):
                found.update({part['key']: free[number] for part, number in zip(parts, numbers)})
    return found


def outside(row, when):
    """Days a payment falls before the bill's payment date (negative) or after its due date."""
    first, last = sorted((row['planned_on'], row['due_on'] or row['planned_on']))
    return min(0, days_apart(when, first)) or max(0, days_apart(when, last))


def score(matcher, event, row):
    away = outside(row, event['date'])
    strength = matcher.strength(event, row['bill_id'], row['name'])
    exact = event['amount'] in bill_amounts(row)
    # A one-time item has no later occurrence that the payment could be for.
    slow = exact and not row['bill_id'] and 0 <= away <= CHECK_DAYS
    if not -EARLY <= away <= LATE and not (slow and (strength > 0 or is_check(event))):
        return None
    target = max(row['planned'] or 0, row['minimum'] or 0)
    if strength < 0 or not exact and is_fee(event, target):
        return None
    if strength == 0 and (not exact or abs(away) > AMOUNT_ONLY and not (slow and is_check(event)) or matcher.named(event)):
        return None
    if not any(near(event['amount'], amount) for amount in bill_amounts(row)) and matcher.fits_another(event, row['bill_id']):
        return None
    if 0 < strength <= 1 and target and not exact and not .3 * (row['minimum'] or target) <= event['amount'] <= 3 * target:
        return None
    close = bool(target) and abs(event['amount'] - target) <= target / 10
    return strength * 50 + (30 if exact else 15 if close else 0) - abs(away), strength


def review(state, transactions, links, today, synced, dismissed=(), everyday=lambda text: False):
    """Compare the plan with the bank.

    found     bill occurrences the bank shows a payment for, waiting to be confirmed
    missing   autopay bills counted as paid that the bank hasn't shown
    cleared   recorded payments that have left the spending account
    deposits  money that arrived in the spending account
    likely    recorded payments the bank may show under another name, waiting to be confirmed: payment id to transaction
              and the bill
    since     the first day of spending account history, or None without any
    synced    the last day the transactions cover
    planned   transactions that belong to a bill or a debt, so they aren't everyday spending: reference to bill id

    `everyday` says whether a description belongs to a payee the person sorted into an expense.
    """
    first = {}
    deposits = []
    for row in transactions:
        link = links.get(row['account'])
        if not link:
            continue
        first[link['target']] = min(first.get(link['target'], row['date']), row['date'])
        amount = -row['amount'] if link['flip'] else row['amount']
        if link['target'] == 'spending' and amount > 0:
            deposits.append({'date': row['date'], 'amount': amount})
    matcher = Matcher(state, payments_seen(state, transactions, links))
    free, cleared, planned, waiting = settle_recorded(state, matcher)
    free = [event for event in free if not (event['spent'] and not event['debt'] and everyday(event['text']))]
    for event in free:
        if event['debt']:
            planned.update(dict.fromkeys(event['refs'], matcher.debt_bills.get(event['debt'])))
    rows = [decorate(row, today) for row in schedule(state, today - timedelta(days=CHECK_DAYS), today + timedelta(days=EARLY + 1))]
    oldest = (today - timedelta(days=LOOK_BACK)).isoformat()
    debts = {debt['bill_id']: f"debt:{debt['id']}" for debt in state['debts'] if debt['bill_id']}
    # A bill paid from another account can still be seen arriving at its linked debt.
    watched = lambda row: row['scope'] == 'paycheck' or row['scope'] == 'other' and row['bill_id'] in debts
    rows = [row for row in rows if (row['scheduled_on'] >= oldest or not row['bill_id']) and watched(row) and not row.get('expense') and not row.get('plan_removed')
            and not row['duplicate'] and not row['skipped'] and (row['assumed'] or not row['settled'])]
    # Ask only about payments that Cash until payday lists. One marked cleared still keeps its charge, so no other bill takes it.
    asking = [payment for payment in waiting if not payment['expense'] and not payment.get('loan') and payment['scope'] == 'paycheck' and not from_elsewhere(payment)
              and 'spending' in first and payment['date'] >= waits_since(first['spending'], today)]
    likely = likely_matches(matcher, asking, free, rows, dismissed)
    free = [event for event in free if event not in likely.values()]
    likely = {key: event for key, event in likely.items() if key not in cleared}
    pairs = []
    for number, event in enumerate(free):
        for row in rows:
            if any((ref, row['id']) in dismissed for ref in event['refs']) or row['scope'] == 'other' and not event['debt']:
                continue
            result = score(matcher, event, row)
            if result:
                pairs.append((result[0], result[1], number, row))
    # An amount on its own only counts when it points one way.
    by_amount = [(number, row['id']) for _, strength, number, row in pairs if strength == 0]
    events_seen, rows_seen = Counter(number for number, _ in by_amount), Counter(row for _, row in by_amount)
    pairs = [pair for pair in pairs if pair[1] or events_seen[pair[2]] == rows_seen[pair[3]['id']] == 1]
    found, used = {}, set()
    for _, _, number, row in sorted(pairs, key=lambda pair: (-pair[0], pair[3]['id'], pair[2])):
        if number in used or row['id'] in found:
            continue
        used.add(number)
        event = free[number]
        planned.update(dict.fromkeys(event['refs'], row['bill_id'] or ''))
        found[row['id']] = {'ref': min(event['refs']), 'date': min(event['date'], today.isoformat()), 'amount': event['amount'],
                            'text': event['text'], 'spent': event['spent'],
                            'period': period_index(state['settings'], date.fromisoformat(row['scheduled_on']))}
    missing = {}
    for row in rows:
        due = row['due_on'] or row['planned_on']
        sources = ('spending', debts.get(row['bill_id'])) if row['scope'] == 'paycheck' else (debts[row['bill_id']],)
        starts = [first[target] for target in sources if target in first]
        if (row['assumed'] and row['id'] not in found and starts and days_apart(due, min(starts)) >= 3
                and days_apart(synced.isoformat(), due) >= DRAFT_GRACE):
            missing[row['id']] = {'period': period_index(state['settings'], date.fromisoformat(row['scheduled_on']))}
    items = {payment['key']: {'item': payment['item'], 'bill': payment['bill']} for payment in waiting if payment['key'] in likely}
    return {'found': found, 'missing': missing, 'cleared': cleared, 'deposits': deposits, 'since': first.get('spending'), 'synced': synced,
            'planned': planned,
            'likely': {key: {**items[key], 'ref': min(event['refs']), 'date': event['date'], 'amount': event['amount'], 'text': event['text']}
                       for key, event in likely.items()}}
