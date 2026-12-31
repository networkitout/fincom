from datetime import date, timedelta
from json import dumps, loads
from unittest import TestCase

from fincom.bankmatch import review
from fincom.data import migrate, mutate
from fincom.backup import check_workspace
from fincom.planning import cash_outlook, dashboard, strategy_export
from fincom.categories import FEES, IGNORE, automatic, is_expense, valid_target
from fincom.spending import analyze, label, payee
from test_bankmatch import TODAY, Bank


class Shop(Bank):
    """The sample bank with recurring expenses. The pay period runs December 11 through December 24."""

    def expense(self, name='Groceries', amount=40000, first='2026-10-02', **extra):
        mutate(self.state, 'expense', dict(name=name, category=name, scope='paycheck', typical=amount, active=True,
                                           **{'frequency': 'biweekly', 'every_two_weeks_from': first, **extra}), TODAY)
        self.state['bills'][-1]['starts_on'] = '2026-10-01'
        return self.state['bills'][-1]['id']

    def analyze(self, sorting=(), today=TODAY, dismissed=(), synced=None, exceptions=None):
        sorting = dict(sorting)
        everyday = lambda text: is_expense(sorting.get(payee(text)))
        rows = sorted(self.rows, key=lambda row: row['date'])      # The database keeps them in this order.
        seen = review(self.state, rows, self.links, today, synced or today, dismissed, everyday)
        return {**seen, **analyze(self.state, rows, self.links, today, synced or today, seen, sorting, dismissed, exceptions)}

    def notices(self, **options):
        return [(row['kind'], row.get('payee')) for row in self.analyze(**options)['notices']]


class PayeeTest(TestCase):
    def test_store_and_reference_numbers_are_dropped(self):
        for text in ('KROGER #412 AUSTIN TX', 'Kroger 0088 DALLAS TX', 'DEBIT CARD PURCHASE 1201 KROGER 77'):
            self.assertEqual(payee(text), 'KROGER')
        self.assertEqual(payee('PAYPAL *STREAMBOX 4029357733'), 'PAYPAL STREAMBOX')
        self.assertEqual(payee('CHECK 1042'), 'CHECK')
        self.assertEqual(payee('0042'), 'NO DESCRIPTION')
        self.assertEqual(payee('STREAMBOX.COM 8005551212'), 'STREAMBOX')
        self.assertEqual((label('CORNER CVS'), label('GYM CLUB')), ('Corner CVS', 'Gym Club'))


class CategoryTest(TestCase):
    def setUp(self):
        self.bank = Shop()
        self.bill = self.bank.bill('Travel Card', 20, 9000)
        self.bank.card('Travel Card', self.bill)
        self.charge('2026-12-14', 16000, 'AIRBNB * HM12')

    def charge(self, day, amount, text):
        self.bank.rows.append(self.bank.row('Travel Card', day, -amount, text))

    def payees(self, *sorting, **options):
        return {row['id']: row for row in self.bank.analyze(*sorting, **options)['payees']}

    def test_card_purchases_are_listed_with_their_account(self):
        self.bank.spent('2026-12-13', 2500, 'CORNER CAFE')
        found = self.bank.analyze({'AIRBNB': 'category:Travel'})
        self.assertEqual([(row['id'], row['to'], row['suggestion']) for row in found['payees']],
                         [('AIRBNB', 'category:Travel', ''), ('CORNER CAFE', '', 'category:Dining')])
        self.assertEqual(found['payees'][0]['purchases'][0]['account'], self.bank.links['Travel Card']['target'])
        self.assertEqual([row['name'] for row in found['accounts']], ['Spending account', 'Travel Card'])

    def test_interest_and_balance_transfers_name_themselves(self):
        for text, to in (('INTEREST CHARGE:PURCHASES', FEES), ('LATE FEE - OCT PAYMENT PAST DUE', FEES), ('BALANCE TRANSFER - TRANSACTION FEE', FEES),
                         ('INTEREST CHARGE-BALANCE TRANSFERS', FEES), ('BALANCE TRANSFER TO 1234', IGNORE), ('SQ *COFFEE BAR', '')):
            self.assertEqual(automatic({'target': 'debt:x', 'amount': 500, 'text': text}), to, text)
        self.assertEqual(automatic({'target': 'spending', 'amount': 500, 'text': 'WIRE FEE'}), '')
        self.charge('2026-12-15', 500000, 'BALANCE TRANSFER TO 1234')
        self.assertEqual(self.payees()['BALANCE']['to'], IGNORE)
        self.assertEqual(self.payees({'BALANCE': 'category:Other'})['BALANCE']['to'], 'category:Other')

    def test_a_single_purchase_can_differ_from_its_payee(self):
        self.charge('2026-12-15', 4000, 'AIRBNB GIFT CARD')
        self.charge('2026-12-15', 4100, 'AIRBNB * HM34')
        ref = next(row['ref'] for row in self.payees()['AIRBNB']['purchases'] if row['amount'] == 4100)
        found = self.payees({'AIRBNB': 'category:Travel'}, exceptions={ref: 'category:Gifts & donations'})
        self.assertEqual([(row['amount'], row['to']) for row in found['AIRBNB']['purchases']],
                         [(4100, 'category:Gifts & donations'), (16000, 'category:Travel')])

    def test_one_purchase_can_count_toward_an_expense(self):
        food = self.bank.expense()
        self.bank.spent('2026-12-13', 2500, 'CORNER STORE')
        ref = self.payees()['CORNER STORE']['purchases'][0]['ref']
        self.assertEqual(self.bank.analyze(exceptions={ref: food})['occurrences'][f'{food}@2026-12-11']['amount'], 2500)

    def test_card_purchases_do_not_use_up_the_paycheck_budget(self):
        food = self.bank.expense()
        self.charge('2026-12-15', 4000, 'KROGER 12')
        found = self.bank.analyze({'KROGER': food})
        self.assertEqual((found['occurrences'], found['expenses'], self.payees({'KROGER': food})['KROGER']['to']), ({}, [], food))

    def test_bill_payments_take_the_bills_category_and_card_payments_are_left_out(self):
        power = self.bank.bill('City Power', 15, 8000)
        self.bank.spent('2026-12-15', 8000, 'CITY POWER BILL')
        self.bank.spent('2026-12-18', 9000, 'TRAVEL CARD EPAY')
        self.bank.rows.append(self.bank.row('Travel Card', '2026-12-19', 9000, 'PAYMENT THANK YOU'))
        found = self.bank.analyze()
        self.assertEqual([(row['name'], row['to'], row['amount']) for row in found['bills']], [('City Power', 'category:Utilities', 8000)])
        self.bank.paid(power, 8000, '2026-12-15')
        self.assertEqual(self.bank.analyze()['bills'], found['bills'])

    def test_a_category_does_not_stop_a_bill_from_matching_or_hide_a_subscription(self):
        self.bank.bill('City Power', 15, 8000)
        self.bank.spent('2026-12-15', 8000, 'CITY POWER BILL')
        sorting = {'CITY POWER': 'category:Utilities', 'STREAMBOX': 'category:Subscriptions'}
        for day in ('2026-10-20', '2026-11-20', '2026-12-20'):
            self.bank.spent(day, 1599, 'STREAMBOX')
        found = self.bank.analyze(sorting)
        self.assertEqual((len(found['found']), [row['kind'] for row in found['notices']]), (1, ['recurring']))

    def test_suggestions_prefer_your_own_expense(self):
        fuel = self.bank.expense('Fuel')
        for day, text in (('2026-12-12', 'GIANT EAGLE GETGO 12'), ('2026-12-12', 'GIANT EAGLE 55'), ('2026-12-13', 'ONLINE TRANSFER TO SAV 1234'),
                          ('2026-12-13', 'JOES THINGS')):
            self.bank.spent(day, 3100, text)
        self.bank.spent('2026-12-13', 100, 'TRAVEL CARD AUTOPAY')
        found = {name: row['suggestion'] for name, row in self.payees().items()}
        self.assertEqual((found['GIANT EAGLE GETGO'], found['GIANT EAGLE'], found['SAV'], found['TRAVEL'], found['JOES THINGS']), (fuel, 'category:Groceries', IGNORE, IGNORE, ''))

    def test_targets_are_checked(self):
        for good in ('', IGNORE, 'food', 'category:Movie night'):
            self.assertTrue(valid_target(good, {'food'}), good)
        for bad in (None, 'gone', 'category:', 'category: Two  spaces', 'category:' + 'x' * 41, 'category:a\nb'):
            self.assertFalse(valid_target(bad, {'food'}), bad)


class ExpenseTest(TestCase):
    def setUp(self):
        self.bank = Shop()
        self.food = self.bank.expense()
        self.bank.spent('2026-12-08', 9000, 'KROGER 1')
        self.bank.spent('2026-12-12', 6000, 'KROGER 2')
        self.bank.spent('2026-12-20', 5000, 'KROGER 3')
        self.bank.spent('2026-12-20', 2500, 'CORNER CAFE')
        self.sorting = {'KROGER': self.food}

    def row(self, day='2026-12-11', **options):
        return self.bank.analyze(self.sorting, **options)['occurrences'].get(f'{self.food}@{day}')

    def test_purchases_land_in_their_own_pay_period(self):
        row = self.row()
        self.assertEqual((row['amount'], row['count'], row['date'], row['payees']), (11000, 2, '2026-12-20', ['Kroger']))
        self.assertEqual(self.row('2026-11-27')['amount'], 9000)
        self.assertEqual(self.bank.analyze()['occurrences'], {}, 'Nothing counts until a payee is sorted.')

    def test_what_is_already_logged_is_not_offered_again(self):
        pay = {'id': f'{self.food}@2026-12-11', 'operation': 'paid', 'amount': 4000, 'date': '2026-12-12'}
        mutate(self.bank.state, 'quick-item', pay, TODAY)
        self.assertEqual(self.row()['amount'], 7000)
        mutate(self.bank.state, 'quick-item', {**pay, 'amount': 7000, 'date': '2026-12-20'}, TODAY)
        self.assertIsNone(self.row())
        self.bank.spent('2026-12-21', 1000, 'KROGER 4')
        self.assertEqual(self.row()['amount'], 1000)

    def test_spending_from_another_account_does_not_use_up_these_purchases(self):
        mutate(self.bank.state, 'quick-item', {'id': f'{self.food}@2026-12-11', 'operation': 'paid', 'amount': 4000,
                                               'date': '2026-12-12', 'source': 'other'}, TODAY)
        self.assertEqual(self.row()['amount'], 11000)

    def test_logging_what_the_bank_shows_leaves_the_cash_answer_alone(self):
        left = lambda: cash_outlook(self.bank.state, TODAY, self.bank.analyze(self.sorting))['left']
        before, row = left(), self.row()
        mutate(self.bank.state, 'quick-item', {'id': f'{self.food}@2026-12-11', 'operation': 'paid', 'amount': row['amount'],
                                               'date': row['date']}, TODAY)
        self.assertEqual(left(), before)

    def test_a_payment_for_a_bill_does_not_use_up_an_expense(self):
        water = self.bank.bill('Water', 20, 5000)
        self.bank.paid(water, 5000, '2026-12-20')
        self.assertEqual(self.row()['amount'], 11000, 'A grocery store with the same amount is still groceries.')
        self.bank.spent('2026-12-20', 5000, 'WATER AUTHORITY')
        self.assertEqual(self.row()['amount'], 11000)

    def test_spending_past_the_budget_can_still_be_logged(self):
        pay = {'id': f'{self.food}@2026-12-11', 'operation': 'paid', 'amount': 41000, 'date': '2026-12-20'}
        mutate(self.bank.state, 'quick-item', pay, TODAY)
        self.bank.spent('2026-12-21', 41000, 'KROGER 4')
        self.assertEqual(self.row()['amount'], 11000)
        mutate(self.bank.state, 'quick-item', {**pay, 'amount': 11000}, TODAY)
        self.assertIsNone(self.row())
        mutate(self.bank.state, 'expense-close', {'id': pay['id'], 'closed': True}, TODAY)
        with self.assertRaisesRegex(ValueError, 'already marked paid'):
            mutate(self.bank.state, 'quick-item', pay, TODAY)

    def test_a_refund_comes_off(self):
        self.bank.rows.append(self.bank.row('check', '2026-12-21', 1500, 'KROGER 3'))
        self.assertEqual((self.row()['amount'], self.row()['count']), (9500, 2))

    def test_card_purchases_do_not_count_twice(self):
        self.bank.card('Card', self.bank.bill('Sample', 28, 10000))
        self.bank.rows.append(self.bank.row('Card', '2026-12-20', -8000, 'KROGER 9'))
        self.assertEqual(self.row()['amount'], 11000)

    def test_a_monthly_expense_covers_pay_periods_until_the_next_one(self):
        gas = self.bank.expense('Fuel', 20000, None, frequency='monthly', planned_day=1, every_two_weeks_from=None)
        for day in ('2026-11-28', '2026-12-21'):
            self.bank.spent(day, 4000, 'SHELL OIL')
        rows = self.bank.analyze({'SHELL OIL': gas})['occurrences']
        self.assertEqual({key: row['amount'] for key, row in rows.items()}, {f'{gas}@2026-12': 8000})

    def test_a_closed_expense_is_left_alone(self):
        mutate(self.bank.state, 'expense-close', {'id': f'{self.food}@2026-12-11', 'closed': True}, TODAY)
        self.assertIsNone(self.row())

    def test_purchases_already_made_are_not_still_to_spend(self):
        cash = lambda sorting: cash_outlook(self.bank.state, TODAY, self.bank.analyze(sorting))
        self.assertEqual(cash({})['unpaid'], 40000)
        self.assertEqual(cash(self.sorting)['unpaid'], 29000)

    def test_a_sorted_payee_is_never_offered_to_a_bill(self):
        self.bank.bill('Water', 20, 5000)
        self.assertEqual(len(self.bank.analyze()['found']), 1)
        self.assertEqual(self.bank.analyze(self.sorting)['found'], {})

    def test_the_average_suggests_a_budget_only_when_it_is_far_off(self):
        self.bank.rows = [self.bank.row('check', (TODAY - timedelta(days=7 * week)).isoformat(), -26000, 'KROGER') for week in range(12)]
        row, = self.bank.analyze(self.sorting)['expenses']
        self.assertEqual((row['average'], row['suggested'], row['weeks']), (56000, 56000, 11))
        self.bank.state['bills'][0]['typical'] = 54000
        self.assertIsNone(self.bank.analyze(self.sorting)['expenses'][0]['suggested'])
        self.bank.rows = self.bank.rows[:3]
        self.assertIsNone(self.bank.analyze(self.sorting)['expenses'][0]['average'], 'Three weeks is too little to go on.')

    def test_averages_start_fresh_when_the_date_arrives(self):
        self.bank.rows = [self.bank.row('check', (TODAY - timedelta(days=7 * week)).isoformat(), -26000 if week > 4 else -10000, 'KROGER')
                          for week in range(12)]
        def average(days):
            self.bank.state['settings']['fresh_start'] = (TODAY + timedelta(days=days)).isoformat()
            row, = self.bank.analyze(self.sorting)['expenses']
            return row['average'], row['suggested'], row['weeks']
        everything = average(1)
        self.assertEqual(everything[2], 11, 'A date still ahead changes nothing yet.')
        # Five shops of $100 in 29 days, at 14 days for each budget.
        self.assertEqual(average(-28), (24138, 24500, 4))
        self.assertEqual(average(-26), (None, None, 3))
        self.assertEqual(average(0), (None, None, 0))
        self.assertEqual(average(-400), everything, 'A date before the history changes nothing.')

    def test_the_fresh_start_date_is_checked_and_kept(self):
        state = migrate(self.bank.state)
        self.assertIsNone(state['settings']['fresh_start'])
        save = lambda **changes: mutate(state, 'settings', {**state['settings'], **changes}, TODAY)
        save(fresh_start='2027-03-31')
        without = {key: value for key, value in state['settings'].items() if key != 'fresh_start'}
        mutate(state, 'settings', without, TODAY)
        self.assertEqual(state['settings']['fresh_start'], '2027-03-31', 'A page that never sent the date must not clear it.')
        with self.assertRaises(ValueError):
            save(fresh_start='March')
        copy = loads(dumps(state))
        check_workspace(copy)
        self.assertEqual(copy['settings']['fresh_start'], '2027-03-31')
        copy['settings']['fresh_start'] = 'March'
        with self.assertRaises(ValueError):
            check_workspace(copy)
        del copy['settings']['fresh_start']
        check_workspace(copy)
        self.assertIsNone(copy['settings']['fresh_start'])
        save(fresh_start=None)
        self.assertIsNone(state['settings']['fresh_start'])


class PayeeListTest(TestCase):
    def test_bills_transfers_and_card_payments_are_not_everyday_spending(self):
        bank = Shop()
        electric = bank.bill('Duke Energy', 20, 9000)
        bank.card('Card', bank.bill('Sample', 21, 10000))
        for day in ('2026-11-20', '2026-12-19'):
            bank.spent(day, 9000, 'DUKE ENERGY')
        bank.spent('2026-12-18', 10000, 'BIGBANK EPAY')
        bank.rows.append(bank.row('Card', '2026-12-19', 10000, 'PAYMENT THANK YOU'))
        bank.spent('2026-11-01', 700, 'CORNER CAFE')
        bank.spent('2026-12-19', 800, 'CORNER CAFE')
        rows = bank.analyze({'CORNER CAFE': IGNORE})['payees']
        self.assertEqual([(row['name'], row['count'], row['recent'], row['total'], row['to']) for row in rows],
                         [('Corner Cafe', 2, 800, 1500, IGNORE)])
        self.assertEqual([row['date'] for row in rows[0]['purchases']], ['2026-12-19', '2026-11-01'])
        self.assertTrue(electric)

    def test_a_deleted_expense_leaves_its_payees_unsorted(self):
        bank = Shop()
        bank.spent('2026-12-19', 800, 'CORNER CAFE')
        self.assertEqual(bank.analyze({'CORNER CAFE': 'gone'})['payees'][0]['to'], '')


class NoticeTest(TestCase):
    def setUp(self):
        self.bank = Shop()
        self.bank.rows = [self.bank.row('check', day, 200000, 'ACME PAYROLL')
                          for day in ('2026-10-02', '2026-10-16', '2026-10-30', '2026-11-13', '2026-11-27', '2026-12-11')]

    def monthly(self, text, *amounts, account='check', day=15):
        for back, amount in enumerate(reversed(amounts)):
            self.bank.rows.append(self.bank.row(account, date(2026, 12 - back, day).isoformat(), -amount, text))

    def test_a_subscription_outside_the_plan_is_pointed_out(self):
        self.monthly('STREAMBOX', 1599, 1599)
        notice, = self.bank.analyze()['notices']
        self.assertEqual((notice['kind'], notice['name'], notice['amount'], notice['day'], notice['started'], notice['on_debt']),
                         ('recurring', 'Streambox', 1599, 15, '2026-11-15', False))
        self.assertEqual(self.notices_after(dismiss=notice), [])
        self.monthly('LONGTIME', 900, 900, 900, day=3)
        started = {row['name']: row['started'] for row in self.bank.analyze()['notices']}
        self.assertIsNone(started['Longtime'], 'It may be older than the history.')

    def notices_after(self, dismiss):
        return self.bank.notices(dismissed={(dismiss['ref'], dismiss['id'])})

    def test_visits_that_only_look_monthly_are_ignored(self):
        self.monthly('CORNER CAFE', 1200, 2300)
        self.monthly('SHOE STORE', 5000)
        self.monthly('GROCER', 5000, 9000, 14000)
        self.bank.spent('2026-10-20', 1000, 'GYM')
        self.bank.spent('2026-09-20', 1000, 'GYM')
        self.assertEqual(self.bank.notices(), [])

    def test_known_sorted_and_ignored_payees_are_not_subscriptions(self):
        self.monthly('STREAMBOX', 1599, 1599)
        self.assertEqual(self.bank.notices(sorting={'STREAMBOX': IGNORE}), [])
        self.assertEqual(self.bank.notices(sorting={'STREAMBOX': self.bank.expense()}), [])
        self.bank.bill('Streambox', 15, 1599)
        self.assertEqual(self.bank.notices(), [])

    def test_a_steady_price_that_rises_is_pointed_out_once(self):
        self.monthly('STREAMBOX', 1599, 1599, 1799)
        self.bank.bill('Streambox', 15, 1599)
        notice, = self.bank.analyze()['notices']
        self.assertEqual((notice['kind'], notice['previous'], notice['amount']), ('increase', 1599, 1799))
        self.bank.rows = self.bank.rows[:6]
        self.monthly('STREAMBOX', 1599, 1799, 1799)
        self.assertEqual(self.bank.notices(), [])

    def test_a_new_charge_that_rose_gets_one_notice(self):
        self.monthly('STREAMBOX', 1599, 1599, 1799)
        notice, = self.bank.analyze()['notices']
        self.assertEqual((notice['kind'], notice['previous']), ('recurring', 1599))
        self.assertEqual([kind for kind, _ in self.notices_after(dismiss=notice)], ['increase'])

    def test_bills_that_vary_and_tiny_rises_are_not_increases(self):
        self.monthly('DUKE ENERGY', 9000, 11000, 14000)
        self.monthly('STREAMBOX', 1599, 1599, 1650, day=12)
        self.bank.bill('Duke Energy', 15, 9000)
        self.bank.bill('Streambox', 12, 1599)
        self.assertEqual(self.bank.notices(), [])

    def test_card_subscriptions_count_but_interest_and_payments_do_not(self):
        self.bank.card('Card', self.bank.bill('Sample', 21, 10000))
        self.monthly('STREAMBOX', 1599, 1599, account='Card')
        self.monthly('INTEREST CHARGE ON PURCHASES', 4000, 4050, 4100, account='Card')
        for day in ('2026-10-20', '2026-11-20', '2026-12-20'):
            self.bank.rows.append(self.bank.row('Card', day, 10000, 'PAYMENT THANK YOU'))
            self.bank.spent(day, 10000, 'BIGBANK EPAY')
        notices = [row for row in self.bank.analyze()['notices']]
        self.assertEqual([(row['name'], row['account'], row['on_debt']) for row in notices], [('Streambox', 'Card', True)])

    def test_a_short_or_missing_paycheck(self):
        self.assertEqual(self.bank.notices(), [])
        self.bank.rows[-1]['amount'] = 188000
        notice, = self.bank.analyze()['notices']
        self.assertEqual((notice['kind'], notice['date'], notice['amount'], notice['expected'], notice['period']),
                         ('paycheck', '2026-12-11', 188000, 200000, 0))
        self.bank.rows.append(self.bank.row('check', '2026-12-11', 12000, 'ACME PAYROLL 2', 'second'))
        self.assertEqual(self.bank.notices(), [], 'It was split in two.')
        self.bank.rows = self.bank.rows[:5]
        self.assertEqual([row['amount'] for row in self.bank.analyze()['notices']], [None])
        self.assertEqual(self.bank.notices(today=date(2026, 12, 13)), [], 'It gets a few days to arrive.')

    def test_paychecks_are_not_missed_when_none_ever_arrived_as_expected(self):
        for row in self.bank.rows:
            row['amount'] = 150000
        self.assertEqual(self.bank.notices(), [])
        self.bank.rows = [self.bank.row('check', '2026-10-01', -500, 'CORNER CAFE')]
        self.assertEqual(self.bank.notices(), [])

    def test_a_large_deposit_beyond_the_paycheck_can_be_counted_once(self):
        self.bank.rows += [self.bank.row('check', '2026-12-15', 640025, 'BANK TRANSFER'), self.bank.row('check', '2026-12-17', 4600, 'REFUND')]
        extra, = self.bank.analyze()['extras']
        self.assertEqual((extra['amount'], extra['date'], extra['period']), (640025, '2026-12-15', 0))
        self.assertEqual(self.bank.analyze(dismissed={(extra['ref'], extra['id'])})['extras'], [])
        count = {'operation': 'count', 'amount': extra['amount'], 'date': extra['date'], 'bank': extra['ref']}
        window = lambda: dashboard(self.bank.state, TODAY, 0)['selected']
        before = window()['headroom']
        mutate(self.bank.state, 'deposit', count, TODAY)
        self.assertEqual((window()['headroom'] - before, window()['paycheck'], window()['income']), (640025, 200000, 840025))
        self.assertEqual(dashboard(self.bank.state, TODAY, 1)['selected']['deposits'], [])
        self.assertEqual((self.bank.analyze()['extras'], self.bank.notices()), ([], []), 'The paycheck check ignores it.')
        self.assertNotIn(extra['ref'], str(strategy_export(self.bank.state, TODAY)))
        check_workspace(self.bank.state)
        for bad in (count, {**count, 'bank': 'x'}, {**count, 'bank': 'a' * 16, 'date': '2026-12-23'}, {**count, 'bank': 'a' * 16, 'amount': 0}):
            with self.assertRaises(ValueError):
                mutate(self.bank.state, 'deposit', bad, TODAY)
        mutate(self.bank.state, 'deposit', {'operation': 'remove', 'id': self.bank.state['deposits'][0]['id']}, TODAY)
        self.assertEqual(window()['headroom'], before)

    def test_early_and_split_paychecks_are_not_extra(self):
        self.bank.rows[-1]['amount'] = 150000
        self.bank.rows += [self.bank.row('check', '2026-12-11', 50000, 'ACME PAYROLL 2'), self.bank.row('check', '2026-12-22', 200000, 'ACME PAYROLL')]
        self.assertEqual(self.bank.analyze()['extras'], [])

    def test_an_edited_payday_sets_what_to_expect(self):
        self.bank.rows[-1]['amount'] = 150000
        mutate(self.bank.state, 'payday', {'nominal': '2026-12-11', 'date': '2026-12-11', 'income': 150000}, TODAY)
        self.assertEqual(self.bank.notices(), [])
