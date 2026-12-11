"""Checks the rules in DESIGN.md that a test can check. When one fails, read DESIGN.md before changing the test."""
import re
from pathlib import Path
from unittest import TestCase

from fincom.__main__ import FILES


ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / 'static'
CSS = (STATIC / 'styles.css').read_text()
GUIDE = (ROOT / 'DESIGN.md').read_text()
SCRIPTS = {path.name: path.read_text() for path in sorted(STATIC.glob('*.js'))}
PAGE = (STATIC / 'index.html').read_text()

# Colors written straight into rules from before the design system. Lower this when you replace some. Never raise it.
OLD_LITERAL_COLORS = 97


def token_blocks():
    """The custom properties set on the whole page, for the light and dark themes."""
    light, dark = {}, {}
    for selector, body in re.findall(r'(:root[^{}]*)\{([^}]*)\}', CSS):
        found = dict(re.findall(r'(--[\w-]+):\s*([^;]+)', body))
        (dark if 'dark' in selector else light).update(found)
    return light, {**light, **dark}, dark


LIGHT, DARK, DARK_ONLY = token_blocks()


def luminance(color):
    digits = color.lstrip('#')
    if len(digits) == 3:
        digits = ''.join(digit * 2 for digit in digits)
    parts = [int(digits[index:index + 2], 16) / 255 for index in (0, 2, 4)]
    parts = [part / 12.92 if part <= .04045 else ((part + .055) / 1.055) ** 2.4 for part in parts]
    return .2126 * parts[0] + .7152 * parts[1] + .0722 * parts[2]


def contrast(first, second):
    high, low = sorted((luminance(first), luminance(second)), reverse=True)
    return (high + .05) / (low + .05)


class TokenTest(TestCase):
    def test_every_token_used_is_defined(self):
        used = set(re.findall(r'var\((--[\w-]+)\)', CSS))
        defined = set(re.findall(r'(--[\w-]+):', CSS))
        self.assertEqual(used - defined, set())

    def test_colors_come_in_light_and_dark(self):
        colors = {name for name, value in LIGHT.items() if value.startswith('#')}
        self.assertEqual(colors - set(DARK_ONLY), set(), 'These colors have no dark value.')
        self.assertEqual(set(DARK_ONLY) - set(LIGHT), set(), 'These colors have no light value.')

    def test_every_token_is_in_the_guide(self):
        self.assertEqual([name for name in LIGHT if f'`{name}`' not in GUIDE], [])

    def test_text_colors_are_readable(self):
        pairs = [(text, surface) for text in ('--ink', '--muted', '--accent-dark') for surface in ('--surface', '--paper', '--inset')]
        pairs += [(f'--{tone}', f'--{tone}-light') for tone in ('green', 'amber', 'red')]
        pairs += [('--on-primary', '--primary'), ('--accent-dark', '--accent-light'), ('--ink', '--done-row'),
                  ('--muted', '--done-row'), ('--stamp', '--done-row'), ('--stamp', '--surface'), ('--ink', '--edit-hover')]
        for theme, tokens in (('light', LIGHT), ('dark', DARK)):
            for text, surface in pairs:
                with self.subTest(theme=theme, text=text, surface=surface):
                    self.assertGreaterEqual(contrast(tokens[text], tokens[surface]), 4.5)

    def test_new_rules_use_color_tokens(self):
        rules = re.sub(r':root[^{}]*\{[^}]*\}', '', CSS)
        literals = re.findall(r'#[0-9a-fA-F]{3,8}\b(?![^{};]*\{)', rules)
        self.assertLessEqual(len(literals), OLD_LITERAL_COLORS, 'Use a color token from DESIGN.md.')


class MarkupTest(TestCase):
    def test_nothing_the_security_policy_blocks(self):
        for name, source in {**SCRIPTS, 'index.html': PAGE}.items():
            with self.subTest(file=name):
                self.assertNotRegex(source, r'<[^>]*\sstyle=', 'Inline styles are blocked. Use a class or set it through the DOM.')
                self.assertNotRegex(source, r'<[^>]*\son(click|change|input|submit|key\w+)=', 'Inline handlers are blocked.')

    def test_every_script_is_served_in_order(self):
        loaded = re.findall(r'src="/([\w.]+\.js)"', PAGE)
        self.assertEqual(set(loaded), set(SCRIPTS))
        self.assertLessEqual({f'/{name}' for name in loaded}, set(FILES))
        self.assertLess(loaded.index('tables.js'), min(loaded.index(name) for name in ('billpay.js', 'directory.js', 'debts.js')))
        self.assertEqual(loaded[-1], 'app.js')

    def test_tables_follow_the_column_rules(self):
        for source in SCRIPTS.values():
            for name, body in re.findall(r"addTable\('(\w+)', \{(.*?)\n\}\);", source, re.DOTALL):
                with self.subTest(table=name):
                    columns = re.findall(r"^    (\w+): \{title: '([^']+)', weight: \d+, least: \d+(.*)\},$", body, re.MULTILINE)
                    first, last = columns[0], columns[-1]
                    self.assertIn("role: 'name'", first[2], 'The first column names the row.')
                    self.assertIn('locked: true', first[2])
                    self.assertEqual((last[1], "role: 'action'" in last[2]), ('Details', True), 'The last column opens Details.')
                    sorts = body.split('sorts:')[1]
                    self.assertEqual([key for key, _, _ in columns[:-1] if f'{key}: row =>' not in sorts], [], 'Every column sorts.')
