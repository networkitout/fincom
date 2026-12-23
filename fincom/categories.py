"""What each purchase was for.

A target is a recurring expense's id, IGNORE, 'category:' and a name, or '' when nobody has said. People choose one for a
payee or for a single purchase. Interest and balance transfers on cards name themselves. Everything else is a suggestion.
"""
import re

from .bankmatch import PAID_WORDS, words

IGNORE = 'ignore'           # money that isn't spending, such as a transfer to savings
CATEGORY = 'category:'
FEES = f'{CATEGORY}Interest & fees'
ONE_TIME = f'{CATEGORY}One-time items'
NAMES = ('Auto', 'Cash', 'Dining', 'Entertainment', 'Fuel', 'Gifts & donations', 'Groceries', 'Health', 'Home', 'Housing', 'Insurance',
         'Interest & fees', 'Kids & pets', 'Personal care', 'Shopping', 'Subscriptions', 'Travel', 'Utilities', 'Other')
NAME_LIMIT = 40

BALANCE_TRANSFER = re.compile(r'\bBALANCE (TRANSFER|TRF)\b')
FEE = re.compile(r'\b(INTEREST CHARGED?|FINANCE CHARGE|FEES?)\b')
TRANSFER = re.compile(r'\b(TRANSFER|XFER)\b')

# Store names and words that say what a purchase was for. The first match wins, so a store's gas station comes before the store.
HINTS = [(name, re.compile(rf'\b({found})\b')) for name, found in (
    ('Fuel', r'\w*GET ?GO|KWIK FILL|SHELL|EXXON|EXXONMOBIL|SUNOCO|SHEETZ|CHEVRON|SPEEDWAY|MARATHON|CIRCLE K|WAWA|VALERO|CITGO|CONOCO|FUEL|GASOLINE|BP'),
    ('Subscriptions', r'NETFLIX|SPOTIFY|SIRIUSXM|SXM|\w* ?SUBSCR\w*|HULU|DISNEY ?PLUS|YOUTUBE|PRIME VIDEO|PATREON|AUDIBLE|APPLE COM BILL|OPENAI|ANTHROPIC|CLAUDE AI|DROPBOX'),
    ('Dining', 'RESTAURANT|CAFE|COFFEE|STARBUCKS|DUNKIN|MCDONALDS?|CHIPOTLE|PIZZA|PIZZERIA|GRILL|DOORDASH|UBER EATS|GRUBHUB|TACO BELL|'
               'BURGER KING|WENDYS|PANERA|CHICK FIL A|CHICKFILA|SUBWAY|DINER|BAKERY|BREWERY|BREWING|TAVERN|BISTRO|STEAKHOUSE|SUSHI|TST'),
    ('Groceries', 'GIANT EAGLE|KROGER|ALDI|SAMS ?CLUB|COSTCO|TRADER JOES?|WHOLE ?FOODS|SAFEWAY|PUBLIX|WEGMANS|FOOD LION|MEIJER|INSTACART|'
                  'GROCERY|GROCERIES|SUPERMARKET|MARKET BASKET|SAVE A LOT|SHOP N SAVE'),
    ('Travel', r'AIRBNB|VRBO|AIR ?LIN\w*|SOUTHWEST AIR|HOTELS?|MOTEL|RESORT|MARRIOTT|HILTON|HYATT|HOLIDAY INN|EXPEDIA|BOOKING COM|UBER|LYFT|'
               'PARKING|AMTRAK|HERTZ|AVIS|TURNPIKE|TOLL|E ?Z ?PASS'),
    ('Entertainment', r'STUBHUB|TICKETMASTER|CINEM\w*|THEATERS?|THEATRES?|STEAM GAMES|STEAMPOWERED|PLAYSTATION|XBOX|NINTENDO|GOLF|'
                      'BOWLING|MUSEUM|ZOO'),
    ('Health', r'PHARMACY|CVS|WALGREENS|RITE AID|DENTAL|DENTISTRY|DENTIST|MEDICAL|HOSPITAL|CLINIC|OPTICAL|ORTHODONTICS|PHYSICIANS?|DERMATOLOGY|HEALTH NETW\w*'),
    ('Home', 'HOME DEPOT|LOWES|IKEA|ACE HARDWARE|HARDWARE|TRACTOR SUPPLY|WAYFAIR'),
    ('Kids & pets', 'PETCO|PETSMART|CHEWY|VETERINARY|DAYCARE|PRESCHOOL'),
    ('Personal care', 'SALON|BARBER|BARBERSHOP|SPA|NAILS|ULTA|SEPHORA|SUPERCUTS|GREAT CLIPS'),
    ('Auto', r'AUTOZONE|OREILLY AUTO|\w*ADVANCE ?AUTO\w*|JIFFY LUBE|CAR WASH|TIRES?|AUTO REPAIR'),
    ('Insurance', 'INSURANCE|GEICO|PROGRESSIVE|STATE FARM|ALLSTATE'),
    ('Utilities', 'ATT|VERIZON|T ?MOBILE|COMCAST|XFINITY|SPECTRUM|ELECTRIC|ENERGY|WATER AUTHORITY|SEWER|UTILITIES'),
    ('Housing', 'MORTGAGE|MORTGAGE SERV|RENT'),
    ('Cash', 'ATM|CASH WITHDRAWAL'),
    ('Shopping', 'AMAZON|AMZN|TARGET|WALMART|WAL MART|WM SUPERCENTER|BEST BUY|EBAY|ETSY|KOHLS|MACYS|TJ ?MAXX|MARSHALLS|OLD NAVY|NIKE|'
                 'DOLLAR (GENERAL|TREE)|FIVE BELOW'),
)]

# What people call the expense that a category's purchases count toward.
EXPENSE_WORDS = {'Groceries': {'GROCERY', 'GROCERIES', 'FOOD'}, 'Fuel': {'FUEL', 'GAS', 'GASOLINE'},
                 'Dining': {'DINING', 'RESTAURANT', 'RESTAURANTS', 'TAKEOUT'}}


def clean(text):
    return ' '.join(re.sub(r"['’&]", '', text.upper()).translate({ord(mark): ' ' for mark in '*.-/_#,:'}).split())


def is_expense(target):
    return bool(target) and target != IGNORE and not target.startswith(CATEGORY)


def valid_target(target, expenses):
    if not isinstance(target, str):
        return False
    if not target.startswith(CATEGORY):
        return target in {'', IGNORE, *expenses}
    name = target.removeprefix(CATEGORY)
    return 0 < len(name) <= NAME_LIMIT and name.isprintable() and name == ' '.join(name.split())


def automatic(row):
    """Card interest, fees, and balance transfers, which never need a person to say what they are."""
    text = clean(row['text'])
    if row['target'] == 'spending' or row['amount'] < 0:
        return ''
    if FEE.search(text):
        return FEES
    return IGNORE if BALANCE_TRANSFER.search(text) else ''


class Categorizer:
    def __init__(self, state, matcher, paid_for, sorting, exceptions):
        self.state, self.matcher, self.paid_for = state, matcher, paid_for
        self.sorting, self.exceptions = sorting, exceptions
        self.bills = {bill['id']: bill for bill in state['bills']}
        self.cards = {debt['bill_id'] for debt in state['debts'] if debt['kind'] == 'revolving'}
        self.expenses = {}
        for bill in state['bills']:
            if bill['active'] and bill.get('expense'):
                for word in re.findall(r'[A-Z]+', bill['name'].upper()):
                    self.expenses.setdefault(word, bill['id'])

    def for_bill(self, bill):
        """A bill's payments belong to its category. Paying a card isn't spending, because its purchases already count."""
        if bill == '':
            return ONE_TIME
        if bill not in self.bills or bill in self.cards or self.bills[bill]['category'] == 'Credit card':
            return IGNORE
        return CATEGORY + self.bills[bill]['category']

    def target(self, row):
        if row['planned']:
            return self.for_bill(self.paid_for.get(row['ref']))
        return self.exceptions.get(row['ref']) or self.sorting.get(row['payee']) or automatic(row)

    def suggest(self, row):
        text = clean(row['text'])
        if row['target'] == 'spending':
            if TRANSFER.search(text):
                return IGNORE
            if PAID_WORDS.search(text):
                event = {'debt': None, 'words': words(row['text'])}
                near = max(self.matcher.active, key=lambda bill: self.matcher.strength(event, bill, ''), default=None)
                if near and self.matcher.strength(event, near, '') >= .5 and not self.bills[near].get('expense'):
                    return self.for_bill(near)
        name = next((name for name, pattern in HINTS if pattern.search(text)), None)
        if not name:
            return ''
        own = next((self.expenses[word] for word in sorted(EXPENSE_WORDS.get(name, {name.upper()})) if word in self.expenses), None)
        return own or CATEGORY + name
