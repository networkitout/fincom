import json
from datetime import date, datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from fincom.backup import read_backup
from fincom.data import Conflict, Store, empty, mutate, subject
from fincom.planning import (add_months, bill_reviews, dashboard, future_income_plan, monthly_interest, payoff_plan,
                             strategy_export)


TODAY = date(2026, 12, 6)


def bill(identifier, due, *, amount=10000, autopay='unknown'):
    return {'id': identifier, 'name': identifier, 'due_day': due, 'planned_day': due, 'typical': amount,
            'minimum': amount, 'scope': 'paycheck', 'movable': False, 'category': 'Credit card',
            'autopay': autopay, 'active': True, 'starts_on': '2026-11-01', 'notes': ''}


def card(identifier, balance, apr, *, minimum=None, bill_id=None, promos=(), kind='revolving', as_of='2026-12-01'):
    return {'id': identifier, 'name': identifier, 'kind': kind, 'scope': 'paycheck', 'bill_id': bill_id, 'apr': apr,
            'apr_verified': True, 'regular': None, 'minimum': minimum, 'cadence': 'Monthly', 'active': True,
            'notes': '', 'promos': list(promos),
            'history': [] if balance is None else [{'date': as_of, 'amount': balance, 'source': '', 'notes': ''}]}


def promo(identifier, expires, *, apr=0, remaining=None, deferred='no'):
    return {'id': identifier, 'label': identifier, 'apr': apr, 'expires': expires, 'remaining': remaining,
            'status': 'confirmed', 'deferred': deferred, 'original': None, 'notes': ''}


def state():
    value = empty(TODAY)
    value['settings'].update(anchor='2026-12-11', cadence=14, income=180000)
    return value


class AutopayTest(TestCase):
    def test_autopay_is_assumed_paid_after_its_date_and_keeps_period_outflow(self):
        value = state()
        value['bills'] = [bill('auto', 3, autopay='yes'), bill('manual', 3), bill('later', 9, autopay='yes')]
        value['settings']['anchor'] = '2026-11-27'
        period = dashboard(value, TODAY, 0)['selected']
        rows = {row['name']: row for row in period['items']}
        self.assertEqual((rows['auto']['status'], rows['auto']['assumed'], rows['auto']['remaining']),
                         ('Autopay assumed', 10000, 0))
        self.assertEqual(rows['manual']['status'], 'Past due · verify')
        self.assertEqual(rows['later']['assumed'], 0)
        self.assertEqual(period['outflow'], 30000)
        self.assertEqual(period['assumed'], 10000)
        self.assertEqual([row['id'] for row in bill_reviews(value, TODAY)], ['manual@2026-11', 'manual@2026-12'])
        export = strategy_export(value, TODAY)
        exported = [row for p in export['paychecks'] for row in p['items'] if row['assumed_autopay']]
        self.assertEqual(len(exported), 1)

    def test_flagging_or_logging_replaces_the_autopay_assumption(self):
        value = state()
        value['bills'] = [bill('auto', 3, autopay='yes')]
        identifier = 'auto@2026-12'
        mutate(value, 'item', {'id': identifier, 'planned_on': '2026-12-03', 'due_on': '2026-12-03', 'planned': 10000,
                               'minimum': 10000, 'source_status': 'Needs verification'}, TODAY)
        self.assertEqual(bill_reviews(value, TODAY)[0]['status'], 'Past due · verify')
        mutate(value, 'item', {'id': identifier, 'planned_on': '2026-12-03', 'due_on': '2026-12-03', 'planned': 10000,
                               'minimum': 10000, 'source_status': 'Planned'}, TODAY)
        mutate(value, 'payment', {'id': identifier, 'date': '2026-12-03', 'amount': 4000}, TODAY)
        row = dashboard(value, TODAY, -1)['periods'][1]
        self.assertEqual(row['assumed'], 0)

    def test_assumed_autopay_after_a_snapshot_lowers_the_projected_balance(self):
        value = state()
        value['bills'] = [bill('cardbill', 3, amount=20000, autopay='yes')]
        value['debts'] = [card('visa', 500000, 2000, bill_id='cardbill', as_of='2026-12-01')]
        plan = future_income_plan(value, TODAY)
        self.assertEqual(plan['logged_since_snapshot'], 20000)
        self.assertEqual(payoff_plan(value, TODAY, 0)['accounts'][0]['balance'], 480000)


class HistoryTest(TestCase):
    def test_every_save_keeps_the_prior_version_and_revert_is_itself_undoable(self):
        with TemporaryDirectory() as temp:
            store = Store(Path(temp) / 'fincom.sqlite3', TODAY)
            first = store.read()
            first['settings']['income'] = 100
            store.write(0, first, action='import')
            second = store.read()
            second['bills'].append(bill('power', 5))
            store.write(1, second, action='bill', subject=subject(second, {'name': 'power'}))
            self.assertEqual([(row['revision'], row['action'], row['subject']) for row in store.history()],
                             [(1, 'bill', 'power')])
            label, before = store.version(1)
            self.assertEqual((label, before['bills']), ('power', []))
            store.write(2, before, action='revert:bill', subject=label)
            self.assertEqual(store.read()['bills'], [])
            self.assertEqual(store.version(2)[1]['bills'][0]['id'], 'power')
            with self.assertRaises(Conflict):
                store.write(2, before)

    def test_history_is_trimmed_and_daily_backups_restore(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp) / 'backups'
            store = Store(Path(temp) / 'fincom.sqlite3', TODAY, backup_dir=folder)
            moment = datetime(2026, 12, 6, 9, tzinfo=timezone.utc)
            for revision in range(60):
                current = store.read()
                current['settings']['income'] = revision
                store.write(revision, current, action='settings', now=moment)
            self.assertEqual(len(store.history()), 50)
            self.assertIsNone(store.version(5))
            files = sorted(folder.iterdir())
            self.assertEqual([file.name for file in files], ['fincom-auto-2026-12-06.json'])
            saved = read_backup(files[0].read_bytes())
            self.assertEqual(saved['settings']['income'], 0)
            for offset in range(35):
                current = store.read()
                store.write(current['revision'], current, now=moment.replace(day=1, month=1, year=2027 + offset))
            self.assertEqual(len(list(folder.glob('fincom-auto-*.json'))), 30)

    def test_subject_names_generated_items_and_promos(self):
        value = state()
        value['bills'] = [bill('water', 5)]
        value['debts'] = [card('visa', 1000, 1000)]
        self.assertEqual(subject(value, {'id': 'water@2026-12'}), 'water')
        self.assertEqual(subject(value, {'debt_id': 'visa', 'id': 'p1'}), 'visa')
        self.assertEqual(subject(value, []), '')


class PayoffTest(TestCase):
    def test_strategies_rank_by_interest_and_rollover_beats_minimums(self):
        value = state()
        value['settings']['extra'] = 20000
        value['debts'] = [card('small', 100000, 1500, minimum=5000), card('costly', 400000, 2900, minimum=12000),
                          card('unknown', None, 2000)]
        plan = payoff_plan(value, TODAY)
        self.assertEqual(plan['default_extra'], round(20000 * 365.25 / 14 / 12))
        self.assertEqual(plan['excluded']['unknown_balance'], ['unknown'])
        result = {row['key']: row for row in plan['strategies']}
        self.assertEqual(result['avalanche']['order'][0]['name'], 'costly')
        self.assertEqual(result['snowball']['order'][0]['name'], 'small')
        self.assertLess(result['avalanche']['interest'], result['snowball']['interest'])
        self.assertLess(result['avalanche']['months'], plan['baseline']['months'])
        self.assertEqual(plan['recommended'], 'avalanche')
        avalanche = result['avalanche']
        self.assertEqual(avalanche['total_paid'], 500000 + avalanche['interest'])
        self.assertEqual(avalanche['series'][0], 500000)
        self.assertEqual(avalanche['series'][-1], 0)

    def test_promo_deadline_clears_a_deferred_balance_that_avalanche_misses(self):
        value = state()
        value['debts'] = [
            card('deferred', 300000, 2999, minimum=3500,
                 promos=[promo('store plan', '2027-06-15', remaining=300000, deferred='yes')]),
            card('standard', 300000, 2400, minimum=9000),
        ]
        plan = payoff_plan(value, TODAY, 60000)
        result = {row['key']: row for row in plan['strategies']}
        self.assertEqual(result['promo']['promo_misses'], [])
        missed = result['avalanche']['promo_misses']
        self.assertEqual(len(missed), 1)
        self.assertGreater(missed[0]['charged'], 0)
        self.assertLess(result['promo']['interest'], result['avalanche']['interest'])
        self.assertEqual(plan['recommended'], 'promo')

    def test_assumptions_are_reported_and_estimated_minimums_cover_interest(self):
        value = state()
        value['debts'] = [card('no apr', 250000, None),
                          card('two promos', 200000, 2500, minimum=4000,
                               promos=[promo('a', '2027-08-01'), promo('b', '2027-12-01'), promo('old', '2026-01-01')]),
                          card('loan', 900000, 1200, kind='installment', minimum=30000)]
        plan = payoff_plan(value, TODAY, None)
        accounts = {row['name']: row for row in plan['accounts']}
        self.assertNotIn('loan', accounts)
        self.assertTrue(accounts['no apr']['apr_assumed'] and accounts['no apr']['minimum_estimated'])
        self.assertEqual([p['balance'] for p in accounts['two promos']['promos']], [100000, 100000])
        self.assertTrue(all(p['balance_assumed'] for p in accounts['two promos']['promos']))
        self.assertEqual(plan['excluded']['lapsed_promos'], ['two promos: old'])
        self.assertTrue(plan['baseline']['complete'])
        with_loans = payoff_plan(value, TODAY, 0, include_installment=True)
        self.assertIn('loan', {row['name'] for row in with_loans['accounts']})

    def test_payments_that_never_cover_interest_stop_the_projection(self):
        value = state()
        value['debts'] = [card('loan', 1000000, 3600, kind='installment', minimum=1000)]
        plan = payoff_plan(value, TODAY, 0, include_installment=True)
        self.assertFalse(plan['baseline']['complete'])
        self.assertIsNone(plan['recommended'])
        self.assertLess(len(plan['baseline']['series']), 200)

    def test_math_helpers(self):
        self.assertEqual(add_months(date(2027, 1, 31), 1), date(2027, 2, 28))
        self.assertEqual(add_months(date(2026, 12, 6), 14), date(2028, 2, 6))
        self.assertEqual(monthly_interest(120000, 1200), 1200)
        self.assertEqual(monthly_interest(-5, 1200), 0)
        self.assertEqual(json.loads(json.dumps(payoff_plan(state(), TODAY)))['strategies'], [])


def income_source(identifier, kind='contract', dates=(), *, available=(500000, 600000), count=(2, 3), share=5000):
    return {'id': identifier, 'name': identifier, 'kind': kind, 'gross_low': 1000000, 'gross_high': 1000000,
            'count_low': count[0], 'count_high': count[1], 'bonus_rate': None, 'available_low': available[0],
            'available_high': available[1], 'debt_share': share, 'active': True, 'dates': list(dates)}


class PayoffIncomeTest(TestCase):
    def setUp(self):
        self.value = state()
        self.value['debts'] = [card('big', 1500000, 2400, minimum=30000), card('small', 300000, 1800, minimum=9000)]
        self.value['future_income']['sources'] = [
            income_source('contract', dates=['2027-01-30', '2027-07-30', '2027-11-30']),
            income_source('undated'),
        ]

    def test_lower_estimate_keeps_the_lower_yearly_count_and_amount(self):
        from fincom.planning import income_deposits
        low, missing = income_deposits(self.value, TODAY, 'low')
        self.assertEqual([(row['date'], row['amount']) for row in low], [('2027-01-30', 250000), ('2027-07-30', 250000)])
        self.assertEqual(missing, ['undated'])
        high, _ = income_deposits(self.value, TODAY, 'high')
        self.assertEqual([row['amount'] for row in high], [300000] * 3)
        repeated, _ = income_deposits(self.value, TODAY, 'low', repeat=True)
        self.assertEqual([row['date'] for row in repeated[2:4]], ['2028-01-30', '2028-07-30'])
        self.assertTrue(repeated[2]['repeated'] and not repeated[0]['repeated'])

    def test_deposits_land_in_the_month_after_they_arrive_and_speed_up_payoff(self):
        from fincom.planning import deposit_month
        self.assertEqual(deposit_month(TODAY, '2026-12-06'), 1)
        self.assertEqual(deposit_month(TODAY, '2027-01-06'), 1)
        self.assertEqual(deposit_month(TODAY, '2027-01-07'), 2)
        self.assertEqual(deposit_month(TODAY, '2027-01-30'), 2)
        without = payoff_plan(self.value, TODAY, 20000)
        plan = payoff_plan(self.value, TODAY, 20000, income='low')
        for row, before in zip(plan['strategies'], without['strategies']):
            self.assertEqual(row['without_income']['interest'], before['interest'])
            self.assertLess(row['interest'], before['interest'])
            self.assertLess(row['months'], before['months'])
            self.assertEqual(row['income_used'], 500000)
            self.assertEqual(row['total_paid'], 1800000 + row['interest'])
        avalanche = plan['strategies'][0]
        self.assertEqual(avalanche['series'][1] - avalanche['series'][2] > 250000, True)
        self.assertEqual(plan['income']['by_month'], {2: 250000, 8: 250000})
        self.assertEqual(plan['baseline'], without['baseline'])

    def test_income_after_payoff_is_not_counted_as_used(self):
        self.value['debts'] = [card('tiny', 5000, 2000, minimum=10000)]
        plan = payoff_plan(self.value, TODAY, 0, income='high')
        self.assertEqual(plan['strategies'][0]['income_used'], 0)
        self.assertEqual(plan['income']['deposits'], [])
