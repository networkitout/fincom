import asyncio
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.util import find_spec
import json
from pathlib import Path
import sys
from threading import Thread
from unittest import TestCase, skipUnless

from fincom.data import empty
from fincom.planning import strategy_export


@skipUnless(find_spec('mcp'), 'The optional connector uses the MCP SDK.')
class ConnectorTest(TestCase):
    def test_discovery_search_fetch_and_upstream_failure(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        today = date(2026, 12, 6)
        state = empty(today)
        state['future_income']['salary'] = 123456789
        export = strategy_export(state, today)
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                requests.append(self.path)
                self.send_response(self.server.status)
                self.end_headers()
                self.wfile.write(json.dumps(export).encode())

        async def run(port):
            script = Path(__file__).resolve().parents[1] / 'fincom_mcp.py'
            params = StdioServerParameters(command=sys.executable, args=[str(script), '--port', str(port)])
            async with stdio_client(params) as (reader, writer), ClientSession(reader, writer) as client:
                await client.initialize()
                tools = (await client.list_tools()).tools
                self.assertEqual({t.name for t in tools}, {'search', 'fetch'})
                self.assertTrue(all(t.annotations.readOnlyHint for t in tools))
                found = await client.call_tool('search', {'query': 'payoff'})
                ids = [r['id'] for r in json.loads(found.content[0].text)['results']]
                self.assertIn('income-projection', ids)
                result = await client.call_tool('fetch', {'id': 'income-projection'})
                doc = json.loads(json.loads(result.content[0].text)['text'])
                self.assertEqual(doc['data']['projection'], export['future_income_scenarios'])
                self.assertEqual(doc['units']['money'], 'USD cents')
                self.assertNotIn('123456789', result.content[0].text)
                invalid = await client.call_tool('fetch', {'id': '/api/backup'})
                self.assertTrue(invalid.isError)
                httpd.status = 503
                unavailable = await client.call_tool('fetch', {'id': 'cash-plan'})
                self.assertTrue(unavailable.isError)

        with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as httpd:
            httpd.status = 200
            thread = Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            try:
                asyncio.run(run(httpd.server_port))
            finally:
                httpd.shutdown()
                thread.join()
        self.assertEqual(set(requests), {'/api/export'})
