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

amountForms.pay = {save: payBill, skips: id => getItem(id)?.expense};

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
  if (row.plan_removed) return `<strong class="money">${money(row.paid)}</strong>`;
  if (row.skipped && !reopened.has(key)) {
    return stampCell(key, {
      word: 'Skipped', when: row.skipped === 'manual' ? dateLabel(row.skipped_on) : 'Nothing due', style: 'skipped', amount: row.paid,
      actions: row.skipped === 'manual' ? quickItemButton(row, 'unskip', 'Undo', 'left') :
        `<button type="button" class="button link small" data-command="reopen" data-id="${h(key)}"
          aria-label="${h(`Pay ${row.name} anyway`)}"${pending}>Pay anyway</button>`,
    });
  }
  if (row.settled && !row.skipped) {
    return stampCell(key, {
      word: row.expense_closed ? 'Closed' : row.assumed ? 'Autopay' : row.expense ? 'Spent' : 'Paid',
      when: last ? dateLabel(last.date) : row.assumed ? dateLabel(row.due_on || row.planned_on) : '',
      style: row.assumed ? 'assumed' : '', amount: row.paid + row.assumed,
      actions: row.expense_closed ? link('close-expense', 'Reopen', `Reopen ${row.name}`) : undo,
    }) + budgetOffer(row);
  }
  const form = amountForm('pay', row, {
    suggested: row.expense || !row.remaining ? null : row.remaining,
    label: `Amount ${row.expense ? 'spent on' : 'paid for'} ${row.name}`, submit: row.expense ? 'Log' : 'Mark paid',
    submitLabel: row.expense ? `Log spending on ${row.name}` : `Mark ${row.name} paid`,
    extra: row.expense || row.skipped ? '' : `<button type="button" class="button link small skip-button" data-command="skip-bill"
      data-id="${h(row.id)}" title="Nothing to pay this time" aria-label="${h(`Skip ${row.name}`)}"${pending}>Skip</button>`,
  });
  if (!row.paid && !row.expense) return form;
  return `${form}<div class="amount-note">
    ${row.paid ? `<span>${money(row.paid)} ${row.expense ? 'spent' : 'paid'} so far</span>${undo}` : ''}
    ${row.expense ? link('close-expense', 'Done spending', `Done spending on ${row.name}`, ' title="Release the unspent budget"') : ''}</div>`;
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
  const under = target - paid;
  const note = row.expense ? '' : short > 0 ? ` ${money(short)} more meets the minimum.` : under > 0 ? ` That’s ${money(under)} under budget.` : '';
  const message = `${row.name}: ${money(amount)} ${row.expense || short > 0 ? 'logged' : 'marked paid'}.${note}`;
  focusNextAmount(form, input);
  if (skipping) {
    skipBill(row, control);
    return;
  }
  queueRowAction(control, 'quick-item', {id, operation: 'paid', amount, date: recordDate('pay')}, message, () => {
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

document.addEventListener('click', event => {
  const control = event.target.closest('[data-command]');
  if (!control || !['skip-bill', 'budget-offer', 'close-expense'].includes(control.dataset.command)) return;
  const {command, id, operation} = control.dataset;
  const row = getItem(id);
  if (!row) return;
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
