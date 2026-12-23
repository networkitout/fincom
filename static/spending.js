'use strict';

// Everyday spending and surprises on Insights, from bank transactions. Built from the shared parts in tables.js.

let payeeFilter = 'todo';
let allPayees = false;
const FIRST_PAYEES = 12;
const everyNames = {biweekly: 'every two weeks', monthly: 'a month', quarterly: 'a quarter'};
const plural = (number, word) => `${number} ${word}${number === 1 ? '' : 's'}`;

addTable('payees', {
  storage: 'fincom-payee-columns',
  columns: {
    payee: {title: 'Payee', weight: 26, least: 120, locked: true, role: 'name'},
    count: {title: 'Purchases', weight: 11, least: 78, numeric: true},
    recent: {title: 'Last 30 days', weight: 14, least: 90, numeric: true},
    total: {title: 'Total', weight: 14, least: 84, numeric: true},
    last: {title: 'Latest', weight: 10, least: 62},
    to: {title: 'Counts toward', weight: 20, least: 120},
    details: {title: 'Details', weight: 11, least: 84, role: 'action'},
  },
  sorts: {
    payee: row => row.name.toLowerCase(), count: row => row.count, recent: row => row.recent, total: row => row.total,
    last: row => row.last, to: row => payeeTarget(row).toLowerCase(),
  },
});

editors.payee = {
  // Filled in by spendingPanels(), because the choices are the person's own expenses.
  fields: {to: {label: 'expense', type: 'choice', options: []}},
  find: id => view.spending?.payees.find(row => row.id === id),
  value: (row, field) => row[field],
  save: sortPayee,
};

const payeeTarget = row => row.to === 'ignore' ? 'Not spending' : getBill(row.to)?.name ?? 'Not sorted';

function spendingPanels() {
  const {spending} = view;
  if (!spending?.since) return '';
  const expenses = view.state.bills.filter(bill => bill.expense && bill.active).sort((a, b) => a.name.localeCompare(b.name));
  editors.payee.fields.to.options = [['', 'Not sorted'], ...expenses.map(bill => [bill.id, bill.name]), ['ignore', 'Not spending']];
  return noticePanel(spending.notices) + spendingPanel(spending, expenses);
}

// Surprises -----------------------------------------------------------------------------------------------------------

function noticePanel(notices) {
  return `<section class="panel section">
    ${panelHead('Surprises', 'New monthly charges, price increases, and paychecks that arrive short.')}
    <div class="panel-body">${notices.length ? `<div class="insight-list">${notices.map(noticeCard).join('')}</div>` :
      '<p class="subtext">Nothing unusual in your bank transactions.</p>'}</div>
  </section>`;
}

function noticeCard(notice) {
  const {title, note, actions} = {paycheck: paycheckNotice, increase: increaseNotice, recurring: recurringNotice}[notice.kind](notice);
  return `<div class="insight"><div><h3>${h(title)}</h3><p>${h(note)}</p></div>
    <div class="actions">${actions}${button(notice.kind === 'recurring' ? 'Not a bill' : 'Dismiss', 'notice-dismiss',
      {id: notice.id, style: 'link small', title: `Dismiss: ${title}`})}</div></div>`;
}

function paycheckNotice({date, amount, expected}) {
  return {
    title: amount == null ? `No paycheck seen for ${dateLabel(date)}` : `${dateLabel(date)} paycheck was ${money(expected - amount)} short`,
    note: amount == null ? `You expected ${money(expected)}. Your bank shows no deposit close to that around this payday.` :
      `${money(amount)} arrived, and you expected ${money(expected)}. If this is your pay from now on, change it in Settings.`,
    actions: amount == null ? '' : '<a class="button small" href="#settings">Open settings</a>',
  };
}

function increaseNotice({name, amount, previous, date, account}) {
  return {
    title: `${name} went up ${money(amount - previous)}`,
    note: `It charged ${money(amount)} on ${dateLabel(date)}, up from ${money(previous)}. Paid from ${account}.`,
    actions: '',
  };
}

function recurringNotice({id, name, amount, previous, date, day, account, started}) {
  return {
    title: `${name} looks like a monthly charge`,
    note: `${money(amount)} on ${dateLabel(date)}, ${previous ? `up from ${money(previous)}, ` : ''}around the ${ordinal(day)} of each month, from ${account}. ` +
      `${started ? `It first appeared on ${dateLabel(started)}. ` : ''}It isn’t in your Bill directory.`,
    actions: button('Add as a bill', 'notice-bill', {id, style: 'small', title: `Add ${name} as a bill`}),
  };
}

// A charge on a card is paid with the card's own bill, so it mustn't come out of the paycheck a second time.
function noticeBill({name, amount, day, on_debt: onDebt, account}) {
  billDialog(undefined, {
    name, category: 'Other', typical: amount, due_day: day, planned_day: day, autopay: 'yes', scope: onDebt ? 'external' : 'paycheck',
    notes: onDebt ? `Charged to ${account}, so it’s paid with that bill.` : '',
  });
}

// Everyday spending ---------------------------------------------------------------------------------------------------

function spendingPanel({payees, expenses: averages, since}, expenses) {
  const groups = {
    todo: payees.filter(row => !row.to), sorted: payees.filter(row => row.to && row.to !== 'ignore'),
    ignored: payees.filter(row => row.to === 'ignore'), all: payees,
  };
  const filters = [['todo', 'To sort'], ['sorted', 'Sorted'], ['ignored', 'Not spending'], ['all', 'All']]
    .filter(([key]) => groups[key].length || key === payeeFilter || ['todo', 'all'].includes(key));
  const rows = sortedRows(tables.payees, groups[payeeFilter]);
  const shown = allPayees ? rows : rows.slice(0, FIRST_PAYEES);
  const total = list => list.reduce((sum, row) => sum + row.total, 0);
  const sorted = payees.length - groups.todo.length;
  return `<div class="work-page"><section class="panel table-panel section">
    ${panelHead('Everyday spending', `Purchases from ${view.state.settings.account} since ${dateLabel(since)}. Choose the expense each payee counts toward, and Overview will add up its purchases.`,
      `<div class="actions">${filters.map(([key, title]) => filterButton(`${title} ${groups[key].length}`, 'payee-filter', key, payeeFilter)).join('')}
        ${button('Add recurring expense', 'expense', {symbol: 'plus', style: 'small'})}</div>`)}
    ${expenses.length ? '' : '<div class="budget-line"><span>Add a recurring expense first, such as groceries or gas, so payees have something to count toward.</span></div>'}
    ${averages.map(averageLine).join('')}
    ${statusBar({
      title: !payees.length ? 'No purchases yet' : groups.todo.length ? `${sorted} of ${payees.length} payees sorted` : `All ${payees.length} payees sorted`,
      detail: `${money(total(groups.todo))} not sorted`, value: sorted, max: payees.length, label: 'Payees sorted', controls: columnMenu('payees'),
    })}
    ${dataTable('payees', shown, payeeRow, {
      todo: 'Every payee is sorted.', sorted: 'Choose an expense for a payee to see it here.', ignored: 'Nothing is set aside.',
    }[payeeFilter] ?? 'Purchases appear here after your bank syncs.')}
    ${rows.length > FIRST_PAYEES ? `<div class="table-more">${button(allPayees ? 'Show fewer' : `Show all ${rows.length}`, 'payee-more', {style: 'link small'})}</div>` : ''}
  </section></div>`;
}

function averageLine({id, budget, frequency, average, suggested, weeks}) {
  const {name} = getBill(id);
  const every = everyNames[frequency];
  const text = average == null ? 'Needs four weeks of history for an average' :
    `About ${money(average)} ${every} over ${weeks} weeks · ${money(budget)} budgeted`;
  return `<div class="budget-line"><span>${h(name)}</span><span>${text}
    ${suggested ? button(`Budget ${money(suggested)}`, 'expense-budget', {id, style: 'link small',
      title: `Budget ${money(suggested)} ${every} for ${name}`, disabled: quickPending.has(id)}) : ''}</span></div>`;
}

function payeeRow(row) {
  return {
    state: row.to === 'ignore' ? 'is-muted' : '',
    cells: {
      payee: () => accountCell(row.name, row.purchases[0].text, row.id, 'payee'),
      count: () => String(row.count),
      recent: () => money(row.recent),
      total: () => money(row.total),
      last: () => dateLabel(row.last),
      to: () => editCell('payee', row, 'to', h(payeeTarget(row))),
      details: () => button('Details', 'payee', {id: row.id, style: 'small', title: `Open ${row.name} purchases`}),
    },
  };
}

function payeeDialog(id) {
  const row = editors.payee.find(id);
  if (!row) return;
  openDialog(row.name, `<p class="subtext">${plural(row.count, 'purchase')}, ${money(row.total)} in all. Counts toward: ${h(payeeTarget(row))}.</p>
    ${gridTable([['Date'], ['Bank’s description'], ['Amount', 'numeric']], row.purchases.map(({date, text, amount}) =>
      `<tr><td>${dateLabel(date, true)}</td><td>${h(text)}</td><td class="numeric money">${money(amount)}</td></tr>`).join(''), '')}`);
}

// Overview ------------------------------------------------------------------------------------------------------------

function noticeLine() {
  if (!view.notices) return '';
  return `<div class="budget-line"><span>${plural(view.notices, 'surprise')} in your bank transactions</span>
    <a class="button link small" href="#insights">See ${view.notices === 1 ? 'it' : 'them'} on Insights</a></div>`;
}

// What the bank shows for an expense beyond what's logged. The amount box is already filled with it, so Log records it.
// A spent budget has a stamp and no box, so it gets its own button.
function spendingNote(row) {
  const bought = bankBought(row);
  if (!bought) return '';
  const names = bought.payees.length > 3 ? [...bought.payees.slice(0, 2), `${bought.payees.length - 2} more`] : bought.payees;
  return `<div class="bank-match"><p>Bank shows <strong class="money">${money(bought.seen)}</strong> through ${dateLabel(bought.date)}
      <span class="meta">${plural(bought.count, 'purchase')} · ${h(names.join(', '))}</span></p>
    ${row.settled ? `<button type="button" class="button small" data-command="log-spending" data-id="${h(row.id)}"
      data-key="${h(`log:${row.id}`)}" aria-label="${h(`Log ${money(bought.amount)} spent on ${row.name}`)}"
      ${quickPending.has(row.id) ? ' disabled' : ''}>Log ${money(bought.amount)}</button>` : ''}</div>`;
}

// Actions -------------------------------------------------------------------------------------------------------------

async function sortPayee(row, field, target, control) {
  const cells = () => [...main.querySelectorAll('.cell-edit[data-kind="payee"]')];
  const place = cells().indexOf(control);
  const name = target && target !== 'ignore' ? getBill(target)?.name : null;
  control.disabled = true;
  try {
    await postBank('/api/bank/payee', {payee: row.id, to: target});
    await load();
    // A sorted payee leaves the To sort list, so carry on with the row that took its place.
    if (!editedCell({kind: 'payee', id: row.id, field}) && [document.body, null].includes(document.activeElement)) {
      focusAfterSave = null;
      const left = cells();
      left[Math.min(place, left.length - 1)]?.focus({preventScroll: true});
    }
    notify(name ? `${row.name} counts toward ${name}.` : target ? `${row.name} no longer counts as spending.` : `${row.name} isn’t sorted.`);
  } catch (failure) {
    control.disabled = false;
    notify(failure.message);
  }
}

async function dismissNotice(notice, control) {
  control.disabled = true;
  try {
    await postBank('/api/bank/dismiss', {id: notice.id, ref: notice.ref});
    await load();
    notify('Dismissed.');
  } catch (failure) {
    control.disabled = false;
    notify(failure.message);
  }
}

document.addEventListener('click', event => {
  const pill = event.target.closest('[data-payee-filter]');
  if (pill) {
    payeeFilter = pill.dataset.payeeFilter;
    allPayees = false;
    draw();
    main.querySelector(`[data-payee-filter="${payeeFilter}"]`)?.focus();
    return;
  }
  const control = event.target.closest('[data-command]');
  if (!control) return;
  const {command, id} = control.dataset;
  if (command === 'payee') payeeDialog(id);
  if (command === 'payee-more') {
    allPayees = !allPayees;
    draw();
    main.querySelector('[data-command="payee-more"]')?.focus();
  }
  if (command === 'notice-bill' || command === 'notice-dismiss') {
    const notice = view.spending.notices.find(row => row.id === id);
    if (notice) command === 'notice-bill' ? noticeBill(notice) : dismissNotice(notice, control);
  }
  if (command === 'expense-budget') {
    const {suggested} = view.spending.expenses.find(row => row.id === id);
    const {name} = getBill(id);
    queueRowAction(control, 'quick-edit', {kind: 'expense', id, field: 'typical', value: suggested},
      `${name} is budgeted at ${money(suggested)} from now on.`);
  }
  if (command === 'log-spending') {
    const row = getItem(id);
    const bought = row && bankBought(row);
    if (bought) queueRowAction(control, 'quick-item', {id, operation: 'paid', amount: bought.amount, date: bought.date},
      `${row.name}: ${money(bought.amount)} logged on ${dateLabel(bought.date)}, as your bank shows.`);
  }
});
