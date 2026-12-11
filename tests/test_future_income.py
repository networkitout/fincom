import json
from datetime import date
from unittest import TestCase

from fincom.backup import make_backup, read_backup
from fincom.data import empty, mutate
from fincom.planning import dashboard, future_income_plan, strategy_export


TODAY = date(2026, 12, 6)


class FutureIncomeTest(TestCase):
    def setUp(self):
        self.state = empty(TODAY)
        self.state['settings'].update(anchor='2026-12-11', income=220000, extra=25000)
        self.state['debts'].append({
            'id': 'card', 'name': 'Card', 'kind': 'revolving', 'scope': 'paycheck', 'bill_id': None,
            'apr': 1900, 'apr_verified': True, 'regular': None, 'cadence': 'Monthly', 'active': True,
            'history': [{'date': '2026-12-06', 'amount': 4_000_000, 'source': 'Manual update', 'notes': ''}],
            'notes': '', 'promos': [],
        })

    def source(self, kind='contract', **options):
        payload = {'kind': kind, 'name': 'Example source', 'active': True}
        if kind == 'contract':
            payload.update(gross_low=600000, gross_high=800000, count_low=2, count_high=3)
        else:
            payload['bonus_rate'] = 1000
        mutate(self.state, 'income-source', {**payload, **options}, TODAY)

    def test_uncertain_gross_stays_out_of_the_bill_schedule_and_debt_estimate(self):
        original = dashboard(self.state, TODAY)
        self.source()
        self.source('bonus')
        forecast = future_income_plan(self.state, TODAY)
        self.assertEqual(forecast['gross'], [1_200_000, 2_400_000])
        self.assertEqual(forecast['gross_missing'], 1)
        self.assertEqual(forecast['contribution_missing'], 2)
        self.assertIsNone(forecast['added'])
        self.assertEqual(dashboard(self.state, TODAY), original)

    def test_annual_comparison_uses_only_selected_cash_and_keeps_salary_private_in_export(self):
        mutate(self.state, 'salary', {'salary': 10_000_000}, TODAY)
        self.source(available_low=400000, available_high=500000, debt_share=5000, name='Private contract')
        self.source('bonus', available_low=700000, available_high=800000, debt_share=5000)
        forecast = future_income_plan(self.state, TODAY)
        self.assertEqual(forecast['gross'], [2_200_000, 3_400_000])
        self.assertEqual(forecast['added'], [750000, 1150000])
        self.assertEqual([s['gross_per_payment'] for s in forecast['sources']],
                         [[600000, 800000], [1_000_000, 1_000_000]])
        self.assertEqual(forecast['deposits'], [])
        self.assertEqual(forecast['baseline'], 650000)
        self.assertEqual(forecast['baseline_remaining'], 3350000)
        self.assertEqual(forecast['scenario_remaining'], [2600000, 2200000])
        self.assertEqual(forecast['equivalent_paychecks'], [30.0, 46.0])
        export = strategy_export(self.state, TODAY)['future_income_scenarios']
        self.assertEqual(export['sources'][0]['label'], 'Future income 1')
        self.assertNotIn('salary', export)
        self.assertNotIn('Private contract', json.dumps(export))

    def test_source_ranges_reject_invalid_cash_and_salary_change_flags_bonus(self):
        with self.assertRaisesRegex(ValueError, 'matching gross'):
            self.source(available_low=610000, debt_share=10000)
        with self.assertRaisesRegex(ValueError, 'low value first'):
            self.source(count_low=4)
        mutate(self.state, 'salary', {'salary': 10_000_000}, TODAY)
        self.source('bonus', available_low=800000, debt_share=10000)
        self.assertEqual(future_income_plan(self.state, TODAY)['added'], [800000, 800000])
        mutate(self.state, 'salary', {'salary': 7_000_000}, TODAY)
        reforecast = future_income_plan(self.state, TODAY)
        self.assertEqual(reforecast['sources'][0]['needs'], 'review')
        self.assertIsNone(reforecast['added'])

    def test_full_backup_keeps_income_and_old_backup_gets_empty_income_plan(self):
        mutate(self.state, 'salary', {'salary': 10_000_000}, TODAY)
        self.source()
        backup = make_backup(self.state, TODAY.isoformat())
        self.assertEqual(read_backup(json.dumps(backup).encode())['future_income'], self.state['future_income'])
        del backup['workspace']['future_income']
        self.assertEqual(read_backup(json.dumps(backup).encode())['future_income'], {'salary': None, 'sources': []})

    def test_dated_target_respects_deadline_and_payday_overrides(self):
        self.source(available_low=400000, available_high=500000, debt_share=5000)
        source = self.state['future_income']['sources'][0]
        original = dashboard(self.state, TODAY)
        mutate(self.state, 'income-dates', {'id': source['id'], 'dates':
               ['2026-12-05', '2026-12-06', '2026-12-24', '2026-12-25']}, TODAY)
        mutate(self.state, 'income-goal', {'date': '2026-12-24', 'balance': 3_499_999}, TODAY)
        self.assertEqual(dashboard(self.state, TODAY), original)
        mutate(self.state, 'payday', {'nominal': '2026-12-25', 'date': '2026-12-24'}, TODAY)
        plan = future_income_plan(self.state, TODAY)
        self.assertEqual([row['payday'] for row in plan['deposits']], ['2026-11-27', '2026-12-24', '2026-12-24'])
        goal = plan['goal']
        self.assertEqual((goal['paychecks'], goal['scheduled_count'], goal['dated_debt']), (2, 2, 400000))
        self.assertEqual((goal['required_per_paycheck'], goal['gap']), (50001, 50001))
        self.assertEqual(plan['added'], [400000, 750000])
        mutate(self.state, 'income-source', {**source, 'name': 'Private edited source'}, TODAY)
        exported = strategy_export(self.state, TODAY)['future_income_scenarios']
        self.assertEqual(len(exported['deposits']), 3)
        self.assertNotIn('Private edited', json.dumps(exported))
        self.assertNotIn(source['id'], json.dumps(exported))
        backup = make_backup(self.state, TODAY.isoformat())
        self.assertEqual(read_backup(json.dumps(backup).encode())['future_income'], self.state['future_income'])

    def test_regular_payments_roll_forward_each_card_and_only_count_unpaid_plans(self):
        card = self.state['debts'][0]
        card['bill_id'] = 'linked'
        card['history'][0].update(date='2026-12-04', amount=80_000)
        bill = {'id': 'linked', 'name': 'Card bill', 'scope': 'paycheck', 'category': 'Credit card',
                'typical': 10_000, 'minimum': 8_000, 'due_day': 11, 'planned_day': 11,
                'autopay': 'yes', 'active': True, 'starts_on': '2026-11-01'}
        self.state['bills'] = [bill, {**bill, 'id': 'unrelated'}]
        self.state['debts'].append({**card, 'id': 'another', 'bill_id': None,
                                    'history': [{**card['history'][0], 'amount': 50_000}]})
        for day, amount in [('2026-12-04', 1000), ('2026-12-05', 2000)]:
            mutate(self.state, 'payment', {'id': 'linked@2026-12', 'date': day, 'amount': amount}, TODAY)
        mutate(self.state, 'income-goal', {'date': '2026-12-11', 'balance': 0}, TODAY)
        plan = future_income_plan(self.state, TODAY)
        self.assertEqual(plan['logged_since_snapshot'], 2000)
        self.assertEqual(plan['starting_balance'], 128_000)
        self.assertEqual(plan['goal']['regular_payments'], 7000)
        self.assertEqual(plan['goal']['required_per_paycheck'], 121_000)
        self.assertEqual(plan['goal']['gap'], 96_000)
        self.assertEqual(plan['regular_payments'], 78_000)
        self.assertEqual(plan['regular_remaining'], 50_000)

        self.state['settings']['extra'] = None
        self.source(available_low=1000, debt_share=10000)
        self.assertEqual(future_income_plan(self.state, TODAY)['income_only_remaining'], [48_000, 47_000])
        mutate(self.state, 'income-goal', {'date': '2026-12-10', 'balance': 0}, TODAY)
        self.assertEqual(future_income_plan(self.state, TODAY)['goal']['regular_payments'], 0)

    def test_optional_inputs_and_zero_payday_target(self):
        self.source()
        source = self.state['future_income']['sources'][0]
        mutate(self.state, 'income-dates', {'id': source['id'], 'dates': [TODAY.isoformat()]}, TODAY)
        mutate(self.state, 'income-goal', {'date': TODAY.isoformat(), 'balance': 0}, TODAY)
        mutate(self.state, 'paycheck-extra', {'extra': None}, TODAY)
        goal = future_income_plan(self.state, TODAY)['goal']
        self.assertEqual((goal['incomplete'], goal['dated_debt'], goal['gap']), (1, 0, 4_000_000))
        self.assertEqual(goal['scheduled_count'], 1)
        self.assertIsNone(goal['required_per_paycheck'])
        self.assertTrue(future_income_plan(self.state, date(2026, 12, 7))['goal']['expired'])
        mutate(self.state, 'income-source', {**source, 'active': False}, TODAY)
        self.assertEqual(future_income_plan(self.state, TODAY)['deposits'], [])
        self.state['debts'].clear()
        self.assertIsNone(future_income_plan(self.state, TODAY)['goal']['gap'])
        with self.assertRaises(ValueError):
            mutate(self.state, 'income-goal', {'date': None, 'balance': 0}, TODAY)
        with self.assertRaises(ValueError):
            mutate(self.state, 'income-dates', {'id': source['id'], 'dates': ['2027-02-31']}, TODAY)
        mutate(self.state, 'income-goal', {'date': None, 'balance': None}, TODAY)
        self.assertIsNone(future_income_plan(self.state, TODAY)['goal'])
