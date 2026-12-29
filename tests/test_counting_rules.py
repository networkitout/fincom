"""What counts, and when: each case here once gave a wrong total."""
from datetime import date, timedelta
from unittest import TestCase

from fincom.backup import check_workspace
from fincom.banksync import SOURCE, record
from fincom.data import empty, mutate
from fincom.lookahead import look_ahead
from fincom.planning import cash_outlook, dashboard, future_income_plan, payoff_plan, projected_load
from test_spending import Shop

PAYDAY = date(2026, 12, 25)


def day(value):
    return date.fromisoformat(value)


def bill(identifier, due, amount, **extra):
    return {'id': identifier, 'name': identifier.title(), 'due_day': due, 'planned_day': due, 'typical': amount, 'minimum': amount,
            'scope': 'paycheck', 'movable': False, 'category': 'Credit card', 'autopay': 'no', 'active': True,
            'starts_on': '2026-11-01', 'notes': '', **extra}


def point(when, amount, **extra):
    return {'date': when, 'amount': amount, 'source': '', 'notes': '', **extra}


def debt(identifier, *history, bill_id=None, apr=2499, minimum=None, promos=(), kind='revolving'):
    return {'id': identifier, 'name': identifier.title(), 'kind': kind, 'scope': 'paycheck', 'bill_id': bill_id, 'apr': apr,
            'apr_verified': True, 'regular': None, 'minimum': minimum, 'cadence': 'Monthly', 'active': True, 'notes': '',
            'promos': list(promos), 'history': list(history)}


def promo(identifier, expires, apr, remaining):
    return {'id': identifier, 'label': identifier, 'apr': apr, 'expires': expires, 'remaining': remaining,
            'status': 'confirmed', 'deferred': 'no', 'original': None, 'notes': ''}


def workspace(*bills, debts=(), **settings):
    value = empty(day('2026-12-06'))
    value['settings'].update(**{'anchor': '2026-12-11', 'cadence': 14, 'income': 180000, **settings})
    value['bills'], value['debts'] = list(bills), list(debts)
    return value


def outflows(state, today, *numbers):
    return [dashboard(state, today, number)['selected']['outflow'] for number in numbers]


def status(state, today, number, identifier):
    return next(row['status'] for row in dashboard(state, today, number)['selected']['items'] if row['id'] == identifier)


class PaycheckTest(TestCase):
    """Paydays are December 11 and 25, with $2,000 expected and $1,000 in the bank."""

    def setUp(self):
        self.bank = Shop()
        self.settings = self.bank.state['settings']
        for when in ('2026-10-30', '2026-11-13', '2026-11-27', '2026-12-11'):
            self.deposit(when, 200000)

    def deposit(self, when, amount, text='ACME PAYROLL', number=0):
        self.bank.rows.append(self.bank.row('check', when, amount, text, f'{when}-{amount}-{text}-{number}'))

    def rows(self, today, cash, synced=None):
        self.settings.update(cash=cash, cash_as_of=today.isoformat())
        seen = self.bank.analyze(today=today, synced=synced)
        found = cash_outlook(self.bank.state, today, seen)
        return [row['left_on_budget'] for row in look_ahead(self.bank.state, today, found, seen)['rows']]

    def test_money_moved_in_near_payday_is_not_the_paycheck(self):
        for text in ('ONLINE TRANSFER FROM SAV', 'IRS TREAS TAX REF', 'MOBILE DEPOSIT'):
            for amount in (99999, 100000, 170000):
                with self.subTest(text=text, amount=amount):
                    self.setUp()
                    self.assertEqual(self.rows(day('2026-12-23'), 100000), [100000, 300000, 500000, 700000])
                    self.deposit('2026-12-23', amount, text)
                    moved = [100000 + amount + 200000 * n for n in range(4)]
                    self.assertEqual(self.rows(day('2026-12-23'), 100000 + amount), moved)
                    self.assertEqual(self.rows(PAYDAY, 100000 + amount), [300000 + amount + 200000 * n for n in range(4)])
                    self.deposit('2026-12-25', 200000)
                    self.assertEqual(self.rows(PAYDAY, 300000 + amount), [300000 + amount + 200000 * n for n in range(4)])
                    seen = self.bank.analyze(today=PAYDAY)
                    self.assertEqual([row['amount'] for row in seen['extras']], [amount])
                    self.assertEqual(seen['notices'], [])

    def test_a_paycheck_split_into_three_counts_once(self):
        for when, today in (('2026-12-23', day('2026-12-23')), ('2026-12-25', PAYDAY)):
            self.setUp()
            for number, amount in enumerate((66667, 66667, 66666)):
                self.deposit(when, amount, number=number)
            first = 300000
            later = [first, *(first + 200000 * n for n in range(3))] if today < PAYDAY else [first + 200000 * n for n in range(4)]
            self.assertEqual(self.rows(today, 300000), later, when)

    def test_a_short_paycheck_from_the_same_employer_still_counts(self):
        self.deposit('2026-12-25', 120000)
        self.assertEqual(self.rows(PAYDAY, 220000)[0], 220000)
        self.assertEqual([row['amount'] for row in self.bank.analyze(today=PAYDAY)['notices']], [120000])

    def test_a_new_employer_counts_when_the_amount_is_right(self):
        self.deposit('2026-12-25', 200000, 'GLOBEX SALARY')
        self.assertEqual(self.rows(PAYDAY, 300000)[0], 300000)

    def test_pay_sent_as_a_transfer_is_recognized_by_its_history(self):
        for row in self.bank.rows:
            row['text'] = 'WIRE TRANSFER ACME'
        self.deposit('2026-12-25', 200000, 'WIRE TRANSFER ACME')
        self.assertEqual(self.rows(PAYDAY, 300000)[0], 300000)

    def test_a_paycheck_counts_when_the_history_has_only_begun(self):
        self.bank.rows.clear()
        self.deposit('2026-12-25', 200000)
        self.assertEqual(self.rows(PAYDAY, 300000)[0], 300000)

    def test_a_deposit_the_person_counted_is_not_the_paycheck(self):
        self.deposit('2026-12-25', 200000, 'GLOBEX SALARY')
        ref = next(row['ref'] for row in self.bank.analyze(today=PAYDAY)['extras'] or [{'ref': None}])
        self.assertIsNone(ref)
        self.deposit('2026-12-24', 190000, 'INSURANCE CLAIM')
        extra, = self.bank.analyze(today=PAYDAY)['extras']
        mutate(self.bank.state, 'deposit', {'operation': 'count', 'date': extra['date'], 'bank': extra['ref'], 'amount': extra['amount']}, PAYDAY)
        self.assertEqual(self.bank.analyze(today=PAYDAY)['extras'], [])

    def test_a_paycheck_may_come_three_days_late(self):
        monday = day('2026-12-28')
        self.assertEqual(self.bank.analyze(today=monday)['notices'], [], 'It can still arrive today.')
        self.deposit('2026-12-28', 200000)
        seen = self.bank.analyze(today=monday)
        self.assertEqual((seen['notices'], seen['extras']), ([], []))

    def test_a_missing_paycheck_is_reported_on_the_fourth_day(self):
        self.assertEqual([row['date'] for row in self.bank.analyze(today=day('2026-12-29'))['notices']], ['2026-12-25'])

    def test_one_deposit_never_belongs_to_two_paydays(self):
        self.settings['cadence'] = 7
        self.settings['overrides']['2026-12-25'] = {'date': '2026-12-24'}
        # Halfway between the paydays on December 18 and 24.
        self.deposit('2026-12-21', 200000)
        paid = self.bank.analyze(today=day('2026-12-24'))['paychecks']
        self.assertEqual((1 in paid, 2 in paid), (False, True))

    def test_a_balance_typed_after_payday_includes_the_paycheck(self):
        synced = day('2026-12-20')
        for today in (PAYDAY, day('2026-12-27'), day('2026-12-28')):
            self.assertEqual(self.rows(today, 300000, synced)[0], 300000, today)
        # A balance from before payday can't include it.
        self.settings.update(cash=100000, cash_as_of='2026-12-24')
        self.assertEqual(cash_outlook(self.bank.state, PAYDAY, self.bank.analyze(today=PAYDAY, synced=synced))['deposit'], 200000)


class ZeroBalanceAutopayTest(TestCase):
    """A $500 autopay draft on December 15."""

    def state(self, *history):
        return workspace(bill('card', 15, 50000, autopay='yes'), debts=[debt('visa', *history, bill_id='card')])

    def test_a_draft_that_paid_off_the_card_stays_in_its_period(self):
        today = day('2026-12-17')
        for history in ([], [point('2026-12-10', 50000)]):
            value = self.state(*history, point('2026-12-17', 0))
            self.assertEqual(outflows(value, today, -2, 0), [50000, 50000])
            self.assertEqual(status(value, today, 0, 'card@2026-12'), 'Autopay assumed')
            # The next payment is still covered by the zero balance.
            self.assertEqual(outflows(value, today, 2), [0])

    def test_the_draft_keeps_counting_until_the_bank_shows_it(self):
        value = self.state(point('2026-12-10', 50000), point('2026-12-17', 0))
        value['settings'].update(cash=200000, cash_as_of='2026-12-17')
        bank = {'since': '2026-10-01', 'synced': day('2026-12-17'), 'found': {}, 'cleared': set(), 'likely': {}, 'paychecks': {0: 180000}}
        self.assertEqual(cash_outlook(value, day('2026-12-17'), bank)['left'], 150000)

    def test_a_card_that_stays_at_zero_has_no_drafts(self):
        today = day('2027-01-20')
        by_hand = self.state(point('2026-11-01', 20000), point('2026-11-05', 0), point('2027-01-20', 0))
        self.assertEqual(outflows(by_hand, today, 0, 2), [0, 0])

        # Used and paid off again after a payment date when nothing was owed.
        used = self.state(point('2026-12-01', 0), point('2026-12-20', 30000), point('2027-01-10', 0))
        self.assertEqual(outflows(used, day('2027-01-10'), 0), [0])

        # A synced balance that hasn't changed keeps one entry, whose date moves forward.
        history = [point('2026-11-01', 20000)]
        for when in ('2026-11-05', '2026-11-20', '2026-12-20', '2027-01-20'):
            history, _ = record(history, when, 0)
        self.assertEqual(history[-1], point('2027-01-20', 0, source=SOURCE, since='2026-11-05'))
        synced = self.state(*history)
        self.assertEqual(outflows(synced, today, 0, 2), [0, 0])
        check_workspace(synced)

    def test_a_synced_balance_that_drops_to_zero_keeps_the_draft(self):
        history = []
        for when, amount in (('2026-12-12', 50000), ('2026-12-16', 50000), ('2026-12-17', 0), ('2026-12-24', 0)):
            history, _ = record(history, when, amount)
        self.assertEqual(outflows(self.state(*history), day('2026-12-24'), 0), [50000])

    def test_a_draft_that_failed_is_settled_by_a_zero_balance(self):
        value = self.state(point('2026-12-10', 50000))
        today = day('2026-12-17')
        mutate(value, 'item', {'id': 'card@2026-12', 'planned_on': '2026-12-15', 'due_on': '2026-12-15', 'planned': 50000,
                               'minimum': 50000, 'source_status': 'Needs verification'}, today)
        self.assertEqual(outflows(value, today, 0), [50000])
        value['debts'][0]['history'].append(point('2026-12-17', 0))
        self.assertEqual(outflows(value, today, 0), [0])

    def test_a_bill_without_autopay_is_still_skipped(self):
        value = self.state(point('2026-12-10', 50000), point('2026-12-17', 0))
        value['bills'][0]['autopay'] = 'no'
        self.assertEqual(outflows(value, day('2026-12-17'), 0), [0])


class ScheduleTest(TestCase):
    def edit(self, state, today, **changes):
        mutate(state, 'bill', {**state['bills'][0], **changes}, today)

    def test_an_earlier_due_day_starts_with_the_next_payment(self):
        today = day('2026-12-28')
        value = workspace(bill('loan', 26, 40000))
        before = outflows(value, today, -2, -1, 0, 1)
        self.edit(value, today, due_day=10, planned_day=10)
        self.assertEqual(outflows(value, today, -2, -1, 0, 1), before)
        self.assertEqual(outflows(value, today, 2, 3), [40000, 0], 'January 10, and not again on January 26.')

    def test_the_payment_that_keeps_its_date_still_takes_the_new_amount(self):
        today = day('2026-12-28')
        value = workspace(bill('loan', 26, 40000))
        self.edit(value, today, due_day=10, planned_day=10, typical=45000, minimum=45000)
        self.assertEqual(outflows(value, today, 1, 2), [45000, 45000])
        # Changing it back doesn't bill the month twice.
        self.edit(value, today, due_day=26, planned_day=26)
        self.assertEqual(outflows(value, today, 0, 1, 2, 3), [0, 45000, 0, 45000])

    def test_a_later_payment_this_month_stays_when_the_new_day_has_passed(self):
        today = day('2026-12-12')
        value = workspace(bill('loan', 31, 40000))
        self.edit(value, today, due_day=5, planned_day=5)
        self.assertEqual(outflows(value, today, 0, 1, 2), [0, 80000, 0], 'December 31 and January 5.')

    def test_a_bill_added_this_pay_period_keeps_its_first_payment(self):
        today = day('2026-12-28')
        value = workspace(bill('loan', 26, 40000, starts_on='2026-12-20'))
        self.edit(value, today, due_day=10, planned_day=10)
        self.assertEqual(outflows(value, today, 0, 1, 2), [0, 40000, 40000])

    def test_an_amount_change_does_not_bring_back_a_paused_occurrence(self):
        value = workspace()
        expense = dict(name='Food', category='Food', scope='paycheck', typical=30000, frequency='biweekly', every_two_weeks_from='2026-11-27')
        mutate(value, 'expense', {**expense, 'active': True}, day('2026-11-27'))
        expense['id'] = value['bills'][0]['id']
        mutate(value, 'expense', {**expense, 'active': False}, day('2026-12-10'))
        mutate(value, 'expense', {**expense, 'active': True}, day('2026-12-20'))
        self.assertEqual(outflows(value, day('2026-12-22'), 0, 1), [0, 30000])
        mutate(value, 'expense', {**expense, 'active': True, 'typical': 35000}, day('2026-12-22'))
        self.assertEqual(outflows(value, day('2026-12-22'), 0, 1), [0, 35000])

    def test_undoing_a_payment_after_the_edit_keeps_the_bill(self):
        for today in (day('2026-12-28'), day('2027-01-10')):
            value = workspace(bill('loan', 26, 40000))
            mutate(value, 'quick-item', {'id': 'loan@2026-12', 'operation': 'paid', 'amount': 40000, 'date': '2026-12-27'}, day('2026-12-27'))
            self.edit(value, today, due_day=10, planned_day=10)
            paid = next(item for item in value['items'] if item['payments'])
            mutate(value, 'undo-payment', {'id': paid['id'], 'payment_id': paid['payments'][0]['id']}, today)
            self.assertEqual(outflows(value, today, 0, 1), [0, 40000], today)

    def test_no_edit_changes_a_finished_pay_period(self):
        for today in (day('2026-12-12'), day('2026-12-28'), day('2027-01-09')):
            current = (today - day('2026-12-11')).days // 14
            for old in range(1, 32, 3):
                for new in range(1, 32, 3):
                    value = workspace(bill('loan', old, 40000))
                    finished = range(current - 3, current)
                    before = outflows(value, today, *finished)
                    count = lambda: sum(outflows(value, today, *range(current, current + 6))) // 40000
                    ahead = count()
                    self.edit(value, today, due_day=new, planned_day=new)
                    self.assertEqual(outflows(value, today, *finished), before, (today, old, new))
                    self.assertLessEqual(abs(count() - ahead), 1, (today, old, new))

    def test_moving_a_two_week_expense_leaves_finished_pay_periods_alone(self):
        today = day('2026-12-28')
        value = workspace()
        expense = dict(name='Food', category='Food', scope='paycheck', typical=30000, active=True, frequency='biweekly')
        mutate(value, 'expense', {**expense, 'every_two_weeks_from': '2026-11-27'}, day('2026-11-27'))
        before = outflows(value, today, -1, 0)
        mutate(value, 'expense', {**expense, 'id': value['bills'][0]['id'], 'every_two_weeks_from': '2026-12-04'}, today)
        self.assertEqual(outflows(value, today, -1, 0, 1, 2), [*before, 30000, 30000])

    def test_a_new_expense_starts_with_its_first_planned_date(self):
        expense = dict(name='Food', category='Food', scope='paycheck', typical=30000, active=True)
        today = day('2026-12-12')
        for frequency, field in (('biweekly', 'every_two_weeks_from'), ('quarterly', 'quarterly_from')):
            for first, expected in (('2026-12-11', 30000), ('2026-12-26', 0)):
                value = workspace()
                mutate(value, 'expense', {**expense, 'frequency': frequency, field: first}, today)
                self.assertEqual(outflows(value, today, -1, 0), [0, expected], (frequency, first))
        # Finished pay periods stay as they were.
        value = workspace()
        mutate(value, 'expense', {**expense, 'frequency': 'biweekly', 'every_two_weeks_from': '2026-11-13'}, today)
        self.assertEqual(outflows(value, today, -2, -1, 0, 1), [0, 0, 30000, 30000])

    def test_correcting_the_first_date_brings_back_this_pay_period(self):
        expense = dict(name='Food', category='Food', scope='paycheck', typical=30000, active=True, frequency='biweekly')
        value = workspace()
        mutate(value, 'expense', {**expense, 'every_two_weeks_from': '2026-12-25'}, day('2026-12-12'))
        mutate(value, 'expense', {**expense, 'id': value['bills'][0]['id'], 'every_two_weeks_from': '2026-12-11'}, day('2026-12-13'))
        self.assertEqual(outflows(value, day('2026-12-13'), -1, 0, 1), [0, 30000, 30000])

    def test_a_suggested_due_day_leaves_out_payments_a_zero_balance_skips(self):
        value = workspace(bill('card', 28, 60000, movable=True), bill('rent', 8, 100000), bill('car', 6, 50000),
                          debts=[debt('visa', point('2026-12-10', 0), bill_id='card')])
        today = day('2026-12-10')
        suggestion = next(row for row in projected_load(value, today)['suggestions'] if row['id'] == 'card')
        moved = workspace(bill('card', suggestion['to'], 60000), bill('rent', 8, 100000), bill('car', 6, 50000), debts=value['debts'])
        self.assertEqual(suggestion['projected'], projected_load(moved, today)['baseline'])
        self.assertGreaterEqual(min(suggestion['projected']), 0)


class UnpaidTest(TestCase):
    def test_an_unpaid_bill_without_a_minimum_is_mentioned_after_its_period(self):
        value = workspace(bill('water', 18, 30000, starts_on='2026-12-01'),
                          bill('school', 18, 50000, minimum=None, starts_on='2026-12-01'), cash=100000, cash_as_of='2026-12-26')
        cash = cash_outlook(value, day('2026-12-26'))
        self.assertEqual((cash['earlier'], cash['earlier_count']), (80000, 2))

    def test_a_met_minimum_or_an_unused_budget_is_not_an_unpaid_bill(self):
        recent = {'starts_on': '2026-12-01'}
        value = workspace(bill('card', 18, 50000, minimum=10000, **recent), bill('food', 18, 30000, minimum=None, expense=True, due_day=None, **recent),
                          bill('school', 18, 50000, minimum=None, **recent), bill('reserve', None, 55000, minimum=0, planned_day=18, **recent),
                          cash=100000, cash_as_of='2026-12-26')
        for identifier, amount in (('card', 10000), ('school', 20000)):
            mutate(value, 'payment', {'id': f'{identifier}@2026-12', 'date': '2026-12-18', 'amount': amount}, day('2026-12-18'))
        cash = cash_outlook(value, day('2026-12-26'))
        self.assertEqual((cash['earlier'], cash['earlier_count']), (30000, 1))

    def test_a_same_day_balance_already_includes_the_payment(self):
        today = day('2026-12-27')
        value = workspace(bill('card', 26, 30000), debts=[debt('visa', point('2026-12-20', 80000), bill_id='card')])
        mutate(value, 'payment', {'id': 'card@2026-12', 'date': '2026-12-26', 'amount': 30000}, today)
        value['bills'][0].update(typical=0, minimum=0)
        owed = lambda: [row['owed'] for row in dashboard(value, today)['unplanned']]
        self.assertEqual(owed(), [50000])
        value['debts'][0]['history'].append(point('2026-12-26', 50000))
        self.assertEqual(owed(), [50000])
        self.assertEqual(payoff_plan(value, today, 0)['accounts'][0]['balance'], 50000)


class ProjectionTest(TestCase):
    def test_a_payment_counts_until_its_due_date(self):
        for autopay in ('yes', 'no'):
            card = bill('card', 28, 40000, planned_day=16, autopay=autopay)
            value = workspace(card, debts=[debt('visa', point('2026-12-20', 1000000), bill_id='card')])
            mutate(value, 'income-goal', {'balance': 800000, 'date': '2027-02-10'}, day('2026-12-20'))
            for today in ('2026-12-24', '2026-12-25', '2026-12-26', '2026-12-27', '2026-12-28'):
                plan = future_income_plan(value, day(today))
                self.assertEqual(plan['goal']['regular_payments'], 80000, (autopay, today))
        value['bills'][0]['autopay'] = 'yes'
        plan = future_income_plan(value, day('2026-12-29'))
        self.assertEqual((plan['logged_since_snapshot'], plan['goal']['regular_payments']), (40000, 40000))

    def test_an_edited_draft_still_lowers_the_balance(self):
        today = day('2026-12-30')
        value = workspace(bill('card', 28, 40000, planned_day=18, autopay='yes'),
                          debts=[debt('visa', point('2026-12-20', 1000000), bill_id='card')])
        mutate(value, 'item', {'id': 'card@2026-12', 'planned_on': '2026-12-18', 'due_on': '2026-12-28', 'planned': 40000,
                               'minimum': 40000, 'source_status': 'Planned', 'notes': 'Confirmed'}, day('2026-12-15'))
        self.assertEqual(payoff_plan(value, today, 0)['accounts'][0]['balance'], 960000)
        self.assertEqual(future_income_plan(value, today)['logged_since_snapshot'], 40000)

    def test_avalanche_sends_each_extra_dollar_to_the_highest_rate(self):
        today = day('2026-12-15')
        value = workspace(debts=[
            debt('harbor', point('2026-12-15', 620000), apr=2899, minimum=12000, promos=[promo('zero', '2028-06-15', 0, 600000)]),
            debt('summit', point('2026-12-15', 500000), apr=2499, minimum=15000)])
        result = payoff_plan(value, today, 50000)
        plans = {plan['key']: plan for plan in result['strategies']}
        self.assertEqual([row['payment'] for row in plans['avalanche']['first_month']], [32483, 45034])
        self.assertEqual(plans['avalanche']['interest'], 54486)
        self.assertEqual(result['recommended'], 'avalanche')

    def test_promo_deadline_clears_both_promos_on_one_card(self):
        today = day('2026-12-15')
        value = workspace(debts=[
            debt('harbor', point('2026-12-15', 498900), promos=[promo('first', '2027-05-28', 0, 203800),
                                                                promo('second', '2028-01-28', 799, 295100)]),
            debt('summit', point('2026-12-15', 500000))])
        plan = next(plan for plan in payoff_plan(value, today, 99600)['strategies'] if plan['key'] == 'promo')
        self.assertEqual(plan['promo_misses'], [])
