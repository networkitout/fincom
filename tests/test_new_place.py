"""New place: what is left for rent, worked out by hand for a made-up person."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from fincom.backup import check_workspace, make_backup, read_backup
from fincom.data import Store, empty, migrate, mutate, subject
from fincom.newplace import new_place_plan
from test_counting_rules import bill, day, debt, point, promo, workspace

TODAY = day('2026-12-28')


def home(**settings):
    """Two paychecks of $2,000 a pay period schedule of 14 days: 26 a year, so $4,333.33 a month."""
    value = workspace(
        bill('loan', 5, 40000, category='Personal loan'), bill('visa', 10, 5000), bill('house', 1, 150000, category='Housing', scope='external'),
        bill('heloc', 3, 30000, category='Home equity'), bill('electric', 8, 12000, category='Utilities'), bill('car', 9, 9000, category='Insurance'),
        bill('extras', None, 10000, minimum=0, planned_day=20, category='Flex spending'),
        bill('food', None, 24000, minimum=None, category='Groceries', expense=True, every_two_weeks_from='2026-12-11', planned_day=None),
        bill('filters', None, 3000, minimum=None, category='Home', expense=True, quarterly_from='2026-12-11', planned_day=None),
        bill('old', 9, 7000, active=False),
        debts=[debt('loan-debt', point('2026-12-27', 900000), bill_id='loan', kind='installment', apr=1000),
               debt('visa-debt', point('2026-12-27', 300000), bill_id='visa', apr=2400),
               debt('empty-card', point('2026-12-27', 0)),
               debt('mortgage', point('2026-12-27', 20000000), bill_id='house', kind='secured', apr=300),
               debt('heloc-debt', point('2026-12-27', 4000000), bill_id='heloc', kind='secured', apr=900)],
        **{'income': 200000, **settings})
    return value


def plan(value, usual=None, cash=None, today=TODAY):
    return new_place_plan(value, today, usual, cash)


def place(state, /, **payload):
    mutate(state, 'new-place', payload, TODAY)


class LeftForRentTest(TestCase):
    def row(self, result, identifier):
        return next(row for row in result['rows'] if row['id'] == identifier)

    def test_the_sum_by_hand(self):
        result = plan(home())
        self.assertEqual(result['income'], 433333)
        amounts = {row['id']: row['amount'] for row in result['rows']}
        # A month of interest on $3,000 at 24% is $60, plus 1% of $3,060, rounded down.
        self.assertEqual(amounts, {'bill:loan': 40000, 'bill:visa': 6000 + 3060, 'bill:house': 150000, 'bill:heloc': 30000,
                                   'bill:electric': 12000, 'bill:car': 9000, 'bill:extras': 10000, 'bill:food': 52000, 'bill:filters': 1000})
        self.assertEqual(result['totals'], {'debts': 79060, 'bills': 21000, 'everyday': 63000, 'place': 0})
        self.assertEqual(result['budget'], {'everyday': 63000, 'costs': 163060, 'left': 270273, 'after': None, 'lean': None})
        self.assertIsNone(result['habit'])

    def test_what_someone_else_pays_does_not_come_along_unless_you_say_so(self):
        value = home()
        self.assertFalse(self.row(plan(value), 'bill:house')['comes'])
        place(value, field='comes', id='bill:house', value=True)
        self.assertEqual(plan(value)['totals']['debts'], 229060)
        place(value, field='comes', id='bill:heloc', value=False)
        self.assertEqual(plan(value)['totals']['debts'], 199060)

    def test_a_new_amount_replaces_today_and_a_blank_one_goes_back(self):
        value = home()
        place(value, field='amount', id='bill:electric', value=8000)
        row = self.row(plan(value), 'bill:electric')
        self.assertEqual((row['today'], row['amount'], row['own']), (12000, 8000, True))
        self.assertEqual(plan(value)['totals']['bills'], 17000)
        place(value, field='amount', id='bill:electric', value=None)
        self.assertEqual(self.row(plan(value), 'bill:electric')['amount'], 12000)
        self.assertEqual(value['new_place']['choices'], {})
        place(value, field='amount', id='bill:electric', value=0)
        self.assertEqual(plan(value)['totals']['bills'], 9000)

    def test_the_real_bills_never_change(self):
        value = home()
        before = json.dumps([value[key] for key in ('bills', 'debts', 'items', 'settings')])
        place(value, field='comes', id='bill:heloc', value=False)
        place(value, field='amount', id='bill:electric', value=8000)
        place(value, field='rent', value=150000)
        self.assertEqual(json.dumps([value[key] for key in ('bills', 'debts', 'items', 'settings')]), before)

    def test_rent_and_a_month_with_only_two_paychecks(self):
        value = home()
        place(value, field='rent', value=200000)
        mutate(value, 'new-place-cost', {'name': 'Parking', 'amount': 5000, 'when': 'monthly'}, TODAY)
        mutate(value, 'new-place-cost', {'name': 'Deposit', 'amount': 90000, 'when': 'once'}, TODAY)
        result = plan(value)
        self.assertEqual(result['budget'], {'everyday': 63000, 'costs': 168060, 'left': 265273, 'after': 65273, 'lean': 31940})
        self.assertEqual(result['lean'], {'paychecks': 2, 'income': 400000})

    def test_usual_spending_replaces_the_budgets_and_the_reserve(self):
        result = plan(home(), usual={'amount': 60000, 'periods': 6})
        # The quarterly filters fall in too few pay periods for the middle one to show them.
        self.assertEqual(result['usual'], {'amount': 130000, 'each': 60000, 'periods': 6, 'change': 0, 'budgets': False, 'added': ['Filters'], 'everyday': 131000})
        self.assertEqual(result['habit']['costs'], 79060 + 21000 + 131000)
        self.assertEqual(result['habit']['left'], 433333 - 231060)

    def test_usual_spending_never_looks_better_than_the_budgets(self):
        result = plan(home(), usual={'amount': 10000, 'periods': 6})
        self.assertTrue(result['usual']['budgets'])
        self.assertEqual(result['habit'], result['budget'])

    def test_usual_spending_adds_what_it_cannot_see(self):
        def everyday(cadence=14, **extra):
            value = workspace(bill('food', None, 20000, minimum=None, expense=True, every_two_weeks_from='2026-12-11'),
                              bill('more', None, 30000, minimum=None, expense=True, **extra), cadence=cadence)
            return plan(value, usual={'amount': 100000, 'periods': 6})['usual']
        self.assertEqual((everyday()['added'], everyday()['everyday']), (['More'], 216667 + 30000))
        self.assertEqual(everyday(cadence=28)['added'], [])
        # Half of the weekly pay periods is enough for the middle one to show it.
        self.assertEqual(everyday(cadence=7)['added'], ['More'])
        self.assertEqual(everyday(cadence=7, every_two_weeks_from='2026-12-11')['added'], [])
        self.assertEqual(everyday(every_two_weeks_from='2026-12-11')['added'], [])
        self.assertEqual(everyday(every_two_weeks_from='2026-12-11', scope='other')['everyday'], 216667 + 65000)
        self.assertEqual(everyday(scope='external')['added'], [])

    def test_flex_spending_with_a_due_date_is_a_bill(self):
        value = workspace(bill('lessons', 15, 30000, category='Flex spending'), bill('reserve', None, 10000, planned_day=20, category='Flex spending'))
        self.assertEqual((plan(value)['totals']['bills'], plan(value)['totals']['everyday']), (30000, 10000))

    def test_amounts_tried_for_everyday_spending_move_both_answers(self):
        value, usual = home(), {'amount': 60000, 'periods': 6}
        place(value, field='amount', id='bill:food', value=62000)
        result = plan(value, usual)
        self.assertEqual((result['usual']['change'], result['habit']['everyday'], result['budget']['everyday']), (10000, 141000, 73000))
        place(value, field='comes', id='bill:food', value=False)
        self.assertEqual(plan(value, usual)['habit']['everyday'], 131000 - 52000)

    def test_short_is_negative(self):
        value = home(income=50000)
        self.assertEqual(plan(value)['budget']['left'], 108333 - 163060)

    def test_other_payday_schedules(self):
        for cadence, income, lean in ((7, 866667, {'paychecks': 4, 'income': 800000}), (28, 216667, {'paychecks': 1, 'income': 200000}),
                                      (15, 405556, None), (30, 202778, None)):
            result = plan(home(cadence=cadence))
            self.assertEqual((result['income'], result['lean']), (income, lean), cadence)

    def test_without_a_paycheck_there_is_no_answer(self):
        result = plan(home(income=None))
        self.assertEqual((result['income'], result['budget']['left'], result['budget']['after'], result['lean']), (None, None, None, None))

    def test_paid_off_debts_and_unused_cards_are_left_out(self):
        value = home()
        value['debts'][0]['history'] = [point('2026-12-28', 0)]
        value['bills'].append(bill('store', 9, 0))
        result = plan(value)
        self.assertNotIn('bill:loan', [row['id'] for row in result['rows']])
        self.assertNotIn('bill:store', [row['id'] for row in result['rows']])
        self.assertEqual(result['left_out']['paid_off'], 3)

    def test_what_payroll_takes_is_named_but_not_subtracted_twice(self):
        value = home()
        value['debts'].append({**debt('retirement', point('2026-12-27', 500000), kind='installment'), 'scope': 'payroll', 'regular': 10000})
        result = plan(value)
        self.assertEqual(result['left_out']['payroll'], ['Retirement'])
        self.assertEqual(result['totals']['debts'], 79060)

    def test_a_missing_amount_is_counted_and_not_guessed(self):
        value = home()
        value['bills'].append(bill('water', 9, None, category='Utilities'))
        mutate(value, 'new-place-cost', {'name': 'Renters insurance', 'amount': None, 'when': 'monthly'}, TODAY)
        self.assertEqual(plan(value)['missing'], 2)
        place(value, field='comes', id='bill:water', value=False)
        self.assertEqual(plan(value)['missing'], 1)

    def test_the_end_of_a_promo_rate_is_pointed_out(self):
        value = home()
        value['debts'][1]['promos'] = [promo('transfer', '2027-05-14', 0, 300000)]
        result = plan(value)
        row = self.row(result, 'bill:visa')
        # At 0% it's the statement's $50. At 24%, it's $60 of interest plus 1%.
        self.assertEqual((row['amount'], row['later']), (5000, {'amount': 9060, 'date': '2027-05-14'}))
        self.assertEqual(result['promo_rise'], {'amount': 4060, 'date': '2027-05-14'})
        place(value, field='amount', id='bill:visa', value=20000)
        self.assertIsNone(plan(value)['promo_rise'])

    def test_home_costs_ask_to_be_checked(self):
        value = home()
        asked = lambda: [row['id'] for row in plan(value)['rows'] if row['check']]
        self.assertEqual(asked(), ['bill:house', 'bill:heloc', 'bill:electric'])
        place(value, field='comes', id='bill:heloc', value=True)
        place(value, field='amount', id='bill:electric', value=8000)
        self.assertEqual(asked(), ['bill:house'])

    def test_cards_without_a_balance_count_the_recorded_minimum(self):
        value = workspace(bill('visa', 10, 50000, minimum=4000), debts=[debt('card', bill_id='visa')])
        row = self.row(plan(value), 'bill:visa')
        self.assertEqual((row['amount'], row['note'], row['planned']), (4000, 'Minimum', 50000))

    def test_someone_elses_card_has_an_estimate_if_it_comes_along(self):
        value = workspace(debts=[{**debt('card', point('2026-12-27', 300000), apr=2400), 'scope': 'external'}])
        self.assertEqual(self.row(plan(value), 'debt:card')['amount'], 9060)

    def test_an_old_zero_balance_does_not_hide_a_bill(self):
        for when, count in (('2026-12-01', 0), ('2026-09-01', 1)):
            value = workspace(bill('visa', 10, 30000, minimum=4000), debts=[debt('card', point(when, 0), bill_id='visa')])
            self.assertEqual(len(plan(value)['rows']), count)

    def test_an_old_balance_that_payments_used_up_does_not_hide_a_bill(self):
        for when, count in (('2026-12-10', 0), ('2026-09-01', 1)):
            value = workspace(bill('visa', 20, 5000, autopay='yes'), debts=[debt('card', point(when, 5000), bill_id='visa')])
            self.assertEqual(len(plan(value)['rows']), count)

    def test_deleting_a_bill_keeps_what_its_debt_costs(self):
        value = workspace(bill('loan', 5, 40000), debts=[{**debt('car', point('2026-12-27', 900000), bill_id='loan', kind='installment'), 'cadence': 'Every two weeks'}])
        self.assertEqual(plan(value)['totals']['debts'], 40000)
        mutate(value, 'delete-recurring', {'id': 'loan'}, TODAY)
        self.assertEqual(plan(value)['totals']['debts'], 40000)

    def test_an_unlinked_debts_cadence_counts(self):
        for cadence, amount in (('Every two weeks', 43333), ('Biweekly', 43333), ('Weekly', 86667), ('Twice a month', 40000), ('Monthly', 20000),
                                ('Every 12 weeks', 20000), ('Every quarter', 6667), ('?', 20000), ('Bi weekly', 43333), ('bi\u2011weekly', 43333),
                                ('Monthly, two weeks after payday', 20000), ('Monthly for 3 months', 20000), ('Twice monthly', 40000), ('Semi-monthly', 40000)):
            value = workspace(debts=[{**debt('loan', point('2026-12-27', 900000), kind='installment'), 'regular': 20000, 'cadence': cadence}])
            self.assertEqual(self.row(plan(value), 'debt:loan')['amount'], amount, cadence)

    def test_a_linked_bill_is_counted_once(self):
        records = [(row['record'], row['record_id']) for row in plan(home())['rows']]
        self.assertEqual(len(records), len(set(records)))
        self.assertNotIn(('bill', 'loan'), records)


class MoveTest(TestCase):
    CASH = {'left': 120000, 'until': '2027-01-08', 'as_of': '2026-12-28', 'stale': False}

    def test_the_first_rent_is_part_of_moving(self):
        value = home()
        value['cash_accounts'] = [{'id': 'savings', 'name': 'Savings', 'active': True, 'history': [point('2026-12-27', 500000)]},
                                  {'id': 'closed', 'name': 'Closed', 'active': False, 'history': [point('2026-12-27', 1)]}]
        mutate(value, 'new-place-cost', {'name': 'Deposit', 'amount': 150000, 'when': 'once'}, TODAY)
        place(value, field='rent', value=150000)
        move = plan(value, cash=self.CASH)['move']
        self.assertEqual((move['costs'], move['available'], move['left']), (300000, 120000, -180000))
        self.assertEqual([(row['id'], row['balance'], row['counts']) for row in move['funds']],
                         [('spending', 120000, True), ('savings', 500000, False)])
        place(value, field='counts', id='savings', value=True)
        place(value, field='counts', id='spending', value=False)
        self.assertEqual(plan(value, cash=self.CASH)['move']['left'], 200000)

    def test_an_old_or_missing_balance_is_not_money(self):
        for cash in (None, {**self.CASH, 'left': None, 'stale': True}):
            move = plan(home(), cash=cash)['move']
            self.assertEqual((move['available'], move['left'], move['funds'][0]['balance']), (None, None, None))
        value = home()
        place(value, field='counts', id='spending', value=False)
        self.assertEqual(plan(value)['move']['left'], 0)


class SavingTest(TestCase):
    def test_bad_entries_are_refused(self):
        value = home()
        for payload in ({'field': 'rent', 'value': -1}, {'field': 'rent', 'value': '100'}, {'field': 'rent', 'value': True},
                        {'field': 'comes', 'id': 'bill:nope', 'value': True}, {'field': 'comes', 'id': 'bill:car', 'value': 'yes'},
                        {'field': 'comes', 'id': 'car', 'value': True}, {'field': 'amount', 'id': 'debt:car', 'value': 5},
                        {'field': 'amount', 'id': None, 'value': 5}, {'field': 'amount', 'id': ['bill:car'], 'value': 5},
                        {'field': 'counts', 'id': 'nope', 'value': True}, {'field': 'cost', 'id': 'nope', 'value': 5}, {'field': 'when', 'id': 'nope', 'value': 'once'}, {'field': 'choices', 'value': {}}):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                place(value, **payload)
        for payload in ({'name': '', 'amount': 1, 'when': 'once'}, {'name': 'A', 'amount': -1, 'when': 'once'}, {'name': 'A', 'amount': 1, 'when': 'x'},
                        {'id': 'nope', 'name': 'A', 'amount': 1, 'when': 'once'}):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                mutate(value, 'new-place-cost', payload, TODAY)

    def test_costs_can_be_changed_and_removed(self):
        value = home()
        mutate(value, 'new-place-cost', {'name': 'Parking', 'amount': None, 'when': 'monthly'}, TODAY)
        cost = value['new_place']['costs'][0]
        self.assertEqual(subject(value, {'id': cost['id']}), 'Parking')
        self.assertEqual(subject(value, {'id': 'bill:car'}), 'Car')
        place(value, field='cost', id=cost['id'], value=4000)
        self.assertEqual(plan(value)['totals']['place'], 4000)
        place(value, field='when', id=cost['id'], value='once')
        self.assertEqual(plan(value)['totals']['place'], 0)
        mutate(value, 'new-place-cost', {'id': cost['id'], 'name': 'Garage', 'amount': 6000, 'when': 'once'}, TODAY)
        self.assertEqual((plan(value)['totals']['place'], plan(value)['move']['costs']), (0, 6000))
        mutate(value, 'remove-new-place-cost', {'id': cost['id']}, TODAY)
        self.assertEqual(value['new_place']['costs'], [])

    def test_deleting_a_bill_forgets_its_choice(self):
        value = home()
        place(value, field='amount', id='bill:car', value=100)
        mutate(value, 'delete-recurring', {'id': 'car'}, TODAY)
        self.assertEqual(value['new_place']['choices'], {})
        plan(value)

    def test_a_choice_follows_its_payment(self):
        value = home()
        left = lambda: plan(value)['totals']
        save = lambda **changes: mutate(value, 'debt', {**value['debts'][0], **changes}, TODAY)
        for record in value['debts']:
            record['notes'] = ''
        before = left()
        place(value, field='comes', id='bill:loan', value=False)
        without = left()
        self.assertEqual(before['debts'] - without['debts'], 40000)
        save(active=False)          # The bill is listed by itself.
        self.assertEqual(left(), without)
        save(active=True, bill_id=None, regular=40000)      # Now both are, and neither comes along.
        self.assertEqual(left(), without)
        save(bill_id='loan')
        self.assertEqual(left(), without)
        self.assertEqual(value['new_place']['choices'], {'bill:loan': {'comes': False}})
        mutate(value, 'delete-recurring', {'id': 'loan'}, TODAY)
        self.assertEqual((left(), value['new_place']['choices']), (without, {'debt:loan-debt': {'comes': False}}))

    def test_linking_a_payment_that_was_listed_twice_keeps_it(self):
        def linked(debt_choice, bill_choice):
            value = workspace(bill('loan', 5, 40000), debts=[{**debt('car', point('2026-12-27', 900000), kind='installment'), 'regular': 40000}])
            for key, chosen in (('debt:car', debt_choice), ('bill:loan', bill_choice)):
                for field, entry in chosen.items():
                    place(value, field=field, id=key, value=entry)
            mutate(value, 'debt', {**value['debts'][0], 'bill_id': 'loan', 'regular': None}, TODAY)
            self.assertNotIn('debt:car', value['new_place']['choices'])
            return plan(value)['totals']['debts']
        left = {'comes': False}
        self.assertEqual([linked(*pair) for pair in (({'amount': 25000}, left), ({}, left), (left, {}), (left, {'amount': 30000}), (left, left), ({}, {}))],
                         [25000, 40000, 40000, 30000, 0, 40000])

    def test_a_new_debt_takes_its_bills_choice(self):
        value = home()
        place(value, field='comes', id='bill:car', value=False)
        before = plan(value)['budget']['left']
        mutate(value, 'debt', {'name': 'Car loan', 'kind': 'installment', 'bill_id': 'car', 'active': True, 'minimum': 9000, 'regular': 9000, 'cadence': 'Monthly',
                               'apr': None, 'apr_verified': False, 'balance': 500000, 'balance_date': '2026-12-27'}, TODAY)
        self.assertEqual(plan(value)['budget']['left'], before)

    def test_trying_amounts_leaves_room_in_the_version_history(self):
        with TemporaryDirectory() as folder:
            store = Store(Path(folder) / 'x.sqlite3', TODAY)
            state = store.write(0, home(), action='import')
            state = store.write(state['revision'], state, action='bill', subject='Car')
            for _ in range(80):
                state = store.write(state['revision'], state, action='new-place')
            kept = [row['action'] for row in store.history()]
            self.assertEqual((kept.count('new-place'), kept.count('bill')), (10, 1))
            # The latest change can still be undone.
            self.assertIsNotNone(store.version(state['revision'] - 1))
            state = store.write(state['revision'], state, action='revert:new-place')
            for _ in range(20):
                state = store.write(state['revision'], state, action='new-place')
            self.assertIn('revert:new-place', [row['action'] for row in store.history()])
            for _ in range(60):
                state = store.write(state['revision'], state, action='bill')
            self.assertEqual(len(store.history()), 50)

    def test_backups_keep_it_and_older_ones_still_open(self):
        value = home()
        for record in value['debts']:
            record['notes'] = ''
        place(value, field='rent', value=150000)
        place(value, field='comes', id='bill:house', value=True)
        place(value, field='counts', id='spending', value=False)
        mutate(value, 'new-place-cost', {'name': 'Parking', 'amount': 4000, 'when': 'monthly'}, TODAY)
        restored = read_backup(json.dumps(make_backup(value, '2026-12-28')).encode())
        self.assertEqual(restored['new_place'], value['new_place'])
        older = json.loads(json.dumps(value))
        del older['new_place']
        check_workspace(older)
        self.assertEqual(older['new_place'], empty(TODAY)['new_place'])
        del older['new_place']
        self.assertEqual(plan(migrate(older))['rent'], None)
        for damage in ({'rent': 'x'}, {'costs': [{'id': 'a'}]}, {'costs': {}}, {'costs': ''}, {'choices': []}, {'choices': {'bill:car': {'comes': 1}}},
                       {'choices': {'bill:car': {'amount': -5}}}, {'choices': {'bill:car': {'other': 1}}}):
            broken = {**value, 'new_place': {**value['new_place'], **damage}}
            with self.subTest(damage=damage), self.assertRaises((ValueError, KeyError, TypeError, AttributeError)):
                check_workspace(broken)
