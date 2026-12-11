import json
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


def plan(identifier, due, *, planned=10000, minimum=4000, **extra):
    return {'id': identifier, 'bill_id': 'card', 'name': 'card', 'category': 'Credit card', 'scope': 'paycheck',
            'due_on': due, 'planned_on': due, 'planned': planned, 'minimum': minimum, 'source_status': 'Draft',
            'notes': '', 'payments': [], 'covers_cycle': True, 'cycle': due[:7], **extra}


def state(*bills, items=()):
    value = empty(TODAY)
    value['settings'].update(anchor='2026-12-11', cadence=14, income=180000)
    value['bills'] = list(bills) or [bill()]
    value['items'] = list(items)
    return value


def pay(value, amount, identifier=ITEM, **extra):
    mutate(value, 'quick-item', {'id': identifier, 'operation': 'paid', 'amount': amount, **extra}, TODAY)


def answer(value, operation, amount=None, identifier=ITEM):
    mutate(value, 'budget-offer', {'id': identifier, 'operation': operation, 'amount': amount}, TODAY)


def row(value, index=None, identifier=ITEM):
    return next(item for item in dashboard(value, TODAY, index)['selected']['items'] if item['id'] == identifier)


def saved(value, identifier):
    return next(item for item in value['items'] if item['id'] == identifier)


class BudgetOfferTest(TestCase):
    def test_a_different_payment_offers_its_amount_for_the_future(self):
        for amount in (8500, 12500):
            value = state()
            pay(value, amount)
            self.assertEqual(row(value)['budget_offer'], {'amount': amount, 'current': 10000})

    def test_no_offer_when_nothing_would_change(self):
        value = state()
        self.assertIsNone(row(value)['budget_offer'])
        pay(value, 10000)
        self.assertIsNone(row(value)['budget_offer'])
        partial = state()
        pay(partial, 3000)
        self.assertIsNone(row(partial)['budget_offer'])

    def test_no_offer_for_one_time_items_archived_bills_or_old_payments(self):
        once = state(items=[plan('once', '2026-12-15', bill_id=None, covers_cycle=False)])
        pay(once, 8500, 'once')
        self.assertIsNone(row(once, identifier='once')['budget_offer'])
        archived = state()
        pay(archived, 8500)
        archived['bills'][0]['active'] = False
        self.assertIsNone(row(archived)['budget_offer'])
        old = state()
        pay(old, 8500, date='2026-11-20')
        self.assertIsNone(row(old)['budget_offer'])

    def test_no_offer_when_one_due_date_is_split_across_plans(self):
        value = state(items=[plan('half', '2026-12-15', planned=5000), plan('rest', '2026-12-15', planned=5000)])
        pay(value, 6000, 'half')
        self.assertIsNone(row(value, identifier='half')['budget_offer'])

    def test_update_changes_the_bill_and_upcoming_unpaid_plans_only(self):
        value = state(items=[
            plan('jan', '2027-01-15'), plan('feb', '2027-02-15', minimum=9000), plan('late', '2026-12-04', cycle='2026-11'),
            plan('mar', '2027-03-15', payments=[{'id': 't', 'date': '2026-12-10', 'amount': 10000, 'notes': ''}]),
            plan('apr', '2027-04-15', plan_removed=True, removed_on='2026-12-01'),
            plan('split1', '2027-05-15'), plan('split2', '2027-05-15'),
        ])
        pay(value, 8500)
        answer(value, 'update', 8500)
        self.assertEqual(value['bills'][0]['typical'], 8500)
        self.assertEqual({key: saved(value, key)['planned'] for key in ('jan', 'feb', 'late', 'mar', 'apr', 'split1', 'split2')},
                         {'jan': 8500, 'feb': 9000, 'late': 10000, 'mar': 10000, 'apr': 10000, 'split1': 10000, 'split2': 10000})
        self.assertIsNone(row(value)['budget_offer'])
        self.assertEqual(row(value)['paid'], 8500)
        june = next(item for item in dashboard(value, TODAY, 13)['selected']['items'] if item['id'] == 'card@2027-06')
        self.assertEqual(june['planned'], 8500)

    def test_update_keeps_the_statement_minimum_as_the_floor(self):
        value = state(bill(minimum=9000), items=[plan(ITEM, '2026-12-15', minimum=4000)])
        pay(value, 8500)
        self.assertEqual(row(value)['budget_offer'], {'amount': 9000, 'current': 10000})
        answer(value, 'update', 9000)
        self.assertEqual((value['bills'][0]['typical'], value['bills'][0]['minimum']), (9000, 9000))
        self.assertIsNone(row(value)['budget_offer'])

    def test_a_bill_without_a_budget_can_take_its_first_one(self):
        value = state(bill(typical=None, minimum=None))
        pay(value, 3250)
        self.assertEqual(row(value)['budget_offer'], {'amount': 3250, 'current': None})
        answer(value, 'update', 3250)
        self.assertEqual(value['bills'][0]['typical'], 3250)

    def test_keep_hides_the_offer_until_another_payment(self):
        value = state()
        pay(value, 8500)
        answer(value, 'keep')
        self.assertIsNone(row(value)['budget_offer'])
        self.assertEqual(value['bills'][0]['typical'], 10000)
        restored = read_backup(json.dumps(backup_document(value, '2026-12-11')).encode())
        self.assertIsNone(row(restored)['budget_offer'])
        mutate(value, 'payment', {'id': ITEM, 'amount': 500, 'date': '2026-12-11'}, TODAY)
        self.assertEqual(row(value)['budget_offer'], {'amount': 9000, 'current': 10000})

    def test_a_stale_or_missing_offer_is_refused(self):
        value = state()
        pay(value, 8500)
        with self.assertRaisesRegex(ValueError, 'changed'):
            answer(value, 'update', 8400)
        answer(value, 'update', 8500)
        for operation in ('update', 'keep'):
            with self.assertRaisesRegex(ValueError, 'changed'):
                answer(value, operation, 8500)

    def test_recurring_expenses_offer_once_spending_is_done(self):
        schedules = [{'planned_day': 14}, {'planned_day': None, 'every_two_weeks_from': '2026-12-14'},
                     {'planned_day': None, 'quarterly_from': '2026-12-14'}]
        for schedule in schedules:
            value = state(bill('food', typical=20000, minimum=None, due_day=None, expense=True,
                               autopay='no', **schedule))
            identifier = dashboard(value, TODAY)['selected']['items'][0]['id']
            pay(value, 15000, identifier)
            self.assertIsNone(row(value, identifier=identifier)['budget_offer'])
            mutate(value, 'expense-close', {'id': identifier, 'closed': True}, TODAY)
            self.assertEqual(row(value, identifier=identifier)['budget_offer'], {'amount': 15000, 'current': 20000})
            before = dict(value['bills'][0])
            answer(value, 'update', 15000, identifier)
            after = value['bills'][0]
            self.assertEqual({k for k in after if after.get(k) != before.get(k)}, {'typical'})
