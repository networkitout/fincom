'use strict';

// Bill directory, built from the shared parts in tables.js.

let billFilter = 'all';
const autopayNames = {unknown: 'Unknown', yes: 'Yes', no: 'No'};

addTable('directory', {
  storage: 'fincom-directory-columns',
  columns: {
    bill: {title: 'Bill', weight: 24, least: 120, locked: true, role: 'name'},
    due: {title: 'Due', weight: 9, least: 58},
    plan: {title: 'Pay on', weight: 12, least: 72},
    minimum: {title: 'Minimum', weight: 12, least: 72, numeric: true},
    budget: {title: 'Budgeted', weight: 12, least: 72, numeric: true},
    autopay: {title: 'Autopay', weight: 13, least: 76},
    funding: {title: 'Funding', weight: 15, least: 90},
    details: {title: 'Details', weight: 11, least: 84, role: 'action'},
  },
  sorts: {
    bill: row => row.name.toLowerCase(), due: row => row.due_day ?? 99, plan: row => row.planned_day ?? 99,
    minimum: row => row.minimum ?? -1, budget: row => row.typical ?? -1,
    autopay: row => row.expense ? '' : autopayNames[row.autopay], funding: row => scopeNames[row.scope],
  },
});

editors.bill = {
  fields: {
    due_day: {label: 'due day', type: 'day'}, planned_day: {label: 'payment day', type: 'day'},
    every_two_weeks_from: {label: 'first date', type: 'date'}, quarterly_from: {label: 'first date', type: 'date'},
    minimum: {label: 'minimum', type: 'money'}, typical: {label: 'budgeted amount', type: 'money'},
    autopay: {label: 'autopay', type: 'choice', options: Object.entries(autopayNames)},
    // Filled in below, because app.js loads later.
    scope: {label: 'funding', type: 'choice', options: []},
  },
  find: id => getBill(id),
  value: (row, field) => row[field],
  save: (row, field, value, control) => queueRowAction(control, 'quick-edit',
    {kind: row.expense ? 'expense' : 'bill', id: row.id, field, value}, `${row.name} ${editors.bill.fields[field].label} saved.`),
};

// What a bill paid from this paycheck still needs before FinCom can plan it.
function billGaps(bill) {
  if (!bill.active || bill.expense || bill.scope !== 'paycheck') return {};
  return {
    day: !bill.due_day && !bill.planned_day && !['Savings', 'Flex spending'].includes(bill.category),
    amount: bill.typical == null && bill.minimum == null,
  };
}

const hasGaps = bill => Object.values(billGaps(bill)).some(Boolean);

function monthlyCost(bill) {
  const amount = Math.max(bill.typical ?? 0, bill.minimum ?? 0);
  return bill.every_two_weeks_from ? amount * 26 / 12 : bill.quarterly_from ? amount / 3 : amount;
}

function billsPage() {
  editors.bill.fields.scope.options = Object.entries(scopeNames);
  const sorted = [...view.state.bills].sort((a, b) => a.name.localeCompare(b.name));
  const active = sorted.filter(row => row.active);
  const groups = {
    all: active, bills: active.filter(row => !row.expense), expenses: active.filter(row => row.expense),
    gaps: active.filter(hasGaps), archived: sorted.filter(row => !row.active),
  };
  const filters = [['all', 'All'], ['bills', 'Bills'], ['expenses', 'Expenses'], ['gaps', 'Needs details'], ['archived', 'Archived']]
    .filter(([key]) => groups[key].length || key === billFilter || key === 'all');
  const ready = active.length - groups.gaps.length;
  const monthly = active.filter(row => row.scope === 'paycheck').reduce((sum, row) => sum + monthlyCost(row), 0);
  return heading('Bill directory', 'Set when each bill is due and what to budget for it.',
    button('Add recurring expense', 'expense', {symbol: 'plus'}) + button('Add recurring bill', 'bill', {symbol: 'plus', style: 'primary'})) +
    `<div class="work-page"><section class="panel table-panel">
      ${panelHead('Bills and expenses', 'Click a value to change it. Changes apply from the current pay period forward.',
        `<div class="actions">${filters.map(([key, title]) => filterButton(`${title} ${groups[key].length}`, 'bill-filter', key, billFilter)).join('')}</div>`)}
      ${statusBar({
        title: !active.length ? 'No active bills' : ready === active.length ? `All ${active.length} ready to plan` : `${ready} of ${active.length} ready to plan`,
        detail: `About ${money(Math.round(monthly))} a month from ${view.state.settings.account}`,
        value: ready, max: active.length, label: 'Bills and expenses ready to plan', controls: columnMenu('directory'),
      })}
      ${dataTable('directory', groups[billFilter], directoryRow, {
        all: 'Add a recurring bill, or import your workbook in Settings.', expenses: 'Add expenses such as groceries, gas, or household supplies.',
      }[billFilter])}
    </section></div>`;
}

function directoryRow(row) {
  const kind = row.expense ? 'expense' : 'bill';
  const gaps = billGaps(row);
  const edit = (field, text, missing) => row.active ? editCell('bill', row, field, missing ? null : text) : text;
  const starts = row.every_two_weeks_from ? ['every_two_weeks_from', 'Every 2 weeks'] : row.quarterly_from ? ['quarterly_from', 'Every quarter'] : null;
  return {
    state: row.active ? '' : 'is-muted',
    cells: {
      bill: () => accountCell(row.name, [row.category, row.expense && 'Budget', !row.active && 'Archived'].filter(Boolean).join(' · '), row.id, kind),
      due: () => row.expense ? '—' : edit('due_day', ordinal(row.due_day), gaps.day),
      plan: () => starts ? `${edit(starts[0], dateLabel(row[starts[0]]))}<div class="meta">${starts[1]}</div>` :
        edit('planned_day', ordinal(row.planned_day)),
      minimum: () => row.expense ? '—' : edit('minimum', money(row.minimum)),
      budget: () => edit('typical', money(row.typical), gaps.amount),
      autopay: () => row.expense ? '—' : edit('autopay', autopayNames[row.autopay]),
      funding: () => edit('scope', scopeNames[row.scope]),
      details: () => button('Details', kind, {id: row.id, style: 'small', title: `Open ${row.name} details`}),
    },
  };
}
