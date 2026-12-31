'use strict';

// The Spending page, from bank transactions: totals by category, surprises, and what each payee is for.

let spendRange = 'period';
let spendAccount = '';
let payeeFilter = 'todo';
let allPayees = false;
const FIRST_PAYEES = 12;
const cycleDays = {biweekly: 14, monthly: 365 / 12, quarterly: 365 / 4};
const everyNames = {biweekly: 'every two weeks', monthly: 'a month', quarterly: 'a quarter'};
const plural = (number, word) => `${number} ${word}${number === 1 ? '' : 's'}`;

addTable('spending', {
  storage: 'fincom-spending-columns',
  columns: {
    category: {title: 'Category', weight: 24, least: 120, locked: true, role: 'name'},
    spent: {title: 'Spent', weight: 13, least: 80, numeric: true, locked: true},
    budget: {title: 'Budget', weight: 16, least: 96, numeric: true},
    accounts: {title: 'Accounts', weight: 34, least: 130},
    details: {title: 'Details', weight: 13, least: 84, role: 'action'},
  },
  sorts: {
    category: row => row.name.toLowerCase(), spent: row => row.spent, budget: row => row.budget ?? -1,
    accounts: row => row.accounts[0][0].toLowerCase(),
  },
});

addTable('payees', {
  storage: 'fincom-payee-columns',
  columns: {
    payee: {title: 'Payee', weight: 26, least: 120, locked: true, role: 'name'},
    count: {title: 'Purchases', weight: 11, least: 78, numeric: true},
    recent: {title: 'Last 30 days', weight: 14, least: 90, numeric: true},
    total: {title: 'Total', weight: 14, least: 84, numeric: true},
    last: {title: 'Latest', weight: 10, least: 62},
    to: {title: 'Category', weight: 20, least: 120},
    details: {title: 'Details', weight: 11, least: 84, role: 'action'},
  },
  sorts: {
    payee: row => row.name.toLowerCase(), count: row => row.count, recent: row => row.recent, total: row => row.total,
    last: row => row.last, to: row => payeeTarget(row).toLowerCase(),
  },
});

editors.payee = {
  // Filled in by spendingPage(), because the choices include the person's own expenses.
  fields: {to: {label: 'category', type: 'choice', options: []}},
  find: id => view.spending?.payees.find(row => row.id === id),
  value: (row, field) => row[field],
  save: sortPayee,
};

const categoryName = to => to === 'ignore' ? 'Not spending' : to.startsWith('category:') ? to.slice(9) : getBill(to)?.name ?? 'Not sorted';
const payeeTarget = row => categoryName(row.to);
const accountName = id => view.spending.accounts.find(account => account.id === id)?.name ?? 'Another account';

// The person's own expenses come first. A category with an expense's name would only compete with it.
function spendingChoices(blank) {
  const expenses = view.state.bills.filter(bill => bill.expense && bill.active).sort((a, b) => a.name.localeCompare(b.name));
  const names = new Set(expenses.map(bill => bill.name.toLowerCase()));
  return [['', blank], ...expenses.map(bill => [bill.id, bill.name]),
    ...view.spending.categories.filter(name => !names.has(name.toLowerCase())).map(name => [`category:${name}`, name]), ['ignore', 'Not spending']];
}

function spendingPage() {
  const {spending} = view;
  const head = heading('Spending', 'See where the money goes from each account.', button('Add recurring expense', 'expense', {symbol: 'plus'}));
  if (!spending.accounts.length) {
    return `${head}<section class="panel empty"><h2>No purchases yet</h2><p>Link your spending account and cards to a bank to see what they’re used for.</p>
      <div class="actions"><a class="button primary" href="#settings">Open bank sync</a></div></section>`;
  }
  if (!spending.accounts.some(account => account.id === spendAccount)) spendAccount = '';
  if (spendRange === 'fresh' && !showsFresh()) spendRange = 'period';
  editors.payee.fields.to.options = spendingChoices('Not sorted');
  return `${head}<div class="work-page">${categoryPanel(spending)}${noticePanel(spending.notices)}${payeePanel(spending)}</div>`;
}

// Categories ----------------------------------------------------------------------------------------------------------

const firstPurchases = () => view.spending.accounts.map(account => account.since).sort()[0];
const daysSince = start => Math.round((dateValue(view.today) - dateValue(start)) / 864e5) + 1;
// The dates since a fresh start are worth a filter only when they differ from all of them.
const showsFresh = () => {
  const {date, ahead} = freshStart();
  return Boolean(date) && !ahead && date > firstPurchases();
};

function spendingRange() {
  const {period_start: start} = view.spending;
  if (spendRange === 'period') return {start, days: view.state.settings.cadence};
  if (spendRange === 'month') return {start: dateShift(view.today, -29), days: 30};
  const from = spendRange === 'fresh' ? freshStart().date : firstPurchases();
  return {start: from, days: daysSince(from)};
}

// Purchases and bill payments in the chosen dates and account, apart from money that isn't spending.
function spendingRows() {
  const {payees, bills} = view.spending;
  const {start} = spendingRange();
  return [...payees.flatMap(payee => payee.purchases.map(row => ({...row, name: payee.name}))), ...bills]
    .filter(row => row.to !== 'ignore' && row.date >= start && (!spendAccount || row.account === spendAccount));
}

function categoryRows() {
  const {days} = spendingRange();
  const groups = Map.groupBy(spendingRows(), row => row.to);
  return [...groups].map(([to, rows]) => {
    const accounts = [...Map.groupBy(rows, row => row.account)].map(([id, found]) => [accountName(id), found.reduce((sum, row) => sum + row.amount, 0)]);
    const bill = getBill(to);
    const repeats = bill?.every_two_weeks_from ? 'biweekly' : bill?.quarterly_from ? 'quarterly' : 'monthly';
    return {
      id: to || 'unsorted', name: categoryName(to), rows, count: rows.filter(row => row.amount > 0).length,
      spent: rows.reduce((sum, row) => sum + row.amount, 0), accounts: accounts.sort((a, b) => b[1] - a[1]),
      // One account's share of a budget says nothing about whether it's spent.
      budget: bill?.expense && !spendAccount ? Math.round(bill.typical * days / cycleDays[repeats]) : null,
    };
  }).sort((a, b) => (a.id === 'unsorted') - (b.id === 'unsorted') || b.spent - a.spent);
}

function categoryPanel({accounts}) {
  const rows = categoryRows();
  const total = rows.reduce((sum, row) => sum + row.spent, 0);
  const unsorted = rows.find(row => row.id === 'unsorted')?.spent ?? 0;
  const {start} = spendingRange();
  const late = accounts.filter(account => account.since > start && (!spendAccount || account.id === spendAccount));
  const picker = `<label class="record-date"><span>Account</span><select data-spend-account data-key="spend-account">${
    [['', 'All accounts'], ...accounts.map(account => [account.id, account.name])].map(([id, name]) =>
      `<option value="${h(id)}"${id === spendAccount ? ' selected' : ''}>${h(name)}</option>`).join('')}</select></label>`;
  return `<section class="panel table-panel">
    ${panelHead('By category', 'Purchases and bill payments. Card payments and transfers are left out, because the purchases on each card already count.',
      `<div class="actions">${[['period', 'This pay period'], ['month', 'Last 30 days'],
        ...(showsFresh() ? [['fresh', `Since ${dateLabel(freshStart().date)}`]] : []), ['all', 'All']]
        .map(([key, title]) => filterButton(title, 'spend-range', key, spendRange)).join('')}</div>`)}
    ${statusBar({
      title: `${money(total)} spent`, note: `${dateLabel(start)} to ${dateLabel(view.today)}`, detail: unsorted ? `${money(unsorted)} not sorted` : 'All sorted',
      value: Math.max(0, total - unsorted), max: Math.max(0, total), label: 'Spending sorted', controls: picker + columnMenu('spending'),
    })}
    ${['all', 'fresh'].includes(spendRange) && late.length ? `<p class="cash-note">History starts later for ${h(late.map(account => `${account.name} (${dateLabel(account.since)})`).join(', '))}.</p>` : ''}
    ${dataTable('spending', rows, categoryRow, 'Nothing spent in these dates.')}
  </section>`;
}

function categoryRow(row) {
  const over = row.budget == null ? 0 : row.spent - row.budget;
  const unsorted = row.id === 'unsorted';
  return {
    state: unsorted ? 'is-muted' : '',
    cells: {
      category: () => accountCell(row.name, plural(row.count, 'transaction'), row.id, 'spending-category'),
      spent: () => money(row.spent),
      budget: () => row.budget == null ? '—' : `${money(row.budget)}<div class="meta${over > 0 ? ' over' : ''}">${money(Math.abs(over))} ${over > 0 ? 'over' : spendRange === 'period' ? 'left' : 'under'}</div>`,
      accounts: () => row.accounts.map(([name, amount]) => `${h(name)} <span class="money">${money(amount)}</span>`).join(' · '),
      details: () => unsorted ? button('Sort', 'sort-payees', {id: 'unsorted', style: 'small', title: 'Choose categories for these payees'}) :
        button('Details', 'spending-category', {id: row.id, style: 'small', title: `Open ${row.name} transactions`}),
    },
  };
}

function categoryDialog(id) {
  const row = categoryRows().find(category => category.id === id);
  if (!row) return;
  const {start} = spendingRange();
  openDialog(row.name, `<p class="subtext">${money(row.spent)} from ${dateLabel(start)} to ${dateLabel(view.today)}.</p>
    ${gridTable([['Date'], ['Payee'], ['Account'], ['Amount', 'numeric']], [...row.rows].sort((a, b) => b.date.localeCompare(a.date)).map(({date, name, text, account, amount}) =>
      `<tr><td>${dateLabel(date)}</td><td>${h(name)}<div class="meta">${h(text)}</div></td><td>${h(accountName(account))}</td><td class="numeric money">${money(amount)}</td></tr>`).join(''), '')}`);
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

// Payees --------------------------------------------------------------------------------------------------------------

// Payees with purchases on the chosen account, counting only those purchases.
function payeeRows() {
  const {payees} = view.spending;
  if (!spendAccount) return payees;
  const recent = dateShift(view.today, -29);
  const sum = rows => rows.reduce((total, row) => total + row.amount, 0);
  return payees.map(payee => ({...payee, purchases: payee.purchases.filter(row => row.account === spendAccount)})).filter(payee => payee.purchases.length)
    .map(payee => ({...payee, count: payee.purchases.filter(row => row.amount > 0).length, total: sum(payee.purchases),
      recent: sum(payee.purchases.filter(row => row.date >= recent)), last: payee.purchases[0].date}))
    .sort((a, b) => b.total - a.total);
}

function payeePanel({expenses: averages}) {
  const payees = payeeRows();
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
  const suggested = groups.todo.filter(row => row.suggestion).length;
  return `<section class="panel table-panel section" id="payees">
    ${panelHead('Payees', `Choose what each payee is for, once.${spendAccount ? ` Showing ${accountName(spendAccount)}.` : ''} An expense such as groceries also adds up its purchases on Overview.`,
      `<div class="actions">${filters.map(([key, title]) => filterButton(`${title} ${groups[key].length}`, 'payee-filter', key, payeeFilter)).join('')}</div>`)}
    ${freshLine()}
    ${averages.map(averageLine).join('')}
    ${statusBar({
      title: !payees.length ? 'No purchases yet' : groups.todo.length ? `${sorted} of ${payees.length} payees sorted` : `All ${payees.length} payees sorted`,
      detail: `${money(total(groups.todo))} not sorted`, value: sorted, max: payees.length, label: 'Payees sorted', controls: columnMenu('payees'),
    })}
    ${suggested ? `<div class="budget-line"><span>FinCom recognizes ${plural(suggested, 'payee')}</span>
      ${button(suggested === 1 ? 'Use the suggestion' : `Use all ${suggested} suggestions`, 'suggest-all', {id: 'all', style: 'link small'})}</div>` : ''}
    ${dataTable('payees', shown, payeeRow, {
      todo: 'Every payee is sorted.', sorted: 'Choose a category for a payee to see it here.', ignored: 'Nothing is set aside.',
    }[payeeFilter] ?? 'Purchases appear here after your bank syncs.')}
    ${rows.length > FIRST_PAYEES ? `<div class="table-more">${button(allPayees ? 'Show fewer' : `Show all ${rows.length}`, 'payee-more', {style: 'link small'})}</div>` : ''}
  </section>`;
}

function freshLine() {
  const {date, ahead} = freshStart();
  if (!date) return '';
  return `<div class="budget-line"><span>${ahead ? `Spending trends start fresh on ${dateLabel(date, true)}` : `Averages leave out purchases before ${dateLabel(date, true)}`}</span>
    <span>${ahead ? 'Until then, averages use your purchases so far.' : 'They’re still listed below.'} <a href="#settings">Change the date</a></span></div>`;
}

// Whether the fresh start, rather than when the bank's history begins, limits what averages can use.
function freshLimits() {
  const {date, ahead} = freshStart();
  const since = view.spending.accounts.find(account => account.id === 'spending')?.since;
  return Boolean(date) && !ahead && date > since;
}

function averageLine({id, budget, frequency, average, suggested, weeks}) {
  const {name} = getBill(id);
  const every = everyNames[frequency];
  const text = average == null ? `Needs four weeks of ${freshLimits() ? `purchases since ${dateLabel(freshStart().date)}` : 'history'} for an average` :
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
      to: () => editCell('payee', row, 'to', h(payeeTarget(row))) + (row.suggestion ?
        button(row.suggestion === 'ignore' ? 'Set as not spending' : `Use ${categoryName(row.suggestion)}`, 'suggest',
          {id: row.id, style: 'link small', title: `Suggested for ${row.name}: ${categoryName(row.suggestion)}`}) : ''),
      details: () => button('Details', 'payee', {id: row.id, style: 'small', title: `Open ${row.name} purchases`}),
    },
  };
}

function payeeDialog(id) {
  const row = editors.payee.find(id);
  if (!row) return;
  const choices = spendingChoices('Same as payee');
  const picker = purchase => `<select data-purchase="${h(purchase.ref)}" aria-label="${h(`Category for ${money(purchase.amount)} on ${dateLabel(purchase.date)}`)}">${
    choices.map(([value, text]) => `<option value="${h(value)}"${value === purchase.own ? ' selected' : ''}>${h(text)}</option>`).join('')}</select>`;
  openDialog(row.name, `<p class="subtext">${plural(row.count, 'purchase')}, ${money(row.total)} in all. Category: ${h(payeeTarget(row))}.
      Change a single purchase below if it was for something else.</p>
    <form class="new-category" data-new-category="${h(id)}"><label class="field"><span>New category for ${h(row.name)}</span>
      <input type="text" name="category" maxlength="40" required autocomplete="off"></label><button type="submit" class="button small">Use it</button></form>
    ${gridTable([['Purchase'], ['Amount', 'numeric'], ['Category']], row.purchases.map(purchase =>
      `<tr><td>${h(purchase.text)}<div class="meta">${dateLabel(purchase.date)} · ${h(accountName(purchase.account))}</div></td>
        <td class="numeric money">${money(purchase.amount)}</td><td>${picker(purchase)}</td></tr>`).join(''), '')}`);
}

// Overview ------------------------------------------------------------------------------------------------------------

function noticeLine() {
  if (!view.notices) return '';
  return `<div class="budget-line"><span>${plural(view.notices, 'surprise')} in your bank transactions</span>
    <a class="button link small" href="#spending">See ${view.notices === 1 ? 'it' : 'them'} on Spending</a></div>`;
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

function showUnsorted() {
  payeeFilter = 'todo';
  allPayees = false;
  draw();
  document.querySelector('#payees').scrollIntoView();
  main.querySelector('[data-payee-filter="todo"]').focus({preventScroll: true});
}

async function sortPayee(row, field, target, control) {
  const cells = () => [...main.querySelectorAll('.cell-edit[data-kind="payee"]')];
  const place = cells().indexOf(control);
  control.disabled = true;
  try {
    await postBank('/api/bank/payee', {payees: {[row.id]: target}});
    await load();
    // A sorted payee leaves the To sort list, so carry on with the row that took its place.
    if (!editedCell({kind: 'payee', id: row.id, field}) && [document.body, null].includes(document.activeElement)) {
      focusAfterSave = null;
      const left = cells();
      left[Math.min(place, left.length - 1)]?.focus({preventScroll: true});
    }
    notify(target === 'ignore' ? `${row.name} no longer counts as spending.` : target ? `${row.name}: ${categoryName(target)}.` : `${row.name} isn’t sorted.`);
  } catch (failure) {
    control.disabled = false;
    notify(failure.message);
  }
}

async function useSuggestions(control) {
  const chosen = Object.fromEntries(payeeRows().filter(row => !row.to && row.suggestion).map(row => [row.id, row.suggestion]));
  control.disabled = true;
  try {
    await postBank('/api/bank/payee', {payees: chosen});
    payeeFilter = 'sorted';
    await load();
    const ignored = Object.values(chosen).filter(target => target === 'ignore').length;
    notify(`${plural(Object.keys(chosen).length, 'payee')} sorted${ignored ? `, ${ignored} as not spending` : ''}. Click a category to change it.`);
  } catch (failure) {
    control.disabled = false;
    notify(failure.message);
  }
}

async function sortPurchase(select) {
  const {purchase: ref} = select.dataset;
  select.disabled = true;
  try {
    await postBank('/api/bank/purchase', {ref, to: select.value});
    await load();
    notify(select.value ? `That purchase: ${categoryName(select.value)}.` : 'That purchase follows its payee.');
  } catch (failure) {
    notify(failure.message);
  }
  select.disabled = false;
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

document.addEventListener('change', event => {
  const control = event.target;
  if (control.matches('[data-spend-account]')) {
    spendAccount = control.value;
    allPayees = false;
    draw();
  }
  if (control.matches('[data-purchase]')) sortPurchase(control);
});
document.addEventListener('submit', event => {
  const target = event.target;
  if (!target.matches('[data-new-category]')) return;
  event.preventDefault();
  const name = target.elements.category.value.trim().replace(/\s+/g, ' ');
  if (!name) return;
  // Typing a name that exists picks that one, whatever its capitals.
  const known = spendingChoices('').find(([, text]) => text.toLowerCase() === name.toLowerCase());
  const row = editors.payee.find(target.dataset.newCategory);
  dialog.close();
  sortPayee(row, 'to', known?.[0] || `category:${name}`, document.createElement('button'));
});
document.addEventListener('click', event => {
  const range = event.target.closest('[data-spend-range]');
  if (range) {
    spendRange = range.dataset.spendRange;
    draw();
    main.querySelector(`[data-spend-range="${spendRange}"]`)?.focus();
    return;
  }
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
  if (command === 'spending-category') id === 'unsorted' ? showUnsorted() : categoryDialog(id);
  if (command === 'sort-payees') showUnsorted();
  if (command === 'suggest-all') useSuggestions(control);
  if (command === 'suggest') {
    const row = editors.payee.find(id);
    sortPayee(row, 'to', row.suggestion, control);
  }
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
