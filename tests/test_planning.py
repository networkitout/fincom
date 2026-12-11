import json
from copy import deepcopy
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from fincom.backup import make_backup, read_backup
from fincom.data import Conflict, Store, empty, mutate
from fincom.planning import (bill_reviews, dashboard, future_income_plan, period_index, projected_load, review_backlog,
                             schedule, strategy_export)


TODAY = date(2026, 12, 6)


def bill(identifier, due, *, amount=10000, scope='paycheck', movable=False):
    return {
        'id': identifier, 'name': identifier, 'due_day': due, 'planned_day': due,
        'typical': amount, 'minimum': amount, 'scope': scope, 'movable': movable,
        'category': 'Credit card', 'autopay': 'unknown', 'active': True,
        'starts_on': '2026-11-01', 'notes': '',
    }


def state():
    value = empty(TODAY)
    value['settings'].update(anchor='2026-12-11', cadence=14, income=180000)
    return value


class PlanningTest(TestCase):
    def test_payday_starts_the_next_window_and_external_bills_are_excluded(self):
        value = state()
        value['bills'] = [bill('start', 11), bill('last', 24), bill('next', 25), bill('external', 16, scope='external')]
        upcoming = dashboard(value, TODAY)['selected']
        self.assertEqual((upcoming['start'], upcoming['end']), ('2026-12-11', '2026-12-25'))
        self.assertEqual({row['name'] for row in upcoming['items']}, {'start', 'last', 'external'})
        self.assertEqual(upcoming['outflow'], 20000)
        self.assertEqual(upcoming['headroom'], 160000)
        self.assertEqual(period_index(value['settings'], date(2026, 12, 25)), 1)

    def test_holiday_override_moves_the_window_boundary(self):
        value = state()
        value['bills'] = [bill('holiday', 24), bill('prior', 23)]
        mutate(value, 'payday', {'nominal': '2026-12-25', 'date': '2026-12-24', 'income': 200000}, TODAY)
        first = dashboard(value, TODAY, 0)['selected']
        second = dashboard(value, TODAY, 1)['selected']
        self.assertEqual(first['end'], second['start'])
        self.assertEqual([row['name'] for row in first['items']], ['prior'])
        self.assertEqual([row['name'] for row in second['items']], ['holiday'])
        self.assertEqual(second['income'], 200000)
        with self.assertRaises(ValueError):
            mutate(value, 'payday', {'nominal': '2026-12-25', 'date': '2026-12-11'}, TODAY)

    def test_short_month_and_partial_payments_keep_the_plan(self):
        value = state()
        target = bill('month-end', 31, amount=14000)
        target['minimum'] = 9000
        value['bills'] = [target]
        due = date(2027, 2, 28)
        row, = schedule(value, due, date(2027, 3, 1))
        self.assertEqual(row['due_on'], '2027-02-28')
        mutate(value, 'payment', {'id': row['id'], 'date': '2027-02-27', 'amount': 9000}, due)
        planned = dashboard(value, due, period_index(value['settings'], due))['selected']['items']
        self.assertEqual(len(planned), 1)
        self.assertEqual((planned[0]['status'], planned[0]['remaining'], planned[0]['remaining_min']), ('Minimum met', 5000, 0))
        mutate(value, 'payment', {'id': row['id'], 'date': '2027-02-28', 'amount': 5000}, due)
        self.assertEqual(dashboard(value, due, period_index(value['settings'], due))['selected']['items'][0]['status'], 'Paid')

    def test_edits_preserve_closed_estimates_and_billing_cycle(self):
        value = state()
        old = bill('card', 1)
        value['bills'] = [old]
        now = date(2027, 3, 8)
        payload = {**old, 'name': 'Card', 'minimum': 20000, 'typical': 20000}
        mutate(value, 'bill', payload, now)
        mutate(value, 'bill', {**payload, 'due_day': 2}, now)
        jan = schedule(value, date(2027, 1, 1), date(2027, 2, 1))
        self.assertEqual([(row['due_on'], row['minimum']) for row in jan], [('2027-01-01', 10000)])
        mutate(value, 'item', {
            'id': 'card@2027-04', 'due_on': '2027-05-01', 'planned_on': '2027-04-30',
            'planned': 20000, 'minimum': 20000, 'source_status': 'Planned',
        }, now)
        april = schedule(value, date(2027, 4, 1), date(2027, 5, 1))
        self.assertEqual([row['scheduled_on'] for row in april], ['2027-04-30'])

    def test_forecast_preserves_total_and_does_not_raise_peak(self):
        value = state()
        value['bills'] = [bill('A', 12, amount=95000, movable=True), bill('B', 13, amount=95000)]
        forecast = projected_load(value, TODAY)
        self.assertTrue(forecast['suggestions'])
        for proposal in forecast['suggestions']:
            self.assertEqual(sum(forecast['baseline']), sum(proposal['projected']))
            self.assertLessEqual(proposal['peak'], forecast['peak'])

    def test_deleting_a_bill_keeps_saved_history_and_detaches_its_debt(self):
        value = state()
        value['bills'] = [bill('Card', 12), bill('Other', 13)]
        mutate(value, 'debt', {
            'name': 'Card debt', 'bill_id': 'Card', 'kind': 'revolving', 'cadence': 'Monthly',
            'active': True, 'apr_verified': False, 'minimum': 10000, 'balance': 90000, 'balance_date': '2026-12-06',
        }, TODAY)
        for cycle in ('2026-11', '2027-01'):
            mutate(value, 'item', {
                'id': 'Card@' + cycle, 'due_on': cycle + '-12', 'planned_on': cycle + '-12',
                'planned': 10000, 'minimum': 10000, 'source_status': 'Planned',
            }, TODAY)
        mutate(value, 'payment', {'id': 'Card@2026-12', 'date': '2026-12-06', 'amount': 3000}, TODAY)
        mutate(value, 'delete-recurring', {'id': 'Card'}, TODAY)

        self.assertEqual([row['id'] for row in value['bills']], ['Other'])
        self.assertEqual([row['id'] for row in value['items']], ['Card@2026-11', 'Card@2026-12'])
        self.assertIsNone(value['items'][0]['bill_id'])
        self.assertEqual(value['items'][0]['planned'], 10000)
        upcoming = dashboard(value, TODAY)['selected']
        history = next(row for row in upcoming['items'] if row['name'] == 'Card')
        self.assertEqual((history['paid'], history['remaining'], history['remaining_min']), (3000, 0, None))
        self.assertEqual(upcoming['outflow'], 13000)
        debt, = strategy_export(value, TODAY)['debts']
        self.assertEqual((debt['balance'], debt['minimum']), (90000, 10000))

    def test_quick_payment_uses_exact_remaining_and_undo_removes_only_quick_entry(self):
        value = state()
        value['bills'] = [bill('card', 12)]
        identifier = 'card@2026-12'
        mutate(value, 'payment', {'id': identifier, 'amount': 2000, 'date': TODAY.isoformat()}, TODAY)
        with self.assertRaisesRegex(ValueError, 'quick payment is unavailable'):
            mutate(deepcopy(value), 'quick-item', {'id': identifier, 'operation': 'paid', 'amount': 10000}, TODAY)
        mutate(value, 'quick-item', {'id': identifier, 'operation': 'paid', 'amount': 8000}, TODAY)
        first, quick = value['items'][0]['payments']
        self.assertFalse(first.get('quick', False))
        self.assertTrue(quick['quick'])
        self.assertEqual((quick['amount'], quick['date']), (8000, TODAY.isoformat()))
        row = dashboard(value, TODAY)['selected']['items'][0]
        self.assertEqual((row['status'], row['paid'], row['remaining']), ('Paid', 10000, 0))
        with self.assertRaises(ValueError):
            mutate(deepcopy(value), 'quick-item', {'id': identifier, 'operation': 'undo-paid', 'payment_id': first['id']}, TODAY)
        mutate(value, 'quick-item', {'id': identifier, 'operation': 'undo-paid', 'payment_id': quick['id']}, TODAY)
        self.assertEqual(value['items'][0]['payments'], [first])

    def test_verification_of_a_draft_does_not_log_payment_or_hide_amount_problems(self):
        value = state()
        value['bills'] = [bill('draft', 12), bill('gap', 13)]
        for identifier, due, planned in [('draft', '2026-12-12', 10000), ('gap', '2026-12-13', 8000)]:
            mutate(value, 'item', {'id': f'{identifier}@2026-12', 'planned_on': due, 'due_on': due, 'planned': planned,
                                    'minimum': 10000, 'source_status': 'Needs verification'}, TODAY)
        draft, gap = dashboard(value, TODAY)['selected']['items']
        self.assertTrue(draft['can_verify'])
        self.assertFalse(draft['can_quick_pay'])
        self.assertFalse(gap['can_verify'])
        self.assertFalse(gap['can_quick_pay'])
        mutate(value, 'quick-item', {'id': draft['id'], 'operation': 'verify'}, TODAY)
        reviewed = dashboard(value, TODAY)['selected']['items'][0]
        self.assertEqual((reviewed['status'], reviewed['paid'], reviewed['needs_review']), ('Verified', 0, False))
        self.assertTrue(reviewed['can_quick_pay'])
        mutate(value, 'quick-item', {'id': draft['id'], 'operation': 'unverify'}, TODAY)
        self.assertEqual(dashboard(value, TODAY)['selected']['items'][0]['status'], 'Review')

    def test_bill_reviews_collect_only_exceptions_and_keep_verification_reversible(self):
        value = state()
        value['bills'] = [bill('normal', 12), bill('draft', 11), bill('past', 3)]
        for row in value['bills']:
            row['starts_on'] = '2026-12-01'
        identifier = 'draft@2027-05'
        mutate(value, 'item', {'id': identifier, 'due_on': '2027-05-11', 'planned_on': '2027-05-11',
                               'planned': 10000, 'minimum': 10000, 'source_status': 'Draft'}, TODAY)

        def checks():
            return bill_reviews(value, TODAY)

        self.assertEqual([row['id'] for row in checks()], ['past@2026-12', identifier])
        mutate(value, 'quick-item', {'id': identifier, 'operation': 'verify'}, TODAY)
        self.assertEqual([(row['needs_review'], row['paid']) for row in checks()], [(True, 0), (False, 0)])
        mutate(value, 'quick-item', {'id': identifier, 'operation': 'unverify'}, TODAY)
        self.assertTrue(checks()[1]['needs_review'])
        mutate(value, 'payment', {'id': 'past@2026-12', 'date': TODAY.isoformat(), 'amount': 10000}, TODAY)
        self.assertEqual([row['id'] for row in checks()], [identifier])

    def test_old_untouched_minimum_ages_out_but_touched_ones_stay_until_resolved(self):
        value = state()
        card = bill('card', 12)
        card.update(starts_on='2026-12-01', typical=15000)
        value['bills'] = [card, bill('external', 12, scope='external'), bill('zero', 12, amount=0)]
        today = date(2027, 2, 12)
        december = 'card@2026-12'
        january = 'card@2027-01'

        def outstanding():
            rows = bill_reviews(value, today)
            return [(row['id'], row['remaining_min']) for row in rows if row['needs_review']]

        # December is 62 days past due with nothing logged, so it leaves the list and is counted instead.
        self.assertEqual(outstanding(), [(january, 10000)])
        self.assertEqual(review_backlog(value, today)['aged'], 1)
        self.assertEqual(value['items'], [])
        mutate(value, 'quick-item', {'id': december, 'operation': 'verify'}, today)
        self.assertEqual(outstanding(), [(december, 10000), (january, 10000)])
        mutate(value, 'payment', {'id': december, 'date': today.isoformat(), 'amount': 3000}, today)
        self.assertEqual(outstanding(), [(december, 7000), (january, 10000)])
        mutate(value, 'remove-plan', {'id': january}, today)
        mutate(value, 'payment', {'id': december, 'date': today.isoformat(), 'amount': 7000}, today)
        self.assertEqual(outstanding(), [])
        mutate(value, 'restore-plan', {'id': january}, today)
        self.assertEqual(outstanding(), [(january, 10000)])

    def test_removal_reconciles_all_forecasts_and_preserves_posted_payments(self):
        value = state()
        row = bill('card', 12)
        row['starts_on'] = TODAY.isoformat()
        value['bills'] = [row]
        mutate(value, 'debt', {'name': 'Card', 'bill_id': 'card', 'kind': 'revolving', 'cadence': 'Monthly',
                               'active': True, 'apr_verified': False, 'minimum': 10000, 'balance': 500000}, TODAY)
        mutate(value, 'income-goal', {'date': '2026-12-15', 'balance': 0}, TODAY)
        item_id = 'card@2026-12'
        mutate(value, 'payment', {'id': item_id, 'date': TODAY.isoformat(), 'amount': 3000}, TODAY)
        mutate(value, 'item', {'id': item_id, 'planned_on': '2026-12-11', 'due_on': '2026-12-12',
                               'planned': 17000, 'minimum': 10000, 'source_status': 'Draft'}, TODAY)
        self.assertEqual(projected_load(value, TODAY)['baseline'][0], 17000)
        mutate(value, 'remove-plan', {'id': item_id}, TODAY)
        self.assertEqual(bill_reviews(value, TODAY), [])
        actual = dashboard(value, TODAY)['selected']
        self.assertEqual((actual['outflow'], actual['paid'], actual['remaining']), (3000, 3000, 0))
        self.assertEqual(projected_load(value, TODAY)['baseline'][0], 3000)
        self.assertEqual(future_income_plan(value, TODAY)['goal']['regular_payments'], 0)
        exported = strategy_export(value, TODAY)['paychecks'][1]['items'][0]
        self.assertEqual((exported['logged_paid'], exported['planned'], exported['remaining']), (3000, None, 0))
        with self.assertRaisesRegex(ValueError, 'Restore'):
            mutate(value, 'payment', {'id': item_id, 'date': TODAY.isoformat(), 'amount': 1000}, TODAY)
        restored = read_backup(json.dumps(make_backup(value, TODAY.isoformat())).encode())
        mutate(restored, 'restore-plan', {'id': item_id}, TODAY)
        self.assertEqual(future_income_plan(restored, TODAY)['goal']['regular_payments'], 14000)
        self.assertEqual(projected_load(restored, TODAY)['baseline'][0], 17000)

    def test_removing_generated_or_detached_plan_never_regenerates_its_payment(self):
        value = state()
        value['bills'] = [bill('monthly', 12)]
        value['bills'][0]['starts_on'] = TODAY.isoformat()
        identifier = 'monthly@2026-12'
        mutate(value, 'remove-plan', {'id': identifier}, TODAY)
        self.assertEqual(schedule(value, TODAY, date(2027, 1, 1)), [])
        self.assertEqual(projected_load(value, TODAY)['baseline'][0], 0)
        self.assertTrue(schedule(value, date(2027, 1, 1), date(2027, 2, 1)))
        mutate(value, 'restore-plan', {'id': identifier}, TODAY)
        self.assertFalse(value['items'])
        mutate(value, 'item', {'name': 'Old transfer', 'planned_on': '2026-11-27', 'planned': 25000,
                               'scope': 'paycheck'}, TODAY)
        value['items'][0]['source_status'] = 'Unconfirmed'
        old_id = value['items'][0]['id']
        self.assertEqual(bill_reviews(value, TODAY)[0]['id'], old_id)
        mutate(value, 'remove-plan', {'id': old_id}, TODAY)
        self.assertFalse(bill_reviews(value, TODAY))
        mutate(value, 'restore-plan', {'id': old_id}, TODAY)
        self.assertEqual(bill_reviews(value, TODAY)[0]['id'], old_id)

    def test_archiving_pauses_saved_future_plans_and_keeps_manual_skips_on_reactivation(self):
        value = state()
        card = bill('card', 12)
        value['bills'] = [card]
        mutate(value, 'payment', {'id': 'card@2026-12', 'date': TODAY.isoformat(), 'amount': 1500}, TODAY)
        mutate(value, 'remove-plan', {'id': 'card@2027-01'}, TODAY)
        mutate(value, 'bill', {**card, 'active': False}, TODAY)
        self.assertEqual(dashboard(value, TODAY)['selected']['outflow'], 1500)
        self.assertEqual(projected_load(value, TODAY)['baseline'][0], 1500)
        mutate(value, 'bill', card, TODAY)
        self.assertEqual(dashboard(value, TODAY)['selected']['outflow'], 10000)
        self.assertFalse(schedule(value, date(2027, 1, 1), date(2027, 2, 1)))

    def test_undo_keeps_generated_bills_live_for_future_edits(self):
        value = state()
        value['bills'] = [bill('card', 12)]
        identifier = 'card@2026-12'
        mutate(value, 'quick-item', {'id': identifier, 'operation': 'verify'}, TODAY)
        mutate(value, 'quick-item', {'id': identifier, 'operation': 'unverify'}, TODAY)
        self.assertEqual(value['items'], [])
        mutate(value, 'quick-item', {'id': identifier, 'operation': 'paid', 'amount': 10000}, TODAY)
        event = value['items'][0]['payments'][0]
        mutate(value, 'quick-item', {'id': identifier, 'operation': 'undo-paid', 'payment_id': event['id']}, TODAY)
        self.assertEqual(value['items'], [])

    def test_cash_snapshots_and_export_aliases(self):
        value = state()
        mutate(value, 'cash-account', {'name': 'Private account name', 'active': True, 'balance': 0,
                                       'balance_date': '2026-12-05'}, TODAY)
        exported, = strategy_export(value, TODAY)['other_cash_accounts']
        self.assertEqual(exported, {'label': 'Cash account 1', 'balance': 0, 'balance_as_of': '2026-12-05'})
        self.assertEqual(strategy_export(value, TODAY, aliases=False)['other_cash_accounts'][0]['label'], 'Private account name')

    def test_unknown_and_zero_snapshots_in_plans_and_backups(self):
        value = state()
        card = dict(name='Card', kind='revolving', scope='paycheck', active=True, cadence='Monthly', apr_verified=False)
        mutate(value, 'debt', {**card, 'balance': 10000, 'balance_date': '2026-12-04'}, TODAY)
        card['id'] = value['debts'][0]['id']
        mutate(value, 'debt', {**card, 'balance': None, 'balance_date': '2026-12-05'}, TODAY)
        plan = strategy_export(value, TODAY)['future_income_scenarios']
        self.assertEqual((plan['tracked_principal'], plan['missing_balances']), (None, 1))
        self.assertEqual(dashboard(value, TODAY)['debt']['comparable'], 0)
        mutate(value, 'debt', {**card, 'balance': 0}, TODAY)
        plan = strategy_export(value, TODAY)['future_income_scenarios']
        self.assertEqual((plan['tracked_principal'], plan['missing_balances']), (0, 0))
        self.assertEqual(dashboard(value, TODAY)['debt']['change'], 10000)
        self.assertEqual(read_backup(json.dumps(make_backup(value, TODAY.isoformat())).encode()), value)
        entries = strategy_export(value, TODAY)['debts'][0]['balance_history']
        self.assertEqual([p['amount'] for p in entries], [10000, None, 0])

    def test_stale_writes_cannot_overwrite_newer_data(self):
        with TemporaryDirectory() as temp:
            db = Store(Path(temp) / 'test.sqlite3', TODAY)
            first = db.read()
            stale = db.read()
            first['settings']['income'] = 120
            db.write(first['revision'], first)
            with self.assertRaises(Conflict):
                db.write(stale['revision'], stale)
            self.assertEqual(db.read()['settings']['income'], 120)
