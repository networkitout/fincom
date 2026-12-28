'use strict';

// Bill pay on Overview, built from the shared parts in tables.js.

addTable('bills', {
  storage: 'fincom-bill-columns',
  columns: {
    bill: {title: 'Bill', weight: 21, least: 120, locked: true, role: 'name'},
    due: {title: 'Due', weight: 10, least: 62},
    plan: {title: 'Pay on', weight: 11, least: 62, hidden: true},
    minimum: {title: 'Minimum', weight: 11, least: 72, numeric: true},
    budget: {title: 'Budgeted', weight: 11, least: 72, numeric: true},
    pay: {title: 'Amount paid', weight: 31, least: 150, locked: true, role: 'amount'},
    status: {title: 'Status', weight: 10, least: 70, role: 'status'},
    details: {title: 'Details', weight: 12, least: 84, role: 'action'},
  },
  sorts: {
    bill: row => row.name.toLowerCase(), due: row => row.due_on || row.planned_on, plan: row => row.planned_on,
    minimum: row => row.minimum ?? -1, budget: row => budgeted(row) ?? -1, pay: row => Number(row.settled), status: row => billStatus(row),
  },
});

editors.item = {
  fields: {
    due_on: {label: 'due date', type: 'date'}, planned_on: {label: 'payment date', type: 'date'},
    minimum: {label: 'minimum', type: 'money'}, planned: {label: 'budgeted amount', type: 'money'},
  },
  find: id => getItem(id),
  value: (row, field) => field === 'planned' ? budgeted(row) : row[field],
  save: savePlan,
};

// What the bank shows for a bill: a payment to confirm, or an autopay draft that hasn't appeared.
const bankFound = row => view.payments?.found[row.id];
// Purchases for an expense beyond what's already logged.
const bankBought = row => view.payments?.occurrences[row.id];
const bankMissing = row => row.assumed > 0 && Boolean(view.payments?.missing[row.id]);

amountForms.pay = {save: payBill, skips: id => getItem(id)?.expense && !view.payments?.occurrences[id]};

const needsPayment = row => row.remaining > 0 || row.status === 'Amount needed';

function budgeted(row) {
  return row.planned == null && row.minimum == null && !row.paid ? null : row.paid + row.assumed + row.remaining;
}

function billStatus(row) {
  const names = {'Past due · verify': 'Past due', Verified: 'Planned', 'Autopay assumed': 'Autopay', Estimate: 'Planned',
    Review: row.duplicate ? 'Multiple entries' : row.plan_gap ? 'Below minimum' : 'Planned',
    'Needs verification': 'Planned', Unconfirmed: 'Planned'};
  return names[row.status] ?? row.status;
}

function payBar(ownItems) {
  const bills = ownItems.filter(row => !row.expense && !row.skipped && (row.settled || needsPayment(row)));
  const skipped = ownItems.filter(row => row.skipped).length;
  const paid = bills.filter(row => row.settled).length;
  const spent = bills.reduce((sum, row) => sum + row.paid + row.assumed, 0);
  const left = bills.reduce((sum, row) => sum + row.remaining, 0);
  return statusBar({
    title: !bills.length ? 'No bills to pay' : paid === bills.length ? `All ${bills.length} bills paid` : `${paid} of ${bills.length} bills paid`,
    note: skipped ? `${skipped} skipped` : '', detail: `${money(spent)} paid · ${money(left)} to go`,
    value: paid, max: bills.length, label: 'Bills paid',
    controls: recordDateField('pay', 'Paid on', 'Date to record on payments you mark paid') + columnMenu('bills'),
  });
}

function billRow(row, shown) {
  const edit = (field, text) => row.settled ? text : editCell('item', row, field, text);
  return {
    state: row.settled ? (row.skipped ? 'is-muted' : row.assumed ? '' : 'is-done') : row.paid ? 'is-partial' : '',
    cells: {
      bill: () => accountCell(row.name, row.expense ? row.category + ' · Budget' :
        row.autopay === 'yes' ? row.category + ' · Autopay' : row.category, row.id, 'payment'),
      due: () => (row.expense ? edit('planned_on', dateLabel(row.planned_on)) : edit('due_on', dateLabel(row.due_on))) +
        (!row.expense && row.planned_on !== row.due_on && !shown.includes('plan') ? `<div class="meta">Plan ${dateLabel(row.planned_on)}</div>` : ''),
      plan: () => edit('planned_on', dateLabel(row.planned_on)),
      minimum: () => row.expense || row.plan_removed ? '—' : edit('minimum', money(row.minimum)),
      budget: () => edit('planned', money(budgeted(row))),
      pay: () => payCell(row),
      status: () => row.settled ? '' : statusBadge(billStatus(row)),
      details: () => button(row.settled ? 'View' : 'Details', 'payment', {id: row.id, style: 'small',
        title: `${row.settled ? 'View' : 'Open'} ${row.name} payment details`}),
    },
  };
}

function payCell(row) {
  const key = `pay:${row.id}`;
  const last = row.payments.at(-1);
  const pending = quickPending.has(row.id) ? ' disabled' : '';
  const link = (command, label, spoken, extra = '') => `<button type="button" class="button link small" data-command="${command}"
    data-id="${h(row.id)}" aria-label="${h(spoken)}"${extra}${pending}>${label}</button>`;
  const undo = last?.quick ? quickItemButton(row, 'undo-paid', 'Undo', 'left', {paymentId: last.id}) : '';
  if (row.plan_removed) return `<strong class="money">${money(row.paid)}</strong>${elsewhereNote(row)}`;
  if (row.skipped && !reopened.has(key)) {
    return stampCell(key, {
      word: 'Skipped', when: row.skipped === 'manual' ? dateLabel(row.skipped_on) : 'Nothing due', style: 'skipped', amount: row.paid,
      actions: row.skipped === 'manual' ? quickItemButton(row, 'unskip', 'Undo', 'left') :
        `<button type="button" class="button link small" data-command="reopen" data-id="${h(key)}"
          aria-label="${h(`Pay ${row.name} anyway`)}"${pending}>Pay anyway</button>`,
    }) + elsewhereNote(row);
  }
  if (row.settled && !row.skipped) {
    return stampCell(key, {
      word: row.expense_closed ? 'Closed' : row.assumed ? 'Autopay' : row.expense ? 'Spent' : 'Paid',
      when: last ? dateLabel(last.date) : row.assumed ? dateLabel(row.due_on || row.planned_on) : '',
      style: row.assumed ? 'assumed' : '', amount: row.paid + row.assumed,
      actions: row.expense_closed ? link('close-expense', 'Reopen', `Reopen ${row.name}`) : undo,
    }) + elsewhereNote(row) + bankNote(row) + budgetOffer(row);
  }
  const form = amountForm('pay', row, {
    suggested: bankFound(row)?.amount ?? bankBought(row)?.amount ?? (row.expense || !row.remaining ? null : row.remaining),
    label: `Amount ${row.expense ? 'spent on' : 'paid for'} ${row.name}`, submit: row.expense ? 'Log' : 'Mark paid',
    submitLabel: row.expense ? `Log spending on ${row.name}` : `Mark ${row.name} paid`,
    extra: row.expense || row.skipped ? '' : `<button type="button" class="button link small skip-button" data-command="skip-bill"
      data-id="${h(row.id)}" title="Nothing to pay this time" aria-label="${h(`Skip ${row.name}`)}"${pending}>Skip</button>`,
  });
  if (!row.paid && !row.expense) return form + bankNote(row) + billAmountsNote(row);
  return `${form}${elsewhereNote(row)}${bankNote(row)}${billAmountsNote(row)}<div class="amount-note">
    ${row.paid ? `<span>${money(row.paid)} ${row.expense ? 'spent' : 'paid'} so far</span>${undo}` : ''}
    ${row.expense ? link('close-expense', 'Done spending', `Done spending on ${row.name}`, ' title="Release the unspent budget"') : ''}</div>`;
}

// An unpaid bill's amount box is already filled with what the bank shows, so Mark paid confirms it. An autopay stamp has
// no box, so it gets its own button.
function bankNote(row) {
  if (row.expense) return row.expense_closed ? '' : spendingNote(row);
  const found = bankFound(row);
  const action = (operation, label, spoken, style = 'link') => `<button type="button" class="button small ${style}" data-command="bank-payment"
    data-id="${h(row.id)}" data-operation="${operation}" data-key="${h(`bank:${operation}:${row.id}`)}"
    aria-label="${h(spoken)}"${quickPending.has(row.id) ? ' disabled' : ''}>${label}</button>`;
  if (found) {
    return `<div class="bank-match"><p>Bank shows <strong class="money">${money(found.amount)}</strong> on ${dateLabel(found.date)}
        <span class="meta">${h(found.text)}</span></p>
      ${row.settled ? action('confirm', `Confirm ${money(found.amount)}`, `Confirm ${money(found.amount)} paid for ${row.name}`, '') : ''}
      ${action('dismiss', 'Not this bill', `That bank payment isn’t for ${row.name}`)}</div>`;
  }
  if (!bankMissing(row)) return '';
  return `<div class="bank-match missing"><p>No matching draft at your bank yet</p>
    ${action('drafted', 'It was paid', `${row.name} was paid`, '')}${row.scope === 'paycheck' ? action('elsewhere', 'Paid from another account', `${row.name} was paid from another account`) : ''}${action('failed', 'It didn’t draft', `${row.name} didn’t draft`)}</div>`;
}

// Payments found for bills in other pay periods, which this list doesn't show.
function bankElsewhere() {
  const {found = {}, missing = {}, occurrences = {}, extras = []} = view.payments ?? {};
  const {active_index: active} = view.dashboard;
  const periods = new Map();
  for (const [rows, kind] of [[found, 'found'], [missing, 'missing'], [occurrences, 'bought'], [extras, 'extra']]) {
    for (const {period} of Object.values(rows)) {
      // Spending and deposits from an earlier pay period are offered there, but they aren't worth a reminder.
      if (period === selectedPeriod().index || (['bought', 'extra'].includes(kind) && period !== active)) continue;
      if (!periods.has(period)) periods.set(period, {found: 0, missing: 0, bought: 0, extra: 0});
      periods.get(period)[kind] += 1;
    }
  }
  // The list starts on what the paycheck pays, so say when the bank shows something about a bill that another account pays.
  const others = filter === 'other' ? [] : selectedPeriod().items.filter(row => row.scope !== 'paycheck');
  const seen = others.filter(bankFound).length, unseen = others.filter(bankMissing).length;
  const aside = [seen && `${seen} bank ${seen === 1 ? 'payment' : 'payments'} to confirm`,
    unseen && `${unseen} autopay ${unseen === 1 ? 'draft' : 'drafts'} not seen at your bank`].filter(Boolean);
  const asideLine = !aside.length ? '' : `<div class="budget-line"><span>${aside.join(' · ')} under Other funding</span>
    <button type="button" class="button link small" data-filter="other">Show</button></div>`;
  return asideLine + [...periods].sort(([first], [second]) => second - first).map(([period, counts]) => {
    const parts = [counts.found && `${counts.found} bank ${counts.found === 1 ? 'payment' : 'payments'} to confirm`,
      counts.missing && `${counts.missing} autopay ${counts.missing === 1 ? 'draft' : 'drafts'} not seen at your bank`,
      counts.bought && `${counts.bought} ${counts.bought === 1 ? 'expense' : 'expenses'} with spending to log`,
      counts.extra && `${counts.extra} extra ${counts.extra === 1 ? 'deposit' : 'deposits'} to count`].filter(Boolean);
    const ago = selectedPeriod().index - period;
    const when = period === active ? 'the current pay period' : Math.abs(ago) === 1 ? `the ${ago > 0 ? 'previous' : 'next'} pay period` : `${Math.abs(ago)} pay periods ${ago > 0 ? 'ago' : 'ahead'}`;
    return `<div class="budget-line"><span>${parts.join(' · ')} in ${when}</span>
      ${button('Show', 'period', {id: period, style: 'link small', title: `Show ${parts.join(' and ')} in ${when}`})}</div>`;
  }).join('');
}

// Deposits beyond the paycheck, on the payment window: the ones already counted, and the ones the bank shows.
function depositNotes(period) {
  const action = (operation, id, label, spoken, style = 'link') => `<button type="button" class="button small ${style}" data-command="deposit"
    data-operation="${operation}" data-id="${h(id)}" data-key="${h(`${operation}:${id}`)}" aria-label="${h(spoken)}"${quickPending.has(id) ? ' disabled' : ''}>${label}</button>`;
  const counted = period.deposits.map(({id, date, amount}) => `<div class="hero-note">
    <p>Includes <strong class="money">${money(amount)}</strong> that arrived ${dateLabel(date)}</p>
    ${action('remove', id, 'Don’t count it', `Don’t count the ${money(amount)} deposit`)}</div>`);
  const offered = (view.payments?.extras ?? []).filter(row => row.period === period.index).map(({id, date, amount, text}) => `<div class="hero-note">
    <p>Bank shows <strong class="money">${money(amount)}</strong> on ${dateLabel(date)}, beyond your paycheck <small>${h(text)}</small></p>
    ${action('count', id, 'Count it', `Count the ${money(amount)} deposit in this pay period`, '')}
    ${action('dismiss', id, 'Leave out', `Leave out the ${money(amount)} deposit`)}</div>`);
  return [...counted, ...offered].join('');
}

// Payments that count against the balance until the bank shows them. One that's late opens the list by itself.
let unclearedOpen = null;     // Whether the person opened or closed the list.

function unclearedList(uncleared) {
  if (!uncleared.length) return '';
  return `<details class="uncleared"${unclearedOpen ?? uncleared.some(row => row.late || row.match) ? ' open' : ''}><summary>What hasn’t cleared (${uncleared.length})</summary>
    ${uncleared.map(({id, payment_id: payment, name, amount, date, late, match}) => `<div class="uncleared-row">
      <span>${h(name)} <small${late ? ' class="late"' : ''}>${payment ? 'Paid' : 'Autopay'} ${dateLabel(date)}${late ? ' · not at your bank after 10 days' : ''}</small></span>
      <strong class="money">${money(amount)}</strong>
      ${payment ? `<button type="button" class="button link small" data-command="payment-cleared" data-id="${h(id)}" data-payment-id="${h(payment)}"
        data-key="${h(`cleared:${payment}`)}" aria-label="${h(`${name}, ${money(amount)}, cleared`)}"${quickPending.has(id) ? ' disabled' : ''}>It cleared</button>${sourceButton({id, name}, {id: payment, amount})}` : ''}
      ${match ? likelyMatch(id, payment, name, match) : ''}
    </div>`).join('')}</details>`;
}

// Says a logged payment came from a different account, or takes that back.
function sourceButton({id, name}, {id: payment, amount, elsewhere_on: elsewhere}, verb = 'Paid from') {
  const label = `${verb} ${elsewhere ? view.state.settings.account : 'another account'}`;
  return `<button type="button" class="button link small" data-command="payment-source" data-id="${h(id)}" data-payment-id="${h(payment)}"
    data-operation="${elsewhere ? 'spending' : 'other'}" data-key="${h(`source:${payment}`)}" aria-label="${h(`${name}, ${money(amount)}: ${label}`)}"${
    quickPending.has(id) ? ' disabled' : ''}>${h(label)}</button>`;
}

// An answer removes its own button, so the keyboard moves on to the next thing to answer.
function focusAfterAnswer() {
  quickQueue.then(() => {
    if (document.activeElement !== document.body || dialog.open) return;
    const next = ['[data-command="funding-offer"]', '.uncleared summary', 'table[data-table="bills"] button'];
    next.map(selector => main.querySelector(selector)).find(Boolean)?.focus();
  });
}

function changeSource({id, paymentId, operation}, control) {
  const item = view.state.items.find(row => row.id === id);
  const payment = item?.payments.find(row => row.id === paymentId);
  if (!payment) return;
  // An Undo under an open dialog can't be reached.
  if (dialog.open) dialog.close();
  const {account} = view.state.settings;
  queueRowAction(control, 'payment-source', {id, payment_id: paymentId, source: operation}, `${getBill(item.bill_id)?.name ?? item.name}: ${money(payment.amount)} ${
    operation === 'other' ? `was paid from another account, so it doesn’t count against ${account}.` : `counts against ${account} again.`}`);
  focusAfterAnswer();
}

// After a bill was paid from another account, ask once whether it always is.
function fundingOffers() {
  return view.dashboard.funding_offers.map(({id, name}) => {
    const choice = (operation, label, spoken) => `<button type="button" class="button link small" data-command="funding-offer" data-id="${h(id)}"
      data-operation="${operation}" data-key="${h(`funding:${operation}:${id}`)}" aria-label="${h(spoken)}"${quickPending.has(id) ? ' disabled' : ''}>${label}</button>`;
    return `<div class="budget-line"><span>Do you always pay ${h(name)} from another account?</span><span>
      ${choice('always', 'Yes, from now on', `Yes, always pay ${name} from another account`)}
      ${choice('once', 'No, just this time', `No, ${name} was paid from another account just this time`)}</span></div>`;
  }).join('');
}

// Part or all of a bill that another account paid. The paycheck total leaves it out, so the row says why.
const elsewhereNote = row => !row.elsewhere ? '' :
  `<div class="meta">${row.settled && !row.skipped && row.elsewhere === row.paid ? 'Paid' : money(row.elsewhere)} from another account</div>`;

// A charge that could be a logged payment under a name FinCom doesn't know, such as a lender that changed its name.
function likelyMatch(id, payment, name, {amount, date, text}) {
  const action = (operation, label, spoken, style) => `<button type="button" class="button small ${style}" data-command="likely-match" data-id="${h(id)}"
    data-payment-id="${h(payment)}" data-operation="${operation}" data-key="${h(`likely:${operation}:${payment}`)}" aria-label="${h(spoken)}"${
    quickPending.has(id) ? ' disabled' : ''}>${label}</button>`;
  return `<div class="bank-match"><p>Could this be it? Bank shows <strong class="money">${money(amount)}</strong> on ${dateLabel(date)}
      <span class="meta">${h(text)}</span></p>
    ${action('confirm', 'Yes, that’s it', `Yes, ${money(amount)} on ${dateLabel(date)} was ${name}`, '')}
    ${action('dismiss', 'No', `No, that charge wasn’t ${name}`, 'link')}</div>`;
}

async function answerLikely({id, paymentId, operation}, control) {
  const {name, match} = view.cash.uncleared.find(row => row.payment_id === paymentId);
  if (operation === 'confirm') {
    queueRowAction(control, 'payment-cleared', {id, payment_id: paymentId, bank: match.ref}, `${name} cleared on ${dateLabel(match.date)}.${
      view.state.items.find(item => item.id === id)?.bill_id ? ' FinCom will know that name next time.' : ''}`);
    return;
  }
  control.disabled = true;
  try {
    await postBank('/api/bank/dismiss', {id, ref: match.ref});
    await load();
    notify(`FinCom won’t suggest that charge for ${name} again.`);
  } catch (failure) {
    control.disabled = false;
    notify(failure.message);
  }
}

// The spending account from today to the next paycheck. It's about now, so other pay periods don't show it.
function cashPanel() {
  const cash = view.cash;
  const {active_index: active, upcoming_index: upcoming} = view.dashboard;
  if (!cash || ![active, upcoming].includes(selectedPeriod().index)) return '';
  const title = `Cash until ${dateLabel(cash.until)}`;
  const account = view.state.settings.account;
  if (cash.stale) {
    return `<section class="panel cash-panel">${panelHead(title,
      `The ${account} balance is from ${dateLabel(cash.as_of)}. Update it to see what’s left after your bills.`,
      '<a class="button small" href="#settings">Update balance</a>')}</section>`;
  }
  const verdict = cash.left < 0 ? badge(`${money(-cash.left)} short`, 'red') :
    cash.floor && cash.left < cash.floor ? badge(`Below your ${money(cash.floor)} floor`, 'amber') : badge('Covered', 'green');
  const figure = (label, value) => `<div><span>${h(label)}</span><strong class="money">${value}</strong></div>`;
  const count = (number, word) => `${number} ${word}${number === 1 ? '' : 's'}`;
  const notes = [
    cash.unconfirmed && `The bank already shows ${count(cash.unconfirmed, 'payment')} you haven’t confirmed, so ${cash.unconfirmed === 1 ? 'it isn’t' : 'they aren’t'} counted as still to pay.`,
    cash.unknown && `${count(cash.unknown, 'bill')} without an amount ${cash.unknown === 1 ? 'isn’t' : 'aren’t'} counted.`,
    cash.earlier_count && `${count(cash.earlier_count, 'bill')} from earlier pay periods, ${money(cash.earlier)} in all, still ${cash.earlier_count === 1 ? 'shows' : 'show'} as unpaid and ${cash.earlier_count === 1 ? 'isn’t' : 'aren’t'} counted.`,
  ].filter(Boolean);
  return `<section class="panel cash-panel">
    ${panelHead(title, `What’s left in ${account} after the bills due before your next paycheck.`, `<div class="actions">${verdict}
      ${selectedPeriod().index === cash.index ? '' : button('Show these bills', 'period', {id: cash.index, style: 'link small'})}</div>`)}
    <div class="mini-metrics">
      ${figure(`Balance on ${dateLabel(cash.as_of)}`, money(cash.balance))}
      ${cash.deposit ? figure(`${dateLabel(cash.start)} deposit, not in yet`, `+ ${money(cash.deposit)}`) : ''}
      ${figure(`Still to pay (${cash.unpaid_count})`, `− ${money(cash.unpaid)}`)}
      ${cash.clearing_count ? figure(`Paid, not cleared (${cash.clearing_count})`, `− ${money(cash.clearing)}`) : ''}
      ${figure('Left at payday', money(cash.left))}
    </div>
    ${notes.length ? `<p class="cash-note">${h(notes.join(' '))}</p>` : ''}
    ${cash.carried.map(row => `<div class="budget-line"><span>${h(row.name)}, ${money(row.amount)} planned for ${dateLabel(row.date)}, is still unpaid</span>
      ${row.period === selectedPeriod().index ? '' : button('Show', 'period', {id: row.period, style: 'link small', title: `Show ${row.name}`})}</div>`).join('')}
    ${unclearedList(cash.uncleared)}
  </section>`;
}

// A payment saved before its bill changed. Afterwards it follows the bill, unless the person keeps its own amounts.
function billAmountsNote(row) {
  if (!row.bill_amounts) return '';
  const {planned, minimum} = row.bill_amounts;
  const samePlan = (planned ?? 0) === (row.planned ?? 0);
  const [says, use, keep] = samePlan ? [`Its bill’s minimum is ${money(minimum)}`, 'Use it', `Keep ${row.minimum == null ? 'it blank' : money(row.minimum)}`] :
    [`Its bill says ${money(planned)}`, `Use ${money(planned)}`, `Keep ${money(row.planned)}`];
  const choice = (operation, label, style) => `<button type="button" class="button small ${style}" data-command="match-bill" data-id="${h(row.id)}"
    data-operation="${operation}" data-key="${h(`match:${operation}:${row.id}`)}" aria-label="${h(`${says}. ${label} for ${row.name}`)}"${
    quickPending.has(row.id) ? ' disabled' : ''}>${label}</button>`;
  return `<div class="budget-offer"><span class="meta">${h(says)}</span>${choice('use', use, '')}${choice('keep', keep, 'link')}</div>`;
}

// After paying a different amount than planned, offer to budget that amount from now on.
function budgetOffer(row) {
  if (!row.budget_offer) return '';
  const {amount, current} = row.budget_offer;
  const keep = current == null ? 'Not now' : `Keep ${money(current)}`;
  const choice = (operation, label, style) => `<button type="button" class="button small ${style}" data-command="budget-offer"
    data-id="${h(row.id)}" data-operation="${operation}" data-key="${h(`budget:${operation}:${row.id}`)}"
    aria-label="${h(`${label} for ${row.name}`)}"${quickPending.has(row.id) ? ' disabled' : ''}>${label}</button>`;
  return `<div class="budget-offer">${choice('update', `Use ${money(amount)} from now on`, '')}${choice('keep', keep, 'link')}</div>`;
}

// Actions -------------------------------------------------------------------------------------------------------------

function payBill(form, input, control) {
  const {id} = form.dataset;
  const row = getItem(id);
  if (!row) return;
  const amount = parseCents(input.value);
  const skipping = amount === 0 && !row.expense;
  if (!(amount > 0 || skipping)) {
    refuseAmount(input, row.expense ? 'Enter an amount, such as 85.00.' : 'Enter an amount, or 0 to skip this bill.');
    return;
  }
  const target = Math.max(row.planned ?? 0, row.minimum ?? 0);
  if (!confirmLarge(input, amount, target > 0 && row.paid + amount > 5 * target,
    `${money(amount)} is far above the ${money(target)} planned for ${row.name}. Mark it paid again to confirm.`)) return;
  const paid = row.paid + amount;
  const short = (row.minimum ?? 0) - paid;
  const found = bankFound(row) ?? bankBought(row);
  const matched = found?.amount === amount;
  const under = target - paid;
  const note = row.expense ? '' : short > 0 ? ` ${money(short)} more meets the minimum.` : under > 0 ? ` That’s ${money(under)} under budget.` : '';
  const message = `${row.name}: ${money(amount)} ${row.expense || short > 0 ? 'logged' : 'marked paid'}${matched ? ` on ${dateLabel(found.date)}, as your bank shows` : ''}.${note}`;
  focusNextAmount(form, input);
  if (skipping) {
    skipBill(row, control);
    return;
  }
  const details = matched ? {date: found.date, ...(found.ref ? {bank: found.ref} : {})} : {date: recordDate('pay')};
  queueRowAction(control, 'quick-item', {id, operation: 'paid', amount, ...details}, message, () => {
    drafts.delete(`pay:${id}`);
    reopened.delete(`pay:${id}`);
    justSaved.add(`pay:${id}`);
  });
}

function skipBill(row, control) {
  const key = `pay:${row.id}`;
  if (row.skipped) {
    drafts.delete(key);
    reopened.delete(key);
    draw();
    return;
  }
  const due = row.remaining_min > 0 ? ` Its ${money(row.remaining_min)} minimum won’t be budgeted.` : '';
  queueRowAction(control, 'quick-item', {id: row.id, operation: 'skip'}, `${row.name} skipped.${due}`, () => {
    drafts.delete(key);
    justSaved.add(key);
  });
}

function savePlan(row, field, entry, control) {
  const plan = {planned_on: row.planned_on, due_on: row.due_on, planned: row.planned, minimum: row.minimum, [field]: entry};
  // A plan to pay on the due date follows the due date. Otherwise it only moves if it would now be late.
  if (field === 'due_on' && entry && row.scope === 'paycheck' && (row.planned_on === row.due_on || row.planned_on > entry)) {
    plan.planned_on = entry;
  }
  const {start, end} = selectedPeriod();
  const scheduled = row.scope === 'paycheck' && plan.due_on && plan.due_on < plan.planned_on ? plan.due_on : plan.planned_on;
  const moved = scheduled && (scheduled < start || scheduled >= end);
  queueRowAction(control, 'item', {id: row.id, ...plan, notes: row.notes,
    source_status: row.source_status === 'Estimate' ? 'Planned' : row.source_status},
  `${row.name} ${editors.item.fields[field].label} saved.${moved ? ' It’s now in another pay period.' : ''}`);
}

async function answerDeposit(id, operation, control) {
  if (operation === 'remove') {
    const {amount} = selectedPeriod().deposits.find(row => row.id === id);
    queueRowAction(control, 'deposit', {id, operation}, `${money(amount)} is no longer counted.`);
    return;
  }
  const {ref, amount, date} = view.payments.extras.find(row => row.id === id);
  if (operation === 'count') {
    queueRowAction(control, 'deposit', {id, operation, amount, date, bank: ref}, `${money(amount)} from ${dateLabel(date)} counted in this pay period.`);
    return;
  }
  control.disabled = true;
  try {
    await postBank('/api/bank/dismiss', {id, ref});
    await load();
    notify(`${money(amount)} left out of this pay period.`);
  } catch (failure) {
    control.disabled = false;
    notify(failure.message);
  }
}

async function answerBank(row, operation, control) {
  const found = bankFound(row);
  const stamped = () => justSaved.add(`pay:${row.id}`);
  if (operation === 'confirm' && found) {
    queueRowAction(control, 'quick-item', {id: row.id, operation: 'paid', amount: found.amount, date: found.date, bank: found.ref},
      `${row.name}: ${money(found.amount)} marked paid on ${dateLabel(found.date)}, as your bank shows.`, stamped);
  }
  if (operation === 'drafted' || operation === 'elsewhere') {
    const date = row.due_on || row.planned_on;
    const source = operation === 'elsewhere' ? 'other' : 'spending';
    queueRowAction(control, 'quick-item', {id: row.id, operation: 'paid', amount: row.assumed, date, source},
      `${row.name}: ${money(row.assumed)} marked paid on ${dateLabel(date)}${source === 'other' ? ' from another account' : ''}.`, stamped);
  }
  if (operation === 'failed') {
    queueRowAction(control, 'item', {id: row.id, planned_on: row.planned_on, due_on: row.due_on, planned: row.planned, minimum: row.minimum,
      notes: row.notes, source_status: 'Needs verification'}, `${row.name} is back on your list to pay.`);
  }
  if (operation === 'dismiss' && found) {
    control.disabled = true;
    try {
      await postBank('/api/bank/dismiss', {id: row.id, ref: found.ref});
      drafts.delete(`pay:${row.id}`);
      await load();
      notify(`FinCom won’t suggest that payment for ${row.name} again.`);
    } catch (failure) {
      control.disabled = false;
      notify(failure.message);
    }
  }
}

document.addEventListener('toggle', event => {
  if (event.target.matches?.('.uncleared') && event.target.isConnected) unclearedOpen = event.target.open;
}, true);
document.addEventListener('click', event => {
  const control = event.target.closest('[data-command]');
  if (control?.dataset.command === 'deposit') answerDeposit(control.dataset.id, control.dataset.operation, control);
  if (control?.dataset.command === 'payment-source') changeSource(control.dataset, control);
  if (control?.dataset.command === 'funding-offer') {
    const {id, operation} = control.dataset;
    const {name} = view.dashboard.funding_offers.find(row => row.id === id);
    queueRowAction(control, 'funding-offer', {id, operation}, operation === 'always' ?
      `${name} is paid from another account from now on. Change that under Funding in Bill directory.` : `${name} still comes from ${view.state.settings.account}.`);
    focusAfterAnswer();
  }
  if (control?.dataset.command === 'likely-match') answerLikely(control.dataset, control);
  if (control?.dataset.command === 'match-bill') {
    const {id, operation} = control.dataset;
    queueRowAction(control, 'match-bill', {id, operation}, `${getItem(id).name} ${operation === 'use' ? 'now matches its bill' : 'keeps its own amounts'}.`);
  }
  if (control?.dataset.command === 'payment-cleared') {
    const {id, paymentId} = control.dataset;
    const {name, amount} = view.cash.uncleared.find(row => row.payment_id === paymentId);
    queueRowAction(control, 'payment-cleared', {id, payment_id: paymentId}, `${name}: ${money(amount)} marked cleared.`);
  }
  if (!control || !['bank-payment', 'skip-bill', 'budget-offer', 'close-expense'].includes(control.dataset.command)) return;
  const {command, id, operation} = control.dataset;
  const row = getItem(id);
  if (!row) return;
  if (command === 'bank-payment') answerBank(row, operation, control);
  if (command === 'skip-bill') skipBill(row, control);
  if (command === 'budget-offer' && row.budget_offer) {
    const {amount, current} = row.budget_offer;
    queueRowAction(control, 'budget-offer', {id, operation, amount}, operation === 'update' ?
      `${row.name} is budgeted at ${money(amount)} from now on.` :
      current == null ? `${row.name} still has no budget.` : `${row.name} stays budgeted at ${money(current)}.`);
  }
  if (command === 'close-expense') {
    queueRowAction(control, 'expense-close', {id, closed: !row.expense_closed},
      row.expense_closed ? `${row.name} reopened.` : `${row.name} closed. ${money(row.remaining)} released.`,
      () => justSaved.add(`pay:${id}`));
  }
});
