'use strict';

// Bill pay table on Overview: pay, edit, sort, and arrange rows in place. Loads before app.js and uses its helpers.

const columnsKey = 'fincom-bill-columns';
// Weights are relative widths. Locked columns stay visible because bill pay needs them.
const billColumns = {
  bill: {title: 'Bill', weight: 21, least: 120, locked: true},
  due: {title: 'Due', weight: 10, least: 62},
  plan: {title: 'Pay on', weight: 11, least: 62, hidden: true},
  minimum: {title: 'Minimum', weight: 11, least: 72, numeric: true},
  budget: {title: 'Budgeted', weight: 11, least: 72, numeric: true},
  pay: {title: 'Amount paid', weight: 31, least: 150, locked: true},
  status: {title: 'Status', weight: 10, least: 70},
  details: {title: 'Details', weight: 12, least: 84},
};
const payDrafts = new Map();
const justPaid = new Set();
const payAnyway = new Set();
let payDate = null;
let largeAmount = null;
let editing = null;
let columnsOpen = false;
let pointerHeld = false;
let drawWaiting = false;
let restoringFocus = false;
let pressedInput = null;
let billLayout = loadBillLayout();

// Column layout -------------------------------------------------------------------------------------------------------

function defaultBillLayout() {
  const entries = Object.entries(billColumns);
  return {
    order: entries.map(([key]) => key),
    hidden: entries.filter(([, column]) => column.hidden).map(([key]) => key),
    weights: Object.fromEntries(entries.map(([key, column]) => [key, column.weight])),
    sort: null,
  };
}

function loadBillLayout() {
  const layout = defaultBillLayout();
  try {
    const saved = JSON.parse(localStorage.getItem(columnsKey));
    if (!saved) return layout;
    const known = layout.order;
    const order = [...new Set(saved.order)].filter(key => known.includes(key));
    layout.order = [...order, ...known.filter(key => !order.includes(key))];
    layout.hidden = saved.hidden.filter(key => known.includes(key) && !billColumns[key].locked);
    for (const key of known) {
      if (saved.weights[key] > 0 && Number.isFinite(saved.weights[key])) layout.weights[key] = saved.weights[key];
    }
    if (known.includes(saved.sort?.key)) layout.sort = {key: saved.sort.key, down: Boolean(saved.sort.down)};
  } catch {
    return defaultBillLayout();
  }
  return layout;
}

function saveBillLayout() {
  try {
    localStorage.setItem(columnsKey, JSON.stringify(billLayout));
  } catch {
    // The layout still works while this tab is open.
  }
}

const shownColumns = () => billLayout.order.filter(key => !billLayout.hidden.includes(key));

function moveColumn(key, step) {
  const {order} = billLayout;
  const from = order.indexOf(key);
  const to = from + step;
  if (from < 0 || to < 0 || to >= order.length) return;
  [order[from], order[to]] = [order[to], order[from]];
  saveBillLayout();
  draw();
}

function sortBills(key) {
  const {sort} = billLayout;
  if (sort?.key !== key) billLayout.sort = {key, down: false};
  else billLayout.sort = sort.down ? null : {key, down: true};
  saveBillLayout();
  draw();
}

// The style attribute is blocked by the page's security policy, so widths are set through the DOM.
function sizeBillColumns() {
  const table = document.querySelector('.bill-table');
  if (!table) return;
  const shown = shownColumns();
  const total = shown.reduce((sum, key) => sum + billLayout.weights[key], 0);
  shown.forEach((key, index) => {
    const share = 100 * billLayout.weights[key] / total;
    table.querySelectorAll('col')[index].style.width = share + '%';
    table.querySelector(`[data-grip="${key}"]`)?.setAttribute('aria-valuenow', Math.round(share));
  });
}

// Returns a function that moves the line between a column and the next one, so the table always fits its panel.
function columnResizer(key) {
  const shown = shownColumns();
  const next = shown[shown.indexOf(key) + 1];
  const widths = Object.fromEntries(shown.map(name =>
    [name, document.querySelector(`.bill-table th[data-column="${name}"]`).getBoundingClientRect().width]));
  const weightPerPixel = shown.reduce((sum, name) => sum + billLayout.weights[name], 0) /
    Object.values(widths).reduce((sum, width) => sum + width, 0);
  return distance => {
    const pair = widths[key] + widths[next];
    const least = Math.min(billColumns[key].least, widths[key]);
    const most = pair - Math.min(billColumns[next].least, widths[next]);
    const width = Math.max(least, Math.min(most, widths[key] + distance));
    billLayout.weights[key] = width * weightPerPixel;
    billLayout.weights[next] = (pair - width) * weightPerPixel;
    sizeBillColumns();
  };
}

function resetColumnWidths() {
  billLayout.weights = defaultBillLayout().weights;
  saveBillLayout();
  sizeBillColumns();
}

// Rendering -----------------------------------------------------------------------------------------------------------

const needsPayment = row => row.remaining > 0 || row.status === 'Amount needed';
const centsText = cents => (cents / 100).toFixed(2);

function budgeted(row) {
  return row.planned == null && row.minimum == null && !row.paid ? null : row.paid + row.assumed + row.remaining;
}

function billStatus(row) {
  const names = {'Past due · verify': 'Past due', Verified: 'Planned', 'Autopay assumed': 'Autopay', Estimate: 'Planned',
    Review: row.duplicate ? 'Multiple entries' : row.plan_gap ? 'Below minimum' : 'Planned',
    'Needs verification': 'Planned', Unconfirmed: 'Planned'};
  return names[row.status] ?? row.status;
}

function sortedBills(rows) {
  const {sort} = billLayout;
  if (!sort) return rows;
  const value = {
    bill: row => row.name.toLowerCase(), due: row => row.due_on || row.planned_on, plan: row => row.planned_on,
    minimum: row => row.minimum ?? -1, budget: row => budgeted(row) ?? -1, pay: row => Number(row.settled),
    status: billStatus, details: row => row.name.toLowerCase(),
  }[sort.key];
  const direction = sort.down ? -1 : 1;
  return [...rows].sort((a, b) => {
    const [first, second] = [value(a), value(b)];
    return direction * (typeof first === 'number' ? first - second : first.localeCompare(second));
  });
}

function payBar(ownItems) {
  const bills = ownItems.filter(row => !row.expense && !row.skipped && (row.settled || needsPayment(row)));
  const skipped = ownItems.filter(row => row.skipped).length;
  const paid = bills.filter(row => row.settled);
  const spent = bills.reduce((sum, row) => sum + row.paid + row.assumed, 0);
  const left = bills.reduce((sum, row) => sum + row.remaining, 0);
  const done = bills.length > 0 && paid.length === bills.length;
  const last = billLayout.order.length - 1;
  return `<div class="paybar${done ? ' done' : ''}">
    <div class="pay-progress">
      <div><strong>${!bills.length ? 'No bills to pay' : done ? `All ${bills.length} bills paid` : `${paid.length} of ${bills.length} bills paid`}${skipped ? `<small> · ${skipped} skipped</small>` : ''}</strong>
        <span class="money">${money(spent)} paid · ${money(left)} to go</span></div>
      <progress max="${Math.max(1, bills.length)}" value="${paid.length}" aria-label="Bills paid"></progress>
    </div>
    <label class="pay-date"><span>Paid on</span><input type="date" data-pay-date data-key="pay-date" required
      value="${payDate ?? view.today}" max="${view.today}" title="Date to record on payments you mark paid"></label>
    <details class="column-menu"${columnsOpen ? ' open' : ''}><summary class="button small" data-key="columns">Columns</summary>
      <div class="column-list">
        ${billLayout.order.map((key, index) => {
          const {title, locked} = billColumns[key];
          const mover = (step, symbol, word, end) => `<button type="button" class="button icon-only small" data-command="move-column"
            data-id="${key}" data-step="${step}" data-key="move:${key}:${step}" title="Move ${title} ${word}" aria-label="Move ${title} ${word}"${end ? ' disabled' : ''}>${icon(symbol)}</button>`;
          return `<div class="column-choice"><label class="check"><input type="checkbox" data-column-toggle="${key}" data-key="toggle:${key}"
            ${billLayout.hidden.includes(key) ? '' : 'checked'}${locked ? ' disabled' : ''}> ${title}</label>
            ${mover(-1, 'left', 'left', index === 0)}${mover(1, 'right', 'right', index === last)}</div>`;
        }).join('')}
        ${button('Reset columns', 'reset-columns', {style: 'link small'})}
      </div></details>
  </div>`;
}

function billTable(rows) {
  if (!rows.length) return '<div class="empty">There are no items in this view.</div>';
  const shown = shownColumns();
  const headers = shown.map((key, index) => {
    const {title, numeric} = billColumns[key];
    const sort = billLayout.sort?.key === key ? (billLayout.sort.down ? 'descending' : 'ascending') : 'none';
    const label = key === 'details' ? `<span class="sr-only">${title}</span>` :
      `<button type="button" class="sort-button" data-command="sort-bills" data-id="${key}" data-key="sort:${key}"
        title="Sort by ${title.toLowerCase()}">${title}<span aria-hidden="true">${{ascending: ' ▲', descending: ' ▼', none: ''}[sort]}</span></button>`;
    const grip = index === shown.length - 1 ? '' : `<span class="column-grip" data-grip="${key}" data-key="grip:${key}" tabindex="0"
      role="separator" aria-orientation="vertical" aria-valuemin="0" aria-valuemax="100" aria-label="Resize ${title} column"
      title="Drag to resize. Double-click to reset all widths."></span>`;
    return `<th scope="col" data-column="${key}" class="${numeric ? 'numeric' : ''}" aria-sort="${sort}">${label}${grip}</th>`;
  }).join('');
  return `<div class="table-scroll"><table class="bill-table">
    <colgroup>${shown.map(() => '<col>').join('')}</colgroup>
    <thead><tr>${headers}</tr></thead><tbody>${sortedBills(rows).map(row => billRow(row, shown)).join('')}</tbody></table></div>`;
}

function billRow(row, shown) {
  const cells = {
    bill: () => accountCell(row.name, row.expense ? row.category + ' · Budget' :
      row.autopay === 'yes' ? row.category + ' · Autopay' : row.category, row.id, 'payment'),
    due: () => editCell(row, row.expense ? 'planned_on' : 'due_on') +
      (!row.expense && row.planned_on !== row.due_on && !shown.includes('plan') ? `<div class="meta">Plan ${dateLabel(row.planned_on)}</div>` : ''),
    plan: () => editCell(row, 'planned_on'),
    minimum: () => row.expense || row.plan_removed ? '—' : editCell(row, 'minimum'),
    budget: () => editCell(row, 'planned'),
    pay: () => payCell(row),
    status: () => row.settled ? '' : statusBadge(billStatus(row)),
    details: () => button(row.settled ? 'View' : 'Details', 'payment', {id: row.id, style: 'small',
      title: `${row.settled ? 'View' : 'Open'} ${row.name} payment details`}),
  };
  const state = row.settled ? (row.skipped ? 'is-skipped' : row.assumed ? 'is-assumed' : 'is-paid') : row.paid ? 'is-partial' : '';
  return `<tr class="${state}">${shown.map(key => {
    const {title, numeric} = billColumns[key];
    return `<td class="col-${key}${numeric ? ' numeric money' : ''}" data-label="${title}">${cells[key]()}</td>`;
  }).join('')}</tr>`;
}

const editFields = {due_on: 'due date', planned_on: 'payment date', minimum: 'minimum', planned: 'budgeted amount'};

function editCell(row, field) {
  const isDate = field.endsWith('_on');
  const shown = isDate ? dateLabel(row[field]) : money(field === 'planned' ? budgeted(row) : row[field]);
  if (row.settled) return shown;
  if (editing?.id === row.id && editing.field === field) {
    return `<form class="cell-form" data-edit-cell><input data-edit-input data-key="edit" value="${h(editing.value)}"
      aria-label="${h(`${row.name} ${editFields[field]}`)}" autocomplete="off" ${isDate ? 'type="date"' : 'type="text" inputmode="decimal"'}></form>`;
  }
  return `<button type="button" class="cell-edit" data-command="edit-cell" data-id="${h(row.id)}" data-field="${field}"
    data-key="${h(`cell:${row.id}:${field}`)}" title="Change the ${editFields[field]}"
    aria-label="${h(`Change ${row.name} ${editFields[field]}, ${shown === '—' ? 'not set' : shown}`)}"${quickPending.has(row.id) ? ' disabled' : ''}>${shown}</button>`;
}

function payCell(row) {
  const last = row.payments.at(-1);
  const pending = quickPending.has(row.id) ? ' disabled' : '';
  const undo = last?.quick ? quickItemButton(row, 'undo-paid', 'Undo', 'left', {paymentId: last.id}) : '';
  if (row.plan_removed) return `<strong class="money">${money(row.paid)}</strong>`;
  if (row.skipped && !payAnyway.has(row.id)) {
    const when = row.skipped === 'manual' ? dateLabel(row.skipped_on) : 'Nothing due';
    const undoSkip = row.skipped === 'manual' ? quickItemButton(row, 'unskip', 'Undo', 'left') :
      `<button type="button" class="button link small" data-command="pay-anyway" data-id="${h(row.id)}"
        aria-label="${h(`Pay ${row.name} anyway`)}"${pending}>Pay anyway</button>`;
    return `<div class="paid-cell"><span class="stamp skipped${justPaid.has(row.id) ? ' fresh' : ''}"><b>Skipped</b><small>${when}</small></span>
      <div><strong class="money">${money(row.paid)}</strong>${undoSkip}</div></div>`;
  }
  if (row.settled && !row.skipped) {
    const word = row.expense_closed ? 'Closed' : row.assumed ? 'Autopay' : row.expense ? 'Spent' : 'Paid';
    const when = last?.date ?? (row.assumed ? row.due_on || row.planned_on : null);
    return `<div class="paid-cell"><span class="stamp${justPaid.has(row.id) ? ' fresh' : ''}${row.assumed ? ' assumed' : ''}">
      <b>${word}</b>${when ? `<small>${dateLabel(when)}</small>` : ''}</span>
      <div><strong class="money">${money(row.paid + row.assumed)}</strong>
        ${row.expense_closed ? `<button type="button" class="button link small" data-command="close-expense" data-id="${h(row.id)}"
          aria-label="${h(`Reopen ${row.name}`)}"${pending}>Reopen</button>` : undo}</div></div>${budgetOffer(row)}`;
  }
  const value = payDrafts.get(row.id) ?? (row.expense || !row.remaining ? '' : centsText(row.remaining));
  return `<form class="pay-form" data-pay="${h(row.id)}">
      <span class="pay-input"><span aria-hidden="true">$</span><input type="text" inputmode="decimal" autocomplete="off" placeholder="0.00"
        data-pay-input data-key="${h(`pay:${row.id}`)}" value="${h(value)}"
        aria-label="${h(`Amount ${row.expense ? 'spent on' : 'paid for'} ${row.name}`)}"></span>
      <button type="submit" class="button small pay-button" data-key="${h(`mark:${row.id}`)}"
        aria-label="${h(row.expense ? `Log spending on ${row.name}` : `Mark ${row.name} paid`)}"${pending}>${icon('check')}${row.expense ? 'Log' : 'Mark paid'}</button>
      ${row.expense || row.skipped ? '' : `<button type="button" class="button link small skip-button" data-command="skip-bill" data-id="${h(row.id)}"
        title="Nothing to pay this time" aria-label="${h(`Skip ${row.name}`)}"${pending}>Skip</button>`}
    </form>
    ${row.paid || row.expense ? `<div class="pay-note">${row.paid ? `<span>${money(row.paid)} ${row.expense ? 'spent' : 'paid'} so far</span>${undo}` : ''}
      ${row.expense ? `<button type="button" class="button link small" data-command="close-expense" data-id="${h(row.id)}"
        aria-label="${h(`Done spending on ${row.name}`)}" title="Release the unspent budget"${pending}>Done spending</button>` : ''}</div>` : ''}`;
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

// Redraws happen after every save, so keep the cursor where it was and never replace a button that is being clicked.

function holdDraw() {
  if (page === 'overview' && pointerHeld) drawWaiting = true;
  return page === 'overview' && pointerHeld;
}

function keepFocus() {
  const active = document.activeElement;
  if (!active || !main.contains(active)) return () => {};
  const {key, command, id} = active.dataset;
  const selector = key ? `[data-key="${CSS.escape(key)}"]` :
    command && id ? `[data-command="${CSS.escape(command)}"][data-id="${CSS.escape(id)}"]` : null;
  const {selectionStart, selectionEnd} = active;
  return () => {
    const target = selector && main.querySelector(selector);
    if (!target) return;
    restoringFocus = true;
    target.focus({preventScroll: true});
    if (selectionStart != null && target.type === 'text') target.setSelectionRange(selectionStart, selectionEnd);
    restoringFocus = false;
  };
}

// Actions -------------------------------------------------------------------------------------------------------------

// Cents, null for a blank entry, or NaN when the text isn't an amount.
function parseCents(text) {
  const clean = text.replace(/[$,\s]/g, '');
  if (!clean) return null;
  return /^(\d+\.?\d{0,2}|\.\d{1,2})$/.test(clean) ? Math.round(Number(clean) * 100) : NaN;
}

const payInputs = () => [...main.querySelectorAll('[data-pay-input]')];

function payBill(payForm) {
  const id = payForm.dataset.pay;
  const row = getItem(id);
  const input = payForm.querySelector('input');
  const control = payForm.querySelector('button');
  if (!row || quickPending.has(id)) return;
  const amount = parseCents(input.value);
  const skipping = amount === 0 && !row.expense;
  if (!(amount > 0 || skipping)) {
    input.setCustomValidity(row.expense ? 'Enter an amount, such as 85.00.' : 'Enter an amount, or 0 to skip this bill.');
    input.reportValidity();
    return;
  }
  const target = Math.max(row.planned ?? 0, row.minimum ?? 0);
  const check = `${id}:${amount}`;
  if (target > 0 && row.paid + amount > 5 * target && largeAmount !== check) {
    largeAmount = check;
    notify(`${money(amount)} is far above the ${money(target)} planned for ${row.name}. Mark it paid again to confirm.`);
    input.focus();
    input.select();
    return;
  }
  largeAmount = null;
  const paid = row.paid + amount;
  const short = (row.minimum ?? 0) - paid;
  const under = target - paid;
  const note = row.expense ? '' : short > 0 ? ` ${money(short)} more meets the minimum.` : under > 0 ? ` That’s ${money(under)} under budget.` : '';
  const message = `${row.name}: ${money(amount)} ${row.expense || short > 0 ? 'logged' : 'marked paid'}.${note}`;

  // Enter moves on to the next unpaid bill, so a whole payday can be done from the keyboard.
  const inputs = payInputs();
  const next = inputs.slice(inputs.indexOf(input) + 1).find(other => !getItem(other.form.dataset.pay)?.expense);
  if (payForm.contains(document.activeElement)) next?.focus({preventScroll: document.activeElement !== input});

  if (skipping) {
    skipBill(row, control);
    return;
  }
  queueRowAction(control, 'quick-item', {id, operation: 'paid', amount, date: payDate ?? view.today}, message, () => {
    payDrafts.delete(id);
    payAnyway.delete(id);
    justPaid.add(id);
  });
}

function skipBill(row, control) {
  const {id} = row;
  if (row.skipped) {
    payDrafts.delete(id);
    payAnyway.delete(id);
    draw();
    return;
  }
  const due = row.remaining_min > 0 ? ` Its ${money(row.remaining_min)} minimum won’t be budgeted.` : '';
  queueRowAction(control, 'quick-item', {id, operation: 'skip'}, `${row.name} skipped.${due}`, () => {
    payDrafts.delete(id);
    justPaid.add(id);
  });
}

function startEdit(id, field) {
  const row = getItem(id);
  if (!row) return;
  const cents = field === 'planned' ? budgeted(row) : row[field];
  const value = field.endsWith('_on') ? row[field] ?? '' : cents == null ? '' : centsText(cents);
  editing = {id, field, value, before: value};
  draw();
  const input = main.querySelector('[data-edit-input]');
  input?.focus();
  if (input?.type === 'text') input.select();
  if (input?.type === 'date') {
    try {
      input.showPicker();
    } catch {
      // Typing the date works in browsers that won't open the calendar.
    }
  }
}

function endEdit(save, refocus) {
  if (!editing) return;
  const {id, field, value, before} = editing;
  editing = null;
  draw();
  if (refocus) main.querySelector(`[data-key="${CSS.escape(`cell:${id}:${field}`)}"]`)?.focus();
  const row = getItem(id);
  if (!save || !row || value === before) return;
  const entry = field.endsWith('_on') ? value || null : parseCents(value);
  if (Number.isNaN(entry)) {
    notify('Enter an amount, such as 85.00.');
    return;
  }
  const plan = {planned_on: row.planned_on, due_on: row.due_on, planned: row.planned, minimum: row.minimum, [field]: entry};
  // A plan to pay on the due date follows the due date. Otherwise it only moves if it would now be late.
  if (field === 'due_on' && entry && row.scope === 'paycheck' && (row.planned_on === row.due_on || row.planned_on > entry)) {
    plan.planned_on = entry;
  }
  const {start, end} = selectedPeriod();
  const scheduled = row.scope === 'paycheck' && plan.due_on && plan.due_on < plan.planned_on ? plan.due_on : plan.planned_on;
  const moved = scheduled && (scheduled < start || scheduled >= end);
  const control = main.querySelector(`[data-key="${CSS.escape(`cell:${id}:${field}`)}"]`) ?? document.createElement('button');
  queueRowAction(control, 'item', {id, ...plan, notes: row.notes,
    source_status: row.source_status === 'Estimate' ? 'Planned' : row.source_status},
  `${row.name} ${editFields[field]} saved.${moved ? ' It’s now in another pay period.' : ''}`);
}

function billPayCommand(control) {
  const {command, id, field, step} = control.dataset;
  switch (command) {
    case 'edit-cell': startEdit(id, field); return true;
    case 'skip-bill': {
      const row = getItem(id);
      if (row) skipBill(row, control);
      return true;
    }
    case 'pay-anyway':
      payAnyway.add(id);
      draw();
      main.querySelector(`[data-key="${CSS.escape(`pay:${id}`)}"]`)?.focus();
      return true;
    case 'sort-bills': sortBills(id); return true;
    case 'move-column': moveColumn(id, Number(step)); return true;
    case 'reset-columns':
      billLayout = defaultBillLayout();
      saveBillLayout();
      draw();
      return true;
    case 'budget-offer': {
      const row = getItem(id);
      if (!row?.budget_offer) return true;
      const {amount, current} = row.budget_offer;
      const {operation} = control.dataset;
      queueRowAction(control, 'budget-offer', {id, operation, amount}, operation === 'update' ?
        `${row.name} is budgeted at ${money(amount)} from now on.` :
        current == null ? `${row.name} still has no budget.` : `${row.name} stays budgeted at ${money(current)}.`);
      return true;
    }
    case 'close-expense': {
      const row = getItem(id);
      if (!row) return true;
      queueRowAction(control, 'expense-close', {id, closed: !row.expense_closed},
        row.expense_closed ? `${row.name} reopened.` : `${row.name} closed. ${money(row.remaining)} released.`,
        () => justPaid.add(id));
      return true;
    }
    default: return false;
  }
}

document.addEventListener('click', event => {
  if (event.target === pressedInput) pressedInput.select();
  pressedInput = null;
  const control = event.target.closest('[data-command]');
  if (control) billPayCommand(control);
  if (columnsOpen && !event.target.closest('.column-menu')) {
    columnsOpen = false;
    main.querySelector('.column-menu')?.removeAttribute('open');
  }
});
document.addEventListener('submit', event => {
  if (event.target.matches('[data-pay]')) {
    event.preventDefault();
    payBill(event.target);
  } else if (event.target.matches('[data-edit-cell]')) {
    event.preventDefault();
    endEdit(true, true);
  }
});
document.addEventListener('input', event => {
  const input = event.target;
  if (input.matches('[data-pay-input]')) {
    input.setCustomValidity('');
    payDrafts.set(input.form.dataset.pay, input.value);
  } else if (input.matches('[data-edit-input]') && editing) {
    editing.value = input.value;
  }
});
document.addEventListener('change', event => {
  const control = event.target;
  if (control.matches('[data-pay-date]')) {
    if (!control.reportValidity()) return;
    payDate = control.value === view.today ? null : control.value;
  } else if (control.matches('[data-column-toggle]')) {
    const key = control.dataset.columnToggle;
    billLayout.hidden = billLayout.hidden.filter(name => name !== key);
    if (!control.checked) billLayout.hidden.push(key);
    saveBillLayout();
    draw();
  }
});
document.addEventListener('focusin', event => {
  const input = event.target;
  if (!input.matches('[data-pay-input]') || restoringFocus) return;
  // Select the suggested amount so typing replaces it. A mouse press sets its own cursor, so wait for the click to end.
  if (pointerHeld) pressedInput = input;
  else input.select();
});
document.addEventListener('focusout', event => {
  const input = event.target;
  // Wait for focus to land, and ignore an input that a redraw just replaced.
  if (input.matches('[data-edit-input]')) setTimeout(() => {
    if (editing && !document.activeElement?.matches('[data-edit-input]')) endEdit(true, false);
  });
});
document.addEventListener('keydown', event => {
  const target = event.target;
  if (target.matches('[data-edit-input]') && ['Enter', 'Escape'].includes(event.key)) {
    event.preventDefault();
    endEdit(event.key === 'Enter', true);
  } else if (target.matches('[data-pay-input]') && ['ArrowDown', 'ArrowUp'].includes(event.key)) {
    event.preventDefault();
    const inputs = payInputs();
    inputs[inputs.indexOf(target) + (event.key === 'ArrowDown' ? 1 : -1)]?.focus();
  } else if (target.matches('[data-pay-input]') && event.key === 'Escape') {
    payDrafts.delete(target.form.dataset.pay);
    target.setCustomValidity('');
    target.value = target.defaultValue;
    target.select();
  } else if (target.matches('[data-grip]') && ['ArrowLeft', 'ArrowRight'].includes(event.key)) {
    event.preventDefault();
    columnResizer(target.dataset.grip)(event.key === 'ArrowRight' ? 16 : -16);
    saveBillLayout();
  } else if (columnsOpen && event.key === 'Escape') {
    columnsOpen = false;
    const menu = main.querySelector('.column-menu');
    menu?.removeAttribute('open');
    menu?.querySelector('summary').focus();
  }
});
document.addEventListener('toggle', event => {
  if (event.target.matches?.('.column-menu') && event.target.isConnected) columnsOpen = event.target.open;
}, true);
document.addEventListener('dblclick', event => {
  if (event.target.matches('[data-grip]')) resetColumnWidths();
});
document.addEventListener('pointerdown', event => {
  pointerHeld = true;
  const grip = event.target.closest?.('[data-grip]');
  if (!grip || event.button !== 0) return;
  event.preventDefault();
  grip.setPointerCapture(event.pointerId);
  grip.classList.add('dragging');
  const resize = columnResizer(grip.dataset.grip);
  const drag = move => resize(move.clientX - event.clientX);
  const finish = () => {
    grip.removeEventListener('pointermove', drag);
    grip.classList.remove('dragging');
    saveBillLayout();
  };
  grip.addEventListener('pointermove', drag);
  grip.addEventListener('lostpointercapture', finish, {once: true});
}, true);
for (const release of ['pointerup', 'pointercancel']) {
  window.addEventListener(release, () => {
    pointerHeld = false;
    if (!drawWaiting) return;
    drawWaiting = false;
    setTimeout(draw);
  }, true);
}
