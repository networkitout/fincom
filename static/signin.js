'use strict';

// Signing in, and the Sign-in panel in Settings. The server decides who's signed in: it answers 401 to everyone else, and
// readJson() in app.js shows this page when that happens.

let signedOut = false;

const securityEvents = {
  'sign-in': 'Signed in',
  'sign-in-failed': 'Wrong password',
  'password-failed': 'Wrong password while changing it',
  locked: 'Sign-in paused for 15 minutes',
  'sign-out': 'Signed out',
  'sign-out-others': 'Signed out other devices',
  'password-changed': 'Password changed',
  'password-set': 'Password set on the server',
};
const securityWarnings = new Set(['sign-in-failed', 'password-failed', 'locked']);

function passwordField(label, name, autocomplete) {
  return `<label class="field"><span>${h(label)}</span>
    <input name="${name}" type="password" autocomplete="${autocomplete}" maxlength="200" required></label>`;
}

// Password managers need a name to file the password under.
const passwordOwner = '<input name="username" value="fincom" autocomplete="username" hidden>';

function signInPage(setup) {
  const body = setup ? `<div class="stack">
      <p>Set a password before using FinCom. On the computer that runs it, open a terminal in the FinCom folder and run:</p>
      <pre class="command">docker compose exec fincom python -m fincom --set-password</pre>
      <p class="subtext">Without Docker, run <code>python3 -m fincom --set-password</code> instead.</p>
      <div class="actions">${button('Continue', 'reload', {style: 'primary'})}</div>
    </div>` : form('sign-in', passwordOwner + passwordField('Password', 'password', 'current-password'), 'Sign in');
  return `<section class="panel sign-in"><div class="sign-in-head"><img src="/favicon.svg" width="40" height="40" alt="">
      <h1>${setup ? 'Set up sign-in' : 'Sign in to FinCom'}</h1></div>
    <div class="panel-body">${body}</div></section>`;
}

function showSignIn(setup) {
  signedOut = true;
  // Drop what's on the screen and in memory, and ignore anything still loading.
  requestNumber += 1;
  view = undefined;
  editing = null;
  if (dialog.open) dialog.close();
  toast.hidden = true;
  document.body.classList.add('signed-out');
  main.innerHTML = signInPage(setup);
  (main.querySelector('input[type=password]') || main.querySelector('button')).focus();
}

function showSignedIn() {
  if (!signedOut) return;
  signedOut = false;
  document.body.classList.remove('signed-out');
}

async function postSignIn(path, payload = {}) {
  return readJson(await fetch(path, {
    method: 'POST', headers: {'Content-Type': 'application/json', 'X-FinCom-Request': '1'}, body: JSON.stringify(payload),
  }));
}

// Forms that go to the sign-in service instead of saving to the workspace.
const signInForms = {
  async 'sign-in'(data) {
    await postSignIn('/api/sign-in', {password: data.get('password')});
    main.innerHTML = '<div class="loading">Loading FinCom…</div>';
    await load();
  },
  async password(data) {
    if (data.get('new') !== data.get('again')) throw new Error('Those new passwords don’t match. Type them again.');
    await postSignIn('/api/password', {current: data.get('current'), new: data.get('new')});
    dialog.close();
    await load();
    notify('Password changed. Your other devices need to sign in again.');
  },
};

async function submitSignIn(submitted) {
  const error = submitted.querySelector('.error');
  const submitButton = submitted.querySelector('button[type=submit]');
  error.textContent = '';
  submitButton.disabled = true;
  try {
    await signInForms[submitted.dataset.form](new FormData(submitted));
  } catch (failure) {
    error.textContent = failure.message;
    submitButton.disabled = false;
    submitted.querySelector('input[type=password]').select();
  }
}

function passwordDialog() {
  openDialog('Change password', form('password', `${passwordOwner}<div class="stack">
    ${passwordField('Current password', 'current', 'current-password')}
    ${passwordField('New password', 'new', 'new-password')}
    ${passwordField('New password again', 'again', 'new-password')}
    <p class="subtext">Use at least 12 characters, with three of these: lowercase letters, uppercase letters, numbers, and symbols.
      Your other devices will need to sign in again.</p></div>`, 'Change password'));
}

function deviceName(agent) {
  const browser = [[/Edg/, 'Edge'], [/Firefox|FxiOS/, 'Firefox'], [/Chrome|CriOS/, 'Chrome'], [/Safari/, 'Safari']];
  const system = [[/iPhone/, 'iPhone'], [/iPad/, 'iPad'], [/Android/, 'Android'], [/Mac OS/, 'Mac'], [/Windows/, 'Windows'], [/Linux/, 'Linux']];
  const name = list => list.find(([pattern]) => pattern.test(agent))?.[1];
  return [name(browser), name(system)].filter(Boolean).join(' on ') || 'Unknown device';
}

const momentLabel = seconds => timestamp.format(new Date(seconds * 1000));

function securityPanel() {
  if (!view.security) return '';
  const {devices, activity} = view.security;
  const list = devices.map(row => `<div class="history-row"><div><strong>${h(deviceName(row.device))}</strong>
      <div class="meta">Signed in ${momentLabel(row.signed_in)} · Last used ${momentLabel(row.last_used)}</div></div>
    ${row.current ? badge('This device', 'green') : ''}</div>`).join('');
  const rows = activity.map(row => `<tr><td class="date-cell">${momentLabel(row.at)}</td>
    <td>${securityWarnings.has(row.event) ? badge(securityEvents[row.event], 'amber') : h(securityEvents[row.event] ?? row.event)}</td>
    <td>${row.device || row.address ? `${h(deviceName(row.device))}<div class="meta">${h(row.address)}</div>` : '—'}</td></tr>`).join('');
  return `<section class="panel section">${panelHead('Sign-in', 'Each device stays signed in for 7 days.',
    `<div class="actions">${button('Change password', 'change-password', {style: 'small'})}
      ${devices.length > 1 ? button('Sign out other devices', 'sign-out-others', {style: 'small'}) : ''}
      ${button('Sign out', 'sign-out', {symbol: 'signout', style: 'small'})}</div>`)}
    <div class="panel-body stack">${list}</div>
    <details class="panel-body"><summary>Recent sign-in activity (${activity.length})</summary>
      ${gridTable([['When'], ['What happened'], ['Device']], rows, '')}</details>
  </section>`;
}

const signInCommands = {
  'change-password': passwordDialog,
  async 'sign-out'() {
    await postSignIn('/api/sign-out');
    showSignIn(false);
  },
  async 'sign-out-others'() {
    const {count} = await postSignIn('/api/sign-out-others');
    await load();
    notify(`Signed out ${count} other ${count === 1 ? 'device' : 'devices'}.`);
  },
};

document.addEventListener('click', async event => {
  const control = event.target.closest('[data-command]');
  const action = signInCommands[control?.dataset.command];
  if (!action) return;
  control.disabled = true;
  try {
    await action();
  } catch (failure) {
    notify(failure.message);
  } finally {
    control.disabled = false;
  }
});
