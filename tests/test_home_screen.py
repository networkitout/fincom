import json
import struct
import subprocess
import sys
from http.client import HTTPConnection
from pathlib import Path

from fincom.__main__ import FILES, reminder_days
from test_server import ServerTest

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / 'static'


def png_size(data):
    assert data.startswith(b'\x89PNG\r\n\x1a\n')
    return struct.unpack('>II', data[16:24])


class HomeScreenTest(ServerTest):
    locals().update({name: None for name in dir(ServerTest) if name.startswith('test_')})

    def get(self, path):
        connection = HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        connection.request('GET', path)
        response = connection.getresponse()
        body = response.read()
        connection.close()
        return response.status, response.headers['Content-Type'], body

    def test_the_manifest_and_icons_are_public_and_match(self):
        status, kind, body = self.get('/manifest.webmanifest')
        self.assertEqual((status, kind), (200, 'application/manifest+json; charset=utf-8'))
        manifest = json.loads(body)
        self.assertEqual(manifest['display'], 'standalone')
        for icon in manifest['icons']:
            status, kind, data = self.get(icon['src'])
            self.assertEqual((status, kind), (200, 'image/png'))
            width, height = png_size(data)
            self.assertEqual(f'{width}x{height}', icon['sizes'])
        self.assertEqual(png_size(self.get('/apple-touch-icon.png')[2]), (180, 180))

    def test_the_page_points_phones_at_them(self):
        page = (STATIC / 'index.html').read_text()
        for tag in ('rel="manifest" href="/manifest.webmanifest"', 'rel="apple-touch-icon" href="/apple-touch-icon.png"'):
            self.assertIn(tag, page)
        self.assertTrue(all((STATIC / path).exists() for path, _ in FILES.values()))

    def test_the_icons_are_up_to_date_with_the_generator(self):
        before = {name: (STATIC / name).read_bytes() for name in ('apple-touch-icon.png', 'icon-192.png', 'icon-512.png')}
        code = 'import sys; sys.path.insert(0, "tools"); import make_icons; print(make_icons.png(180) == open("static/apple-touch-icon.png", "rb").read())'
        result = subprocess.run([sys.executable, '-c', code], cwd=ROOT, capture_output=True, text=True, timeout=120)
        self.assertEqual(result.stdout.strip(), 'True')
        self.assertEqual(before['apple-touch-icon.png'], (STATIC / 'apple-touch-icon.png').read_bytes())


class BackupReminderTest(ServerTest):
    locals().update({name: None for name in dir(ServerTest) if name.startswith('test_')})

    def test_downloading_a_backup_is_remembered(self):
        self.assertIsNone(self.request('GET', '/api/view')[1]['last_backup'])
        self.request('GET', '/api/backup/recovery')
        self.assertIsNone(self.request('GET', '/api/view')[1]['last_backup'])
        self.assertEqual(self.request('GET', '/api/backup')[0], 200)
        view = self.request('GET', '/api/view')[1]
        self.assertRegex(view['last_backup'], r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d$')
        self.assertEqual(view['backup_reminder_days'], 30)

    def test_changes_and_reverts_leave_the_date_alone(self):
        self.request('GET', '/api/backup')
        noted = self.server.store.last_backup()
        self.mutate('settings', {**self.server.store.read()['settings'], 'extra': 20000}, 1)
        self.mutate('revert', {'to': 1}, 2)
        self.assertEqual(self.server.store.last_backup(), noted)

    def test_the_reminder_setting(self):
        for value, days in (('', 30), ('14', 14), ('0', 0), ('-5', 0), ('often', 30), (' 7 ', 7)):
            self.assertEqual(reminder_days(value), days)
