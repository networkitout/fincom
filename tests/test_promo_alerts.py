import json
from datetime import date
from unittest import TestCase

from fincom.backup import make_backup, read_backup
from fincom.data import empty, mutate
from fincom.planning import debt_summary, strategy_export


TODAY = date(2026, 12, 6)


class PromoAlertTest(TestCase):
    def setUp(self):
        self.state = empty(TODAY)
        mutate(self.state, 'debt', {
            'name': 'Test card', 'scope': 'paycheck', 'kind': 'revolving', 'cadence': 'Monthly',
            'active': True, 'apr_verified': False,
        }, TODAY)
        self.debt = self.state['debts'][0]
        mutate(self.state, 'promo', {
            'debt_id': self.debt['id'], 'label': 'Balance transfer', 'apr': 0, 'expires': '2027-01-15',
            'remaining': 50000, 'status': 'confirmed', 'deferred': 'no',
        }, TODAY)
        self.promo_id = self.debt['promos'][0]['id']

    def dismiss(self, dismissed):
        mutate(self.state, 'promo-alert', {
            'id': self.promo_id, 'debt_id': self.debt['id'], 'dismissed': dismissed,
        }, TODAY)

    def edit(self, **changes):
        mutate(self.state, 'promo', {**self.debt['promos'][0], 'debt_id': self.debt['id'], **changes}, TODAY)

    def test_dismiss_and_restore_keep_promo_terms(self):
        self.assertEqual(len(debt_summary(self.state, TODAY)['promos']), 1)
        self.dismiss(True)
        self.assertEqual(debt_summary(self.state, TODAY)['promos'], [])
        promo, = strategy_export(self.state, TODAY)['debts'][0]['promotions']
        self.assertEqual((promo['apr'], promo['remaining'], promo['status']), (0, 50000, 'confirmed'))
        restored = read_backup(json.dumps(make_backup(self.state, TODAY.isoformat())).encode())
        self.assertTrue(restored['debts'][0]['promos'][0]['alert_dismissed'])
        self.dismiss(False)
        self.assertEqual(len(debt_summary(self.state, TODAY)['promos']), 1)

    def test_terms_reset_dismissal_and_closed_offers_stay_out_of_alerts(self):
        self.dismiss(True)
        self.edit(notes='Statement reviewed')
        self.assertEqual(debt_summary(self.state, TODAY)['promos'], [])
        self.edit(expires='2027-02-01')
        self.assertEqual(debt_summary(self.state, TODAY)['promos'][0]['expires'], '2027-02-01')
        self.edit(status='closed')
        self.assertEqual(debt_summary(self.state, TODAY)['promos'], [])
        self.assertEqual(self.debt['promos'][0]['status'], 'closed')
