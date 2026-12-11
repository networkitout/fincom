"""Read the supplied FinCom workbook layout without executing Excel formulas."""
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from io import BytesIO
from pathlib import PurePosixPath
from re import fullmatch
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from .data import empty, uid


MAX_UPLOAD = 8 * 1024 * 1024
MAIN = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
REL = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'


def key(value):
    return value.strip().casefold()


def sheet_rows(blob, wanted):
    result = {}
    with ZipFile(BytesIO(blob)) as workbook:
        files = {member.filename: member for member in workbook.infolist()}

        def xml(path):
            if path not in files or files[path].file_size > 10 * 1024 * 1024:
                raise ValueError('The workbook structure is invalid or too large.')
            content = workbook.read(path)
            if b'<!DOCTYPE' in content or b'<!ENTITY' in content:
                raise ValueError('Workbook XML declarations are unsupported.')
            return ET.fromstring(content)

        manifest = xml('xl/workbook.xml')
        properties = manifest.find(MAIN + 'workbookPr')
        epoch = date(1904, 1, 1) if properties is not None and properties.get('date1904') in {'1', 'true'} else date(1899, 12, 30)
        links = {entry.get('Id'): entry.get('Target') for entry in xml('xl/_rels/workbook.xml.rels')}
        strings = []
        if 'xl/sharedStrings.xml' in files:
            strings = [
                ''.join(t.text or '' for t in entry.iter(MAIN + 't'))
                for entry in xml('xl/sharedStrings.xml')
            ]
        for sheet in manifest.findall(f'{MAIN}sheets/{MAIN}sheet'):
            name = sheet.get('name')
            if name not in wanted:
                continue
            target = links.get(sheet.get(REL + 'id'), '')
            path = target.lstrip('/') if target.startswith('/') else 'xl/' + target
            if not path.startswith('xl/worksheets/') or '..' in PurePosixPath(path).parts:
                raise ValueError('The workbook contains an invalid worksheet path.')
            raw = xml(path).find(MAIN + 'sheetData')
            rows = {}
            for row in raw if raw is not None else []:
                cells = {}
                for cell in row:
                    address = fullmatch(r'([A-Z]{1,3})[0-9]+', cell.get('r', ''))
                    value = cell.findtext(MAIN + 'v')
                    kind = cell.get('t')
                    if not address or kind == 'e':
                        continue
                    if kind == 'inlineStr':
                        value = ''.join(t.text or '' for t in cell.iter(MAIN + 't'))
                    elif value is None:
                        continue
                    elif kind == 's':
                        value = strings[int(value)]
                    elif kind not in {'str', 'd'}:
                        value = Decimal(value)
                    cells[address[1]] = value
                if cells:
                    rows[int(row.get('r'))] = cells
            result[name] = rows
    return result, epoch


def text(row, column):
    value = row.get(column)
    return value.strip() if isinstance(value, str) else ''


def cash(value):
    return scaled(value, 100)


def scaled(value, factor):
    if isinstance(value, Decimal) and value.is_finite() and abs(value) <= 1_000_000_000:
        return int((value * factor).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
    return None


def rate(value, mixed=False):
    return scaled(value, 100 if mixed and isinstance(value, Decimal) and value > 1 else 10_000)


def excel_day(value, epoch):
    if isinstance(value, Decimal) and value.is_finite() and 0 < value < 110_000:
        return (epoch + timedelta(days=int(value))).isoformat()
    if isinstance(value, str) and fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        return date.fromisoformat(value).isoformat()
    return None


def monthly_day(value):
    return int(value) if isinstance(value, Decimal) and value.is_finite() and value == int(value) and 1 <= value <= 31 else None


def scope_for(payer, spending_owner):
    return 'paycheck' if not payer or payer.casefold() == spending_owner.casefold() else 'external'


def read_workbook(blob, today):
    if len(blob) > MAX_UPLOAD:
        raise ValueError('Choose an Excel workbook smaller than 8 MB.')
    expected = {
        'Bill Directory': {'A': 'Bill', 'C': 'Contract due day'},
        'Paycheck Plan': {'A': 'Funding paycheck', 'D': 'Contract due date'},
        'Debt Tracker': {'A': 'Debt', 'E': 'Current balance'},
        'Balance History': {'A': 'As of', 'C': 'Balance'},
        'Action Log': {'D': 'Status'},
        'Guide & Settings': {},
    }
    try:
        sheets, epoch = sheet_rows(blob, set(expected) | {'Bills by Due Date', 'Balance Transfers'})
        for sheet, headings in expected.items():
            if sheet not in sheets or any(sheets[sheet].get(1, {}).get(col) != label for col, label in headings.items()):
                raise ValueError('Choose the bills workbook with the original FinCom worksheet layout.')
        return convert(sheets, epoch, today)
    except (BadZipFile, IndexError, InvalidOperation, ET.ParseError, KeyError, OverflowError, TypeError) as error:
        raise ValueError('This file could not be read as a FinCom Excel workbook.') from error


def convert(sheets, epoch, today):
    plan = sheets['Paycheck Plan']
    guide = sheets['Guide & Settings']
    directory = sheets['Bill Directory']
    state = empty(today)
    settings = state['settings']
    read_date = lambda value: excel_day(value, epoch)
    guide_value = lambda row: guide.get(row, {}).get('B')
    snapshot = read_date(guide_value(3)) or today.isoformat()
    first_row = next((row for index, row in sorted(plan.items()) if index > 1 and read_date(row.get('A'))), {})
    spending_owner = text(first_row, 'G')
    settings.update({
        'anchor': read_date(first_row.get('A')) or snapshot,
        'cadence': monthly_day(guide_value(8)) or 14,
        'income': cash(guide_value(4)), 'other_income': cash(guide_value(5)), 'withheld': cash(guide_value(6)),
        'floor': cash(guide_value(9)), 'cash': cash(guide_value(10)), 'cash_as_of': read_date(guide_value(11)),
        'account': text(first_row, 'H') or settings['account'],
    })
    bill_index = {}
    for index, row in sorted(directory.items()):
        name = text(row, 'A')
        if index == 1 or not name:
            continue
        category = text(row, 'B') or 'Other'
        scope = scope_for(text(row, 'G'), spending_owner)
        notes = text(row, 'K')
        due_day = monthly_day(row.get('C'))
        if 'contractual due date needs confirmation' in notes.casefold():
            due_day = None
        bill = {
            'id': uid('b'), 'name': name, 'category': category, 'scope': scope,
            'due_day': due_day, 'planned_day': monthly_day(row.get('D')),
            'typical': cash(row.get('E')), 'minimum': cash(row.get('F')),
            'autopay': {'Yes': 'yes', 'No': 'no'}.get(text(row, 'I'), 'unknown'),
            'active': True, 'movable': scope == 'paycheck' and category == 'Credit card',
            'starts_on': snapshot, 'notes': notes,
        }
        state['bills'].append(bill)
        bill_index[key(name)] = bill

    for index, row in sorted(plan.items()):
        planned_on = read_date(row.get('B'))
        name = text(row, 'C')
        if index == 1 or not planned_on or not name:
            continue
        bill = bill_index.get(key(name), {})
        status = text(row, 'I')
        due_on = read_date(row.get('D'))
        actual = cash(row.get('J'))
        paid_on = read_date(row.get('K'))
        state['items'].append({
            'id': f'w{index}', 'bill_id': bill.get('id'), 'name': name,
            'category': bill.get('category', 'One-time item'),
            'scope': scope_for(text(row, 'G'), spending_owner),
            'source_payday': read_date(row.get('A')), 'due_on': due_on, 'planned_on': planned_on,
            'cycle': (due_on or planned_on)[:7],
            'minimum': cash(row.get('E')), 'planned': cash(row.get('F')),
            'source_status': status if status in {'Planned', 'Draft', 'Unconfirmed', 'Needs verification'} else 'Planned',
            'notes': text(row, 'L'), 'covers_cycle': bool(bill),
            'payments': ([{'id': uid('t'), 'date': paid_on, 'amount': actual, 'notes': 'Imported actual payment'}]
                         if actual and paid_on else []),
        })

    history = {}
    for index, row in sorted(sheets['Balance History'].items()):
        name = text(row, 'B')
        observed = read_date(row.get('A'))
        balance = cash(row.get('C'))
        if index > 1 and name and observed and balance is not None:
            history.setdefault(key(name), {})[observed] = {
                'date': observed, 'amount': balance, 'source': text(row, 'D'), 'notes': text(row, 'E'),
            }
    legacy = {key(text(row, 'B')): row for index, row in sheets.get('Bills by Due Date', {}).items()
              if index > 3 and text(row, 'B')}
    debt_index = {}
    for index, row in sorted(sheets['Debt Tracker'].items()):
        name = text(row, 'A')
        if index == 1 or not name:
            continue
        reference = key(name)
        bill = bill_index.get(reference, {})
        older = legacy.get(reference, {})
        category = text(row, 'B')
        cadence = text(row, 'I') or 'Monthly'
        snapshots = history.get(reference, {})
        if not snapshots and (observed := read_date(row.get('J'))) and (balance := cash(row.get('E'))) is not None:
            snapshots[observed] = {'date': observed, 'amount': balance, 'source': text(row, 'K'), 'notes': ''}
        kind = {'Credit card': 'revolving', 'Mortgage': 'secured', 'Home equity': 'secured'}.get(category, 'installment')
        debt = {
            'id': uid('d'), 'name': name, 'kind': kind, 'bill_id': bill.get('id'),
            'scope': 'payroll' if 'payroll' in cadence.casefold() else scope_for(text(row, 'C'), spending_owner),
            'apr': rate(row.get('G')), 'apr_verified': False, 'regular': cash(row.get('H')), 'cadence': cadence,
            'notes': text(row, 'L'), 'active': True, 'history': list(snapshots.values()), 'promos': [],
        }
        expires = read_date(older.get('F'))
        ongoing = rate(older.get('G'), mixed=True)
        if debt['apr'] is None and ongoing is not None:
            debt['apr'] = ongoing
        if expires:
            debt['promos'].append({
                'id': uid('p'), 'label': 'Workbook promotional offer', 'apr': rate(older.get('E'), mixed=True),
                'expires': expires, 'remaining': None, 'original': None, 'status': 'unverified',
                'deferred': 'unknown', 'notes': 'From the original bill directory. Verify current statement terms.',
            })
        state['debts'].append(debt)
        debt_index[reference] = debt

    for reference, bill in bill_index.items():
        if reference in debt_index or bill['category'] != 'Credit card':
            continue
        previous = cash(legacy.get(reference, {}).get('D'))
        notes = ('Older workbook showed a zero balance. Enter a dated statement balance to confirm.'
                 if previous == 0 else '')
        debt = {'id': uid('d'), 'name': bill['name'], 'kind': 'revolving', 'bill_id': bill['id'],
                'scope': bill['scope'], 'apr': None, 'apr_verified': False, 'regular': None,
                'cadence': 'Monthly', 'notes': notes, 'active': True, 'history': [], 'promos': []}
        state['debts'].append(debt)
        debt_index[reference] = debt

    for row in sheets.get('Balance Transfers', {}).values():
        if text(row, 'A') != 'Dest Bank' or not (debt := debt_index.get(key(text(row, 'C')))):
            continue
        expires = read_date(row.get('E'))
        marker = text(row, 'B')
        debt['promos'].append({
            'id': uid('p'), 'label': 'Imported balance transfer', 'apr': rate(row.get('F'), mixed=True),
            'expires': expires, 'original': cash(row.get('D')), 'remaining': None,
            'status': 'unverified', 'deferred': 'unknown',
            'notes': f'Workbook transfer status: {marker or "unspecified"}. Confirm completion and remaining promo balance.',
        })

    for index, row in sorted(sheets['Action Log'].items()):
        name = text(row, 'B')
        if index == 1 or not name:
            continue
        state['actions'].append({
            'id': uid('a'), 'name': name, 'area': text(row, 'C'), 'status': text(row, 'D') or 'Open',
            'scope': scope_for(text(row, 'E'), spending_owner), 'due_on': read_date(row.get('F')),
            'next': text(row, 'G'), 'updated': read_date(row.get('H')), 'notes': text(row, 'I'),
        })
    state['import'] = {'snapshot': snapshot, 'bills': len(state['bills']), 'debts': len(state['debts']),
                       'items': len(state['items']), 'reviews': len(state['actions'])}
    return state
