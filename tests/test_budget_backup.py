import json
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from fincom.backup import make_backup, read_backup
from fincom.data import Conflict, Store, empty, mutate
from fincom.planning import dashboard, projected_load, schedule, strategy_export


TODAY = date(2026, 12, 6)


def add_expense(state, **fields):
    mutate(state, 'expense', {'name': 'Groceries', 'category': 'Groceries', 'scope': 'paycheck', 'active': True,
                              'typical': 15000, 'frequency': 'biweekly', 'every_two_weeks_from': '2026-12-11',
                              **fields}, TODAY)
    return state['bills'][-1]


class BudgetTest(TestCase):
    def setUp(self):
        self.state = empty(TODAY)
        self.state['settings'].update(anchor='2026-12-11', income=200000)

    def test_biweekly_occurrences_are_distinct_and_still_fund_after_payday_override(self):
        add_expense(self.state, every_two_weeks_from='2027-01-01')
        rows = schedule(self.state, date(2027, 1, 1), date(2027, 2, 1))
        self.assertEqual([row['scheduled_on'] for row in rows], ['2027-01-01', '2027-01-15', '2027-01-29'])
        self.assertEqual(len({row['id'] for row in rows}), 3)
        mutate(self.state, 'payment', {'id': rows[0]['id'], 'date': '2027-01-01', 'amount': 10000}, date(2027, 1, 1))
        mutated = schedule(self.state, date(2027, 1, 1), date(2027, 2, 1))
        self.assertEqual(len(mutated), 3)
        self.assertEqual(len(mutated[0]['payments']), 1)
        mutate(self.state, 'payday', {'nominal': '2026-12-25', 'date': '2026-12-24'}, TODAY)
        window = dashboard(self.state, TODAY, 1)['selected']
        self.assertEqual(window['items'][0]['scheduled_on'], '2027-01-01')
        self.assertEqual((window['expense_budget'], window['expense_spent'], window['expense_remaining']),
                         (15000, 10000, 5000))

    def test_monthly_budget_clamps_and_closed_expense_releases_unspent_amount(self):
        monthly = add_expense(self.state, frequency='monthly', planned_day=31)
        self.assertEqual(monthly['every_two_weeks_from'], None)
        february = schedule(self.state, date(2027, 2, 1), date(2027, 3, 1))
        self.assertEqual([row['scheduled_on'] for row in february], ['2027-02-28'])
        row = dashboard(self.state, TODAY, 1)['selected']['items'][0]
        mutate(self.state, 'expense-close', {'id': row['id'], 'closed': True}, TODAY)
        closed = dashboard(self.state, TODAY, 1)['selected']
        self.assertEqual((closed['expense_budget'], closed['outflow'], closed['items'][0]['status']),
                         (15000, 0, 'Closed'))
        mutate(self.state, 'expense-close', {'id': row['id'], 'closed': False}, TODAY)
        reopened = dashboard(self.state, TODAY, 1)['selected']
        self.assertEqual(reopened['outflow'], 15000)

    def test_forecast_and_strategy_export_include_recurring_expenses(self):
        add_expense(self.state)
        forecast = projected_load(self.state, TODAY)
        self.assertEqual(forecast['expense_outflow'], [15000] * 16)
        self.assertEqual(forecast['baseline'], forecast['expense_outflow'])
        data = strategy_export(self.state, TODAY)
        self.assertEqual(data['paychecks'][1]['expense_budget'], 15000)
        self.assertIs(data['paychecks'][1]['items'][0]['recurring_expense'], True)

    def test_quarterly_repeats_from_first_planned_date_and_keeps_its_day(self):
        expense = add_expense(self.state, frequency='quarterly', quarterly_from='2027-01-31')
        rows = schedule(self.state, TODAY, date(2028, 1, 1))
        self.assertEqual([row['planned_on'] for row in rows], ['2027-01-31', '2027-04-30', '2027-07-31', '2027-10-31'])
        mutate(self.state, 'payment', {'id': rows[0]['id'], 'date': '2027-01-31', 'amount': 4000}, date(2027, 1, 31))
        january = schedule(self.state, date(2027, 1, 1), date(2027, 2, 1))
        self.assertEqual(len(january), 1)
        self.assertEqual(january[0]['payments'][0]['amount'], 4000)
        forecast = projected_load(self.state, TODAY)
        self.assertEqual([total for total in forecast['expense_outflow'] if total], [15000, 15000])
        backup = make_backup(self.state, TODAY.isoformat())
        restored = read_backup(json.dumps(backup).encode())
        self.assertEqual(restored['bills'][0], expense)

    def test_deleting_an_expense_releases_unspent_budget_and_keeps_spending(self):
        expense = add_expense(self.state, frequency='quarterly', quarterly_from='2026-12-11')
        occurrence = expense['id'] + '@2026-12'
        mutate(self.state, 'payment', {'id': occurrence, 'date': '2026-12-06', 'amount': 5000}, TODAY)
        mutate(self.state, 'delete-recurring', {'id': expense['id']}, TODAY)
        period = dashboard(self.state, TODAY)['selected']
        self.assertEqual((period['expense_budget'], period['expense_spent'], period['expense_remaining']),
                         (0, 5000, 0))
        self.assertEqual(projected_load(self.state, TODAY)['expense_outflow'], [5000] + [0] * 15)
        restore = read_backup(json.dumps(make_backup(self.state, TODAY.isoformat())).encode())
        self.assertTrue(restore['items'][0]['plan_removed'])
        self.assertEqual(restore['items'][0]['payments'][0]['amount'], 5000)


class BackupTest(TestCase):
    def test_backup_validation_and_legacy_sqlite(self):
        with TemporaryDirectory() as temp:
            old_path = Path(temp) / 'old.sqlite3'
            store = Store(old_path, TODAY)
            state = store.read()
            add_expense(state)
            written = store.write(state['revision'], state)
            backup = make_backup(written, TODAY.isoformat())
            self.assertNotIn('revision', backup['workspace'])
            self.assertEqual(read_backup(json.dumps(backup).encode()), backup['workspace'])
            with closing(store.connect()) as source, closing(sqlite3.connect(':memory:')) as target:
                source.backup(target)
                old_bytes = target.serialize()
            self.assertEqual(read_backup(old_bytes), backup['workspace'])
            backup['workspace']['settings']['cadence'] = 0
            with self.assertRaises(ValueError):
                read_backup(json.dumps(backup).encode())
            with self.assertRaises(ValueError):
                read_backup(b'{"format":"fincom-strategy-v1"}')

    def test_restore_keeps_prior_data_and_rejects_stale_revisions(self):
        with TemporaryDirectory() as temp:
            store = Store(Path(temp) / 'fincom.sqlite3', TODAY)
            state = store.read()
            add_expense(state)
            current = store.write(state['revision'], state)
            restored = store.restore(current['revision'], empty(TODAY), TODAY)
            self.assertEqual(restored['bills'], [])
            self.assertEqual(store.recovery()[1]['bills'], current['bills'])
            with self.assertRaises(Conflict):
                store.restore(current['revision'], empty(TODAY), TODAY)
            self.assertEqual(store.read(), restored)
            self.assertEqual(store.recovery()[1]['bills'], current['bills'])
