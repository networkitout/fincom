"""Checks which addresses FinCom answers to, and that it stays on one computer unless someone chooses otherwise."""
import re
from pathlib import Path
from unittest import TestCase

from fincom.__main__ import allowed_hosts, host_matches


ROOT = Path(__file__).resolve().parent.parent
COMPOSE = (ROOT / 'compose.yaml').read_text()
EXAMPLE = (ROOT / '.env.example').read_text()
GUIDE = (ROOT / 'SERVER.md').read_text()


class HostTest(TestCase):
    def check(self, names, expected, hosts):
        for host in hosts:
            with self.subTest(host=host):
                self.assertEqual(host_matches(host, allowed_hosts(names)), expected)

    def test_this_computer_always_works(self):
        for names in ('', 'fincom.lan'):
            self.check(names, True, ['localhost', 'localhost:8080', 'LOCALHOST:8080', '127.0.0.1:8080', '[::1]:8080'])

    def test_private_addresses_work_without_setup(self):
        self.check('', True, ['192.168.1.50:8080', '10.0.0.4', '172.18.0.2:8080', '100.64.0.9:8080', '[fd00::5]:8080'])

    def test_internet_addresses_do_not(self):
        self.check('', False, ['8.8.8.8:8080', '172.32.0.1', '[2606:4700::1111]:8080'])

    def test_names_have_to_be_listed(self):
        names = ['fincom.lan:8080', 'FinCom.lan', 'fincom']
        self.check('', False, names)
        self.check(' fincom.lan, fincom ,', True, names)

    def test_lookalikes_are_refused(self):
        self.check('fincom.lan', False, [
            '', ':8080', 'attacker.example', '192.168.1.50.attacker.example', 'fincom.lan.attacker.example', 'xfincom.lan',
            'localhost.attacker.example', 'attacker@localhost', 'fincom.lan@attacker.example', 'localhost/x', 'localhost?x',
            'localhost#x', '[::1', 'localhost:abc', '3232235826', '0xC0A80132', '192.168.1', 'fincom.lan, attacker.example', '*'])

    def test_a_wildcard_is_not_a_way_around(self):
        self.check('*', False, ['attacker.example', '8.8.8.8'])


class SetupTest(TestCase):
    def test_compose_stays_on_this_computer_by_default(self):
        self.assertIn('"${FINCOM_BIND:-127.0.0.1}:${FINCOM_PORT:-8080}:8080"', COMPOSE)

    def test_every_setting_is_explained(self):
        names = set(re.findall(r'\$\{(FINCOM_\w+)', COMPOSE))
        self.assertLessEqual({'FINCOM_BIND', 'FINCOM_ALLOWED_HOSTS', 'FINCOM_HTTPS', 'FINCOM_PORT', 'FINCOM_TIMEZONE'}, names)
        self.assertEqual([name for name in sorted(names) if name not in EXAMPLE], [])

    def test_the_example_has_no_unknown_settings(self):
        offered = set(re.findall(r'^#?(FINCOM_\w+)=', EXAMPLE, re.MULTILINE))
        self.assertEqual(offered, set(re.findall(r'\$\{(FINCOM_\w+)', COMPOSE)))

    def test_the_guide_is_linked_and_uses_real_files(self):
        self.assertIn('(SERVER.md)', (ROOT / 'README.md').read_text())
        for name in ('.env.example', 'compose.yaml'):
            self.assertTrue((ROOT / name).exists())
        self.assertIn('--set-password', GUIDE)
