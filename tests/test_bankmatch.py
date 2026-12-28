import json
from datetime import date
from unittest import TestCase

from fincom.backup import check_workspace
from fincom.bankmatch import reference, review, words
from fincom.data import empty, mutate
from fincom.planning import cash_outlook, schedule

TODAY = date(2026, 12, 22)      # The pay period runs December 11 through December 24.


class Bank:
    """A small workspace, with bank accounts `check` for spending, and one for each debt."""

    def __init__(self, cash=100000, as_of='2026-12-22'):
        self.state = empty(TODAY)
        self.state['settings'].update(anchor='2026-12-11', income=200000, cash=cash, cash_as_of=as_of)
        self.links = {'check': {'target': 'spending', 'flip': False}}
        self.rows = [self.row('check', '2026-10-01', 200000, 'PAYROLL')]

    def row(self, account, day, amount, text, identifier=None):
        return {'account': account, 'id': identifier or f'{account}-{day}-{amount}-{text}', 'date': day, 'amount': amount, 'text': text}

    def bill(self, name, day, amount, minimum=None, autopay='no', expense=False, starts='2026-12-11'):
        mutate(self.state, 'bill', dict(name=name, category='Utilities', scope='paycheck', due_day=day, planned_day=day, typical=amount,
                                        minimum=minimum, autopay=autopay, movable=False, active=True), date.fromisoformat(starts))
        self.state['bills'][-1]['starts_on'] = starts
        return self.state['bills'][-1]['id']

    def card(self, name, bill):
        mutate(self.state, 'debt', dict(name=name, kind='revolving', scope='paycheck', active=True, apr=2499, apr_verified=True,
                                        minimum=None, regular=None, cadence='Monthly', balance=160000, balance_date='2026-12-01'), TODAY)
        debt = self.state['debts'][-1]
        debt['bill_id'] = bill
        self.links[name] = {'target': f"debt:{debt['id']}", 'flip': False}

    def spent(self, day, amount, text):
        self.rows.append(self.row('check', day, -amount, text))
        return self.rows[-1]

    def paid(self, bill, amount, day, today=TODAY, **extra):
        mutate(self.state, 'quick-item', {'id': f'{bill}@{extra.pop("month", "2026-12")}', 'operation': 'paid', 'amount': amount,
                                          'date': day, **extra}, today)

    def review(self, today=TODAY, dismissed=()):
        return review(self.state, self.rows, self.links, today, today, dismissed)

    def found(self, **options):
        return {key.split('@')[0]: (row['amount'], row['date']) for key, row in self.review(**options)['found'].items()}

    def cash(self, today=TODAY, bank=True):
        return cash_outlook(self.state, today, self.review(today) if bank else None)


class ClearingTest(TestCase):
    """Money that has been spent but is still in the account keeps counting."""

    def setUp(self):
        self.bank = Bank()

    def once(self, amount=650000, day='2026-12-11'):
        mutate(self.bank.state, 'item', dict(name='Roof repair', planned=amount, scope='paycheck', planned_on=day, due_on=None, minimum=None), TODAY)
        return self.bank.state['items'][-1]['id']

    def cash(self, today):
        self.bank.state['settings']['cash_as_of'] = today.isoformat()
        return self.bank.cash(today)

    def test_a_charge_that_names_another_card_still_pays_the_card_it_reaches(self):
        self.bank.bill('Lakeside', 23, 15000)
        card = self.bank.bill('Sapling', 19, 9000)
        self.bank.card('Sapling', card)
        self.bank.spent('2026-12-17', 9000, 'LAKESIDE CARD AUTOPAY')
        self.bank.rows.append(self.bank.row('Sapling', '2026-12-18', 9000, 'PAYMENT THANK YOU'))
        self.assertEqual(list(self.bank.found()), [card])
        self.bank.paid(card, 9000, '2026-12-17')
        self.assertEqual((self.bank.found(), self.bank.cash()['clearing']), ({}, 0))

    def test_a_check_marked_paid_counts_until_it_clears(self):
        item = self.once(50000)
        mutate(self.bank.state, 'quick-item', {'id': item, 'operation': 'paid', 'amount': 50000, 'date': '2026-12-12'}, TODAY)
        for today, late in ((TODAY, False), (date(2027, 1, 30), True)):
            cash = self.cash(today)
            self.assertEqual((cash['clearing'], [(row['name'], row['late']) for row in cash['uncleared']]), (50000, [('Roof repair', late)]))
        self.bank.spent('2027-01-28', 50000, 'CHECK 1042')
        self.assertEqual(self.cash(date(2027, 1, 30))['clearing'], 0)

    def test_saying_it_cleared_stops_the_wait(self):
        item = self.once(50000)
        mutate(self.bank.state, 'quick-item', {'id': item, 'operation': 'paid', 'amount': 50000, 'date': '2026-12-12'}, TODAY)
        payment = self.bank.state['items'][-1]['payments'][0]['id']
        mutate(self.bank.state, 'payment-cleared', {'id': item, 'payment_id': payment}, TODAY)
        self.assertEqual((self.cash(TODAY)['clearing'], self.cash(TODAY)['uncleared']), (0, []))
        check_workspace(self.bank.state)

    def test_an_unpaid_one_time_item_counts_after_its_pay_period(self):
        item = self.once(50000)
        after = date(2027, 1, 20)
        cash = self.cash(after)
        self.assertEqual((cash['unpaid'], [row['id'] for row in cash['carried']], cash['earlier_count']), (50000, [item], 0))
        self.bank.spent('2027-01-18', 50000, 'CHECK # 1042')
        self.assertIn(item, self.bank.review(after)['found'])
        self.assertEqual(self.cash(after)['unpaid'], 0)
        mutate(self.bank.state, 'remove-plan', {'id': item}, TODAY)
        self.assertEqual(self.cash(after)['carried'], [])

    def test_a_late_equal_amount_that_is_not_a_check_is_left_alone(self):
        item = self.once(50000)
        self.bank.spent('2027-01-18', 50000, 'CORNER STORE')
        self.assertNotIn(item, self.bank.review(date(2027, 1, 20))['found'])

    def test_payments_from_before_the_bank_history_are_not_waited_for(self):
        item = self.once(50000)
        mutate(self.bank.state, 'quick-item', {'id': item, 'operation': 'paid', 'amount': 50000, 'date': '2026-10-05'}, TODAY)
        self.assertEqual(self.cash(TODAY)['clearing'], 0)


class RenamedPayeeTest(TestCase):
    """A logged payment that the bank shows under a name FinCom doesn't know."""

    def setUp(self):
        self.bank = Bank()
        self.loan = self.bank.bill('Old Lender', 21, 50000)
        self.bank.paid(self.loan, 50000, '2026-12-16')

    def match(self, **options):
        row, = [row for row in cash_outlook(self.bank.state, TODAY, self.bank.review(**options))['uncleared'] if row['name'] == 'Old Lender']
        return row['match'] and (row['match']['amount'], row['match']['text'])

    def test_a_close_amount_is_offered_and_teaches_the_new_name(self):
        self.assertIsNone(self.match())
        self.bank.spent('2026-12-21', 49938, 'NEWBRAND 8005550100 PPD')
        self.assertEqual(self.match(), (49938, 'NEWBRAND 8005550100 PPD'))
        self.assertEqual(self.bank.cash()['clearing'], 50000)
        item = self.bank.state['items'][-1]
        ref = self.bank.review()['likely'][item['payments'][0]['id']]['ref']
        mutate(self.bank.state, 'payment-cleared', {'id': item['id'], 'payment_id': item['payments'][0]['id'], 'bank': ref}, TODAY)
        self.assertEqual((self.bank.cash()['clearing'], self.bank.cash()['uncleared']), (0, []))
        check_workspace(self.bank.state)
        self.bank.spent('2027-01-21', 49938, 'NEWBRAND 8005550100 PPD')
        self.assertEqual(self.bank.found(today=date(2027, 1, 22)), {self.loan: (49938, '2027-01-21')})

    def test_an_equal_amount_from_someone_else_never_clears_a_payment(self):
        self.bank.spent('2026-12-18', 50000, 'CORNER STORE')
        cash, seen = self.bank.cash(), self.bank.review()
        self.assertEqual((cash['clearing'], self.match()), (50000, (50000, 'CORNER STORE')))
        self.assertEqual(seen['planned'], {})
        ref, item = next(iter(seen['likely'].values()))['ref'], self.bank.state['items'][-1]['id']
        self.assertIsNone(self.match(dismissed={(ref, item)}))
        self.assertEqual(self.bank.cash()['clearing'], 50000)

    def test_nothing_is_offered_when_it_could_be_either_of_two(self):
        self.bank.spent('2026-12-18', 50000, 'CORNER STORE')
        self.bank.spent('2026-12-19', 50000, 'OTHER STORE')
        self.assertIsNone(self.match())

    def rent(self, amount=50000, day=22, name='Rent'):
        return self.bank.bill(name, day, amount)

    def test_saying_it_cleared_keeps_the_charge_from_paying_another_bill(self):
        self.rent()
        self.bank.spent('2026-12-18', 50000, 'NEWBRAND PPD')
        self.assertEqual(self.bank.cash()['left'], 0)
        item = self.bank.state['items'][-1]
        mutate(self.bank.state, 'payment-cleared', {'id': item['id'], 'payment_id': item['payments'][0]['id']}, TODAY)
        self.assertEqual((self.bank.cash()['left'], self.bank.found(), self.bank.review()['likely']), (50000, {}, {}))
        with self.assertRaisesRegex(ValueError, 'already cleared'):
            mutate(self.bank.state, 'payment-cleared', {'id': item['id'], 'payment_id': item['payments'][0]['id'], 'bank': '0' * 16}, TODAY)

    def test_an_unpaid_bill_that_fits_better_comes_first(self):
        power = self.rent(55000, name='City Power')
        self.bank.spent('2026-12-18', 50000, 'CITY POWER WEB ID: 1')
        self.assertEqual((self.match(), self.bank.found()), (None, {power: (50000, '2026-12-18')}))
        rent = self.rent(49938)
        self.bank.spent('2026-12-20', 49938, 'NEWBRAND PPD')
        self.assertIsNone(self.match())
        self.assertEqual(self.bank.found()[rent], (49938, '2026-12-20'))

    def test_a_learned_name_does_not_take_the_other_loans_payment(self):
        self.bank.bill('Newbrand', 20, 30000)
        charge = self.bank.spent('2026-12-20', 49938, 'NEWBRAND PPD')
        item = self.bank.state['items'][-1]
        mutate(self.bank.state, 'payment-cleared', {'id': item['id'], 'payment_id': item['payments'][0]['id'], 'bank': reference('check', charge['id'])}, TODAY)
        later = date(2027, 1, 22)
        self.bank.paid(self.loan, 50000, '2027-01-17', later, month='2027-01')
        self.bank.spent('2027-01-19', 32000, 'NEWBRAND PPD')
        seen = self.bank.review(later)
        self.assertNotIn(self.bank.state['items'][-1]['payments'][0]['id'], seen['cleared'])
        self.assertEqual([row['amount'] for row in seen['found'].values()], [32000])

    def test_only_payments_that_are_listed_take_a_charge(self):
        rent = self.rent()
        self.bank.state['items'][-1]['scope'] = 'external'
        self.bank.spent('2026-12-18', 50000, 'SOMEONE ELSE')
        self.assertEqual((self.bank.review()['likely'], self.bank.found()), ({}, {rent: (50000, '2026-12-18')}))

    def test_the_card_that_is_named_in_full_wins_over_one_that_shares_a_word(self):
        blue, green = self.bank.bill('Sample Blue', 20, 20000), self.bank.bill('Sample Green', 18, 30000)
        self.bank.paid(green, 30000, '2026-12-16')
        self.bank.spent('2026-12-16', 30000, 'SAMPLE GREEN PMT')
        self.bank.spent('2026-12-19', 30000, 'SAMPLE BLUE PMT')
        self.assertEqual(self.bank.found(), {blue: (30000, '2026-12-19')})

    def test_a_late_fee_is_not_the_payment(self):
        for amount, text in ((1500, 'OLD LENDER LATE FEE'), (39900, 'OLD LENDER LATE FEE'), (25000, 'OLD LENDER PPD')):
            self.bank.rows = self.bank.rows[:1]
            self.bank.spent('2026-12-18', amount, text)
            self.assertEqual((self.bank.review()['cleared'], self.bank.cash()['clearing']), (set(), 50000), text)
        self.bank.spent('2026-12-18', 47000, 'OLD LENDER PPD')
        self.assertEqual(self.bank.cash()['clearing'], 0)

    def test_a_payee_can_have_fees_in_its_name(self):
        home = self.bank.bill('Oakwood HOA', 20, 31000)
        self.bank.spent('2026-12-20', 30000, 'OAKWOOD HOA FEES')
        self.assertEqual(self.bank.found(), {home: (30000, '2026-12-20')})
        self.bank.paid(home, 31000, '2026-12-20')
        self.assertEqual(self.bank.cash()['clearing'], 50000, 'Only the lender is still waiting.')

    def test_a_late_fee_does_not_pay_the_next_bill(self):
        self.bank.rent = self.bank.bill('City Power', 24, 9000)
        self.bank.spent('2026-12-18', 2500, 'CITY POWER LATE FEE')
        self.assertEqual(self.bank.found(), {})
        self.bank.spent('2026-12-20', 9300, 'CITY POWER W CONVENIENCE FEE')
        self.assertEqual(self.bank.found(), {self.bank.rent: (9300, '2026-12-20')})

    def test_equal_parts_of_one_bill_are_matched_in_date_order(self):
        item = self.bank.state['items'][-1]
        first = item['payments'][0]
        first.update(amount=25000, date='2026-12-11')
        item['payments'].append({**first, 'id': 't2', 'date': '2026-12-18'})
        for day in ('2026-12-19', '2026-12-12'):
            self.bank.spent(day, 25000, 'NEWBRAND PPD')
        likely = self.bank.review()['likely']
        self.assertEqual([likely[key]['date'] for key in (first['id'], 't2')], ['2026-12-12', '2026-12-19'])

    def test_a_bill_payment_can_come_a_few_days_before_the_logged_date(self):
        self.bank.spent('2026-12-10', 50000, 'NEWBRAND PPD')
        self.assertEqual(self.match(), (50000, 'NEWBRAND PPD'))

    def test_a_bill_payment_comes_before_a_store_purchase(self):
        self.bank.spent('2026-12-18', 50000, 'CORNER STORE')
        self.bank.spent('2026-12-19', 50000, 'NEWBRAND US CREDITCARD WEB ID: 1')
        self.assertEqual(self.match(), (50000, 'NEWBRAND US CREDITCARD WEB ID: 1'))

    def test_a_store_purchase_for_a_slightly_different_amount_is_not_offered(self):
        self.bank.spent('2026-12-18', 49938, 'CORNER STORE')
        self.assertIsNone(self.match())

    def test_an_amount_or_date_that_is_far_off_is_not_offered(self):
        for day, amount in (('2026-12-18', 49000), ('2026-12-10', 50000)):
            self.bank.spent(day, amount, 'CORNER STORE')
        self.assertIsNone(self.match())

    def test_two_loans_from_one_lender_are_told_apart_by_amount(self):
        other = self.bank.bill('Newbrand', 20, 30000)
        self.bank.spent('2026-12-19', 30000, 'NEWBRAND 8005550100 PPD')
        self.assertIsNone(self.match())
        self.assertEqual(self.bank.found(), {other: (30000, '2026-12-19')})
        self.bank.spent('2026-12-20', 49938, 'NEWBRAND 8005550100 PPD')
        self.assertEqual(self.match(), (49938, 'NEWBRAND 8005550100 PPD'))
        self.assertEqual(self.bank.found(), {other: (30000, '2026-12-19')})


class FindTest(TestCase):
    def setUp(self):
        self.bank = Bank()

    def test_words_that_only_say_how_money_moved_are_ignored(self):
        self.assertEqual(words('ACH DEBIT Duke-Energy WEB PMT 0021'), {'DUKEENERGY'})
        self.assertEqual(words('AT&T *PAYMENT'), {'ATT'})
        self.assertEqual(words('Card payment'), set())

    def test_a_payment_is_found_by_name_with_a_different_amount(self):
        electric = self.bank.bill('Duke Energy', 20, 9000)
        self.bank.spent('2026-12-19', 8412, 'DUKE ENERGY WEB PMT')
        self.assertEqual(self.bank.found(), {electric: (8412, '2026-12-19')})

    def test_a_name_with_an_absurd_amount_is_left_alone(self):
        self.bank.bill('Duke Energy', 20, 9000)
        self.bank.spent('2026-12-19', 90000, 'DUKE ENERGY')
        self.assertEqual(self.bank.found(), {})

    def test_an_equal_amount_alone_needs_to_point_one_way(self):
        rent = self.bank.bill('Rent', 20, 95000)
        self.bank.spent('2026-12-19', 95000, 'ZELLE J SMITH')
        self.assertEqual(self.bank.found(), {rent: (95000, '2026-12-19')})
        self.bank.bill('Storage', 21, 95000)
        self.assertEqual(self.bank.found(), {}, 'Two bills with that amount leave it unclear.')

    def test_an_equal_amount_never_takes_another_bills_payment(self):
        self.bank.bill('Water', 20, 9000)
        self.bank.bill('Duke Energy', 5, 12000)
        self.bank.spent('2026-12-19', 9000, 'DUKE ENERGY')
        self.assertNotIn((9000, '2026-12-19'), [value for key, value in self.bank.found().items() if key == self.bank.state['bills'][0]['id']])

    def test_a_payment_far_from_the_due_date_is_left_alone(self):
        self.bank.bill('Duke Energy', 30, 9000)
        self.bank.spent('2026-12-12', 9000, 'DUKE ENERGY')
        self.assertEqual(self.bank.found(), {})

    def test_both_ends_of_a_card_payment_are_one_payment(self):
        first, second = self.bank.bill('Sample One', 20, 10000), self.bank.bill('Sample Two', 21, 10000)
        self.bank.card('One', first)
        self.bank.card('Two', second)
        self.bank.spent('2026-12-18', 15000, 'BIGBANK EPAY')
        self.bank.rows.append(self.bank.row('Two', '2026-12-19', 15000, 'PAYMENT THANK YOU'))
        result = self.bank.review()
        self.assertEqual(list(result['found']), [f'{second}@2026-12'])
        self.assertTrue(result['found'][f'{second}@2026-12']['spent'])
        self.assertEqual(result['found'][f'{second}@2026-12']['date'], '2026-12-18')

    def test_a_card_payment_counts_before_the_other_end_posts_and_only_once(self):
        bill = self.bank.bill('Sample', 20, 10000)
        self.bank.card('Card', bill)
        self.bank.rows.append(self.bank.row('Card', '2026-12-19', 12000, 'PAYMENT THANK YOU'))
        found = self.bank.review()['found'][f'{bill}@2026-12']
        self.assertFalse(found['spent'])
        self.bank.paid(bill, 12000, found['date'], bank=found['ref'])
        self.bank.spent('2026-12-20', 12000, 'BIGBANK EPAY')
        result = self.bank.review()
        self.assertEqual(result['found'], {})
        self.assertEqual(len(result['cleared']), 1)

    def test_refunds_and_purchases_on_a_card_are_not_payments(self):
        bill = self.bank.bill('Sample', 20, 10000)
        self.bank.card('Card', bill)
        self.bank.rows += [self.bank.row('Card', '2026-12-19', 4500, 'SHOE STORE REFUND'), self.bank.row('Card', '2026-12-19', -10000, 'SHOE STORE')]
        self.assertEqual(self.bank.found(), {})

    def test_a_payment_already_recorded_is_not_offered_to_the_next_bill(self):
        bill = self.bank.bill('Duke Energy', 24, 9000, starts='2026-11-01')
        self.bank.paid(bill, 9000, '2026-12-21')
        self.bank.spent('2026-12-22', 9000, 'DUKE ENERGY')
        self.bank.paid(bill, 8400, '2026-11-24', month='2026-11')
        self.bank.spent('2026-11-25', 8412, 'DUKE ENERGY')
        result = self.bank.review()
        self.assertEqual(result['found'], {})
        self.assertEqual(len(result['cleared']), 2)

    def test_the_banks_name_for_a_payee_is_learned_from_a_confirmation(self):
        bill = self.bank.bill('House', 20, 9000, starts='2026-11-01')
        self.bank.spent('2026-11-20', 9000, 'NORTHSIDE HOLDINGS JANE DOE')
        self.bank.spent('2026-12-19', 14000, 'NORTHSIDE HOLDINGS JANE DOE')
        found = self.bank.review(today=date(2026, 11, 22))['found'][f'{bill}@2026-11']
        self.assertEqual(self.bank.found(), {bill: (9000, '2026-11-20')})
        self.bank.paid(bill, 9000, found['date'], month='2026-11', bank=found['ref'])
        self.assertEqual(self.bank.found(), {bill: (14000, '2026-12-19')})
        self.bank.rows[-1]['text'] = 'OTHER COMPANY JANE DOE'
        self.assertEqual(self.bank.found(), {}, 'Sharing the account holder’s name isn’t enough.')

    def test_a_dismissed_suggestion_stays_away(self):
        bill = self.bank.bill('Duke Energy', 20, 9000)
        row = self.bank.spent('2026-12-19', 9000, 'DUKE ENERGY')
        self.assertEqual(self.bank.found(dismissed={(reference('check', row['id']), f'{bill}@2026-12')}), {})

    def test_expenses_skipped_and_other_funding_are_not_matched(self):
        bill = self.bank.bill('Duke Energy', 20, 9000)
        self.bank.spent('2026-12-19', 9000, 'DUKE ENERGY')
        mutate(self.bank.state, 'quick-item', {'id': f'{bill}@2026-12', 'operation': 'skip'}, TODAY)
        self.assertEqual(self.bank.found(), {})

    def test_the_same_bank_payment_is_recorded_once_and_survives_a_backup(self):
        first, second = self.bank.bill('Duke Energy', 20, 9000), self.bank.bill('Water', 21, 9000)
        self.bank.paid(first, 9000, '2026-12-19', bank='0123456789abcdef')
        with self.assertRaisesRegex(ValueError, 'already recorded for Duke Energy'):
            self.bank.paid(second, 9000, '2026-12-19', bank='0123456789abcdef')
        for bad in ('nope', 5, '0123456789ABCDEF', ''):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, 'isn’t valid'):
                self.bank.paid(second, 9000, '2026-12-19', bank=bad)
        self.assertEqual(self.bank.state['items'][0]['payments'][0]['bank'], '0123456789abcdef')
        check_workspace(json.loads(json.dumps(self.bank.state)))


class AutopayTest(TestCase):
    def test_a_draft_is_confirmed_or_reported_missing(self):
        bank = Bank()
        seen, unseen, recent = (bank.bill('Duke Energy', 14, 9000, autopay='yes'), bank.bill('Water', 15, 4000, autopay='yes'),
                                bank.bill('Sewer', 20, 3000, autopay='yes'))
        bank.spent('2026-12-14', 9150, 'DUKE ENERGY')
        result = bank.review()
        self.assertEqual(list(result['found']), [f'{seen}@2026-12'])
        self.assertEqual(list(result['missing']), [f'{unseen}@2026-12'], 'A draft gets a few days to post.')
        self.assertNotIn(f'{recent}@2026-12', result['missing'])

    def test_nothing_is_missing_without_enough_history(self):
        bank = Bank()
        bank.bill('Water', 14, 4000, autopay='yes')
        bank.rows = []
        self.assertEqual(bank.review()['missing'], {})
        bank.rows = [bank.row('check', '2026-12-13', 5000, 'DEPOSIT')]
        self.assertEqual(bank.review()['missing'], {})


class CashTest(TestCase):
    def test_no_balance_means_no_outlook(self):
        self.assertIsNone(cash_outlook(empty(TODAY), TODAY))

    def test_unpaid_bills_before_payday_come_off_the_balance(self):
        bank = Bank()
        bank.bill('Water', 23, 4000)
        bank.bill('Later', 26, 7000)
        cash = bank.cash(bank=False)
        self.assertEqual((cash['until'], cash['unpaid'], cash['unpaid_count'], cash['left']), ('2026-12-25', 4000, 1, 96000))

    def test_a_payment_counts_until_the_bank_shows_it(self):
        bank = Bank()
        bill = bank.bill('Duke Energy', 20, 9000)
        bank.paid(bill, 9000, '2026-12-20')
        cash = bank.cash()
        self.assertEqual((cash['clearing'], cash['clearing_count'], cash['left']), (9000, 1, 91000))
        self.assertEqual(bank.cash(bank=False)['left'], 100000, 'Without the bank, a balance includes earlier payments.')
        bank.spent('2026-12-21', 9000, 'DUKE ENERGY')
        cash = bank.cash()
        self.assertEqual((cash['clearing'], cash['left']), (0, 100000))

    def test_a_payment_the_bank_shows_is_not_taken_off_twice(self):
        bank = Bank()
        bank.bill('Duke Energy', 20, 9000)
        bank.spent('2026-12-19', 8412, 'DUKE ENERGY')
        cash = bank.cash()
        self.assertEqual((cash['unpaid'], cash['unconfirmed'], cash['left']), (0, 1, 100000))

    def test_an_autopay_draft_counts_until_it_posts(self):
        bank = Bank()
        bank.bill('Duke Energy', 20, 9000, autopay='yes')
        self.assertEqual(bank.cash()['clearing'], 9000)
        bank.spent('2026-12-21', 9000, 'DUKE ENERGY')
        self.assertEqual(bank.cash()['clearing'], 0)

    def test_the_deposit_is_expected_until_it_arrives(self):
        payday = date(2026, 12, 25)
        bank = Bank(cash=5000, as_of='2026-12-24')
        self.assertEqual((bank.cash(payday, bank=False)['deposit'], bank.cash(payday, bank=False)['until']), (200000, '2027-01-08'))
        bank.state['settings']['cash_as_of'] = '2026-12-25'
        self.assertEqual(bank.cash(payday, bank=False)['deposit'], 0)
        self.assertEqual(bank.cash(payday)['deposit'], 200000, 'The bank hasn’t shown it yet.')
        self.assertEqual(bank.cash(date(2026, 12, 29))['deposit'], 0, 'A late deposit isn’t counted on.')
        bank.rows.append(bank.row('check', '2026-12-25', 198000, 'PAYROLL'))
        self.assertEqual(bank.cash(payday)['deposit'], 0)

    def test_an_old_balance_gives_no_answer(self):
        cash = Bank(as_of='2026-12-14').cash(bank=False)
        self.assertEqual((cash['stale'], cash['left']), (True, None))
        self.assertFalse(Bank(as_of='2026-12-15').cash(bank=False)['stale'])

    def test_older_unpaid_bills_are_reported_apart(self):
        bank = Bank()
        bank.bill('Water', 5, 4000, minimum=4000, starts='2026-12-01')
        cash = bank.cash()
        self.assertEqual((cash['earlier'], cash['earlier_count'], cash['unpaid']), (4000, 1, 0))
