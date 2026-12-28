import json
from datetime import date
from unittest import TestCase

from fincom.backup import read_backup
from fincom.data import backup_document, mutate
from fincom.planning import dashboard, payoff_accounts
from test_bankmatch import TODAY, Bank

LATER = date(2026, 12, 28)


class OtherAccountTest(TestCase):
    """A bill paid from another account of the person's own."""

    def setUp(self):
        self.bank = Bank()
        self.state = self.bank.state
        self.bill = self.bank.bill('Harbor Card', 19, 9000)
        self.bank.card('Harbor', self.bill)

    def pay(self, **extra):
        self.bank.paid(self.bill, 9000, '2026-12-13', **extra)
        return self.item(), self.item()['payments'][-1]

    def item(self, month='2026-12'):
        return next(item for item in self.state['items'] if item['id'] == f'{self.bill}@{month}')

    def source(self, source, today=TODAY):
        item = self.item()
        mutate(self.state, 'payment-source', {'id': item['id'], 'payment_id': item['payments'][-1]['id'], 'source': source}, today)

    def offers(self, today=TODAY):
        return dashboard(self.state, today)['funding_offers']

    def answer(self, operation, today=TODAY):
        mutate(self.state, 'funding-offer', {'id': self.offers(today)[0]['id'], 'operation': operation}, today)

    def december(self):
        return dashboard(self.state, TODAY, 0)['selected']

    def test_it_settles_the_bill_without_using_the_spending_account(self):
        self.pay()
        self.assertEqual((self.bank.cash()['clearing'], self.december()['outflow']), (9000, 9000))
        self.source('other')
        cash = self.bank.cash()
        self.assertEqual((cash['clearing'], cash['uncleared'], cash['left']), (0, [], 100000))
        self.assertEqual(self.bank.cash(bank=False)['clearing'], 0)
        period = self.december()
        self.assertEqual((period['outflow'], period['paid'], period['headroom']), (0, 0, 200000))
        row = period['items'][0]
        self.assertEqual((row['status'], row['paid'], row['elsewhere']), ('Paid', 9000, 9000))

    def test_it_can_be_taken_back(self):
        self.pay()
        self.source('other')
        with self.assertRaises(ValueError):
            self.source('other')
        self.source('spending')
        self.assertEqual(self.bank.cash()['clearing'], 9000)
        self.assertEqual(self.offers(), [])

    def test_only_that_part_of_a_split_payment_leaves_the_total(self):
        self.pay()
        item = self.item()
        mutate(self.state, 'payment', {'id': item['id'], 'amount': 4000, 'date': '2026-12-12', 'source': 'other'}, TODAY)
        self.assertEqual((self.december()['outflow'], self.december()['items'][0]['paid']), (9000, 13000))
        with self.assertRaises(ValueError):
            mutate(self.state, 'payment', {'id': item['id'], 'amount': 4000, 'date': '2026-12-12', 'source': 'savings'}, TODAY)

    def test_it_never_takes_a_charge_from_the_spending_account(self):
        self.pay()
        self.source('other')
        self.bank.spent('2026-12-12', 9000, 'HARBOR CARD PAYMENT')
        review = self.bank.review()
        self.assertEqual((review['cleared'], review['likely']), (set(), {}))
        self.source('spending')
        self.assertEqual(len(self.bank.review()['cleared']), 1)

    def test_a_payment_the_card_shows_can_still_be_answered(self):
        self.bank.rows.append(self.bank.row('Harbor', '2026-12-12', 9000, 'PAYMENT THANK YOU'))
        ref = self.bank.review()['found'][f'{self.bill}@2026-12']['ref']
        item, payment = self.pay(bank=ref)
        self.assertEqual(self.bank.cash()['clearing'], 9000)
        self.source('other')
        self.assertEqual(self.bank.cash()['clearing'], 0)
        self.source('spending')
        mutate(self.state, 'payment-cleared', {'id': item['id'], 'payment_id': payment['id']}, TODAY)
        self.assertEqual(self.bank.cash()['clearing'], 0)

    def test_the_bill_changes_only_when_the_person_says_so(self):
        self.pay()
        self.source('other')
        self.assertEqual([offer['name'] for offer in self.offers()], ['Harbor Card'])
        self.answer('once')
        self.assertEqual((self.offers(), self.state['bills'][0]['scope']), ([], 'paycheck'))
        with self.assertRaises(ValueError):
            mutate(self.state, 'funding-offer', {'id': self.item()['id'], 'operation': 'always'}, TODAY)

    def test_the_question_expires(self):
        self.pay()
        self.source('other')
        self.assertEqual(len(self.offers(date(2027, 1, 5))), 1)
        self.assertEqual(self.offers(date(2027, 1, 6)), [])

    def test_always_moves_upcoming_payments_and_keeps_the_debt(self):
        self.pay()
        # January was saved with its own amount.
        mutate(self.state, 'item', {'id': f'{self.bill}@2027-01', 'planned_on': '2027-01-19', 'due_on': '2027-01-19', 'planned': 12000,
                                    'minimum': None, 'source_status': 'Planned', 'notes': ''}, TODAY)
        self.source('other')
        self.answer('always')
        self.assertEqual((self.state['bills'][0]['scope'], self.state['debts'][0]['scope']), ('other', 'other'))
        self.assertEqual((self.item('2027-01')['scope'], self.item('2027-01')['planned']), ('other', 12000))
        self.assertEqual(self.item()['scope'], 'paycheck', 'A finished payment keeps its history.')
        for index in (2, 4):
            self.assertEqual(dashboard(self.state, TODAY, index)['selected']['outflow'], 0)
        self.assertEqual(self.offers(), [])
        self.assertEqual(dashboard(self.state, TODAY)['debt']['revolving'], 160000)
        self.assertEqual([row['name'] for row in payoff_accounts(self.state, TODAY)[0]], ['Harbor'])

    def test_switching_funding_moves_upcoming_payments_both_ways(self):
        for month in ('12', '01'):
            year = 2026 if month == '12' else 2027
            mutate(self.state, 'item', {'id': f'{self.bill}@{year}-{month}', 'planned_on': f'{year}-{month}-19', 'due_on': f'{year}-{month}-19',
                                        'planned': 9000, 'minimum': None, 'source_status': 'Planned', 'notes': ''}, TODAY)
        edit = lambda value: mutate(self.state, 'quick-edit', {'kind': 'bill', 'id': self.bill, 'field': 'scope', 'value': value}, LATER)
        for value in ('external', 'other', 'paycheck'):
            edit(value)
            self.assertEqual((self.item()['scope'], self.item('2027-01')['scope']), ('paycheck', value), 'December is already over.')

    def test_a_backup_keeps_it(self):
        self.pay()
        self.source('other')
        self.answer('once')
        saved = json.loads(json.dumps(backup_document({**self.state, 'revision': 1}, TODAY.isoformat())))
        restored = read_backup(json.dumps(saved).encode())
        payment = next(item for item in restored['items'] if item['id'] == self.item()['id'])['payments'][0]
        self.assertEqual((payment['elsewhere_on'], payment['keep_funding']), (TODAY.isoformat(), True))

    def edit(self, value, today=TODAY):
        mutate(self.state, 'quick-edit', {'kind': 'bill', 'id': self.bill, 'field': 'scope', 'value': value}, today)

    def part(self, amount, source='other'):
        mutate(self.state, 'item', {'id': f'{self.bill}@2026-12', 'planned_on': '2026-12-19', 'due_on': '2026-12-19', 'planned': 9000,
                                    'minimum': None, 'source_status': 'Planned', 'notes': ''}, TODAY)
        mutate(self.state, 'payment', {'id': self.item()['id'], 'amount': amount, 'date': '2026-12-12', 'source': source}, TODAY)

    def test_always_also_moves_the_rest_of_a_part_paid_bill(self):
        self.part(4000)
        self.assertEqual(self.december()['outflow'], 5000)
        self.answer('always')
        self.assertEqual((self.december()['outflow'], self.bank.cash()['unpaid']), (0, 0))
        # Moving back must not charge the paycheck for what the other account paid.
        self.edit('paycheck')
        self.assertEqual((self.december()['outflow'], self.december()['items'][0]['elsewhere']), (5000, 4000))
        self.assertEqual(self.offers(), [], 'It was already answered.')

    def test_a_payment_from_the_spending_account_stays_in_its_totals(self):
        self.part(4000, 'spending')
        self.edit('other')
        self.assertEqual(self.december()['outflow'], 9000)

    def test_a_payment_due_now_comes_back_even_if_planned_earlier(self):
        bill = self.state['bills'][0]
        bill.update(due_day=20, planned_day=5)
        self.edit('other')
        mutate(self.state, 'item', {'id': f'{self.bill}@2026-12', 'planned_on': '2026-12-05', 'due_on': '2026-12-20', 'planned': 9000,
                                    'minimum': None, 'source_status': 'Planned', 'notes': 'Checked'}, TODAY)
        self.edit('paycheck')
        self.assertEqual((self.item()['scope'], self.december()['outflow']), ('paycheck', 9000))

    def test_payments_left_behind_before_now_follow_too(self):
        mutate(self.state, 'item', {'id': f'{self.bill}@2027-01', 'planned_on': '2027-01-19', 'due_on': '2027-01-19', 'planned': 12000,
                                    'minimum': None, 'source_status': 'Planned', 'notes': ''}, TODAY)
        self.state['bills'][0]['scope'] = 'external'
        self.edit('other')
        self.assertEqual(self.item('2027-01')['scope'], 'other')

    def test_a_confirmed_charge_is_free_again(self):
        self.bank.spent('2026-12-12', 9000, 'HARBOR CARD PAYMENT')
        self.pay(bank=self.bank.review()['found'][f'{self.bill}@2026-12']['ref'])
        self.source('other')
        self.assertEqual((self.bank.review()['cleared'], self.bank.review()['planned']), (set(), {}))
        self.source('spending')
        self.assertEqual(len(self.bank.review()['cleared']), 1)

    def test_an_item_funded_elsewhere_leaves_the_check_to_the_one_that_wrote_it(self):
        for name, scope in (('Gift', 'other'), ('Roof repair', 'paycheck')):
            mutate(self.state, 'item', {'name': name, 'category': 'Home', 'scope': scope, 'planned_on': '2026-12-12', 'due_on': '2026-12-12',
                                        'planned': 50000, 'minimum': None, 'source_status': 'Planned', 'notes': ''}, TODAY)
            mutate(self.state, 'payment', {'id': self.state['items'][-1]['id'], 'amount': 50000, 'date': '2026-12-12'}, TODAY)
        self.bank.spent('2026-12-15', 50000, 'CHECK 1042')
        self.assertEqual((self.bank.cash()['clearing'], self.bank.cash()['uncleared']), (0, []))

    def test_a_card_payment_never_absorbs_another_bills_charge(self):
        rent = self.bank.bill('Maple Rent', 12, 9000)
        self.pay()
        self.source('other')
        self.bank.paid(rent, 9000, '2026-12-12')
        self.bank.spent('2026-12-12', 9000, 'MAPLE RENT ACH')
        self.bank.rows.append(self.bank.row('Harbor', '2026-12-12', 9000, 'PAYMENT THANK YOU'))
        self.assertEqual(self.bank.cash()['clearing'], 0)

    def test_a_linked_card_still_shows_its_payment(self):
        self.edit('other')
        self.bank.spent('2026-12-16', 9000, 'HARBOR CARD PAYMENT')
        self.assertEqual(self.bank.review()['found'], {})
        self.bank.rows.append(self.bank.row('Harbor', '2026-12-18', 9000, 'PAYMENT THANK YOU'))
        self.assertIn(f'{self.bill}@2026-12', self.bank.review()['found'])

    def test_the_question_uses_the_bills_current_name(self):
        self.pay()
        self.source('other')
        self.state['bills'][0]['name'] = 'New Lender'
        self.assertEqual(self.offers()[0]['name'], 'New Lender')

    def test_an_unrelated_charge_does_not_offer_a_logged_payment_again(self):
        self.part(4000)
        self.bank.spent('2026-12-13', 4000, 'CORNER MARKET')
        self.bank.rows.append(self.bank.row('Harbor', '2026-12-14', 4000, 'PAYMENT THANK YOU'))
        self.assertEqual(self.bank.review()['found'], {})
        self.answer('always')
        self.assertEqual(self.bank.review()['found'], {})

    def test_an_imported_entry_keeps_its_own_payer(self):
        entry = {'bill_id': self.bill, 'name': 'Harbor Card', 'category': 'Utilities', 'source_payday': None, 'due_on': '2026-12-19',
                 'planned_on': '2026-12-19', 'minimum': None, 'planned': 4500, 'source_status': 'Planned', 'notes': '', 'covers_cycle': True,
                 'cycle': '2026-12', 'payments': []}
        self.state['items'] += [{**entry, 'id': 'w1', 'scope': 'paycheck'}, {**entry, 'id': 'w2', 'scope': 'external'}]
        for value in ('other', 'external', 'paycheck'):
            self.edit(value)
        self.assertEqual([item['scope'] for item in self.state['items'] if item['id'] in ('w1', 'w2')], ['paycheck', 'external'])
        self.assertEqual(self.december()['outflow'], 4500)
        read_backup(json.dumps(backup_document({**self.state, 'revision': 1}, TODAY.isoformat())).encode())

    def test_a_bill_due_before_this_pay_period_stays_with_whoever_paid_it(self):
        self.state['bills'][0].update(due_day=5, planned_day=28, minimum=3000, scope='external', starts_on='2026-11-01')
        self.edit('paycheck')
        self.assertEqual(self.item()['scope'], 'external')
        self.assertEqual(self.bank.cash()['earlier'], 0)

    def test_a_new_amount_leaves_an_earlier_pay_period_alone(self):
        self.state['bills'][0]['scope'] = 'external'
        mutate(self.state, 'item', {'id': f'{self.bill}@2026-12', 'planned_on': '2026-12-05', 'due_on': '2026-12-20', 'planned': 9000,
                                    'minimum': None, 'source_status': 'Planned', 'notes': ''}, TODAY)
        mutate(self.state, 'quick-edit', {'kind': 'bill', 'id': self.bill, 'field': 'typical', 'value': 12000}, TODAY)
        self.assertEqual(self.item()['planned'], 9000)

    def test_an_entry_follows_its_bill_once_its_payment_is_removed(self):
        self.edit('other')
        self.part(9000, 'spending')
        self.edit('paycheck')
        self.assertEqual(self.item()['scope'], 'other')
        mutate(self.state, 'undo-payment', {'id': self.item()['id'], 'payment_id': self.item()['payments'][0]['id']}, TODAY)
        self.assertEqual((self.item()['scope'], self.december()['outflow']), ('paycheck', self.item()['planned']))

    def test_answering_a_missing_draft_keeps_the_row_in_its_pay_period(self):
        self.state['bills'][0].update(due_day=15, planned_day=5, autopay='yes', scope='other')
        self.bank.rows.append(self.bank.row('Harbor', '2026-11-01', 9000, 'PAYMENT THANK YOU'))
        self.assertIn(f'{self.bill}@2026-12', self.bank.review()['missing'])
        self.bank.paid(self.bill, 9000, '2026-12-15')
        self.assertIn(self.item()['id'], [row['id'] for row in self.december()['items']])
