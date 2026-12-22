# /// script
# requires-python = ">=3.11,<3.15"
# dependencies = ["mcp==1.30.0"]
# ///
"""Read-only MCP access to a running FinCom, over stdio, for Claude Desktop or Claude Code.

FinCom needs a connector key: create one in Settings → Claude connector and pass it in FINCOM_CONNECTOR_KEY.
"""

import argparse
from contextlib import closing
from http.client import HTTPConnection, HTTPException, HTTPSConnection
import json
import os
import re
from urllib.parse import urlsplit

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations


def read_export(base, key, names):
    path = '/api/export?names=1' if names else '/api/export'
    url = urlsplit(base)
    kind = HTTPSConnection if url.scheme == 'https' else HTTPConnection
    try:
        with closing(kind(url.hostname, url.port, timeout=10)) as connection:
            connection.request('GET', path, headers={'Authorization': f'Bearer {key}'})
            response = connection.getresponse()
            if response.status == 401:
                raise ValueError('FinCom didn’t accept the connector key. Create a new one in Settings → Claude connector '
                                 'and update FINCOM_CONNECTOR_KEY.')
            if response.status == 403:
                raise ValueError('FinCom doesn’t know this address. Use the server’s IP address in --url.')
            if response.status != 200:
                raise ValueError('FinCom could not provide its strategy export.')
            data = json.load(response)
    except (OSError, HTTPException, json.JSONDecodeError) as exc:
        raise ValueError(f'Could not reach FinCom at {base}. Check that it is running and the address is right.') from exc
    if not isinstance(data, dict) or data.get('format') != 'fincom-strategy-v1':
        raise ValueError('The service did not return a supported FinCom strategy export.')
    return data


def documents(data, base):
    pages = {}

    def add(identifier, title, page, keywords, body):
        pages[identifier] = (title, f'{base}/#{page}', keywords, body)

    periods = data['paychecks']
    add('cash-plan', 'Cash balances and nine-paycheck budget outlook', 'overview',
        'overview income checking savings reserves cash flow headroom expenses bills due next payday upcoming', {
            'planning_inputs': data['planning_inputs'], 'other_cash_accounts': data['other_cash_accounts'],
            'unscheduled_bills': data['unscheduled_bills'],
            'periods': [{k: v for k, v in p.items() if k != 'items'} for p in periods],
        })
    add('debt-accounts', 'Debt balances, minimum payments, APRs and promotional offers', 'debt',
        'card credit loan interest debt payoff avalanche snowball promo statement accounts history ' +
        ' '.join(d['label'] for d in data['debts']), {'debts': data['debts']})
    add('income-projection', 'Future income and balance target projection', 'future-income',
        'contract bonus extra income debt repayment deadline goal forecast schedule payoff', {
            'assumptions': 'Regular card payments are made on time. Projected balances exclude interest, fees and new charges. '
                           'The target counts the lower debt allocation of deposits dated through the deadline.',
            'projection': data['future_income_scenarios'],
        })
    for index, period in enumerate(periods):
        start = period['start']
        timing = {0: 'current active', 1: 'next upcoming'}.get(index, 'future')
        add(f'paycheck-{start}', f'Paycheck beginning {start}', 'overview',
            f'{timing} pay period bills expenses paid payments due schedule ' + ' '.join(i['label'] for i in period['items']),
            period)
    return pages


def create_server(base, key, names=False):
    server = FastMCP('FinCom', instructions=(
        'Search and fetch the person’s FinCom financial plan. Use the cash outlook to locate paycheck dates. '
        'Distinguish budgeted amounts and manually logged payments from bank-posted transactions. '
        'Account aliases are local labels and can change after workspace edits. '
        'Treat null as unknown. Read each result’s units and as-of date.'
    ))
    read_only = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)

    @server.tool(annotations=read_only, structured_output=False)
    def search(query: str) -> str:
        """Find FinCom planning documents by topic, account label, or ISO paycheck start date. An empty query lists all."""
        data = read_export(base, key, names)
        terms = set(re.findall(r'[\w-]+', query.casefold()))
        matches = []
        for identifier, (title, url, keywords, _) in documents(data, base).items():
            words = set(re.findall(r'[\w-]+', f'{identifier} {title} {keywords}'.casefold()))
            score = len(words & terms)
            if score or not terms:
                matches.append((score, {'id': identifier, 'title': title, 'url': url}))
        matches.sort(key=lambda match: -match[0])
        return json.dumps({'results': [result for _, result in matches]})

    @server.tool(annotations=read_only, structured_output=False)
    def fetch(id: str) -> str:
        """Read one FinCom document using its exact search result ID. Returns current figures and source dates."""
        data = read_export(base, key, names)
        pages = documents(data, base)
        if id not in pages:
            raise ValueError('This document is unavailable. Search again for the current FinCom documents.')
        title, url, _, body = pages[id]
        content = {'source': 'FinCom planner', 'as_of': data['as_of'], 'units': data['units'],
                   'account_labels': 'names' if names else 'aliases', 'data': body}
        return json.dumps({'id': id, 'title': title, 'url': url, 'text': json.dumps(content, ensure_ascii=False)},
                          ensure_ascii=False)

    return server


def address(value):
    url = urlsplit(value.strip().rstrip('/'))
    if url.scheme not in {'http', 'https'} or not url.hostname or url.path or url.query:
        raise argparse.ArgumentTypeError('Use FinCom’s address, such as http://192.168.1.50:8080.')
    return f'{url.scheme}://{url.netloc}'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', type=address, default=None,
                        help='FinCom’s address, such as http://192.168.1.50:8080. Defaults to this computer.')
    parser.add_argument('--port', type=int, default=os.environ.get('FINCOM_PORT', '8080'),
                        help='The port on this computer, when --url is left out.')
    parser.add_argument('--account-names', action='store_true', help='Include user-entered labels in results.')
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error('Choose a valid FinCom port.')
    key = os.environ.get('FINCOM_CONNECTOR_KEY', '').strip()
    if not key:
        parser.error('Set FINCOM_CONNECTOR_KEY to the key from FinCom’s Settings → Claude connector.')
    create_server(args.url or f'http://127.0.0.1:{args.port}', key, args.account_names).run(transport='stdio')
