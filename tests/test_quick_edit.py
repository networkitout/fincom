from copy import deepcopy
from datetime import date
from unittest import TestCase

from fincom.data import empty, mutate
from fincom.planning import dashboard


TODAY = date(2026, 12, 11)


def state():
    value = empty(TODAY)
    value['settings'].update(anchor='2026-12-11', cadence=14, income=180000)
    base = {'scope': 'paycheck', 'movable': True, 'active': True, 'starts_on': '2026-11-01', 'notes': 'Keep me'}
    value['bills'] = [
        {**base, 'id': 'card', 'name': 'Card', 'due_day': 15, 'planned_day': 14, 'typical': 10000, 'minimum': 4000,
         'category': 'Credit card', 'autopay': 'unknown'},
        {**base, 'id': 'food', 'name': 'Food', 'due_day': None, 'planned_day': None, 'typical': 20000, 'minimum': None,
         'category': 'Groceries', 'autopay': 'no', 'movable': False, 'expense': True,
         'every_two_weeks_from': '2026-12-11', 'quarterly_from': None},
    ]
    value['debts'] = [
        {'id': 'debt', 'name': 'Card debt', 'kind': 'revolving', 'scope': 'paycheck', 'bill_id': 'card', 'apr': 2499,
         'apr_verified': True, 'regular': None, 'minimum': None, 'cadence': 'Monthly', 'active': True, 'notes': 'Keep me',
         'promos': [{'id': 'offer', 'label': 'Transfer', 'apr': 0, 'expires': '2027-06-01', 'remaining': 5000,
                     'status': 'unverified', 'deferred': 'no', 'original': 9000, 'notes': ''}],
         'history': [{'date': '2026-12-06', 'amount': 50000, 'source': 'Import', 'notes': 'Keep me'}]},
        {'id': 'loan', 'name': 'Loan', 'kind': 'installment', 'scope': 'payroll', 'bill_id': None, 'apr': None,
         'apr_verified': False, 'regular': 3000, 'minimum': 2500, 'cadence': 'Biweekly pay', 'active': True, 'notes': '',
         'promos': [], 'history': []},
    ]
    return value


def edit(value, kind, identifier, field, new, **extra):
    mutate(value, 'quick-edit', {'kind': kind, 'id': identifier, 'field': field, 'value': new, **extra}, TODAY)


def balance(value, identifier, amount, on='2026-12-11'):
    mutate(value, 'balance', {'id': identifier, 'amount': amount, 'date': on}, TODAY)


class QuickEditTest(TestCase):
    def test_each_edit_changes_only_its_field(self):
        edits = [('bill', 'bills', 0, 'due_day', 20), ('bill', 'bills', 0, 'planned_day', None),
                 ('bill', 'bills', 0, 'minimum', 4500), ('bill', 'bills', 0, 'typical', None),
                 ('bill', 'bills', 0, 'autopay', 'yes'), ('bill', 'bills', 0, 'scope', 'paycheck'),
                 ('expense', 'bills', 1, 'typical', 25000), ('expense', 'bills', 1, 'every_two_weeks_from', '2026-12-25'),
                 ('debt', 'debts', 1, 'minimum', 2600), ('debt', 'debts', 1, 'regular', None),
                 ('debt', 'debts', 0, 'apr_verified', False)]
        for kind, group, index, field, new in edits:
            with self.subTest(kind=kind, field=field):
                value, expected = state(), state()
                expected[group][index][field] = new
                edit(value, kind, expected[group][index]['id'], field, new)
                self.assertEqual(value[group][index], {**value[group][index], **expected[group][index]})

    def test_funding_follows_the_bill_to_its_debt(self):
        value = state()
        edit(value, 'bill', 'card', 'scope', 'external')
        self.assertEqual((value['bills'][0]['scope'], value['debts'][0]['scope']), ('external', 'external'))

    def test_a_linked_debt_minimum_is_saved_on_its_bill(self):
        value = state()
        edit(value, 'debt', 'debt', 'minimum', 5500)
        self.assertEqual((value['bills'][0]['minimum'], value['debts'][0]['minimum']), (5500, None))

    def test_a_linked_debt_and_its_bill_share_one_regular_payment(self):
        value = state()
        edit(value, 'debt', 'debt', 'regular', 12000)
        self.assertEqual((value['bills'][0]['typical'], value['bills'][0]['minimum'], value['debts'][0]['regular']), (12000, 4000, None))
        self.assertEqual(value['debts'][0]['history'], state()['debts'][0]['history'])

    def test_a_new_rate_needs_confirming_again(self):
        value = state()
        edit(value, 'debt', 'debt', 'apr', 2499)
        self.assertTrue(value['debts'][0]['apr_verified'])
        edit(value, 'debt', 'debt', 'apr', 2599)
        self.assertEqual((value['debts'][0]['apr'], value['debts'][0]['apr_verified']), (2599, False))
        edit(value, 'debt', 'debt', 'apr_verified', True)
        self.assertTrue(value['debts'][0]['apr_verified'])

    def test_promo_edits(self):
        value = state()
        edit(value, 'promo', 'offer', 'remaining', 4000, debt_id='debt')
        edit(value, 'promo', 'offer', 'status', 'confirmed', debt_id='debt')
        offer = value['debts'][0]['promos'][0]
        self.assertEqual((offer['remaining'], offer['status'], offer['original']), (4000, 'confirmed', 9000))

    def test_bad_edits_are_refused(self):
        bad = [('bill', 'card', 'name', 'New'), ('bill', 'card', 'id', 'x'), ('bill', 'card', 'due_day', 32),
               ('bill', 'card', 'typical', -1), ('bill', 'card', 'autopay', 'maybe'), ('bill', 'food', 'typical', 100),
               ('expense', 'food', 'typical', None), ('expense', 'food', 'planned_day', 5), ('expense', 'card', 'typical', 100),
               ('expense', 'food', 'every_two_weeks_from', None), ('debt', 'debt', 'history', []), ('debt', 'debt', 'apr', 'x'),
               ('item', 'card', 'planned', 1), ([], 'card', 'typical', 1), ('bill', 'card', ['typical'], 1),
               ('bill', 'missing', 'typical', 1)]
        for kind, identifier, field, new in bad:
            with self.subTest(kind=kind, field=field, new=new), self.assertRaises(ValueError):
                edit(state(), kind, identifier, field, new)
        value = state()
        value['debts'][0]['promos'][0]['expires'] = None
        with self.assertRaisesRegex(ValueError, 'expiration date'):
            edit(value, 'promo', 'offer', 'status', 'confirmed', debt_id='debt')


class BalanceTest(TestCase):
    def test_a_balance_is_added_to_the_history(self):
        value = state()
        balance(value, 'debt', 42000)
        self.assertEqual([(point['date'], point['amount']) for point in value['debts'][0]['history']],
                         [('2026-12-06', 50000), ('2026-12-11', 42000)])
        self.assertEqual(dashboard(value, TODAY)['debt']['revolving'], 42000)

    def test_an_unchanged_balance_is_recorded_on_the_new_date(self):
        value = state()
        balance(value, 'debt', 50000)
        self.assertEqual(value['debts'][0]['history'][-1]['date'], '2026-12-11')

    def test_saving_twice_on_a_date_replaces_the_balance(self):
        value = state()
        balance(value, 'debt', 42000)
        balance(value, 'debt', 41000)
        self.assertEqual([point['amount'] for point in value['debts'][0]['history']], [50000, 41000])

    def test_zero_and_credit_balances(self):
        value = state()
        balance(value, 'debt', 0)
        balance(value, 'loan', -2500, '2026-12-01')
        self.assertEqual((value['debts'][0]['history'][-1]['amount'], value['debts'][1]['history'][-1]['amount']), (0, -2500))

    def test_bad_balances_are_refused(self):
        for amount, on in ((None, '2026-12-11'), ('5', '2026-12-11'), (500, '2026-12-12'), (500, 'soon')):
            value = state()
            before = deepcopy(value)
            with self.subTest(amount=amount, on=on), self.assertRaises(ValueError):
                balance(value, 'debt', amount, on)
            self.assertEqual(value, before)
