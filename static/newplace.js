'use strict';

// New place: what's left for rent after moving, built from the shared parts in tables.js. Nothing here changes a real bill.

let placeFilter = 'all';
let addedCost = null;       // The name of a cost just added, so the cursor can go to its amount.

const placeGroups = {debts: 'Debts', bills: 'Bills', everyday: 'Everyday spending'};
const moveChoices = {comes: 'Comes with you', left: 'Left behind'};
const costTimes = {monthly: 'Every month', once: 'Once, to move in'};
// One click adds each of these, so nothing common is forgotten.
const usualCosts = [['Renters insurance', 'monthly'], ['Parking', 'monthly'], ['Water and trash', 'monthly'],
  ['Security deposit', 'once'], ['Movers', 'once'], ['Furniture', 'once']];

addTable('place', {
  storage: 'fincom-place-columns',
  columns: {
    cost: {title: 'Cost', weight: 28, least: 130, locked: true, role: 'name'},
    today: {title: 'Monthly today', weight: 22, least: 96, numeric: true},
    comes: {title: 'When you move', weight: 20, least: 110},
    amount: {title: 'Monthly after', weight: 18, least: 96, numeric: true, locked: true},
    details: {title: 'Details', weight: 12, least: 84, role: 'action'},
  },
  sorts: {
    cost: row => row.name.toLowerCase(), today: row => row.today ?? -1, comes: row => moveChoice(row),
    amount: row => row.comes ? row.amount ?? -1 : -2,
  },
});

addTable('placecosts', {
  storage: 'fincom-place-cost-columns',
  columns: {
    cost: {title: 'Cost', weight: 36, least: 120, locked: true, role: 'name'},
    when: {title: 'When', weight: 26, least: 100},
    amount: {title: 'Amount', weight: 24, least: 84, numeric: true, locked: true},
    details: {title: 'Details', weight: 14, least: 84, role: 'action'},
  },
  sorts: {cost: row => row.name.toLowerCase(), when: row => row.when, amount: row => row.amount ?? -1},
});

const moveChoice = row => row.comes ? 'comes' : 'left';

let lastPlaceSave = null;

function savePlace(control, payload, message) {
  // A checked row leaves the To check list, so carry on with the row that takes its place.
  const ids = [...new Set([...main.querySelectorAll('.cell-edit[data-kind="place"]:not([data-field="rent"])')].map(cell => cell.dataset.id))];
  const at = ids.indexOf(payload.id);
  const nearby = at < 0 ? [] : [...ids.slice(at), ...ids.slice(0, at).reverse()];
  const save = lastPlaceSave = {};
  queueRowAction(control, 'new-place', payload, message);
  quickQueue.then(() => {
    // Only the latest change moves the cursor, so it never leaves a value being worked on.
    if (save !== lastPlaceSave || ![document.body, null].includes(document.activeElement) || dialog.open) return;
    focusAfterSave = null;
    const find = selector => main.querySelector(selector);
    (nearby.map(id => find(`.cell-edit[data-kind="place"][data-id="${CSS.escape(id)}"]`)).find(Boolean) ??
      find(at < 0 ? `[data-command="${CSS.escape(control.dataset.command ?? '')}"][data-id="${CSS.escape(payload.id)}"]` : '[data-place-filter="check"]'))
      ?.focus({preventScroll: true});
  });
}

editors.place = {
  fields: {
    rent: {label: 'amount', type: 'money'}, amount: {label: 'monthly amount at the new place', type: 'money'},
    comes: {label: 'choice for when you move', type: 'choice', options: Object.entries(moveChoices)},
  },
  find: id => id === 'rent' ? rentRow() : view.new_place.rows.find(row => row.id === id),
  value: (row, field) => field === 'comes' ? moveChoice(row) : row[field],
  save: (row, field, value, control) => savePlace(control, {id: row.id, field, value: field === 'comes' ? value === 'comes' : value},
    field === 'rent' ? value == null ? 'Rent cleared.' : `Trying ${money(value)} rent.` :
    field === 'comes' ? `${row.name}: ${moveChoices[value].toLowerCase()}. Your real plan is unchanged.` :
    value == null ? `${row.name} is back to what it costs today.` : `${row.name}: ${money(value)} a month at the new place. Your real plan is unchanged.`),
};

editors.placecost = {
  fields: {amount: {label: 'amount', type: 'money'}, when: {label: 'timing', type: 'choice', options: Object.entries(costTimes)}},
  find: id => placeCosts().find(row => row.id === id),
  value: (row, field) => row[field],
  save: (row, field, value, control) => savePlace(control, {id: row.id, field: field === 'amount' ? 'cost' : field, value}, `${row.name} saved.`),
};

const placeCosts = () => view.state.new_place.costs;
const rentRow = () => ({id: 'rent', name: 'Rent to try', rent: view.new_place.rent});
const leftOrShort = value => value == null ? '—' : value < 0 ? `<span class="warning-text">${money(-value)} short</span>` : money(value);

function newPlacePage() {
  if (addedCost) {
    const added = placeCosts().findLast(row => row.name === addedCost);
    if (added) focusAfterSave = {kind: 'placecost', id: added.id, field: 'amount'};
    addedCost = null;
  }
  return heading('New place', 'See how much is left for rent. Nothing you try here changes your real bills or debts.',
    button('Add a cost', 'place-cost', {symbol: 'plus', style: 'primary'})) +
    `<div class="work-page">${rentPanel()}${comingPanel()}${placeCostPanel()}${movePanel()}</div>`;
}

// The answer, and the sum behind it. Budgets and habits stay in separate columns.
function rentPanel() {
  const {income, lean, rent, totals, budget, habit, usual, missing, promo_rise: rise, left_out: leftOut} = view.new_place;
  const {cadence, account} = view.state.settings;
  const each = value => `<td class="numeric money">${value}</td>`;
  const row = (label, pick, style = '') => `<tr class="${style}"><th scope="row">${h(label)}</th>${each(pick(budget))}${habit ? each(pick(habit)) : ''}</tr>`;
  const less = value => `− ${money(value)}`;
  const headers = [['Each month'], ['On budget', 'numeric'], ...(habit ? [['At your usual spending', 'numeric']] : [])];
  const paychecks = {7: 'Pay is 52 paychecks spread over 12 months. ', 14: 'Pay is 26 paychecks spread over 12 months. '}[cadence] ?? 'Pay is averaged over the year. ';
  // A plain sum: the usual amount, then what the budgets, the tried amounts, and the expenses it can't see do to it.
  const usualNote = !usual ? '' : [`Usual spending is ${money(usual.each)} a pay period, the middle of your last ${usual.periods}, or ${money(usual.amount)} a month.`,
    usual.change ? `What you changed below makes it ${money(Math.abs(usual.change))} ${usual.change > 0 ? 'more' : 'less'}.` : '',
    usual.budgets ? 'The everyday budgets that come with you are more than that, so they’re used instead.' : 'It takes the place of your everyday budgets.',
    usual.added.length ? `Added to it, because it can miss them: ${usual.added.join(', ')}.` : ''].filter(Boolean).join(' ');
  return `<section class="panel rent-sum">
    ${panelHead('Left for rent', 'What your pay leaves each month after everything below. Click the rent to try an amount.')}
    ${income == null ? callout('<p><strong>FinCom doesn’t know your paycheck</strong></p><p>Enter it in <a href="#settings">Settings</a> to see what’s left for rent.</p>', 'amber') : ''}
    <div class="mini-metrics rent-metrics">
      <div><span>Rent to try</span><strong class="money">${editCell('place', rentRow(), 'rent', rent == null ? null : money(rent))}</strong></div>
      <div><span>Left for rent, on budget</span><strong class="money">${leftOrShort(budget.left)}</strong></div>
      ${habit ? `<div><span>Left for rent, at your usual spending</span><strong class="money">${leftOrShort(habit.left)}</strong></div>` : ''}
    </div>
    ${missing ? `<div class="budget-line"><span>${plural(missing, 'cost')} ${missing === 1 ? 'has' : 'have'} no amount yet</span><span>Less will be left once you add ${missing === 1 ? 'it' : 'them'}.</span></div>` : ''}
    ${rise ? `<div class="budget-line"><span>Card minimums could rise by about ${money(rise.amount)} a month</span><span>Promo rates start ending ${dateLabel(rise.date, true)}. This uses today’s balances.</span></div>` : ''}
    ${gridTable(headers, [
      row('Your pay', () => money(income)),
      row('Debts', () => less(totals.debts)),
      row('Bills', () => less(totals.bills)),
      row('Everyday spending', answer => less(answer.everyday)),
      row('New place costs', () => less(totals.place)),
      row('Left for rent', answer => leftOrShort(answer.left), 'total-row'),
      ...(rent == null || income == null ? [] : [
        row('Rent to try', () => less(rent)),
        row('Left after rent', answer => leftOrShort(answer.after), 'total-row'),
        ...(lean ? [row(`In a month with ${plural(lean.paychecks, 'paycheck')}`, answer => leftOrShort(answer.lean))] : []),
      ]),
    ].join(''), '')}
    <p class="cash-note">${paychecks}${lean && income != null ? `A month with ${plural(lean.paychecks, 'paycheck')} has ${money(income - lean.income)} less. ` : ''}Contract and bonus income aren’t counted.
      ${usual ? `${h(usualNote)} <a href="#spending">See it on Spending</a>.` :
        `When your bank has shown at least 4 weeks of purchases from ${h(account)}, this also shows your usual spending.`}
      ${leftOut.payroll.length ? `Already taken out of your pay: ${h(leftOut.payroll.join(', '))}.` : ''}
      ${leftOut.paid_off ? `${plural(leftOut.paid_off, 'item')} with nothing owed or budgeted ${leftOut.paid_off === 1 ? 'isn’t' : 'aren’t'} listed.` : ''}</p>
  </section>`;
}

function comingPanel() {
  const {rows, totals} = view.new_place;
  const home = rows.filter(row => row.home);
  const groups = {all: rows, check: rows.filter(row => row.check)};
  for (const key of Object.keys(placeGroups)) groups[key] = rows.filter(row => row.group === key);
  const filters = [['all', 'All'], ['check', 'To check'], ...Object.entries(placeGroups)]
    .filter(([key]) => groups[key].length || key === placeFilter || key === 'all');
  const checked = home.length - groups.check.length;
  return `<section class="panel table-panel section">
    ${panelHead('Debts and bills', 'Amounts are for a month. Say what comes with you, and click an amount if it will change. Cards count their minimum. Details opens the real bill or debt.',
      `<div class="actions">${filters.map(([key, title]) => filterButton(`${title} ${groups[key].length}`, 'place-filter', key, placeFilter)).join('')}</div>`)}
    ${statusBar({
      title: !home.length ? 'No home costs to check' : checked === home.length ? `All ${home.length} home costs checked` : `${checked} of ${home.length} home costs checked`,
      detail: `${money(totals.debts + totals.bills + totals.everyday)} a month comes with you, on budget`,
      value: checked, max: home.length, label: 'Home costs checked', controls: columnMenu('place'),
    })}
    ${dataTable('place', groups[placeFilter], comingRow, placeFilter === 'check' ? 'You’ve checked every home cost.' : 'Add your bills and debts first, and they’ll appear here.')}
  </section>`;
}

function comingRow(row) {
  const notes = [row.each && `${money(row.each.amount)} ${row.each.every}`, row.note, row.planned != null && `You plan ${money(row.planned)}`,
    row.later && `About ${money(row.later.amount)} once promos end`].filter(Boolean);
  const pending = quickPending.has(row.id);
  return {
    state: row.comes ? '' : 'is-muted',
    cells: {
      cost: () => accountCell(row.name, row.category || kindNames[row.kind], row.record_id, row.record),
      today: () => `${money(row.today)}${notes.map(note => `<div class="meta">${h(note)}</div>`).join('')}`,
      comes: () => editCell('place', row, 'comes', moveChoices[moveChoice(row)]) +
        (row.check ? button('Confirm', 'place-confirm', {id: row.id, style: 'link small', title: `Confirm ${row.name}: ${moveChoices[moveChoice(row)].toLowerCase()}`, disabled: pending}) : ''),
      amount: () => !row.comes ? '—' : editCell('place', row, 'amount', row.amount == null ? null : money(row.amount)) +
        (row.own ? button('Use today’s', 'place-today', {id: row.id, style: 'link small', title: `Use today’s amount for ${row.name}`, disabled: pending}) : ''),
      details: () => button('Details', row.record, {id: row.record_id, style: 'small', title: `Open ${row.name} details`}),
    },
  };
}

function placeCostPanel() {
  const costs = placeCosts();
  const known = costs.filter(row => row.amount != null).length;
  const names = new Set(costs.map(row => row.name.toLowerCase()));
  const ideas = usualCosts.filter(([name]) => !names.has(name.toLowerCase()));
  return `<section class="panel table-panel section">
    ${panelHead('New place costs', 'Costs you don’t have today. Put the rent at the top of the page and today’s utilities in the list above.')}
    ${ideas.length ? `<div class="budget-line"><span>Add</span>${ideas.map(([name]) =>
      button(name, 'place-idea', {id: name, style: 'link small', title: `Add ${name}`, disabled: quickPending.has(name)})).join('')}</div>` : ''}
    ${statusBar({
      title: !costs.length ? 'No costs yet' : known === costs.length ? 'Every cost has an amount' : `${known} of ${plural(costs.length, 'cost')} ${costs.length === 1 ? 'has' : 'have'} an amount`,
      detail: `${money(view.new_place.totals.place)} a month`, value: known, max: costs.length, label: 'Costs with an amount', controls: columnMenu('placecosts'),
    })}
    ${dataTable('placecosts', costs, placeCostRow, 'Add what the new place will cost besides rent, such as renters insurance or a deposit.')}
  </section>`;
}

function placeCostRow(row) {
  return {
    state: '',
    cells: {
      cost: () => accountCell(row.name, 'New place', row.id, 'place-cost'),
      when: () => editCell('placecost', row, 'when', costTimes[row.when]),
      amount: () => editCell('placecost', row, 'amount', row.amount == null ? null : money(row.amount)),
      details: () => button('Details', 'place-cost', {id: row.id, style: 'small', title: `Open ${row.name} details`}),
    },
  };
}

// The sum adds up line by line, so money that isn't counted is listed under it.
function movePanel() {
  const {move, rent} = view.new_place;
  const once = placeCosts().filter(row => row.when === 'once');
  const toggle = (fund, label) => button(label, 'place-fund', {id: fund.id, style: 'link small', title: `${label}: ${fund.name}`, disabled: quickPending.has(fund.id)});
  const describe = fund => fund.until ? `${fund.name}, after what’s planned before ${dateLabel(fund.until)}` :
    `${fund.name}${fund.as_of ? `, as of ${dateLabel(fund.as_of, fund.as_of.slice(0, 4) !== view.today.slice(0, 4))}` : ''}`;
  const line = (label, value, action = '') => `<div><dt>${h(label)} ${action}</dt><dd class="money">${value}</dd></div>`;
  const costs = [...(rent == null ? [] : [['First month’s rent', rent]]), ...once.map(row => [row.name, row.amount])];
  const counted = move.funds.filter(fund => fund.counts);
  const others = move.funds.filter(fund => !fund.counts);
  const unknown = counted.filter(fund => fund.balance == null);
  // Without a current balance there's no verdict, only what the move takes.
  const sum = unknown.length ? costs.map(([name, amount]) => line(name, money(amount))).join('') + line('What you need', money(move.costs)) :
    (counted.map(fund => line(describe(fund), money(fund.balance), toggle(fund, 'Leave out'))).join('') || line('No money counted', money(0))) +
    costs.map(([name, amount]) => line(name, amount == null ? '—' : `− ${money(amount)}`)).join('') +
    line(move.left < 0 ? 'Short by' : 'Left after moving in', move.left < 0 ? `<span class="warning-text">${money(-move.left)}</span>` : money(move.left));
  const fundList = (title, funds) => !funds.length ? '' : `<h3>${title}</h3><div class="uncounted">${funds.map(fund => `<div><span>${h(describe(fund))}: ${
    fund.balance == null ? 'no current balance' : money(fund.balance)}</span> ${toggle(fund, fund.counts ? 'Leave out' : 'Count it')}</div>`).join('')}</div>`;
  return `<section class="panel section move-in">
    ${panelHead('Moving in', 'What you need at once, next to the money you have.')}
    <div class="panel-body">
      ${move.missing ? `<p class="subtext">${plural(move.missing, 'move-in cost')} ${move.missing === 1 ? 'has' : 'have'} no amount yet.</p>` : ''}
      ${costs.length ? '' : '<p class="subtext">Try a rent, or add one-time costs such as a deposit, to see what moving takes.</p>'}
      ${unknown.map(fund => callout(`<p><strong>${h(fund.name)} has no current balance</strong></p>
        <p>Update it to see what’s left after moving in, or leave it out.</p>
        <div class="actions"><a class="button small" href="#settings">Update balance</a>${toggle(fund, 'Leave out')}</div>`, 'amber')).join('')}
      <dl class="sum-list">${sum}</dl>
      ${unknown.length ? fundList('Money you have', counted.filter(fund => fund.balance != null)) : ''}
      ${fundList('Not counted', others)}
    </div></section>`;
}

function placeCostDialog(id) {
  const row = placeCosts().find(cost => cost.id === id) ?? {name: '', amount: null, when: 'monthly'};
  openDialog(id ? row.name : 'Add a cost', form('new-place-cost', `
    ${field('Name', 'name', row.name, {required: true})}
    <div class="form-grid">${moneyField('Amount', 'amount', row.amount)}${selectField('When', 'when', Object.entries(costTimes), row.when)}</div>
    ${id ? `<div class="actions">${button('Remove this cost', 'place-remove', {id, style: 'link small delete-link', title: `Remove ${row.name}`})}</div>` : ''}`,
  'Save cost', id));
}

document.addEventListener('click', event => {
  const pill = event.target.closest('[data-place-filter]');
  if (pill) {
    placeFilter = pill.dataset.placeFilter;
    draw();
    main.querySelector(`[data-place-filter="${placeFilter}"]`)?.focus();
    return;
  }
  const control = event.target.closest('[data-command]');
  if (!control) return;
  const {command, id} = control.dataset;
  if (command === 'place-cost') placeCostDialog(id);
  if (command === 'place-remove') {
    const row = editors.placecost.find(id);
    dialog.close();
    if (!row) {
      notify('That cost was already removed.');
      return;
    }
    queueRowAction(control, 'remove-new-place-cost', {id}, `${row.name} removed.`);
    quickQueue.then(() => {
      if (document.activeElement === document.body && !dialog.open) main.querySelector('.page-head [data-command="place-cost"]')?.focus({preventScroll: true});
    });
  }
  if (command === 'place-idea') {
    const [name, when] = usualCosts.find(([idea]) => idea === id);
    queueRowAction(control, 'new-place-cost', {name, when, amount: null}, `${name} added. Enter its amount when you know it.`, () => { addedCost = name; });
  }
  if (command === 'place-confirm') {
    const row = editors.place.find(id);
    focusAfterSave = {kind: 'place', id, field: 'comes'};
    editors.place.save(row, 'comes', moveChoice(row), control);
  }
  if (command === 'place-today') {
    focusAfterSave = {kind: 'place', id, field: 'amount'};
    editors.place.save(editors.place.find(id), 'amount', null, control);
  }
  if (command === 'place-fund') {
    const fund = view.new_place.move.funds.find(row => row.id === id);
    savePlace(control, {id, field: 'counts', value: !fund.counts}, `${fund.name} ${fund.counts ? 'left out' : 'counted'}.`);
  }
});
