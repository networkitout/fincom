import json
from copy import deepcopy
from datetime import date
from unittest import TestCase

from fincom.backup import read_backup
from fincom.data import backup_document, empty, mutate
from fincom.planning import dashboard


TODAY = date(2026, 12, 11)
ITEM = 'card@2026-12'


def bill(identifier='card', *, typical=10000, minimum=4000, **extra):
    return {'id': identifier, 'name': identifier, 'due_day': 15, 'planned_day': 15, 'typical': typical,
            'minimum': minimum, 'scope': 'paycheck', 'movable': False, 'category': 'Credit card', 'autopay': 'unknown',
            'active': True, 'starts_on': '2026-11-01', 'notes': '', **extra}


def state(*bills):
    value = empty(TODAY)
    value['settings'].update(anchor='2026-12-11', cadence=14, income=180000)
    value['bills'] = list(bills) or [bill()]
    return value


def pay(value, amount, identifier=ITEM, **extra):
    mutate(value, 'quick-item', {'id': identifier, 'operation': 'paid', 'amount': amount, **extra}, TODAY)


def period(value):
    return dashboard(value, TODAY)['selected']


class QuickPayTest(TestCase):
    def row(self, value):
        return period(value)['items'][0]

    def test_paying_less_than_planned_but_at_least_the_minimum_settles_the_bill(self):
        value = state()
        pay(value, 8500)
        row = self.row(value)
        self.assertEqual((row['status'], row['settled'], row['paid'], row['remaining']), ('Paid', True, 8500, 0))
        self.assertEqual((period(value)['outflow'], period(value)['headroom']), (8500, 171500))

    def test_paying_below_the_minimum_stays_open_until_the_minimum_is_covered(self):
        value = state()
        pay(value, 3000)
        row = self.row(value)
        self.assertEqual((row['status'], row['settled'], row['remaining'], row['remaining_min']), ('Partial', False, 7000, 1000))
        pay(value, 1000)
        self.assertTrue(self.row(value)['settled'])

    def test_paying_more_than_planned_counts_the_actual_amount(self):
        value = state()
        pay(value, 12500)
        self.assertEqual((self.row(value)['status'], period(value)['outflow']), ('Paid', 12500))

    def test_rows_that_need_a_look_can_still_be_paid(self):
        flagged = {'due_on': '2026-12-15', 'planned_on': '2026-12-15', 'planned': 2000, 'minimum': 4000,
                   'source_status': 'Needs verification'}
        for value, changes in [(state(), flagged), (state(bill(typical=None, minimum=None)), None),
                               (state(bill(typical=0, minimum=None)), None)]:
            if changes:
                mutate(value, 'item', {'id': ITEM, **changes}, TODAY)
            pay(value, 4000)
            self.assertEqual(self.row(value)['status'], 'Paid')

    def test_undo_reopens_the_bill(self):
        value = state()
        before = deepcopy(value)
        pay(value, 8500)
        event = value['items'][0]['payments'][0]
        mutate(value, 'quick-item', {'id': ITEM, 'operation': 'undo-paid', 'payment_id': event['id']}, TODAY)
        self.assertEqual(value, before)

    def test_raising_the_plan_after_paying_reopens_the_bill_but_moving_it_does_not(self):
        value = state()
        pay(value, 8500)
        plan = {'id': ITEM, 'planned_on': '2026-12-14', 'due_on': '2026-12-15', 'planned': 10000, 'minimum': 4000,
                'source_status': 'Planned'}
        mutate(value, 'item', plan, TODAY)
        self.assertTrue(self.row(value)['settled'])
        mutate(value, 'item', {**plan, 'planned': 15000}, TODAY)
        self.assertEqual((self.row(value)['settled'], self.row(value)['remaining']), (False, 6500))

    def test_a_bill_cannot_be_paid_twice_by_accident(self):
        value = state()
        pay(value, 8500)
        with self.assertRaisesRegex(ValueError, 'already marked paid'):
            pay(value, 8500)

    def test_payment_date_defaults_to_today_and_cannot_be_in_the_future(self):
        value = state()
        with self.assertRaisesRegex(ValueError, 'today or an earlier date'):
            pay(deepcopy(value), 8500, date='2026-12-12')
        other = deepcopy(value)
        pay(other, 8500, date='2026-12-10')
        self.assertEqual(other['items'][0]['payments'][0]['date'], '2026-12-10')
        pay(value, 8500)
        self.assertEqual(value['items'][0]['payments'][0]['date'], '2026-12-11')
        for amount in (0, -5, None, 85.5):
            with self.assertRaises(ValueError):
                pay(state(), amount)

    def test_logging_spending_leaves_the_rest_of_an_expense_budget_open(self):
        food = bill('food', typical=20000, minimum=None, due_day=None, planned_day=15, expense=True)
        value = state(food)
        identifier = self.row(value)['id']
        pay(value, 5000, identifier)
        self.assertEqual((self.row(value)['settled'], self.row(value)['remaining']), (False, 15000))

    def test_backups_keep_a_short_payment_marked_paid(self):
        value = state()
        pay(value, 8500)
        restored = read_backup(json.dumps(backup_document(value, '2026-12-11')).encode())
        self.assertTrue(self.row(restored)['settled'])
