'use strict';

const transfers = () => view.state.consolidations || [];
const cardsForTransfer = () => view.state.debts.filter(row => row.active && row.kind === 'revolving');
const transferTotal = entry => entry.payments.reduce((sum, row) => sum + row.paid, 0);
const releasedBudget = entry => entry.payments.reduce((sum, row) => sum + (row.before === row.paid ? row.budget : 0), 0);
const previousTransfers = loan => transfers().filter(entry => entry.loan_id === loan);
const allocated = entries => entries.reduce((sum, entry) => sum + transferTotal(entry), 0);
const budgetChange = cents => cents === 0 ? 'No monthly change' :
  money(Math.abs(cents)) + (cents > 0 ? ' less per month' : ' more per month');

function transferHistory() {
  if (!transfers().length) return '';
  const loans = [...new Set(transfers().map(entry => entry.loan_id))].reverse();
  return `<section class="panel section">${panelHead('Consolidation history',
    'Loan-funded payments move debt between accounts. Monthly changes compare linked card budgets with the loan payment.')}
    <div class="panel-body stack">${loans.map(id => {
      const entries = previousTransfers(id);
      const last = entries.at(-1);
      const moved = allocated(entries);
      const left = last.principal - last.fee - moved;
      const released = entries.reduce((sum, entry) => sum + releasedBudget(entry), 0);
      return `<div class="transfer-box">
        <div class="transfer-line"><strong>${h(last.name)}</strong>${badge(budgetChange(released - last.monthly),
          released > last.monthly ? 'green' : released < last.monthly ? 'amber' : '')}</div>
        <p class="subtext">${money(moved)} transferred · ${money(left)} unallocated · ${money(last.fee)} withheld</p>
        ${entries.slice().reverse().map(entry => `<div class="history-row">
          <span>${dateLabel(entry.date, true)} · ${money(transferTotal(entry))}
            <span class="meta">${entry.payments.map(row => h(row.name)).join(', ')}</span></span>
          ${button('View receipt', 'transfer-receipt', {id: entry.id, style: 'small',
            title: `View ${entry.name} receipt for ${dateLabel(entry.date, true)}`})}</div>`).join('')}
        ${left && getDebt(id)?.active ? button('Record more payments', 'consolidate', {id, style: 'small'}) : ''}
      </div>`;
    }).join('')}</div></section>`;
}

function transferReceipt(entry, preview = false) {
  const entries = previousTransfers(entry.loan_id);
  const prior = preview ? entries : entries.slice(0, entries.indexOf(entry));
  const total = transferTotal(entry);
  const left = entry.principal - entry.fee - allocated(prior) - total;
  const relief = releasedBudget(entry);
  const delta = relief - (entry.added_bill ? entry.monthly : 0);
  return `<div class="stack">
    <div class="transfer-box">
      <div class="transfer-line"><strong>${h(entry.name)}</strong>${dateLabel(entry.date, true)}</div>
      <p class="subtext">${money(entry.principal)} principal · ${money(entry.fee)} withheld${prior.length ?
        ' · ' + money(allocated(prior)) + ' previously allocated' : ''}</p>
      <div class="transfer-line"><strong>${money(total)} transferred</strong><span>${money(left)} unallocated</span></div>
    </div>
    <h3>Card balances</h3>
    ${entry.payments.map(row => `<div>
      <div class="transfer-line"><strong>${h(row.name)}</strong><span>${money(row.paid)} paid</span></div>
      <p class="subtext">${money(row.before)} → ${money(row.before - row.paid)} · ${row.before === row.paid ?
        'Minimum and budget reset to $0.00' : 'Partial payment, budget unchanged'}</p>
      ${row.previous !== row.before ? `<p class="subtext">Previous tracked balance was ${balanceLabel(row.previous)}.</p>` : ''}
    </div>`).join('')}
    <div class="transfer-box">
      <strong>${budgetChange(delta)}</strong>
      <p class="subtext">${money(relief)} released from monthly card budgets. The ${money(entry.monthly)} loan payment
        ${entry.added_bill ? 'is a new monthly bill.' : 'was already in your budget.'}</p>
      <h3>Paycheck commitments</h3>
      <div class="transfer-periods"><span>Payday</span><span>Before</span><span>After</span><span>Left after</span>
        ${entry.periods.map(row => `<span>${dateLabel(row.start)}</span><span>${money(row.before)}</span>
          <span>${money(row.after)}</span><span class="${row.income != null && row.income < row.after ? 'warning-text' : ''}">${money(row.income == null ? null : row.income - row.after)}</span>`).join('')}
      </div>
      <p class="meta">All paycheck bills and expenses at ${preview ? 'preview' : 'recording'} time. A dash means no paycheck amount is set.</p>
    </div>
    ${entry.notes ? `<p class="subtext">${h(entry.notes)}</p>` : ''}
    <p class="subtext">Check the next statement for interest or new charges. Review any remaining minimums on partially paid cards.</p>
  </div>`;
}

function showTransfer(id) {
  const entry = transfers().find(row => row.id === id);
  if (entry) openDialog('Consolidation receipt', transferReceipt(entry));
}

function transferDialog(id = '') {
  if (!cardsForTransfer().length) {
    openDialog('Consolidate debt', `<p>Add an active credit card in Debt tracker to record its payoff.</p>
      <div class="dialog-actions">${button('Add debt', 'debt', {style: 'primary'})}</div>`);
    return;
  }
  const loans = view.state.debts.filter(debt => debt.active && debt.kind === 'installment');
  const options = [['', 'New installment loan'], ...loans.map(loan => [loan.id, loan.name])];
  openDialog('Consolidate debt', form('consolidate', `
    <fieldset class="transfer-fields stack">
      <p class="subtext">Record payments that have posted. FinCom won’t send money or count the loan as income.</p>
      <div class="form-grid">${selectField('Source loan', 'loan_id', options, id)}
        ${dateField('Payments posted', 'date', view.today, {required: true, max: view.today})}</div>
      <div data-new-loan class="form-grid">${field('Loan name', 'name', '', {required: true})}
        ${moneyField('APR (%)', 'apr', null, {max: 1000, placeholder: 'Optional'})}</div>
      <div class="form-grid">${moneyField('Original principal', 'principal', null, {required: true, min: '.01'})}
        ${moneyField('Fee withheld', 'fee', 0, {required: true})}</div>
      <div data-new-bill class="form-grid">${moneyField('Monthly payment', 'monthly', null, {required: true, min: '.01'})}
        ${dateField('First payment due', 'first_due', '', {required: true})}</div>
      <p class="subtext" data-loan-note></p>
      <h3>Card payments</h3>
      <p class="subtext">Check each balance just before payment. Enter the actual amount paid from this loan.</p>
      <div class="stack" data-payments></div>
      <div class="actions">${button('Add another card', 'add-transfer-card', {symbol: 'plus', style: 'small'})}</div>
      <div class="transfer-box" data-transfer-total aria-live="polite"></div>
      ${memo('')}
    </fieldset>
    <div data-review hidden></div>`, 'Review consolidation'));
  const editor = dialog.querySelector('form');
  editor.dataset.revision = view.state.revision;
  setLoanFields(editor);
  appendCard(editor);
  editor.addEventListener('input', () => transferSummary(editor));
  editor.addEventListener('change', event => {
    if (event.target.name === 'loan_id') setLoanFields(editor);
    if (event.target.name === 'card_id') fillCard(event.target.closest('[data-allocation]'));
    transferSummary(editor);
  });
}

function setLoanFields(editor) {
  const fields = editor.elements;
  const loan = getDebt(fields.loan_id.value);
  const bill = loan && getBill(loan.bill_id);
  const prior = previousTransfers(loan?.id)[0];
  for (const [selector, hide] of [['[data-new-loan]', !!loan], ['[data-new-bill]', !!bill]]) {
    const group = editor.querySelector(selector);
    group.hidden = hide;
    for (const input of group.querySelectorAll('input')) input.disabled = hide;
  }
  fields.principal.value = numberValue(prior?.principal ?? (loan ? latest(loan).amount : null));
  fields.fee.value = numberValue(prior?.fee ?? 0);
  fields.principal.readOnly = fields.fee.readOnly = !!prior;
  fields.monthly.value = numberValue(loan ? debtRegular(loan) ?? debtMinimum(loan) : null);
  editor.querySelector('[data-loan-note]').textContent = bill ?
    `Using the existing ${bill.name} bill. ${prior ? 'Original loan terms are locked.' : 'Verify the original principal.'} The loan balance stays unchanged.` :
    'Creates a monthly paycheck bill starting on the first due date. Only include fees deducted from the proceeds.';
}

function appendCard(editor, focus = false) {
  const group = editor.querySelector('[data-payments]');
  const choices = cardsForTransfer().map(card => [card.id, card.name]);
  const selected = Array.from(group.querySelectorAll('select'), node => node.value);
  const next = choices.find(([id]) => !selected.includes(id));
  if (!next) return;
  group.insertAdjacentHTML('beforeend', `<fieldset class="transfer-box" data-allocation>
    <legend>Card payment</legend>
    ${selectField('Credit card', 'card_id', choices, next[0])}
    <div class="form-grid">${moneyField('Balance before', 'before', null, {required: true, min: '.01'})}
      ${moneyField('Amount paid', 'paid', null, {required: true, min: '.01'})}</div>
    <div class="transfer-line"><span class="subtext" data-remaining></span>
      ${button('Remove', 'remove-transfer-card', {style: 'small link'})}</div>
  </fieldset>`);
  const row = group.lastElementChild;
  fillCard(row);
  transferSummary(editor);
  if (focus) row.querySelector('select').focus();
}

function fillCard(row) {
  const card = getDebt(row.querySelector('select').value);
  const balance = latest(card);
  row.querySelector('[name=before]').value = row.querySelector('[name=paid]').value =
    balance.amount > 0 ? numberValue(balance.amount) : '';
  row.dataset.asOf = balance.date || '';
}

function transferPayload(editor) {
  const data = new FormData(editor);
  const payload = Object.fromEntries(data);
  for (const key of ['principal', 'fee', 'monthly', 'apr']) payload[key] = parseCents(data.get(key) || '');
  payload.payments = Array.from(editor.querySelectorAll('[data-allocation]'), row => ({
    card_id: row.querySelector('select').value, before: parseCents(row.querySelector('[name=before]').value),
    paid: parseCents(row.querySelector('[name=paid]').value),
  }));
  for (const key of ['card_id', 'before', 'paid']) delete payload[key];
  return payload;
}

function transferSummary(editor) {
  const payload = transferPayload(editor);
  const prior = allocated(previousTransfers(payload.loan_id));
  const paid = transferTotal(payload);
  const left = payload.principal - payload.fee - prior - paid;
  const rows = editor.querySelectorAll('[data-allocation]');
  rows.forEach((row, index) => {
    const payment = payload.payments[index];
    row.querySelector('[data-remaining]').textContent =
      (row.dataset.asOf ? `As of ${dateLabel(row.dataset.asOf)} · ` : '') +
      (payment.before == null ? 'Enter balance' : money(payment.before - payment.paid) + ' left on card');
    row.querySelector('button').hidden = rows.length === 1;
  });
  editor.querySelector('[data-command="add-transfer-card"]').hidden = rows.length >= cardsForTransfer().length;
  editor.querySelector('[data-transfer-total]').innerHTML = `
    <div class="transfer-line"><strong>${money(paid)} to cards</strong>
      ${payload.principal ? badge(money(Math.abs(left)) + (left < 0 ? ' over proceeds' : ' unallocated'), left < 0 ? 'amber' : 'green') : ''}</div>
    ${prior ? `<p class="subtext">${money(prior)} already allocated from this loan.</p>` : ''}`;
}

function editTransfer(editor) {
  const fields = editor.querySelector('.transfer-fields');
  fields.hidden = fields.disabled = false;
  editor.querySelector('[data-review]').hidden = true;
  editor.querySelector('[type=submit]').textContent = 'Review consolidation';
  editor.querySelector('.error').textContent = '';
  editor.elements.loan_id.focus();
  dialog.scrollTop = 0;
}

async function submitTransfer(editor) {
  const fields = editor.querySelector('.transfer-fields');
  const review = editor.querySelector('[data-review]');
  const preview = review.hidden;
  const submit = editor.querySelector('[type=submit]');
  if (submit.disabled) return;
  const error = editor.querySelector('.error');
  submit.disabled = true;
  if (preview) editor.transfer = transferPayload(editor);
  fields.disabled = true;
  try {
    const response = await fetch('/api/mutate', {method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-FinCom-Request': '1'},
      body: JSON.stringify({action: preview ? 'preview-consolidation' : 'consolidate',
        payload: editor.transfer, revision: Number(editor.dataset.revision)})});
    const result = await readJson(response);
    if (preview) {
      if (!editor.isConnected) return;
      fields.hidden = true;
      review.innerHTML = transferReceipt(result, true) + button('Edit entries', 'edit-transfer', {style: 'small'});
      review.hidden = false;
      submit.textContent = 'Record consolidation';
      review.querySelector('button').focus();
      dialog.scrollTop = 0;
    } else {
      if (editor.isConnected) dialog.close();
      notify(messages.consolidate, result.revision - 1);
      await load();
    }
  } catch (failure) {
    error.textContent = failure.message;
    if (preview) fields.disabled = false;
    error.scrollIntoView({block: 'nearest'});
  } finally {
    submit.disabled = false;
  }
}
