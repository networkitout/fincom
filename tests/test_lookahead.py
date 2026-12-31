from datetime import date, timedelta
from unittest import TestCase

from fincom.data import mutate
from fincom.lookahead import budget_per_period, look_ahead
from fincom.planning import cash_outlook, dashboard
from test_bankmatch import TODAY
from test_spending import Shop

PERIODS = ('2026-10-02', '2026-10-16', '2026-10-30', '2026-11-13', '2026-11-27')


class LookAheadTest(TestCase):
    """The pay period runs December 11 through December 24, with paychecks of $2,000 and $1,000 in the bank on December 22."""

    def setUp(self):
        self.bank = Shop()
        self.state = self.bank.state

    def spend(self, *amounts, text='CORNER STORE'):
        for start, amount in zip(PERIODS, amounts):
            self.bank.spent((date.fromisoformat(start) + timedelta(days=5)).isoformat(), amount, text)

    def ahead(self, today=TODAY, shown=None, sorting=()):
        self.state['settings']['cash_as_of'] = today.isoformat()
        seen = self.bank.analyze(sorting, today=today)
        cash = cash_outlook(self.state, today, seen)
        result = look_ahead(self.state, today, cash, seen, shown)
        short = result['shortfall']
        if short:       # The sum on screen has to add up.
            self.assertEqual(short['available'] + short['income'] - short['bills'] - short['spending'], -short['amount'])
        self.assertEqual(result['rows'][0]['left_on_budget'], cash['left'])
        return result

    def once(self, amount, day, name='Roof repair'):
        mutate(self.state, 'item', dict(name=name, planned=amount, scope='paycheck', planned_on=day, due_on=None, minimum=None), TODAY)
        return self.state['items'][-1]['id']

    def test_each_payday_carries_on_from_the_last(self):
        self.bank.bill('Rent', 28, 150000)
        self.bank.expense(amount=40000)
        rows = self.ahead()['rows']
        self.assertEqual([row['payday'] for row in rows], ['2026-12-25', '2027-01-08', '2027-01-22', '2027-02-05'])
        # $400 of groceries in each pay period, and rent on December 28 and January 28.
        self.assertEqual([row['left_on_budget'] for row in rows], [60000, 70000, 230000, 240000])
        headroom = [period['headroom'] for period in dashboard(self.state, TODAY)['periods'][1:4]]
        self.assertEqual([later['left_on_budget'] - earlier['left_on_budget'] for earlier, later in zip(rows, rows[1:])], headroom)
        self.assertIsNone(self.ahead()['shortfall'])

    def test_usual_spending_is_the_middle_pay_period(self):
        self.spend(60000, 70000, 900000, 80000, 50000)
        found = self.ahead()
        self.assertEqual(found['usual'], {'amount': 70000, 'periods': 5})
        # Three days are left, and purchases take about three to post, so 6 of 14 days count.
        self.assertEqual(found['rows'][0]['left_as_usual'], 100000 - 30000)
        self.assertEqual(found['rows'][1]['left_as_usual'], 70000 + 200000 - 70000)

    def test_spending_so_far_counts_toward_the_usual_amount(self):
        self.spend(*[70000] * 5)
        self.bank.spent('2026-12-12', 65000, 'CORNER STORE')
        self.assertEqual(self.ahead()['rows'][0]['left_as_usual'], 100000 - 5000)

    def test_a_one_off_does_not_replace_the_rest_of_the_period(self):
        for start in PERIODS:
            for days in (1, 4, 7, 10):
                self.bank.spent((date.fromisoformat(start) + timedelta(days=days)).isoformat(), 20000, 'CORNER STORE')
        early = date(2026, 12, 14)       # The first day that no longer waits for the paycheck.
        self.bank.spent('2026-12-12', 20000, 'CORNER STORE')
        self.assertEqual(self.ahead(early)['rows'][0]['left_as_usual'], 100000 - 60000)
        self.bank.spent('2026-12-12', 80000, 'TIRE BARN')
        self.assertEqual(self.ahead(early)['rows'][0]['left_as_usual'], 100000 - 60000)

    def test_a_monthly_budget_is_not_counted_twice(self):
        self.bank.expense(amount=130000, frequency='monthly', every_two_weeks_from=None, planned_day=28)
        self.spend(*[60000] * 5)
        self.bank.spent('2026-12-12', 60000, 'CORNER STORE')
        rows = self.ahead()['rows']
        self.assertEqual([row['budgets'] for row in rows], [0, 130000, 130000, 260000])
        self.assertEqual([row['usual'] for row in rows], [0, 130000, 130000, 260000])

    def test_a_bill_named_after_a_store_does_not_hide_the_shopping(self):
        self.bank.bill('Corner Store+', 20, 1295)
        self.spend(*[60000] * 5)
        self.spend(*[1295] * 5, text='CORNER STORE MEMBER')
        self.assertEqual(self.ahead()['usual']['amount'], 60000)

    def test_a_paycheck_that_comes_early_counts_once(self):
        self.once(270000, '2027-01-02')
        self.state['settings']['cash'] = 50000
        for today, early in ((TODAY, False), (date(2026, 12, 23), True), (date(2026, 12, 24), True), (date(2026, 12, 25), True)):
            if early and self.state['settings']['cash'] == 50000:
                self.state['settings']['cash'] += 200000
                self.bank.rows.append(self.bank.row('check', '2026-12-23', 200000, 'PAYROLL'))
            short = self.ahead(today)['shortfall']
            self.assertEqual((short['payday'], short['amount']), ('2027-01-08', 20000), today)

    def test_a_paycheck_the_bank_could_not_show_yet_still_counts(self):
        self.state['settings']['cash_as_of'] = '2026-12-24'
        today = date(2026, 12, 28)
        left = lambda synced: cash_outlook(self.state, today, self.bank.analyze(today=today, synced=synced))['left']
        self.assertEqual(left(date(2026, 12, 24)), 300000)
        self.assertEqual(left(today), 100000, 'After a sync, a missing paycheck is missing.')

    def test_a_later_more_certain_shortfall_is_not_hidden(self):
        self.spend(*[250000] * 5)
        first = self.ahead()['shortfall']
        self.assertEqual((first['payday'], first['level'], first['sooner']), ('2026-12-25', 'usual', None))
        shown = {first['payday']: {'level': 'usual', 'amount': first['amount']}}
        self.once(800000, '2027-01-12')
        short = self.ahead(shown=shown)['shortfall']
        self.assertEqual((short['payday'], short['level'], short['amount'], short['announce']), ('2027-01-22', 'bills', 300000, True))
        self.assertEqual((short['sooner']['payday'], short['sooner']['amount'], short['sooner']['announce']), ('2026-12-25', first['amount'], False))

    def test_an_improvement_is_not_news(self):
        self.spend(*[250000] * 5)
        self.once(110000, '2026-12-23')
        self.assertEqual((self.ahead()['shortfall']['level'], self.ahead()['shortfall']['amount']), ('bills', 10000))
        self.state['settings']['cash'] += 15000
        short = self.ahead(shown={'2026-12-25': {'level': 'bills', 'amount': 10000}})['shortfall']
        self.assertEqual((short['level'], short['announce']), ('usual', False))

    def test_usual_spending_needs_four_weeks(self):
        self.bank.rows[0]['date'] = '2026-11-14'
        self.bank.spent('2026-11-28', 70000, 'CORNER STORE')
        found = self.ahead()
        self.assertEqual((found['usual'], found['rows'][0]['left_as_usual']), (None, None))
        self.bank.rows[0]['date'] = '2026-11-13'
        self.assertEqual(self.ahead()['usual'], {'amount': 35000, 'periods': 2})

    def test_usual_spending_starts_fresh_when_the_date_arrives(self):
        self.spend(60000, 70000, 900000, 80000, 50000)
        def usual(day):
            self.state['settings']['fresh_start'] = day
            return self.ahead()['usual']
        self.assertEqual(usual('2026-11-13'), {'amount': 65000, 'periods': 2})
        self.assertIsNone(usual('2026-11-14'), 'A pay period that began before the date is a mix, so only one is left.')
        self.assertIsNone(usual(TODAY.isoformat()))
        self.assertEqual(usual('2026-09-01'), {'amount': 70000, 'periods': 5})

    def test_pay_periods_after_a_fresh_start_count_their_budgets(self):
        self.bank.expense(amount=40000)
        self.spend(*[70000] * 5)
        def usual(day):
            self.state['settings']['fresh_start'] = day
            return [row['usual'] for row in self.ahead()['rows']]
        # $300 of usual spending is left in this pay period, so its $400 budget counts. Then each one adds $700, or its budget.
        same = [40000, 100000, 170000, 240000]
        for day, expected in ((None, same), ('2027-06-01', same), ('2027-01-08', [40000, 100000, 140000, 180000]),
                              ('2027-01-09', [40000, 100000, 170000, 210000])):
            self.assertEqual(usual(day), expected, day)

    def test_usual_spending_leaves_out_bills_transfers_and_card_payments(self):
        self.bank.bill('City Power', 20, 8000)
        self.bank.card('Corner Store Card', self.bank.bill('Corner Store Card', 20, 9000))
        self.spend(*[20000] * 5)
        for text in ('CITY POWER 8005550100', 'ONLINE TRANSFER TO SAV 1234', 'SAMPLEBANK CREDITCARD WEB', 'SAMPLE LENDING PPD', 'CORNER STORE CARD EPAY'):
            self.spend(*[5000] * 5, text=text)
        self.assertEqual(self.ahead()['usual']['amount'], 20000)

    def test_a_renamed_lenders_older_payments_are_not_usual_spending(self):
        loan = self.bank.bill('Old Lender', 18, 50000)
        self.bank.paid(loan, 50000, '2026-12-17')
        self.spend(*[20000] * 5)
        self.spend(*[49938] * 5, text='NEWBRAND 8005550100 PPD')
        self.bank.spent('2026-12-18', 49938, 'NEWBRAND 8005550100 PPD')
        self.assertEqual(self.ahead()['usual']['amount'], 20000)

    def test_usual_spending_never_looks_better_than_the_budgets(self):
        self.bank.expense(amount=40000)
        self.spend(*[10000] * 5)
        for row in self.ahead()['rows']:
            self.assertEqual(row['left_as_usual'], row['left_on_budget'])

    def test_a_shortfall_says_how_certain_it_is(self):
        self.assertIsNone(self.ahead()['shortfall'])
        self.spend(*[250000] * 5)
        short = self.ahead()['shortfall']
        self.assertEqual((short['level'], short['payday'], short['days']), ('usual', '2026-12-25', 3))
        self.bank.expense(amount=120000)
        self.assertEqual((self.ahead()['shortfall']['level'], self.ahead()['shortfall']['amount']), ('budgets', 20000))
        self.once(130000, '2026-12-23')
        short = self.ahead()['shortfall']
        self.assertEqual((short['level'], short['amount'], short['before_spending']), ('bills', 150000, -30000))

    def test_a_later_payday_can_be_the_first_one_short(self):
        self.once(560000, '2027-01-12')
        short = self.ahead()['shortfall']
        self.assertEqual((short['payday'], short['level'], short['income'], short['amount'], short['days']),
                         ('2027-01-22', 'bills', 400000, 60000, 31))

    def test_a_bill_paid_early_is_not_subtracted_twice(self):
        rent = self.bank.bill('Rent', 28, 90000)
        before = self.ahead()['rows'][1]['left_on_budget']
        self.bank.spent('2026-12-20', 90000, 'RENT')
        self.assertIn(rent, self.bank.found())
        self.state['settings']['cash'] -= 90000
        self.assertEqual(self.ahead()['rows'][1]['left_on_budget'], before)
        self.bank.paid(rent, 90000, '2026-12-20')
        self.assertEqual(self.ahead()['rows'][1]['left_on_budget'], before)

    def test_unanswered_questions_come_before_the_pop_up(self):
        loan = self.bank.bill('Old Lender', 18, 50000)
        self.bank.paid(loan, 50000, '2026-12-17')
        self.bank.spent('2026-12-18', 49938, 'NEWBRAND PPD')
        item = self.once(70000, '2026-12-23')
        short = self.ahead()['shortfall']
        self.assertEqual((short['amount'], short['questions'], short['likely'], short['announce']), (20000, 1, False, False))
        mutate(self.state, 'item', {'id': item, 'planned': 170000, 'planned_on': '2026-12-23', 'due_on': None, 'minimum': None, 'notes': '',
                                    'source_status': 'Planned'}, TODAY)
        short = self.ahead()['shortfall']
        self.assertEqual((short['questions'], short['likely'], short['announce']), (1, True, False))

    def test_the_pop_up_comes_back_only_for_something_worse(self):
        self.once(140000, '2026-12-23')
        short = self.ahead()['shortfall']
        self.assertEqual((short['amount'], short['announce']), (40000, True))
        announce = lambda payday='2026-12-25', level='bills', amount=40000: self.ahead(
            shown={payday: {'level': level, 'amount': amount}})['shortfall']['announce']
        self.assertFalse(announce())
        self.assertFalse(announce(amount=30001), 'Less than $100 more.')
        self.assertTrue(announce(amount=30000))
        self.assertTrue(announce(level='budgets'), 'More certain than before.')
        self.assertTrue(announce(payday='2027-01-08'), 'A different payday.')

    def test_a_shortfall_has_to_grow_by_a_quarter(self):
        self.once(600000, '2026-12-23')
        for amount, announced in ((400001, False), (400000, True), (450000, False)):
            shown = {'2026-12-25': {'level': 'bills', 'amount': amount}}
            self.assertEqual(self.ahead(shown=shown)['shortfall']['announce'], announced, amount)

    def test_no_look_ahead_without_a_current_balance_or_income(self):
        self.assertIsNone(look_ahead(self.state, TODAY, None, {}))
        self.state['settings']['cash_as_of'] = '2026-12-01'
        self.assertIsNone(look_ahead(self.state, TODAY, cash_outlook(self.state, TODAY), {}))
        self.state['settings']['income'] = None
        self.assertEqual(len(self.ahead()['rows']), 1)

    def test_it_works_without_a_bank(self):
        self.once(140000, '2026-12-23')
        self.state['settings']['cash_as_of'] = TODAY.isoformat()
        found = look_ahead(self.state, TODAY, cash_outlook(self.state, TODAY), {'found': {}, 'usual': None})
        self.assertEqual((found['usual'], found['shortfall']['amount'], found['shortfall']['level']), (None, 40000, 'bills'))

    def test_budgets_are_shared_out_over_pay_periods(self):
        self.bank.expense(amount=40000)
        self.bank.expense('Haircut', 6000, frequency='monthly', every_two_weeks_from=None, planned_day=5)
        self.assertEqual(budget_per_period(self.state), round(40000 + 6000 * 14 / (365 / 12)))
