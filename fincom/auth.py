"""Sign-in for FinCom's one account.

Everything here lives in its own database file, so workspace backups, restores, and reverts never carry or change a password.
"""
import getpass
import hashlib
import hmac
import os
import secrets
import sqlite3
import sys
import time
from contextlib import closing
from threading import Lock


COOKIE = 'fincom_session'
SESSION_SECONDS = 7 * 24 * 60 * 60
SEEN_SECONDS = 5 * 60
MAX_FAILURES = 10
LOCK_SECONDS = 15 * 60
LOG_LIMIT = 500
LOG_SHOWN = 50
KEY_PREFIX = 'fincom-key-'
SCRYPT = {'n': 2 ** 15, 'r': 8, 'p': 3}


class WrongPassword(Exception):
    """The password doesn't match."""


class Locked(Exception):
    """Too many wrong passwords."""


class NotReady(Exception):
    """No password has been set."""


def auth_path(database):
    return database.with_suffix('.auth.sqlite3')


def normal(password):
    # A password pasted from a password manager can bring a space or newline along.
    return password.strip().encode('utf-8')


def check_strength(password):
    text = password.strip()
    if len(text) < 12:
        raise ValueError('Use a password of at least 12 characters.')
    if len(text) > 200:
        raise ValueError('Use a password of 200 characters or fewer.')
    kinds = [str.islower, str.isupper, str.isdigit, lambda letter: not letter.isalnum()]
    if sum(any(map(kind, text)) for kind in kinds) < 3:
        raise ValueError('Use at least three of these: lowercase letters, uppercase letters, numbers, and symbols.')


def derive(password, salt, n, r, p):
    return hashlib.scrypt(normal(password), salt=salt, n=n, r=r, p=p, maxmem=128 * 1024 * 1024, dklen=32)


def hash_password(password):
    salt = secrets.token_bytes(16)
    n, r, p = SCRYPT['n'], SCRYPT['r'], SCRYPT['p']
    return f'scrypt${n}${r}${p}${salt.hex()}${derive(password, salt, n, r, p).hex()}'


def matches(password, stored):
    try:
        kind, n, r, p, salt, digest = stored.split('$')
        return kind == 'scrypt' and hmac.compare_digest(
            derive(password, bytes.fromhex(salt), int(n), int(r), int(p)), bytes.fromhex(digest))
    except ValueError:
        return False


def fingerprint(token):
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


class Auth:
    def __init__(self, path, clock=time.time, https=False):
        self.path = path
        self.clock = clock
        self.https = https
        # One password check at a time, so guesses can't outrun the count or use up memory.
        self.checking = Lock()
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS account (id INTEGER PRIMARY KEY CHECK (id = 1), password TEXT, '
                       'failures INTEGER NOT NULL DEFAULT 0, locked_until REAL NOT NULL DEFAULT 0)')
            db.execute('INSERT OR IGNORE INTO account (id) VALUES (1)')
            # Only a hash of each token is kept, so reading this file isn't enough to sign in.
            db.execute('CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, signed_in REAL, last_used REAL, '
                       'device TEXT, address TEXT)')
            db.execute('CREATE TABLE IF NOT EXISTS log (id INTEGER PRIMARY KEY, at REAL, event TEXT, device TEXT, address TEXT)')
            # One connector key at a time. It reads the strategy export and nothing else.
            db.execute('CREATE TABLE IF NOT EXISTS connector (token TEXT PRIMARY KEY, created REAL, last_used REAL)')
        os.chmod(path, 0o600)

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    def ready(self):
        with closing(self.connect()) as db:
            return db.execute('SELECT password FROM account').fetchone()[0] is not None

    def session(self, token):
        """Whether a token belongs to someone who is signed in."""
        if not token:
            return False
        now = self.clock()
        with closing(self.connect()) as db, db:
            row = db.execute('SELECT signed_in, last_used FROM sessions WHERE token = ?', (fingerprint(token),)).fetchone()
            if row is None or now - row[0] >= SESSION_SECONDS:
                return False
            if now - row[1] >= SEEN_SECONDS:
                db.execute('UPDATE sessions SET last_used = ? WHERE token = ?', (now, fingerprint(token)))
        return True

    def connector_key(self, key):
        """Whether a key is the current connector key. Only the strategy export accepts one."""
        if not key or not key.startswith(KEY_PREFIX):
            return False
        now = self.clock()
        with closing(self.connect()) as db, db:
            row = db.execute('SELECT last_used FROM connector WHERE token = ?', (fingerprint(key),)).fetchone()
            if row is None:
                return False
            if row[0] is None or now - row[0] >= SEEN_SECONDS:
                db.execute('UPDATE connector SET last_used = ? WHERE token = ?', (now, fingerprint(key)))
        return True

    def create_connector_key(self, device='', address=''):
        """Replaces any earlier key. The key itself is returned once and never stored."""
        key = KEY_PREFIX + secrets.token_urlsafe(32)
        with closing(self.connect()) as db, db:
            db.execute('DELETE FROM connector')
            db.execute('INSERT INTO connector VALUES (?, ?, NULL)', (fingerprint(key), self.clock()))
            self._log(db, 'connector-key-created', device, address)
        return key

    def remove_connector_key(self, device='', address=''):
        with closing(self.connect()) as db, db:
            if db.execute('DELETE FROM connector').rowcount:
                self._log(db, 'connector-key-removed', device, address)

    def sign_in(self, password, device='', address='', replacing=None):
        with self.checking, closing(self.connect()) as db, db:
            self._check(db, password, 'sign-in-failed', device, address)
            if replacing:
                db.execute('DELETE FROM sessions WHERE token = ?', (fingerprint(replacing),))
            return self._start(db, 'sign-in', device, address)

    def sign_out(self, token, device='', address=''):
        with closing(self.connect()) as db, db:
            db.execute('DELETE FROM sessions WHERE token = ?', (fingerprint(token),))
            self._log(db, 'sign-out', device, address)

    def sign_out_others(self, token, device='', address=''):
        with closing(self.connect()) as db, db:
            db.execute('DELETE FROM sessions WHERE signed_in <= ?', (self.clock() - SESSION_SECONDS,))
            count = db.execute('DELETE FROM sessions WHERE token != ?', (fingerprint(token),)).rowcount
            self._log(db, 'sign-out-others', device, address)
        return count

    def change_password(self, current, new, device='', address=''):
        """Ends every session and returns a new one for the device that made the change."""
        with self.checking, closing(self.connect()) as db, db:
            self._check(db, current, 'password-failed', device, address)
            check_strength(new)
            self._save(db, new)
            return self._start(db, 'password-changed', device, address)

    def set_password(self, new):
        """For the server command. It needs no current password, so it also recovers a forgotten one."""
        check_strength(new)
        with self.checking, closing(self.connect()) as db, db:
            self._save(db, new)
            self._log(db, 'password-set', '', '')

    def overview(self, token):
        mine = fingerprint(token) if token else None
        with closing(self.connect()) as db:
            devices = db.execute('SELECT token, signed_in, last_used, device, address FROM sessions WHERE signed_in > ? '
                                 'ORDER BY token = ? DESC, last_used DESC', (self.clock() - SESSION_SECONDS, mine)).fetchall()
            log = db.execute('SELECT at, event, device, address FROM log ORDER BY id DESC LIMIT ?', (LOG_SHOWN,)).fetchall()
            key = db.execute('SELECT created, last_used FROM connector').fetchone()
        return {'connector': key and {'created': key[0], 'last_used': key[1]},
                'devices': [{'current': found == mine, 'signed_in': signed_in, 'last_used': last_used, 'device': device,
                             'address': address} for found, signed_in, last_used, device, address in devices],
                'activity': [{'at': at, 'event': event, 'device': device, 'address': address}
                             for at, event, device, address in log]}

    def _check(self, db, password, event, device, address):
        now = self.clock()
        db.execute('BEGIN IMMEDIATE')
        stored, failures, locked_until = db.execute('SELECT password, failures, locked_until FROM account').fetchone()
        if stored is None:
            raise NotReady
        if now < locked_until:
            raise Locked
        if matches(password, stored):
            db.execute('UPDATE account SET failures = 0, locked_until = 0')
            return
        failures += 1
        self._log(db, event, device, address)
        if failures >= MAX_FAILURES:
            db.execute('UPDATE account SET failures = 0, locked_until = ?', (now + LOCK_SECONDS,))
            self._log(db, 'locked', device, address)
        else:
            db.execute('UPDATE account SET failures = ?', (failures,))
        # Raising undoes whatever isn't committed, and the count has to last.
        db.commit()
        raise WrongPassword

    def _save(self, db, password):
        db.execute('UPDATE account SET password = ?, failures = 0, locked_until = 0', (hash_password(password),))
        db.execute('DELETE FROM sessions')
        db.execute('DELETE FROM connector')

    def _start(self, db, event, device, address):
        now = self.clock()
        token = secrets.token_urlsafe(32)
        db.execute('DELETE FROM sessions WHERE signed_in <= ?', (now - SESSION_SECONDS,))
        db.execute('INSERT INTO sessions VALUES (?, ?, ?, ?, ?)', (fingerprint(token), now, now, device[:300], address))
        self._log(db, event, device, address)
        return token

    def _log(self, db, event, device, address):
        db.execute('INSERT INTO log (at, event, device, address) VALUES (?, ?, ?, ?)', (self.clock(), event, device[:300], address))
        db.execute('DELETE FROM log WHERE id <= (SELECT max(id) FROM log) - ?', (LOG_LIMIT,))


def set_from_terminal(auth):
    """Ask for a new password, or read one line when it's piped in. Returns an exit code."""
    try:
        if sys.stdin.isatty():
            password = getpass.getpass('New FinCom password: ')
            if getpass.getpass('Type it again: ') != password:
                raise ValueError('Those passwords don’t match. Try again.')
        else:
            password = sys.stdin.readline()
        auth.set_password(password)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print('\nThe password wasn’t changed.', file=sys.stderr)
        return 1
    print('FinCom password set. Every device needs to sign in again.')
    return 0
