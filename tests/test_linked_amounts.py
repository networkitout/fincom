"""Values that a bill, its debt, and its upcoming payments share."""
from datetime import date
from unittest import TestCase

from fincom.backup import check_workspace
from fincom.data import mutate
from fincom.planning import dashboard, regular_payment, unplanned_balances
from test_quick_edit import TODAY, balance, edit, state


def save(value, identifier, today=TODAY, **changes):
    row = next(row for row in dashboard(value, today, 0)['selected']['items'] if row['id'] == identifier)
    mutate(value, 'item', {'id': identifier, 'planned_on': row['planned_on'], 'due_on': row['due_on'], 'planned': row['planned'],
                           'minimum': row['minimum'], 'notes': '', 'source_status': 'Planned', **changes}, today)
    return next(item for item in value['items'] if item['id'] == identifier)


class RegularPaymentTest(TestCase):
    def setUp(self):
        self.state = state()
        self.bill, self.debt = self.state['bills'][0], self.state['debts'][0]

    def values(self):
        return self.state['bills'][0]['typical'], self.state['debts'][0]['regular']

    def test_two_old_values_wait_for_a_choice(self):
        self.debt['regular'] = 8800
        edit(self.state, 'debt', 'debt', 'apr', 1999)
        self.assertEqual(self.values(), (10000, 8800), 'Another edit must not choose for the person.')
        edit(self.state, 'debt', 'debt', 'regular', 8800)
        self.assertEqual(self.values(), (8800, None))

    def test_the_bill_can_win(self):
        self.debt['regular'] = 8800
        edit(self.state, 'debt', 'debt', 'regular', 10000)
        self.assertEqual(self.values(), (10000, None))
        self.state['debts'][0]['regular'] = 8800
        edit(self.state, 'bill', 'card', 'typical', 9000)
        self.assertEqual(self.values(), (9000, None))

    def test_linking_a_bill_keeps_its_amounts_when_the_debt_has_none(self):
        self.debt['bill_id'] = None
        debt = {**self.debt, 'bill_id': 'card', 'balance': 50000, 'balance_date': '2026-12-06'}
        mutate(self.state, 'debt', debt, TODAY)
        self.assertEqual((self.state['bills'][0]['typical'], self.state['bills'][0]['minimum']), (10000, 4000))

    def test_deleting_the_bill_leaves_both_amounts_on_the_debt(self):
        mutate(self.state, 'delete-recurring', {'id': 'card'}, TODAY)
        self.assertEqual((self.debt['minimum'], self.debt['regular'], regular_payment(self.debt, {})), (4000, 10000, 10000))


class UpcomingPaymentTest(TestCase):
    def setUp(self):
        self.state = state()
        self.item = save(self.state, 'card@2026-12', notes='Call first')

    def offered(self):
        return next(row for row in dashboard(self.state, TODAY, 0)['selected']['items'] if row['id'] == 'card@2026-12')['bill_amounts']

    def test_a_saved_payment_follows_its_bill(self):
        edit(self.state, 'bill', 'card', 'typical', 12000)
        edit(self.state, 'debt', 'debt', 'minimum', 4500)
        self.assertEqual((self.item['planned'], self.item['minimum'], self.offered()), (12000, 4500, None))

    def test_an_amount_set_for_one_payment_stays(self):
        save(self.state, 'card@2026-12', planned=15000)
        edit(self.state, 'bill', 'card', 'typical', 12000)
        self.assertEqual((self.item['planned'], self.offered()), (15000, None))
        check_workspace(self.state)

    def test_older_differences_are_offered_once(self):
        self.item['planned'] = 7000
        self.assertEqual(self.offered(), {'planned': 10000, 'minimum': 4000})
        mutate(self.state, 'match-bill', {'id': 'card@2026-12', 'operation': 'use'}, TODAY)
        self.assertEqual((self.item['planned'], self.offered()), (10000, None))
        self.item['planned'] = 7000
        mutate(self.state, 'match-bill', {'id': 'card@2026-12', 'operation': 'keep'}, TODAY)
        self.assertEqual((self.item['planned'], self.offered()), (7000, None))

    def test_a_blank_minimum_and_zero_are_the_same(self):
        edit(self.state, 'bill', 'card', 'minimum', 0)
        self.item['minimum'] = None
        self.assertIsNone(self.offered())

    def test_paid_and_past_payments_stay_as_they_were(self):
        mutate(self.state, 'quick-item', {'id': 'card@2026-12', 'operation': 'paid', 'amount': 10000}, TODAY)
        edit(self.state, 'bill', 'card', 'typical', 12000)
        self.assertEqual((self.item['planned'], self.offered()), (10000, None))


class PayoffTest(TestCase):
    """A card that was paid off, with nothing planned, and then used again."""

    def setUp(self):
        self.state = state()
        self.state['bills'][0].update(typical=0, minimum=0)

    def owed(self, today=TODAY):
        return [(row['name'], row['owed'], row['due']) for row in unplanned_balances(self.state, today)]

    def payoff(self, **changes):
        mutate(self.state, 'payoff', {'id': 'debt', 'amount': 50000, 'date': '2026-12-12', **changes}, TODAY)

    def test_a_balance_with_nothing_planned_is_pointed_out(self):
        self.assertEqual(self.owed(), [('Card debt', 50000, '2026-12-15')])
        balance(self.state, 'debt', 0)
        self.assertEqual(self.owed(), [])
        edit(self.state, 'bill', 'card', 'typical', 2500)
        balance(self.state, 'debt', 60000)
        self.assertEqual(self.owed(), [])

    def test_a_payoff_counts_in_its_pay_period(self):
        before = dashboard(self.state, TODAY, 0)['selected']['headroom']
        self.payoff()
        after = dashboard(self.state, TODAY, 0)['selected']
        self.assertEqual((before - after['headroom'], self.owed()), (50000, []))
        self.assertEqual([row['planned_on'] for row in after['items'] if row['bill_id'] == 'card'], ['2026-12-12'])
        mutate(self.state, 'quick-item', {'id': 'card@2026-12', 'operation': 'paid', 'amount': 50000}, TODAY)
        self.assertEqual(self.owed(), [], 'A payment since the balance was recorded comes off it.')

    def test_a_later_payoff_goes_on_the_payment_due_after_it(self):
        self.payoff(date='2026-12-28')
        item, = self.state['items']
        self.assertEqual((item['id'], item['due_on'], item['planned_on']), ('card@2027-01', '2027-01-15', '2026-12-28'))

    def test_nothing_due_lasts_until_the_due_date(self):
        mutate(self.state, 'quick-item', {'id': 'card@2026-12', 'operation': 'skip'}, TODAY)
        self.assertEqual(self.owed(), [])
        self.assertEqual(self.owed(date(2026, 12, 16)), [('Card debt', 50000, '2027-01-15')])

    def test_bad_payoffs_are_refused(self):
        for bad in ({'date': '2026-12-10'}, {'amount': 0}, {'id': 'loan'}, {'date': None}):
            with self.subTest(bad), self.assertRaises(ValueError):
                self.payoff(**bad)
        self.assertEqual(self.state['items'], [])
