'use strict';

// Settings → Bank sync. SimpleFIN reads balances; the server keeps the connection and records them in the workspace.

const simplefinBridge = 'https://beta-bridge.simplefin.org/';

async function postBank(path, payload = {}) {
  return readJson(await fetch(path, {
    method: 'POST', headers: {'Content-Type': 'application/json', 'X-FinCom-Request': '1'}, body: JSON.stringify(payload),
  }));
}

function bankTargets() {
  const {state} = view;
  return [
    ['', 'Don’t sync'],
    ['spending', /spending account/i.test(state.settings.account) ? state.settings.account : `${state.settings.account} (spending account)`],
    ...state.debts.filter(debt => debt.active).map(debt => [`debt:${debt.id}`, `${debt.name} (debt)`]),
    ...state.cash_accounts.filter(account => account.active).map(account => [`cash:${account.id}`, `${account.name} (cash)`]),
  ];
}

// What FinCom will write, so a card that reports its debt the other way round is caught before saving.
function bankPreview(balance, target, flip) {
  if (!target || balance == null) return 'Not synced';
  // Adding 0 turns -0 into 0, so a zero balance doesn't read as "-$0.00".
  const value = (flip ? -balance : balance) + 0;
  if (!target.startsWith('debt:')) return `Records ${money(value)}`;
  const owed = -value + 0;
  return owed >= 0 ? `Records ${money(owed)} owed` : `Records a ${money(-owed)} credit`;
}

function bankRow(account, index) {
  const link = account.link || {target: '', flip: false};
  const choices = bankTargets();
  const linked = choices.some(([value]) => value === link.target) ? link.target : '';
  return `<div class="bank-row" data-account="${h(account.id)}" data-balance="${account.balance ?? ''}">
    <div><strong>${h(account.name)}</strong>
      <div class="meta">${h(account.connection || 'SimpleFIN')} · ${money(account.balance)} on ${dateLabel(account.date)}
        ${account.currency && account.currency !== 'USD' ? ` · ${h(account.currency)} isn’t synced` : ''}</div></div>
    <div class="bank-link">
      <label class="field"><span>FinCom account</span><select name="target-${index}">${choices.map(([value, label]) =>
        `<option value="${h(value)}"${value === linked ? ' selected' : ''}>${h(label)}</option>`).join('')}</select></label>
      ${checkbox('Flip sign', `flip-${index}`, link.flip)}
      <span class="meta" data-preview>${h(bankPreview(account.balance, linked, link.flip))}</span>
    </div>
  </div>`;
}

function bankPanel() {
  const bank = view.bank;
  if (!bank) return '';
  const intro = 'Fills in balances from your banks each morning through SimpleFIN. FinCom only reads balances: it never sees ' +
    'your bank passwords and can’t move money.';
  if (!bank.connected) {
    return `<section class="panel section">${panelHead('Bank sync', intro)}
      <div class="panel-body stack">
        <ol class="steps">
          <li>Open <a href="${simplefinBridge}" target="_blank" rel="noopener noreferrer">SimpleFIN Bridge</a>, sign up, and
            connect your banks there.</li>
          <li>In SimpleFIN Bridge, create a setup token for a new app.</li>
          <li>Paste the token here. It works once, and FinCom swaps it for a private connection.</li>
        </ol>
        ${form('bank-connect', `<label class="field"><span>SimpleFIN setup token</span>
          <textarea name="token" rows="3" autocomplete="off" spellcheck="false" required></textarea></label>`, 'Connect')}
      </div></section>`;
  }
  const problems = [bank.problem, ...bank.messages].filter(Boolean);
  const checked = bank.last_sync ? `Last checked ${momentLabel(bank.last_sync)}.` : 'Not checked yet.';
  return `<section class="panel section">${panelHead('Bank sync', intro,
    `<div class="actions">${button('Sync now', 'bank-sync', {style: 'small', title: 'Sync bank balances now'})}
      ${button('Disconnect', 'bank-disconnect', {style: 'small', title: 'Disconnect SimpleFIN'})}</div>`)}
    <div class="panel-body stack">
      <p class="subtext">${checked} FinCom checks every morning. A balance you enter yourself with a later date is kept.</p>
      ${problems.length ? callout(problems.map(text => `<p>${h(text)}</p>`).join('') +
        '<p>Problems with a bank’s sign-in are fixed in SimpleFIN Bridge.</p>', 'amber') : ''}
      ${bank.accounts.length ? form('bank-links', `<div class="stack">${bank.accounts.map(bankRow).join('')}</div>`, 'Save links')
        : '<p class="subtext">SimpleFIN hasn’t listed any accounts yet. Connect banks in SimpleFIN Bridge, then choose Sync now.</p>'}
    </div></section>`;
}

const bankForms = {
  async 'bank-connect'(data) {
    await postBank('/api/bank/connect', {token: data.get('token')});
    await load();
    notify(view.bank.accounts.length ? 'SimpleFIN connected. Choose which FinCom account each bank account fills in.'
      : 'SimpleFIN connected, but it hasn’t listed any accounts yet.');
  },
  async 'bank-links'(data, submitted) {
    const links = {};
    submitted.querySelectorAll('[data-account]').forEach((row, index) => {
      links[row.dataset.account] = {target: data.get(`target-${index}`), flip: data.get(`flip-${index}`) === 'on'};
    });
    const {recorded} = await postBank('/api/bank/links', {links});
    await load();
    notify(recorded.length ? `Links saved. Balances recorded for ${recorded.join(', ')}.` : 'Links saved. Balances were already up to date.');
  },
};

async function submitBank(submitted) {
  const error = submitted.querySelector('.error');
  const submitButton = submitted.querySelector('button[type=submit]');
  error.textContent = '';
  submitButton.disabled = true;
  try {
    await bankForms[submitted.dataset.form](new FormData(submitted), submitted);
  } catch (failure) {
    error.textContent = failure.message;
    submitButton.disabled = false;
  }
}

const bankCommands = {
  async 'bank-sync'() {
    const {recorded} = await postBank('/api/bank/sync');
    await load();
    notify(recorded.length ? `Balances recorded for ${recorded.join(', ')}.` : 'Checked SimpleFIN. No balances changed.');
  },
  'bank-disconnect'() {
    openDialog('Disconnect SimpleFIN?', `<div class="stack">
      <p>FinCom stops syncing and forgets the connection and its links. Balances already recorded stay.</p>
      <p class="subtext">To stop SimpleFIN sharing your data with FinCom completely, also remove the app in SimpleFIN Bridge.</p>
      <div class="dialog-actions">${button('Cancel', 'close', {style: 'link'})}${button('Disconnect', 'bank-disconnect-confirm', {style: 'primary'})}</div></div>`);
  },
  async 'bank-disconnect-confirm'() {
    await postBank('/api/bank/disconnect');
    dialog.close();
    await load();
    notify('SimpleFIN disconnected.');
  },
};

document.addEventListener('click', async event => {
  const control = event.target.closest('[data-command]');
  const action = bankCommands[control?.dataset.command];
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

document.addEventListener('change', event => {
  const row = event.target.closest('.bank-row');
  if (!row) return;
  const target = row.querySelector('select').value;
  const flip = row.querySelector('input[type=checkbox]').checked;
  const balance = row.dataset.balance === '' ? null : Number(row.dataset.balance);
  row.querySelector('[data-preview]').textContent = bankPreview(balance, target, flip);
});
