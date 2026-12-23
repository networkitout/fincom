import json
from copy import deepcopy
from datetime import date
from unittest import TestCase

from fincom.backup import make_backup, read_backup
from fincom.data import empty, mutate
from fincom.planning import dashboard, latest_balance, payoff_accounts, regular_payment, schedule, strategy_export


TODAY = date(2026, 12, 17)


def workspace():
    state = empty(TODAY)
    state['settings']['income'] = 315000
    for label, amount, budget in [('Travel', 350000, 12000), ('Blue', 270000, 9500), ('Everyday', 190000, 8500)]:
        mutate(state, 'bill', dict(name=label, category='Credit card', scope='paycheck', active=True, due_day=22,
                                   planned_day=22, minimum=4000, typical=budget, autopay='no', movable=False), TODAY)
        mutate(state, 'debt', dict(name=label, kind='revolving', active=True, apr=2499, apr_verified=True,
                                   bill_id=state['bills'][-1]['id'], minimum=4000, regular=budget, cadence='Monthly',
                                   balance=amount, balance_date='2026-12-12'), TODAY)
    return state


def batch(state):
    return dict(name='Sample Loan', date=TODAY.isoformat(), apr=1299, principal=600000,
                fee=15000, monthly=14820, first_due='2027-01-11', notes='Posted with lender',
                payments=[dict(card_id=state['debts'][0]['id'], before=350000, paid=350000),
                          dict(card_id=state['debts'][1]['id'], before=270000, paid=190000)])


class ConsolidationTest(TestCase):
    def setUp(self):
        self.state = workspace()
        self.payload = batch(self.state)

    def post(self, **changes):
        mutate(self.state, 'consolidate', {**self.payload, **changes}, TODAY)

    def test_mixed_payments_change_debt_once_and_preserve_income(self):
        self.post()
        state = self.state
        first, partial, untouched, loan = state['debts']
        self.assertEqual([latest_balance(d)['amount'] for d in state['debts']], [0, 80000, 190000, 600000])
        self.assertEqual(first['history'][0]['amount'], 350000)
        bills = {bill['id']: bill for bill in state['bills']}
        self.assertEqual([regular_payment(d, bills) for d in (first, partial, untouched)], [0, 9500, 8500])
        self.assertTrue(first['active'])
        self.assertEqual([b['minimum'] for b in state['bills']], [0, 4000, 4000, 14820])
        self.assertEqual(loan['bill_id'], state['bills'][-1]['id'])
        self.assertEqual(loan['kind'], 'installment')
        self.assertEqual(loan['apr'], 1299)
        period = dashboard(state, TODAY, 0)['selected']
        self.assertEqual((period['outflow'], period['income'], period['headroom']), (18000, 315000, 297000))
        other = [item for item in period['items'] if item['scope'] == 'external']
        self.assertEqual(sum(item['paid'] for item in other), 540000)
        self.assertTrue(all(item['settled'] for item in other))
        with self.assertRaises(ValueError):
            mutate(state, 'remove-plan', {'id': other[0]['id']}, TODAY)
        self.assertEqual([(p['before'], p['after']) for p in state['consolidations'][0]['periods']],
                         [(30000, 18000), (0, 14820), (30000, 18000), (0, 0)])
        accounts, _ = payoff_accounts(state, TODAY, True)
        self.assertEqual(sum(a['balance'] for a in accounts), 870000)
        export = json.dumps(strategy_export(state, TODAY))
        for private in ('Travel', 'Blue', 'Sample Loan', 'Posted with lender'):
            self.assertNotIn(private, export)

    def test_prior_payments_remain_and_unpaid_saved_plans_clear(self):
        bill = self.state['bills'][0]['id']
        mutate(self.state, 'quick-item', {'id': bill + '@2026-12', 'operation': 'paid', 'amount': 5000}, TODAY)
        mutate(self.state, 'item', {'id': bill + '@2027-02', 'planned': 16000, 'minimum': 4000,
                                    'planned_on': '2027-02-22', 'due_on': '2027-02-22',
                                    'source_status': 'Planned'}, TODAY)
        self.post()
        self.assertEqual(self.state['items'][0]['payments'][0]['amount'], 5000)
        self.assertEqual(self.state['items'][1]['planned'], 0)
        self.assertEqual(self.state['items'][1]['minimum'], 0)
        self.assertEqual(dashboard(self.state, TODAY, 0)['selected']['outflow'], 23000)

    def test_partial_paycheck_spending_remains_without_an_extra_minimum(self):
        identifier = self.state['bills'][0]['id'] + '@2026-12'
        mutate(self.state, 'payment', dict(id=identifier, amount=1000, date=TODAY.isoformat()), TODAY)
        self.payload['payments'][0].update(before=349000, paid=349000)
        self.post()
        current = dashboard(self.state, TODAY, 0)['selected']
        self.assertEqual((current['paid'], current['outflow']), (1000, 19000))
        self.assertEqual(next(row for row in current['items'] if row['id'] == identifier)['remaining_min'], 0)

    def test_reusing_existing_source_never_duplicates_principal_or_payment(self):
        self.post()
        loan = deepcopy(self.state['debts'][-1])
        card = self.state['debts'][2]['id']
        later = dict(loan_id=loan['id'], payments=[dict(card_id=card, before=190000, paid=45000)])
        for invalid in [dict(fee=0), dict(principal=650000),
                        dict(payments=[dict(card_id=card, before=190000, paid=45001)]),
                        dict(payments=[dict(card_id=self.state['debts'][1]['id'], before=80000, paid=1)])]:
            with self.assertRaises(ValueError):
                self.post(**{**later, **invalid})
        self.post(**later)
        self.assertEqual(self.state['debts'][-1], loan)
        self.assertEqual(len(self.state['bills']), 4)
        self.assertFalse(self.state['consolidations'][-1]['added_bill'])
        self.assertEqual(latest_balance(self.state['debts'][2])['amount'], 145000)

    def test_existing_unlinked_installment_gets_one_bill(self):
        mutate(self.state, 'debt', dict(name='Loan', kind='installment', scope='paycheck', active=True,
                                       apr=1650, apr_verified=True, cadence='Monthly', balance=550000), TODAY)
        self.post(loan_id=self.state['debts'][-1]['id'])
        self.assertEqual(len(self.state['debts']), 4)
        self.assertEqual(latest_balance(self.state['debts'][-1])['amount'], 550000)
        self.assertEqual(self.state['bills'][-1]['name'], 'Loan')
        self.assertEqual(self.state['bills'][-1]['starts_on'], '2027-01-11')
        rows = schedule(self.state, TODAY, date(2027, 3, 1))
        self.assertEqual([r['due_on'] for r in rows if r['name'] == 'Loan'], ['2027-01-11', '2027-02-11'])

    def test_rejections_do_not_change_workspace(self):
        first, second = self.payload['payments']
        prior = deepcopy(self.state)
        for changes in [dict(date='2026-12-18'), dict(date='2026-12-11'), dict(payments=[]),
                        dict(payments=[first, first]), dict(principal=550000), dict(fee=-1),
                        dict(monthly=0), dict(name='Travel'), dict(payments=[None]),
                        *[dict(payments=[first, {**second, **patch}]) for patch in
                          [dict(paid=0), dict(paid=True), dict(paid=270001), dict(card_id='bad')]]]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.post(**changes)
            self.assertEqual(self.state, prior)

    def test_backup_preserves_receipt_and_rejects_corruption(self):
        self.post()
        backup = make_backup(self.state, TODAY.isoformat())
        self.assertEqual(read_backup(json.dumps(backup).encode()), self.state)
        for patch in [dict(fee=70000), dict(payments=[]), dict(loan_id='missing'), dict(date='bad')]:
            bad = deepcopy(backup)
            bad['workspace']['consolidations'][0].update(patch)
            with self.assertRaises(ValueError):
                read_backup(json.dumps(bad).encode())
