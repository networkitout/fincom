import json
from copy import deepcopy
from datetime import date
from unittest import TestCase

from fincom.backup import read_backup
from fincom.data import backup_document, empty, mutate
from fincom.planning import bill_reviews, dashboard


TODAY = date(2026, 12, 11)
ITEM = 'card@2026-12'


def bill(*, typical=10000, minimum=4000, **extra):
    return {'id': 'card', 'name': 'card', 'due_day': 15, 'planned_day': 15, 'typical': typical, 'minimum': minimum,
            'scope': 'paycheck', 'movable': False, 'category': 'Credit card', 'autopay': 'unknown', 'active': True,
            'starts_on': '2026-11-01', 'notes': '', **extra}


def state(card=None, balance=None, as_of='2026-12-06'):
    value = empty(TODAY)
    value['settings'].update(anchor='2026-12-11', cadence=14, income=180000)
    value['bills'] = [card or bill()]
    if balance is not None:
        value['debts'] = [{'id': 'debt', 'name': 'debt', 'kind': 'revolving', 'scope': 'paycheck', 'bill_id': 'card',
                           'apr': None, 'apr_verified': False, 'regular': None, 'minimum': None, 'cadence': 'Monthly',
                           'active': True, 'notes': '', 'promos': [],
                           'history': [{'date': as_of, 'amount': balance, 'source': '', 'notes': ''}]}]
    return value


def quick(value, operation, today=TODAY, **extra):
    mutate(value, 'quick-item', {'id': ITEM, 'operation': operation, **extra}, today)


def period(value, index=None, today=TODAY):
    return dashboard(value, today, index)['selected']


def row(value, index=None, today=TODAY):
    return next(item for item in period(value, index, today)['items'] if item['bill_id'] == 'card')


class AutomaticSkipTest(TestCase):
    def test_a_zero_plan_is_skipped(self):
        for minimum in (0, None):
            item = row(state(bill(typical=0, minimum=minimum)))
            self.assertEqual((item['skipped'], item['settled'], item['status']), ('auto', True, 'No payment due'))

    def test_an_unknown_amount_is_not_skipped(self):
        item = row(state(bill(typical=None, minimum=None)))
        self.assertEqual((item['skipped'], item['status']), (None, 'Amount needed'))

    def test_a_zero_plan_on_a_card_that_owes_money_is_not_skipped(self):
        self.assertIsNone(row(state(bill(typical=0, minimum=0), balance=50000))['skipped'])

    def test_a_zero_balance_card_is_skipped_and_leaves_the_budget(self):
        for balance in (0, -2500):
            value = state(balance=balance)
            item = row(value)
            self.assertEqual((item['skipped'], item['remaining'], item['remaining_min']), ('auto', 0, 0))
            self.assertEqual((period(value)['outflow'], period(value)['headroom']), (0, 180000))

    def test_a_card_that_owes_money_is_not_skipped(self):
        self.assertIsNone(row(state(balance=1))['skipped'])
        self.assertIsNone(row(state())['skipped'])

    def test_an_old_zero_balance_does_not_hide_a_bill(self):
        self.assertIsNone(row(state(balance=0, as_of='2026-11-13'))['skipped'])
        self.assertEqual(row(state(balance=0, as_of='2026-11-14'))['skipped'], 'auto')
        self.assertIsNone(row(state(balance=0), index=2)['skipped'])

    def test_a_zero_balance_clears_an_unpaid_minimum_from_review(self):
        late = date(2026, 12, 20)
        self.assertTrue(bill_reviews(state(), late))
        value = state(balance=0, as_of='2026-12-18')
        self.assertFalse([item for item in bill_reviews(value, late) if item['due_on'] == '2026-12-15'])
        self.assertFalse(dashboard(value, late)['overdue'])

    def test_autopay_is_not_assumed_for_a_skipped_bill(self):
        value = state(bill(autopay='yes'), balance=0)
        item = row(value, index=0, today=date(2026, 12, 20))
        self.assertEqual((item['skipped'], item['assumed']), ('auto', 0))

    def test_a_skipped_bill_can_still_be_paid(self):
        value = state(balance=0)
        quick(value, 'paid', amount=2500)
        item = row(value)
        self.assertEqual((item['skipped'], item['paid']), (None, 2500))


class ManualSkipTest(TestCase):
    def test_skip_settles_the_bill_without_a_payment(self):
        value = state()
        quick(value, 'skip')
        item = row(value)
        self.assertEqual((item['skipped'], item['settled'], item['status'], item['paid']), ('manual', True, 'Skipped', 0))
        self.assertEqual((item['payments'], period(value)['outflow']), ([], 0))
        self.assertIsNone(item['budget_offer'])
        self.assertEqual(row(value, index=2)['remaining'], 10000)

    def test_undo_restores_the_bill(self):
        value = state()
        before = deepcopy(value)
        quick(value, 'skip')
        quick(value, 'unskip')
        self.assertEqual(value, before)
        with self.assertRaises(ValueError):
            quick(value, 'unskip')

    def test_skipping_the_rest_keeps_what_was_paid(self):
        value = state()
        quick(value, 'paid', amount=3000)
        quick(value, 'skip')
        item = row(value)
        self.assertEqual((item['settled'], item['paid'], item['remaining'], period(value)['outflow']), (True, 3000, 0, 3000))
        self.assertIsNone(item['budget_offer'])

    def test_paying_or_replanning_a_skipped_bill_reopens_it(self):
        value = state()
        quick(value, 'skip')
        paid = deepcopy(value)
        quick(paid, 'paid', amount=10000)
        self.assertEqual((row(paid)['skipped'], row(paid)['status']), (None, 'Paid'))
        mutate(value, 'item', {'id': ITEM, 'planned_on': '2026-12-15', 'due_on': '2026-12-15', 'planned': 12000,
                               'minimum': 4000, 'source_status': 'Planned'}, TODAY)
        self.assertEqual((row(value)['skipped'], row(value)['remaining']), (None, 12000))

    def test_paid_bills_and_expenses_cannot_be_skipped(self):
        value = state()
        quick(value, 'paid', amount=10000)
        with self.assertRaisesRegex(ValueError, 'already'):
            quick(value, 'skip')
        food = state(bill(expense=True, minimum=None, due_day=None))
        with self.assertRaisesRegex(ValueError, 'Done spending'):
            quick(food, 'skip')

    def test_backups_keep_a_skip(self):
        value = state()
        quick(value, 'skip')
        document = backup_document(value, '2026-12-11')
        self.assertEqual(row(read_backup(json.dumps(document).encode()))['skipped'], 'manual')
        document['workspace']['items'][0]['skipped_on'] = 'soon'
        with self.assertRaises(ValueError):
            read_backup(json.dumps(document).encode())
