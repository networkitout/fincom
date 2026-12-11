'use strict';

const views = [
  ['overview', 'Overview', 'grid'],
  ['bills', 'Bill directory', 'list'],
  ['debt', 'Debt tracker', 'card'],
  ['payoff', 'Payoff plan', 'target'],
  ['future-income', 'Future income', 'income'],
  ['insights', 'Insights', 'chart'],
  ['settings', 'Settings', 'settings'],
];
const icons = {
  income: '<path d="M3 11h18v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zm4 5h3m4-7V3m-3 3 3-3 3 3"/>',
  grid: '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
  list: '<rect x="5" y="3" width="14" height="18" rx="2"/><path d="M9 8h6m-6 4h6m-6 4h4"/>',
  card: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 10h18m-14 5h4"/>',
  chart: '<path d="M4 4v16h16M8 16l4-5 3 2 5-6"/>',
  settings: '<circle cx="12" cy="12" r="3"/><path d="m19.4 15 .1.4 1.2 1.4-2 2-1.4-1.2-.4-.1-1.7.7-.3.4-.2 1.9h-3l-.2-1.9-.3-.4-1.7-.7-.4.1-1.4 1.2-2-2 1.2-1.4.1-.4-.7-1.7-.4-.3-1.9-.2v-3l1.9-.2.4-.3.7-1.7-.1-.4-1.2-1.4 2-2 1.4 1.2.4.1 1.7-.7.3-.4.2-1.9h3l.2 1.9.3.4 1.7.7.4-.1 1.4-1.2 2 2-1.2 1.4-.1.4.7 1.7.4.3 1.9.2v3l-1.9.2-.4.3z" transform="translate(-.5,1) scale(.94)"/>',
  calendar: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M16 3v4M8 3v4M3 10h18m-13 5h2m4 0h2"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  left: '<path d="m15 5-7 7 7 7"/>',
  right: '<path d="m9 5 7 7-7 7"/>',
  arrow: '<path d="M4 12h15m-6-6 6 6-6 6"/>',
  bell: '<path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9m-8 12a2 2 0 0 0 4 0"/>',
  bolt: '<path d="m13 2-8 12h6l-1 8 9-12h-6z"/>',
  home: '<path d="m3 10 9-7 9 7v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zm6 11v-7h6v7"/>',
  upload: '<path d="M12 16V3m-5 5 5-5 5 5M4 17v4h16v-4"/>',
  download: '<path d="M12 3v13m-5-5 5 5 5-5M4 17v4h16v-4"/>',
  moon: '<path d="M20.2 15.4A8.7 8.7 0 0 1 8.6 3.8a8.8 8.8 0 1 0 11.6 11.6Z"/>',
  check: '<path d="m5 12 4 4L20 5"/>',
  target: '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="4.5"/><circle cx="12" cy="12" r=".8"/>',
  history: '<path d="M4 12a8 8 0 1 0 2.4-5.7L4 8.6M4 4v4.6h4.6M12 8v4.5l3 1.8"/>',
  close: '<path d="m6 6 12 12M18 6 6 18"/>',
};

const main = document.querySelector('main');
const dialog = document.querySelector('dialog');
const toast = document.querySelector('#toast');
const nav = document.querySelector('#nav');
const currency = new Intl.NumberFormat('en-US', {style: 'currency', currency: 'USD'});
const compactCurrency = new Intl.NumberFormat('en-US', {
  style: 'currency', currency: 'USD', maximumFractionDigits: 0,
});
const shortDate = new Intl.DateTimeFormat('en-US', {month: 'short', day: 'numeric', timeZone: 'UTC'});
const fullDate = new Intl.DateTimeFormat('en-US', {month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC'});
const weekday = new Intl.DateTimeFormat('en-US', {weekday: 'long', timeZone: 'UTC'});
const scopeNames = {paycheck: 'This paycheck', external: 'Paid separately', payroll: 'Payroll deduction'};
const kindNames = {revolving: 'Credit card', installment: 'Installment', secured: 'Secured', other: 'Other'};
const categories = ['Credit card', 'Utilities', 'Auto', 'Housing', 'Insurance', 'Personal loan',
  'Home equity', 'Savings', 'Flex spending', 'Other'];

let page;
let view;
let selected = null;
let filter = 'all';
let debtFilter = 'active';
let promoFilter = 'alerts';
let selectedSuggestion;
let requestNumber = 0;
let toastTimer;
let previousFocus;
let restoreCandidate;
let quickQueue = Promise.resolve();
let payoffExtra = null;
let payoffInstallment = false;
let payoffIncome = null;
let payoffIncomeRepeat = false;
let payoffStrategy = null;
let payoffChart = null;
const quickPending = new Set();

const h = value => String(value ?? '').replace(/[&<>"']/g, character => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
})[character]);
const icon = name => `<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${icons[name] ?? icons.list}</svg>`;
const money = (value, compact = false) => value == null ? '—' : (compact ? compactCurrency : currency).format(value / 100);
const dateValue = value => new Date(value + 'T00:00:00Z');
const dateLabel = (value, long = false) => value ? (long ? fullDate : shortDate).format(dateValue(value)) : '—';
const dateShift = (value, days) => {
  const date = dateValue(value);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
};
const ordinal = day => {
  if (day == null) return '—';
  const suffix = day % 100 >= 11 && day % 100 <= 13 ? 'th' : ({1: 'st', 2: 'nd', 3: 'rd'}[day % 10] ?? 'th');
  return day + suffix;
};
const apr = value => value == null ? '—' : (value / 100).toFixed(2) + '%';
const numberValue = value => value == null ? '' : value / 100;
const selectedPeriod = () => view.dashboard.selected;
const latest = debt => [...debt.history].sort((a, b) => b.date.localeCompare(a.date))[0] ?? {};
const getBill = id => view.state.bills.find(bill => bill.id === id);
const getItem = id => [...selectedPeriod().items, ...view.dashboard.overdue, ...(view.bill_reviews || [])].find(item => item.id === id);
const getDebt = id => view.state.debts.find(debt => debt.id === id);

function button(label, command, {id, symbol, style = '', title = label, disabled = false} = {}) {
  return `<button type="button" class="button ${style}" data-command="${command}" ${id === undefined ? '' : `data-id="${h(id)}"`} title="${h(title)}" aria-label="${h(title)}"${disabled ? ' disabled' : ''}>${symbol ? icon(symbol) : ''}${h(label)}</button>`;
}

function badge(label, theme = '') {
  return `<span class="badge ${theme}">${h(label)}</span>`;
}

function statusBadge(status) {
  const theme = {'Paid': 'green', 'Verified': 'green', 'Past due · verify': 'red', 'Past due': 'red', 'Review': 'amber',
    'Partial': 'amber', 'Minimum met': 'green', 'Amount needed': 'amber', 'Needs verification': 'amber', 'Done': 'green', 'Closed': 'green',
    'Autopay assumed': 'green'};
  return badge(status, theme[status]);
}

function heading(title, description, actions = '') {
  return `<div class="page-head"><div><h1>${h(title)}</h1><p>${h(description)}</p></div>
    ${actions ? `<div class="actions">${actions}</div>` : ''}</div>`;
}

function panelHead(title, note = '', actions = '') {
  return `<div class="panel-head"><div><h2>${h(title)}</h2>${note ? `<p class="panel-note">${h(note)}</p>` : ''}</div>${actions}</div>`;
}

function callout(text, tone = '', symbol = 'bell') {
  return `<div class="callout ${tone}">${icon(symbol)}<div>${text}</div></div>`;
}

function gridTable(headers, body, emptyLabel) {
  if (!body) return `<div class="empty">${h(emptyLabel)}</div>`;
  return `<div class="table-scroll" tabindex="0" role="region" aria-label="Scrollable table"><table>
    <thead><tr>${headers.map(item => `<th scope="col" class="${item[1] || ''}">${h(item[0])}</th>`).join('')}</tr></thead><tbody>${body}</tbody>
  </table></div>`;
}

function accountCell(name, category, id, edit) {
  let iconName = 'card';
  let theme = '';
  const baseCategory = category.split(' · ')[0];
  if (edit === 'income-source') [iconName, theme] = ['income', 'utility'];
  else if (baseCategory === 'Utilities') [iconName, theme] = ['bolt', 'utility'];
  else if (['Housing', 'Home equity'].includes(baseCategory)) [iconName, theme] = ['home', 'other'];
  else if (baseCategory !== 'Credit card') [iconName, theme] = ['list', 'other'];
  return `<div class="account-cell"><span class="account-icon ${theme}">${icon(iconName)}</span>
    <div><button class="click-name account-name" type="button" data-command="${edit}" data-id="${h(id)}">${h(name)}</button>
    <div class="meta">${h(category)}</div></div></div>`;
}

function filterButton(label, group, value, active) {
  return `<button type="button" class="pill" data-${group}="${value}" aria-pressed="${active === value}">${h(label)}</button>`;
}

function welcome() {
  return heading('Your pay period', 'Plan your bills around each payday.') +
    `<section class="panel empty setup">
      <span class="symbol">${icon('upload')}</span><br>
      <h2>Start with your bills workbook</h2>
      <p>Bring in your bills, paycheck plan, balances, and statement follow-ups. You can also start by entering your payday schedule.</p>
      <div class="actions">${button('Import workbook', 'import', {style: 'primary', symbol: 'upload'})}
        <a class="button" href="#settings">Set up paydays</a></div>
    </section>`;
}

function periodTitle(start, end) {
  return dateLabel(start) + ' – ' + dateLabel(dateShift(end, -1));
}

function overview() {
  if (!view.state.revision) return welcome();
  const dashboard = view.dashboard;
  const period = selectedPeriod();
  const committedPercent = period.income > 0 ? Math.round(100 * period.outflow / period.income) : null;
  const account = view.state.settings.account;
  const debt = dashboard.debt;
  const ownItems = period.items.filter(row => row.scope === 'paycheck');
  const counts = {
    all: ownItems.length,
    todo: ownItems.filter(row => row.remaining > 0).length,
    paid: ownItems.filter(row => row.settled).length,
    expenses: ownItems.filter(row => row.expense).length,
    other: period.items.length - ownItems.length,
  };
  const chosen = period.items.filter(row => {
    if (filter === 'other') return row.scope !== 'paycheck';
    if (row.scope !== 'paycheck') return false;
    if (filter === 'paid') return row.settled;
    if (filter === 'expenses') return row.expense;
    if (filter === 'todo') return row.remaining > 0;
    return true;
  });
  return heading('Your pay period', 'See what each paycheck needs to cover.', button(
    'Add one-time item', 'one-time', {symbol: 'plus', style: 'primary'},
  )) +
    `<div class="overview-grid">
      <section class="hero" aria-label="Selected pay period">
        <div class="hero-top">
          <div class="hero-heading"><div class="hero-icon">${icon('calendar')}</div>
            <div><div class="hero-label">Payment window</div><h2>${periodTitle(period.start, period.end)}</h2></div>
          </div>
          <div class="actions">
            ${button('', 'period', {id: period.index - 1, symbol: 'left', title: 'Previous pay period', style: 'icon-only'})}
            ${button('', 'period', {id: period.index + 1, symbol: 'right', title: 'Next pay period', style: 'icon-only'})}
            ${button('Edit payday', 'payday', {style: 'link small'})}
          </div>
        </div>
        <div class="hero-metrics">
          <div><small>${h(account)} deposit</small><strong class="money">${money(period.income)}</strong></div>
          <div><small>Bills &amp; commitments</small><strong class="money">${money(period.outflow)}</strong></div>
          <div class="headroom"><small>After listed items</small><strong class="money ${period.headroom == null ? '' :
            period.headroom >= 0 ? 'favorable' : 'unfavorable'}">${money(period.headroom)}</strong></div>
        </div>
        ${committedPercent == null ? '' : `<div class="deposit-meter ${period.headroom < 0 ? 'over-deposit' : ''}">
          <progress max="${period.income}" value="${Math.min(period.outflow, period.income)}" aria-hidden="true"></progress>
          <span>${period.headroom < 0 ? `${money(-period.headroom)} over deposit` : `${committedPercent}% of deposit committed`}</span>
        </div>`}
      </section>
      <section class="summary-card">
        <div class="summary-top"><h2>Tracked revolving card debt</h2><span class="symbol">${icon('card')}</span></div>
        <div class="summary-value money">${debt.known ? money(debt.revolving) : '—'}</div>
        <p>${debt.known} with balances${debt.unknown ? ` · ${debt.unknown} need a statement balance` : ''}</p>
        <a class="button link" href="#debt">View debt tracker ${icon('arrow')}</a>
      </section>
      <section class="panel bill-panel">
        ${panelHead(counts.expenses ? 'Bills and expenses in this period' : 'Bills in this period',
          `${counts.todo} open · ${money(period.remaining)} still budgeted`,
          period.index !== dashboard.upcoming_index ? button('Upcoming payday', 'period', {id: dashboard.upcoming_index, style: 'link small'}) : '')}
        ${counts.expenses ? `<div class="budget-line"><span>Recurring expenses</span>
          <span>${money(period.expense_budget)} planned · ${money(period.expense_spent)} spent · ${money(period.expense_remaining)} left to spend</span></div>` : ''}
        <div class="controls">
          ${[['all', counts.expenses ? 'All items' : 'All bills'], ['todo', 'To pay'],
             ['paid', counts.expenses ? 'Completed' : 'Paid'],
             ...(counts.expenses ? [['expenses', 'Expenses']] : []), ['other', 'Other funding']]
            .map(([key, title]) => filterButton(`${title} ${counts[key]}`, 'filter', key, filter)).join('')}
        </div>
        ${gridTable([[counts.expenses ? 'Item' : 'Bill'], [counts.expenses ? 'Due / planned' : 'Due'],
          ['Minimum', 'numeric'], ['Budgeted', 'numeric'], ['Status'], ['']],
          chosen.map(paymentRow).join(''), 'There are no items in this view.')}
      </section>
      <aside class="side-stack" aria-label="Paycheck outlook">
        ${cashChart()}
      </aside>
    </div>`;
}

function paymentRow(row) {
  const budgeted = row.planned == null && row.minimum == null && !row.paid ? null : row.paid + row.assumed + row.remaining;
  const paymentStatuses = {'Past due · verify': 'Past due', Verified: 'Planned', 'Autopay assumed': 'Autopay',
    Review: row.duplicate ? 'Multiple entries' : row.plan_gap ? 'Below minimum' : 'Planned',
    'Needs verification': 'Planned', Unconfirmed: 'Planned'};
  const status = paymentStatuses[row.status] ?? row.status;
  return `<tr>
    <td>${accountCell(row.name, row.expense ? row.category + ' · Budget' : row.autopay === 'yes' ? row.category + ' · Autopay' : row.category, row.id, 'payment')}
      ${quickItemActions(row)}</td>
    <td class="date-cell">${row.expense ? dateLabel(row.planned_on) : dateLabel(row.due_on)}
      ${!row.expense && row.planned_on !== row.due_on ? `<div class="meta">Plan ${dateLabel(row.planned_on)}</div>` : ''}</td>
    <td class="numeric money">${money(row.plan_removed ? null : row.minimum)}</td><td class="numeric money">${money(budgeted)}</td>
    <td class="status-cell">${statusBadge(status)}</td>
    <td>${button(row.settled ? 'View' : 'Details', 'payment', {id: row.id, style: 'small', title: `${row.settled ? 'View' : 'Open'} ${row.name} payment details`})}</td>
  </tr>`;
}

function quickItemActions(row) {
  const actions = [];
  const latestPayment = row.payments.at(-1);
  if (row.can_quick_pay) {
    actions.push(quickItemButton(row, 'paid', `Mark ${money(row.remaining)} paid`, 'check', {amount: row.remaining}));
  }
  if (latestPayment?.quick) {
    actions.push(quickItemButton(row, 'undo-paid', 'Undo payment', 'left', {paymentId: latestPayment.id}));
  }
  return actions.length ? `<div class="item-quick-actions">${actions.join('')}</div>` : '';
}

function quickItemButton(row, operation, text, symbol, {amount = '', paymentId = ''} = {}) {
  const label = `${text} for ${row.name}`;
  return `<button type="button" class="button link small" data-command="quick-item" data-operation="${operation}"
    data-id="${h(row.id)}" data-amount="${amount}" data-payment-id="${h(paymentId)}"
    title="${h(operation === 'paid' ? label + ' today' : label)}" aria-label="${h(label)}"${quickPending.has(row.id) ? ' disabled' : ''}>
    ${icon(symbol)}${h(text)}</button>`;
}

function cashChart() {
  const periods = view.dashboard.periods;
  const limit = Math.max(1, ...periods.map(period => period.outflow));
  return `<section class="panel">
    ${panelHead('Paycheck outlook', 'Spending-account outflow by payday')}
    <div class="cash-chart">${periods.map(period => `<button type="button" class="cash-row" data-command="period" data-id="${period.index}"
      aria-label="${dateLabel(period.start, true)}, ${money(period.outflow)} budgeted" aria-pressed="${period.index === selectedPeriod().index}">
      <span>${dateLabel(period.start)}</span>
      <progress max="${limit}" value="${period.outflow}" aria-hidden="true"></progress>
      <strong class="money">${money(period.outflow, true)}</strong>
    </button>`).join('')}</div>
    <p class="chart-foot">Includes recurring expenses and statement minimums where they exceed the planned amount.</p>
  </section>`;
}

function completeReviewButton(row) {
  if (row.status === 'Done') return '';
  return button('Mark done', 'quick-review', {id: row.id, symbol: 'check', style: 'link small review-done',
    title: `Mark done: ${row.name}`, disabled: quickPending.has(row.id)});
}

function billsPage() {
  const sorted = [...view.state.bills].sort((a, b) => a.name.localeCompare(b.name));
  const rows = sorted.filter(row => !row.expense);
  const expenses = sorted.filter(row => row.expense);
  return heading('Bill directory', 'Manage bill due dates and recurring spending budgets.',
    button('Add recurring bill', 'bill', {symbol: 'plus', style: 'primary'})) +
    `<section class="panel">${panelHead('Recurring expenses', 'Set aside money for spending that repeats.',
      button('Add recurring expense', 'expense', {symbol: 'plus', style: 'small'}))}
      ${gridTable([['Expense'], ['Repeats'], ['Budget', 'numeric'], ['Funding'], ['']],
        expenses.map(row => `<tr>
          <td>${accountCell(row.name, row.category, row.id, 'expense')}</td>
          <td>${row.quarterly_from || row.every_two_weeks_from ?
            `${row.quarterly_from ? 'Quarterly' : 'Every two weeks'}<div class="meta">From
              ${dateLabel(row.quarterly_from || row.every_two_weeks_from, true)}</div>` :
            `Monthly on the ${ordinal(row.planned_day)}`}</td>
          <td class="numeric money">${money(row.typical)}</td><td>${badge(row.active ? scopeNames[row.scope] : 'Archived')}</td>
          <td>${button('Edit', 'expense', {id: row.id, style: 'small', title: `Edit ${row.name}`})}</td>
        </tr>`).join(''), 'Add expenses such as groceries, gas, or household supplies.')}
    </section>
    <section class="panel section">${panelHead('Recurring bills', `${rows.filter(row => row.active).length} active`)}
      ${gridTable([['Bill'], ['Due day'], ['Planned day'], ['Typical', 'numeric'], ['Latest minimum', 'numeric'], ['Funding'], ['']],
        rows.map(row => `<tr>
          <td>${accountCell(row.name, row.category, row.id, 'bill')}</td>
          <td>${ordinal(row.due_day)}${!row.due_day ? '<div class="meta">Unconfirmed</div>' : ''}</td>
          <td>${ordinal(row.planned_day)}</td><td class="numeric money">${money(row.typical)}</td>
          <td class="numeric money">${money(row.minimum)}</td>
          <td>${badge(row.active ? scopeNames[row.scope] : 'Archived')}</td>
          <td>${button('Edit', 'bill', {id: row.id, style: 'small', title: `Edit ${row.name}`})}</td>
        </tr>`).join(''), 'Add a recurring bill or import your workbook.')}
    </section>`;
}

function promoState(promo) {
  if (promo.status === 'closed') return ['Closed', ''];
  if (promo.expires && promo.expires < view.today) return ['Date passed', 'red'];
  if (promo.expires === view.today) return ['Expires today', 'red'];
  if (promo.status === 'unverified') return ['Verify terms', 'amber'];
  if (!promo.expires) return ['Expiry needed', 'amber'];
  if (promo.expires <= dateShift(view.today, 90)) return ['Due within 90 days', 'amber'];
  return ['Confirmed', 'green'];
}

function promoPanel(alerts) {
  const offers = view.state.debts.flatMap(debt =>
    debt.promos.map(promo => ({...promo, debt: debt.name, debt_id: debt.id})));
  const dismissed = offers.filter(promo => promo.alert_dismissed && promo.status !== 'closed');
  const visible = {alerts, dismissed, all: offers}[promoFilter];
  const alertIds = new Set(alerts.map(promo => promo.id));
  const emptyMessage = {alerts: 'No promotional offers need review.',
    dismissed: 'No promo alerts dismissed.', all: 'Add a promotional offer from its debt account.'};
  return `<section class="panel section promo-panel">
    ${panelHead('Promo dates to review', 'Review unverified offers, past dates, and offers ending within 90 days.')}
    <div class="controls">${[['alerts', `Alerts ${alerts.length}`], ['dismissed', `Dismissed ${dismissed.length}`], ['all', 'All offers']]
      .map(([key, label]) => filterButton(label, 'promo-filter', key, promoFilter)).join('')}</div>
    ${gridTable([['Debt'], ['Offer'], ['Promo APR'], ['Expires'], ['Remaining', 'numeric'], ['Status']],
      visible.map(row => promoRow(row, alertIds.has(row.id))).join(''), emptyMessage[promoFilter])}
  </section>`;
}

function promoRow(offer, activeAlert) {
  const id = offer.debt_id + ',' + offer.id;
  const restoring = offer.alert_dismissed && offer.status !== 'closed';
  const label = restoring ? 'Restore alert' : 'Dismiss alert';
  const alertButton = restoring || activeAlert ? button(label, restoring ? 'promo-alert-restore' : 'promo-alert-dismiss', {
    id, style: 'link small', title: `${label} for ${offer.label}`, disabled: quickPending.has(offer.id),
  }) : '';
  return `<tr>
    <td><button type="button" class="click-name account-name" data-command="debt" data-id="${h(offer.debt_id)}">${h(offer.debt)}</button></td>
    <td><button type="button" class="click-name account-name" data-command="promo" data-id="${h(id)}">${h(offer.label)}</button>
      <div class="actions promo-actions">${button('Edit offer', 'promo', {
        id, style: 'small', title: `Edit ${offer.label} for ${offer.debt}`,
      })}${alertButton}</div></td>
    <td>${apr(offer.apr)}</td><td class="date-cell">${dateLabel(offer.expires, true)}</td>
    <td class="numeric money">${money(offer.remaining)}</td>
    <td>${badge(...promoState(offer))}${restoring ? '<div class="meta">Alert dismissed</div>' : ''}</td>
  </tr>`;
}

function debtPage() {
  const debt = view.dashboard.debt;
  const rows = view.state.debts.filter(row => debtFilter === 'all' ||
    (row.active && (debtFilter !== 'cards' || row.kind === 'revolving')));
  rows.sort((a, b) => (latest(b).amount ?? -Infinity) - (latest(a).amount ?? -Infinity) || a.name.localeCompare(b.name));
  return heading('Debt tracker', 'Track statement balances, minimums, and promotional offers.',
    button('Add debt', 'debt', {symbol: 'plus', style: 'primary'})) +
    `<div class="panel mini-metrics">
      <div><span>Tracked revolving card debt</span><strong class="money">${debt.known ? money(debt.revolving) : '—'}</strong></div>
      <div><span>Cards with known balances</span><strong>${debt.known} of ${debt.known + debt.unknown}</strong></div>
      <div><span>Balance reduction across comparable cards</span><strong>${debt.comparable ? money(debt.change) : '—'}</strong></div>
    </div>
    <section class="panel section">${panelHead('Accounts', 'APR estimates stay flagged until you confirm them against a statement.')}
      <div class="controls">
        ${[['active', 'Active'], ['cards', 'Credit cards'], ['all', 'All accounts']]
          .map(([key, label]) => filterButton(label, 'debt-filter', key, debtFilter)).join('')}
      </div>
      ${gridTable([['Debt'], ['Balance', 'numeric'], ['As of'], ['Minimum', 'numeric'], ['Standard APR', 'numeric'], ['Promos'], ['']],
        rows.map(row => `<tr>
          <td>${accountCell(row.name, row.active ? kindNames[row.kind] : 'Archived', row.id, 'debt')}</td>
          <td class="numeric money">${balanceLabel(latest(row).amount)}</td><td class="date-cell">${dateLabel(latest(row).date, true)}</td>
          <td class="numeric money">${money(row.bill_id ? getBill(row.bill_id)?.minimum : row.minimum)}${!row.bill_id && row.regular != null ? `<div class="meta">${money(row.regular)} regular</div>` : ''}</td>
          <td class="numeric">${apr(row.apr)}${row.apr != null && !row.apr_verified ? '<div class="meta">Verify</div>' : ''}</td>
          <td>${row.promos.filter(promo => promo.status !== 'closed').length || '—'}</td>
          <td>${button('Edit', 'debt', {id: row.id, style: 'small', title: `Edit ${row.name}`})}</td>
        </tr>`).join(''), 'No debts match this view.')}
    </section>${promoPanel(debt.promos)}`;
}

function incomeRangeLabel(range) {
  if (!range) return '—';
  return range[0] === range[1] ? money(range[0]) : `${money(range[0])} – ${money(range[1])}`;
}

function futureIncomePage() {
  const forecast = view.future_income;
  const income = view.state.future_income;
  const estimates = Object.fromEntries(forecast.sources.map(source => [source.id, source]));
  const equivalent = forecast.equivalent_paychecks;
  const equivalents = equivalent && (equivalent[0] === equivalent[1] ? equivalent[0] : equivalent.join('–'));
  const needs = {available: 'Add cash available', share: 'Choose a share for debt', review: 'Review the cash estimate'};
  return heading('Future income', 'See how irregular income could accelerate your revolving debt payoff.',
    button('Apply to payoff plan', 'payoff-income', {symbol: 'target'}) +
    button('Add income source', 'income-source', {symbol: 'plus', style: 'primary'})) +
    `<div class="layout-two">
      <section class="panel income-summary">
        ${panelHead('Possible additional income', 'Annual estimates for contracts, bonuses, and other irregular payments.')}
        <div class="panel-body income-summary-grid">
          <div><span>Gross estimate</span><strong>${forecast.gross ? incomeRangeLabel(forecast.gross) : forecast.sources.length ? 'Salary needed' : 'No active sources'}</strong>
            ${forecast.gross_missing ? `<small>${forecast.gross_missing} ${forecast.gross_missing === 1 ? 'source needs' : 'sources need'} a gross estimate</small>` : ''}</div>
          <div><span>Planned for extra debt payments</span><strong>${forecast.added ? incomeRangeLabel(forecast.added) : forecast.sources.length ? 'Allocation needed' : 'No active sources'}</strong>
            ${forecast.contribution_missing ? `<small>${forecast.contribution_missing} ${forecast.contribution_missing === 1 ? 'source needs' : 'sources need'} debt contribution inputs</small>` : ''}
          </div>
        </div>
      </section>
      <section class="panel">
        ${panelHead('Salary and paycheck budget')}
        <div class="panel-body stack">
          <div class="history-row"><span>Annual gross salary</span><strong class="money">${income.salary == null ? 'Not set' : money(income.salary)}</strong></div>
          <p class="subtext">Use annual base salary before taxes to calculate a salary-based bonus.</p>
          <div class="history-row"><span>Planned extra per paycheck</span><strong class="money">${forecast.extra_per_paycheck == null ? 'Not set' : money(forecast.extra_per_paycheck)}</strong></div>
          <div class="actions">${button(income.salary == null ? 'Set gross salary' : 'Edit gross salary', 'salary', {style: 'small'})}
            ${button('Edit paycheck budget', 'paycheck-extra', {style: 'small'})}</div>
        </div>
      </section>
    </div>
    ${incomeGoalPanel(forecast)}
    ${expectedPaymentsPanel(forecast, estimates)}
    <section class="panel section" id="income-sources">
      ${panelHead('Income sources', 'Enter the cash you expect to have after taxes and work expenses, then choose the share to put toward debt.')}
      ${gridTable([['Source'], ['Frequency'], ['Annual gross', 'numeric'], ['Annual extra to debt', 'numeric'], ['Actions']],
        income.sources.map(source => {
          const estimate = estimates[source.id];
          const frequency = source.kind === 'bonus' ? `${(source.bonus_rate / 100).toLocaleString('en-US')}% of salary · Annual` :
            `${source.count_low === source.count_high ? source.count_low : `${source.count_low}–${source.count_high}`} payments per year`;
          return `<tr><td>${accountCell(source.name, source.active ? (source.kind === 'bonus' ? 'Salary bonus' : 'Variable income') : 'Archived', source.id, 'income-source')}</td>
            <td>${frequency}</td><td class="numeric">${estimate ? (estimate.gross ? incomeRangeLabel(estimate.gross) : 'Set annual salary') : 'Excluded'}</td>
            <td class="numeric">${estimate ? (estimate.needs ? needs[estimate.needs] : incomeRangeLabel(estimate.debt_contribution)) : 'Excluded'}</td>
            <td><div class="actions">${button('Edit', 'income-source', {id: source.id, style: 'small', title: `Edit ${source.name}`})}
              ${button('Dates', 'income-dates', {id: source.id, style: 'small', title: `Plan dates for ${source.name}`})}</div></td></tr>`;
        }).join(''), 'Add irregular income to compare possible extra debt payments.')}
    </section>
    <section class="panel section">
      ${panelHead('12-month debt comparison', 'Every scenario includes regular card payments. Future income estimates use the annual payment counts.')}
      <div class="panel-body stack">
        <div class="forecast-totals"><span><strong>${balanceLabel(forecast.starting_balance)}</strong> starting balance</span>
          <span><strong>${forecast.paychecks}</strong> scheduled paychecks</span>
          ${forecast.missing_balances ? `<span>${forecast.missing_balances} ${forecast.missing_balances === 1 ? 'card needs' : 'cards need'} a current balance</span>` : ''}
        </div>
        ${forecast.contribution_missing ? '<p class="subtext">The income scenarios include only sources with a complete debt allocation.</p>' : ''}
        ${forecast.logged_since_snapshot ? `<p class="subtext">The starting balance includes ${money(forecast.logged_since_snapshot)} in payments logged since the latest card balances.</p>` : ''}
        ${scenarioTable(forecast)}
        ${equivalents != null ? `<p class="income-equivalent">${icon('chart')} Future income could add the equivalent of
          <strong>${equivalents} ${equivalents === 1 ? 'regular extra payment' : 'regular extra payments'}</strong>.</p>` : ''}
        ${forecast.baseline == null && forecast.added ? '<p class="subtext">Set a paycheck budget to include additional payments each payday.</p>' : ''}
        <p class="subtext">Balances are estimates before interest, fees, and new charges. Regular payments use the unpaid amounts on linked card bills, up to each card’s balance. Undated and duplicate plans are excluded.</p>
      </div>
    </section>`;
}

function incomeGoalPanel(forecast) {
  const goal = forecast.goal;
  const action = button(goal ? 'Edit target' : 'Set a target', 'income-goal', {style: 'small'});
  let body;
  if (!goal) {
    body = 'Choose a revolving balance and a deadline to see the extra payment needed each payday. Enter $0 for full payoff.';
  } else if (goal.expired) {
    body = `Your ${money(goal.balance)} target date was ${dateLabel(goal.date, true)}. Review your current balances and choose a new date.`;
  } else {
    const allocated = goal.scheduled_count - goal.incomplete;
    const scheduledAmount = allocated ? money(goal.dated_debt) :
      goal.scheduled_count ? 'Allocation needed' : 'None scheduled';
    const outcome = goal.gap == null ? '' : goal.gap > 0 ?
      `<p>Your plan is <strong>${money(goal.gap)} short</strong> of the target.</p>` :
      '<p>Your plan covers the target before interest and new charges.</p>';
    body = `<div class="target-figures">
      <div><span>Target balance by ${dateLabel(goal.date, true)}</span><strong>${money(goal.balance)}</strong></div>
      <div><span>Debt payments from scheduled income</span><strong>${scheduledAmount}</strong></div>
      <div><span>Extra needed per paycheck</span><strong>${goal.required_per_paycheck != null ? money(goal.required_per_paycheck) :
        goal.paychecks ? 'Balance needed' : 'No paydays left'}</strong></div>
    </div>
    <p>Regular card payments through the deadline total <strong>${forecast.starting_balance == null ? 'Balance needed' : money(goal.regular_payments)}</strong>.</p>
    <p class="subtext">${goal.scheduled_count ?
      `Using the lower debt estimate from ${allocated} of ${goal.scheduled_count} ${goal.scheduled_count === 1 ? 'payment due' : 'payments due'} by the deadline.` :
      forecast.deposits.length ? 'All scheduled payments arrive after the target date.' :
      forecast.sources.length ? 'Add a payment date in the schedule below to count income toward this deadline.' :
      'Add an active income source and its expected payment date to count it toward this deadline.'}
      ${goal.incomplete ? 'Set the missing debt allocation in the payment schedule.' : ''}</p>
    ${outcome}
    ${forecast.tracked_principal == null || forecast.missing_balances ? '<p><a href="#debt">Update card balances</a> to include all your revolving debt in this target.</p>' : ''}
    ${goal.paychecks && forecast.extra_per_paycheck == null && goal.gap == null ? `<div>${button('Set paycheck budget', 'paycheck-extra', {style: 'small'})} <span class="subtext">See whether your planned extra covers the target.</span></div>` : ''}
    <p class="subtext">${forecast.starting_balance != null ? `Starting balance ${money(forecast.starting_balance)} · ` : ''}${goal.paychecks} ${goal.paychecks === 1 ? 'payday' : 'paydays'} through the deadline. Assumes scheduled card payments are made on time. Interest, fees, and new charges can increase the extra needed.</p>`;
  }
  return `<section class="panel section">${panelHead('Balance target', '', action)}<div class="panel-body stack">${body}</div></section>`;
}

function expectedPaymentsPanel(forecast, estimates) {
  const scheduled = new Set(forecast.deposits.map(row => row.source_id));
  const rows = [...forecast.deposits, ...forecast.sources.filter(source => !scheduled.has(source.id))
    .map(source => ({source_id: source.id}))];
  return `<section class="panel section">${panelHead('Payment schedule', 'Estimates are per payment. Add an expected arrival date when you know it. Only dated payments can count toward your balance target.')}
    ${gridTable([['Source'], ['Expected arrival'], ['Gross per payment', 'numeric'], ['For debt', 'numeric']],
      rows.map(row => {
        const source = estimates[row.source_id];
        const label = row.date ? dateLabel(row.date, true) : 'Add date';
        const dateAction = button(label, 'income-dates', {id: source.id, style: 'small',
          title: row.date ? `Edit payment dates for ${source.name}` : `Add a payment date for ${source.name}`});
        const allocation = source.per_payment ? incomeRangeLabel(source.per_payment) :
          button('Set allocation', 'income-source', {id: source.id, style: 'small', title: `Set debt allocation for ${source.name}`});
        const afterTarget = row.date && forecast.goal && !forecast.goal.expired && row.date > forecast.goal.date;
        return `<tr><td>${h(source.name)}</td><td>${dateAction}<div class="meta">${row.payday ?
          `Pay period starting ${dateLabel(row.payday, true)}` : 'No upcoming date'}</div></td>
          <td class="numeric">${source.gross_per_payment ? incomeRangeLabel(source.gross_per_payment) :
            button('Set salary', 'salary', {style: 'small'})}</td>
          <td class="numeric">${allocation}${afterTarget ? '<div class="meta">After target date</div>' : ''}</td></tr>`;
      }).join(''), 'Add an active income source to start scheduling payments.')}
    </section>`;
}

function scenarioTable(forecast) {
  const rows = [['Regular card payments', 0, 0, forecast.regular_remaining]];
  if (forecast.baseline != null && forecast.baseline > 0) {
    rows.push(['With paycheck extras', forecast.baseline, 0, forecast.baseline_remaining]);
  }
  if (forecast.added) {
    const remaining = forecast.scenario_remaining ?? forecast.income_only_remaining;
    ['With lower income estimate', 'With higher income estimate'].forEach((label, index) => {
      rows.push([label, forecast.baseline ?? 0, forecast.added[index], remaining?.[index]]);
    });
  }
  return gridTable([['Scenario'], ['Regular payments', 'numeric'], ['Paycheck extras', 'numeric'],
    ['Future income for debt', 'numeric'], ['Balance before interest', 'numeric']],
    rows.map(([name, paycheck, income, remaining]) => `<tr>
      <td><strong>${name}</strong></td><td class="numeric money">${forecast.starting_balance == null ? 'Balance needed' : money(forecast.regular_payments)}</td>
      <td class="numeric money">${money(paycheck)}</td><td class="numeric money">${money(income)}</td>
      <td class="numeric money">${remaining == null ? 'Balance needed' : money(remaining)}</td>
    </tr>`).join(''), '');
}

function insightsPage() {
  const forecast = view.insights;
  const actions = view.state.actions;
  const unscheduled = view.state.bills.filter(bill => bill.active && bill.scope === 'paycheck' &&
    !bill.expense && !bill.due_day && !bill.planned_day && !['Savings', 'Flex spending'].includes(bill.category));
  const expenseTotal = forecast.expense_outflow.reduce((sum, value) => sum + value, 0);
  return heading('Insights', 'Review uneven pay periods and prepare your next debt payoff plan.',
    button('Export strategy data', 'export', {symbol: 'download', style: 'primary'})) +
    `<section class="panel forecast-panel">
      ${panelHead('Recurring expense forecast', 'Spending set aside in the next 16 paychecks.')}
      <div class="panel-body stack">
        ${expenseTotal ? `<div class="forecast-totals">
          <span><strong>${money(expenseTotal)}</strong> planned outflow</span>
          <span><strong>${money(Math.round(expenseTotal / forecast.dates.length))}</strong> per paycheck on average</span>
        </div>
        <details><summary>See recurring expenses by payday</summary>
          ${gridTable([['Payday'], ['Recurring expenses', 'numeric'], ['Total forecast', 'numeric']],
            forecast.dates.map((date, index) => `<tr><td>${dateLabel(date, true)}</td>
              <td class="numeric money">${money(forecast.expense_outflow[index])}</td>
              <td class="numeric money">${money(forecast.baseline[index])}</td></tr>`).join(''), '')}
        </details>` : '<p class="subtext">Add recurring expenses in the bill directory to include them here.</p>'}
        <div class="actions"><a class="button small" href="#bills">Open bill directory</a></div>
      </div>
    </section>` +
    `<div class="layout-two section">
      <section class="panel">
        ${panelHead('Due-date changes to consider', 'Compares recurring outflow across the next 16 paychecks. Each option is tested on its own.')}
        <div class="panel-body">
          <div class="insight-list">${forecast.suggestions.length ? forecast.suggestions.map((item, index) => `<div class="insight">
            <div><h3>${h(item.name)}</h3><p>Due on the ${ordinal(item.from)} now · Test the ${ordinal(item.to)}</p></div>
            ${button(selectedSuggestion === index ? 'Hide forecast' : 'Compare', 'suggestion', {id: index, style: 'small'})}
            <p class="subtext">Paycheck variability would fall by ${money(item.improvement)}.
              Peak estimated outflow would move from ${money(forecast.peak)} to ${money(item.peak)}.</p>
            ${selectedSuggestion === index ? comparison(forecast, item) : ''}
          </div>`).join('') : '<p class="subtext">No eligible due-date change reduced variability in this forecast. You can mark a bill as eligible in the bill directory.</p>'}</div>
          <details class="section"><summary>How Insights calculates this</summary>
            <p class="panel-note">FinCom groups estimated bills, recurring expenses, and one-time commitments by payday.
              It tries one eligible bill’s due day at a time and measures how much spending varies between paychecks.
              Options must keep the same number of payments and avoid increasing the highest paycheck outflow.
              FinCom runs these calculations locally and connects to no AI service.</p>
          </details>
          <p class="panel-note section">
            Confirm available dates and the effective statement with your biller before updating a due day.</p>
          <p class="sources section"><a href="https://www.consumerfinance.gov/archive/blog/adjusting-your-bill-due-dates-can-help-you-stay-top-your-bills-and-manage-your-cash-flow/" target="_blank" rel="noopener noreferrer">CFPB due-date worksheet</a></p>
        </div>
      </section>
      <div class="side-stack">
        <section class="panel">
          ${panelHead('Debt payoff planning')}
          <div class="panel-body stack">
            <p class="subtext">Compare avalanche, snowball, and promo-deadline payoff locally on the Payoff plan page.
              The strategy export includes balances, APRs, promo deadlines, minimums, and nine pay periods for use elsewhere. Account aliases are used by default.</p>
            <p class="subtext">Set an extra-payment budget and cash floor in Settings so a strategy can account for both.</p>
            <div class="actions"><a class="button small primary" href="#payoff">Open payoff plan</a>
              <a class="button small" href="#settings">Planning settings</a>
              <a class="button small" href="https://www.consumerfinance.gov/archive/blog/how-reduce-your-debt/" target="_blank" rel="noopener noreferrer">CFPB payoff methods</a></div>
          </div>
        </section>
        ${unscheduled.length ? `<section class="panel">
          ${panelHead('Bills without a due or planned day', 'Add a day to include these items in paycheck forecasts.')}
          <div class="panel-body stack">${unscheduled.map(row => button(row.name, 'bill', {id: row.id, style: 'link small'})).join('')}</div>
        </section>` : ''}
      </div>
    </div>
    <section class="panel section">
      ${panelHead('Statement and paycheck follow-ups', `${actions.filter(row => row.status !== 'Done').length} open`)}
      ${gridTable([['Follow-up'], ['Target'], ['Status'], ['']],
        actions.map(row => `<tr><td><button type="button" class="click-name account-name" data-command="review" data-id="${h(row.id)}">${h(row.name)}</button>
          <div class="meta">${h(row.area)}</div></td><td>${dateLabel(row.due_on, true)}</td><td>${statusBadge(row.status)}</td>
          <td><div class="actions">${completeReviewButton(row)}
            ${button('Open', 'review', {id: row.id, style: 'small', title: `Open ${row.name}`})}</div></td></tr>`).join(''),
        'No follow-ups are recorded.')}
    </section>`;
}

function comparison(forecast, change) {
  return `<div class="comparison">
    <div class="comparison-row chart-label"><span>Payday</span><span>Current</span><span>Proposed</span><span>Change</span></div>
    ${forecast.dates.map((date, index) => {
      const current = forecast.baseline[index];
      const proposed = change.projected[index];
      return `<div class="comparison-row"><span>${dateLabel(date)}</span><span>${money(current, true)}</span>
        <span>${money(proposed, true)}</span><span>${money(proposed - current, true)}</span></div>`;
    }).join('')}
  </div>`;
}

function field(label, id, value = '', {type = 'text', required = false, min, max, step, placeholder} = {}) {
  return `<label class="field"><span>${h(label)}</span><input name="${id}" type="${type}" value="${h(value)}"
    ${required ? 'required' : ''} ${min == null ? '' : `min="${min}"`} ${max == null ? '' : `max="${max}"`}
    ${step == null ? '' : `step="${step}"`} ${placeholder ? `placeholder="${h(placeholder)}"` : ''}></label>`;
}

function moneyField(label, id, value, options = {}) {
  return field(label, id, numberValue(value), {type: 'number', min: 0, max: 1e9, step: '.01', ...options});
}

function selectField(label, id, choices, current) {
  return `<label class="field"><span>${h(label)}</span><select name="${id}">${choices.map(([value, name]) =>
    `<option value="${h(value)}"${value === current ? ' selected' : ''}>${h(name)}</option>`
  ).join('')}</select></label>`;
}

function dateField(label, id, value, options = {}) {
  return field(label, id, value, {type: 'date', ...options});
}

function memo(value) {
  return `<label class="field"><span>Notes</span><textarea name="notes" maxlength="4000" rows="3">${h(value)}</textarea></label>`;
}

const balanceLabel = amount => amount == null ? 'Unknown' : money(amount);

function accountBalanceFields(label, amount, asOf, spending = false) {
  const dateName = spending ? 'cash_as_of' : 'balance_date';
  return `<div class="account-balance-fields">
    <div class="form-grid">${moneyField(label, spending ? 'cash' : 'balance', amount, {min: -1e9, placeholder: 'Unknown'})}
      ${dateField('Balance as of', dateName, asOf, {max: view.today})}</div>
    <div class="actions">${button('Set to $0', 'balance-zero', {style: 'small'})}
      ${button('Mark unknown', 'balance-unknown', {style: 'small'})}</div>
    <p class="subtext">Balance changes use today’s date unless you choose another date.</p>
    </div>`;
}

function dateBalanceChange(group) {
  const date = group.querySelector('input[type=date]');
  if (!date.dataset.chosen || !date.value) date.value = view.today;
}

function checkbox(label, id, checked) {
  return `<label class="check"><input name="${id}" type="checkbox"${checked ? ' checked' : ''}> ${h(label)}</label>`;
}

function form(action, inner, label, id = '', extra = {}, submitStyle = 'primary') {
  return `<form class="form" data-form="${action}" data-id="${h(id)}" ${Object.entries(extra).map(([key, value]) =>
    `data-${key}="${h(value)}"`).join(' ')}>${inner}<p class="error" role="alert"></p>
    <div class="dialog-actions"><button type="submit" class="button ${submitStyle}">${h(label)}</button></div></form>`;
}

function removePlanButton(id, name) {
  return button('Remove plan', 'remove-plan', {id, style: 'link small delete-link', title: `Remove plan for ${name}`});
}

function billReviewPanel() {
  const removed = view.state.items.filter(item => item.removed_on);
  const checks = view.bill_reviews.filter(row => row.needs_review);
  const verified = view.bill_reviews.filter(row => row.verified_on && !row.needs_review);
  const setup = view.state.bills.filter(bill => bill.active && !bill.expense && bill.scope === 'paycheck' &&
    ((!bill.due_day && !bill.planned_day && !['Savings', 'Flex spending'].includes(bill.category)) ||
      (bill.typical == null && bill.minimum == null)));
  const content = setup.map(bill => {
    const issue = [!bill.due_day && !bill.planned_day && 'Add a due or planned day',
      bill.typical == null && bill.minimum == null && 'Add a payment amount'].filter(Boolean).join(' · ');
    return `<tr><td>${h(bill.name)}</td><td>Recurring bill</td><td>${issue}</td>
      <td><div class="actions">${button('Edit bill', 'bill', {id: bill.id, style: 'small'})}
        ${button('Delete recurring bill', 'delete-recurring', {id: bill.id, style: 'link small delete-link'})}</div></td></tr>`;
  });
  function reviewRow(row) {
    const issues = [row.duplicate && 'Multiple entries for this due date',
      row.plan_gap > 0 && 'Plan below statement minimum',
      row.planned == null && row.minimum == null && 'Amount missing',
      row.remaining_min > 0 && row.due_on && row.due_on < view.today && 'Unpaid minimum'];
    const reason = issues.filter(Boolean).join(' · ') || (row.verified_on ? 'Plan verified' : row.source_status);
    const detached = !row.bill_id && row.plan_removed === false;
    const verify = row.verified_on ? quickItemButton(row, 'unverify', 'Undo verification', 'left') :
      row.can_verify ? quickItemButton(row, 'verify', 'Verify plan', 'check') : '';
    return `<tr><td>${h(row.name)}</td><td>${dateLabel(row.due_on || row.planned_on, true)}</td>
      <td>${h(reason)}${detached ? '<div class="meta">Saved from a deleted recurring bill</div>' : ''}<div class="meta">Budgeted ${money(row.planned == null && row.minimum == null ? null : row.paid + row.assumed + row.remaining)} · Logged ${money(row.paid)}</div></td>
      <td><div class="actions">${button('Details', 'payment', {id: row.id, style: 'small', title: `Open ${row.name} payment details`})}${verify}
        ${removePlanButton(row.id, row.name)}</div></td></tr>`;
  }
  const headers = [['Bill'], ['Applies to'], ['Check'], ['']];
  return `<section class="panel">${panelHead('Bill verification', 'Fix recurring bill details here and check individual payment plans against your statements. Verifying a plan leaves its payment history intact.')}
    ${checks.length || setup.length ? `<details class="panel-body"${checks.length + setup.length <= 5 ? ' open' : ''}>
      <summary>Outstanding checks (${checks.length + setup.length})</summary>
      ${gridTable(headers, content.join('') + checks.map(reviewRow).join(''), '')}</details>` :
      '<p class="panel-body subtext">No bill checks are outstanding.</p>'}
    ${view.bill_reviews_aged?.count ? `<p class="panel-body subtext">${view.bill_reviews_aged.count} older
      ${view.bill_reviews_aged.count === 1 ? 'minimum is' : 'minimums are'} hidden: more than ${view.bill_reviews_aged.window_days}
      days past due with nothing logged, so FinCom treats ${view.bill_reviews_aged.count === 1 ? 'it' : 'them'} as handled outside the app.
      Autopay bills count as paid once their date passes.</p>` : ''}
    ${verified.length ? `<details class="panel-body"><summary>Verified unpaid plans (${verified.length})</summary>
      ${gridTable(headers, verified.map(reviewRow).join(''), '')}</details>` : ''}
    ${removed.length ? `<details class="panel-body"><summary>Removed plans (${removed.length})</summary>
      ${gridTable([['Item'], ['Planned date'], ['Removed'], ['']], removed.map(item => {
        const name = getBill(item.bill_id)?.name || item.name;
        return `<tr><td>${h(name)}</td><td>${dateLabel(item.planned_on, true)}</td><td>${dateLabel(item.removed_on, true)}</td>
          <td>${button('Restore plan', 'restore-plan', {id: item.id, style: 'small', title: `Restore plan for ${name}`})}</td></tr>`;
      }).join(''), '')}</details>` : ''}
    </section>`;
}

function settingsPage() {
  const {settings, import: imported} = view.state;
  const overrides = Object.entries(settings.overrides).sort(([a], [b]) => a.localeCompare(b));
  return heading('Settings', 'Control payday timing, planned income, and cash targets.') +
    billReviewPanel() +
    `<div class="layout-two section">
      <section class="panel">${panelHead('Payday and planning settings')}
        <div class="panel-body">${form('settings', `<div class="form-grid">
          ${dateField('Recurring payday anchor', 'anchor', settings.anchor, {required: true})}
          ${field('Days between paydays', 'cadence', settings.cadence, {type: 'number', min: 1, max: 60, required: true})}
          ${field('Spending account name', 'account', settings.account, {required: true})}
          ${moneyField('Deposit to spending account', 'income', settings.income)}
          ${moneyField('Deposit to other accounts', 'other_income', settings.other_income)}
          ${moneyField('Withheld before net pay', 'withheld', settings.withheld)}
          ${accountBalanceFields('Spending account balance', settings.cash, settings.cash_as_of, true)}
          ${moneyField('Desired cash floor', 'floor', settings.floor)}
          ${moneyField('Extra debt budget per paycheck', 'extra', settings.extra)}
        </div><p class="subtext">The anchor is any regular payday. The spending-account deposit funds the dashboard.
          The cash floor and extra debt budget are included in strategy exports.</p>`, 'Save settings')}</div>
      </section>
      <div class="side-stack">
        <section class="panel">${panelHead('Other cash accounts', 'Track dated balances for savings and other accounts.',
          button('Add account', 'cash-account', {symbol: 'plus', style: 'small'}))}
          <div class="panel-body stack">
            ${view.state.cash_accounts.length ? view.state.cash_accounts.map(account => {
              const snapshot = latest(account);
              return `<div class="history-row"><div><strong>${h(account.name)}</strong>
                <div class="meta">${account.active ? dateLabel(snapshot.date, true) : 'Archived'} · ${balanceLabel(snapshot.amount)}</div></div>
                ${button('Edit', 'cash-account', {id: account.id, style: 'small', title: 'Edit ' + account.name})}</div>`;
            }).join('') : '<p class="subtext">No other cash balances are recorded.</p>'}
          </div>
        </section>
        <section class="panel">${panelHead('Payday overrides', 'Adjust individual deposits for holidays or changes in pay.')}
          <div class="panel-body stack">
            ${overrides.length ? overrides.map(([nominal, override]) => `<div class="history-row">
              <span>${dateLabel(nominal, true)} → ${dateLabel(override.date, true)}
                ${override.income == null ? '' : `<span class="meta">${money(override.income)}</span>`}</span>
              ${button('Edit', 'payday-override', {id: nominal, style: 'small', title: `Edit ${dateLabel(nominal, true)} override`})}</div>`).join('') :
              '<p class="subtext">No single-payday changes have been saved.</p>'}
            <a href="#overview" class="button small">Open paycheck schedule</a>
          </div>
        </section>
        <section class="panel">${panelHead('Workbook import')}
          <div class="panel-body stack">${imported ?
            `<p class="subtext">Snapshot from ${dateLabel(imported.snapshot, true)}. Imported ${imported.bills} bills,
              ${imported.debts} tracked debts, ${imported.items} scheduled entries, and ${imported.reviews} follow-ups.</p>` :
            '<p class="subtext">Load the supplied workbook into a new FinCom database.</p>'}
            ${!view.state.revision ? button('Import workbook', 'import', {symbol: 'upload'}) : ''}
          </div>
        </section>
        <section class="panel">${panelHead('Backup and restore')}
          <div class="panel-body stack">
            <p class="subtext">Download a full backup to keep a copy of your balances, schedules, payments, and settings.</p>
            <div class="actions">
              <a class="button small" href="/api/backup" download>${icon('download')} Download backup</a>
              ${button('Restore from backup', 'restore-select', {symbol: 'upload', style: 'small'})}
              ${view.has_recovery ? '<a class="button small" href="/api/backup/recovery" download>Download pre-restore backup</a>' : ''}
            </div>
            <p class="subtext">FinCom also saves a restorable backup file before the first change each day and keeps the last 30, in a
              <code>backups</code> folder beside the database.</p>
          </div>
        </section>
      </div>
    </div>
    ${historyPanel()}`;
}

const timestamp = new Intl.DateTimeFormat('en-US', {month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit'});

function historyLabel(action) {
  if (action?.startsWith('revert:')) return 'Reverted: ' + (historyLabel(action.slice(7)) || 'an earlier change');
  return (messages[action] || '').replace(/\.$/, '').replace(/\. .*$/, '') || 'Workspace change';
}

function historyPanel() {
  const entries = view.history || [];
  const rows = entries.map(entry => {
    const label = historyLabel(entry.action);
    return `<tr><td class="date-cell">${h(timestamp.format(new Date(entry.saved_at)))}</td>
      <td>${h(label)}${entry.subject ? `<div class="meta">${h(entry.subject)}</div>` : ''}</td>
      <td>${button('Revert to before this', 'revert', {id: entry.revision, style: 'small',
        title: `Revert to before ${label}${entry.subject ? ': ' + entry.subject : ''}`})}</td></tr>`;
  }).join('');
  return `<section class="panel section">${panelHead('Version history',
    'FinCom keeps the last 50 versions of your workspace. Reverting saves a new version, so you can undo a revert too.')}
    ${entries.length ? `<details class="panel-body"${entries.length <= 5 ? ' open' : ''}><summary>Recent changes (${entries.length})</summary>
      ${gridTable([['When'], ['Change'], ['']], rows, '')}</details>` :
      '<p class="panel-body subtext">Changes you save will appear here.</p>'}
  </section>`;
}

function revertDialog(revision) {
  const entry = (view.history || []).find(row => row.revision === Number(revision));
  if (!entry) return;
  const label = historyLabel(entry.action) + (entry.subject ? ` (${entry.subject})` : '');
  openDialog('Revert workspace', form('revert', `<p>FinCom will put your workspace back the way it was before
    “${h(label)}” on ${h(timestamp.format(new Date(entry.saved_at)))}. Every change after it is undone too.</p>
    <p class="subtext">The current workspace stays in version history, so you can undo this.</p>`,
  'Revert workspace', revision));
}

function drawNav() {
  nav.innerHTML = views.map(([id, title, symbol]) => `<a class="nav-link" href="#${id}" aria-label="${title}"
    ${page === id ? 'aria-current="page"' : ''}>${icon(symbol)}<span>${title}</span></a>`).join('');
  document.querySelector('#breadcrumb').textContent = views.find(([id]) => id === page)[1];
  drawThemeToggle();
  if (view) {
    const today = document.querySelector('#today');
    today.dateTime = view.today;
    today.innerHTML = icon('calendar') + `${weekday.format(dateValue(view.today))}, ${dateLabel(view.today)}`;
  }
}

function drawThemeToggle() {
  const dark = document.documentElement.dataset.theme === 'dark';
  document.querySelector('#theme-toggle').innerHTML =
    `<button type="button" class="button small" data-command="theme" aria-pressed="${dark}">${icon('moon')} Dark mode</button>`;
}

function draw() {
  drawNav();
  const renderPage = {overview, bills: billsPage, debt: debtPage, 'future-income': futureIncomePage,
    insights: insightsPage, settings: settingsPage, payoff: payoffPage}[page];
  main.innerHTML = renderPage();
  if (page === 'payoff') drawPayoffChart();
}

async function readJson(response) {
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || 'FinCom could not complete the request.');
  return data;
}

async function load() {
  const running = ++requestNumber;
  const query = new URLSearchParams();
  if (selected !== null && page !== 'settings') query.set('period', selected);
  if (page === 'settings') {
    query.set('bill_reviews', '1');
    query.set('history', '1');
  }
  if (page === 'payoff') {
    query.set('payoff', '1');
    if (payoffExtra !== null) query.set('payoff_extra', payoffExtra);
    if (payoffInstallment) query.set('payoff_installment', '1');
    if (payoffIncome) query.set('payoff_income', payoffIncome);
    if (payoffIncome && payoffIncomeRepeat) query.set('payoff_income_repeat', '1');
  }
  if (page === 'insights') query.set('insights', '1');
  if (page === 'future-income') query.set('future_income', '1');
  try {
    const data = await readJson(await fetch('/api/view?' + query));
    if (running !== requestNumber) return;
    view = data;
    draw();
  } catch (error) {
    if (running !== requestNumber) return;
    main.innerHTML = `<section class="panel empty"><h2>FinCom could not load</h2><p>${h(error.message)}</p>
      <div class="actions">${button('Try again', 'reload', {style: 'primary'})}</div></section>`;
  }
}

function route() {
  if (dialog.open) dialog.close();
  const fragment = location.hash.slice(1);
  page = views.some(([id]) => fragment === id) ? fragment : 'overview';
  drawNav();
  main.innerHTML = '<div class="loading">Loading FinCom…</div>';
  window.scrollTo(0, 0);
  load();
}

function notify(message, undoRevision) {
  clearTimeout(toastTimer);
  const undo = undoRevision > 0;
  toast.innerHTML = `<span>${h(message)}</span>` +
    (undo ? button('Undo', 'undo', {id: undoRevision, style: 'link small toast-undo', title: 'Undo this change'}) : '');
  toast.hidden = false;
  toastTimer = setTimeout(() => { toast.hidden = true; }, undo ? 9000 : 3400);
}

function openDialog(title, contents) {
  if (!dialog.open) previousFocus = document.activeElement;
  dialog.innerHTML = `<header class="dialog-head"><h2 id="dialog-title">${h(title)}</h2>
    ${button('', 'close', {symbol: 'close', style: 'icon-only', title: 'Close dialog'})}</header>
    <div class="dialog-body">${contents}</div>`;
  if (!dialog.open) dialog.showModal();
  const firstField = dialog.querySelector('.dialog-body input:not([type=checkbox]), .dialog-body select, .dialog-body textarea');
  (firstField || dialog.querySelector('button')).focus();
}

function importDialog() {
  openDialog('Import bills workbook', form('import', `
    <p class="subtext">Select the Excel workbook containing your bill directory and paycheck plan.</p>
    <label class="field"><span>Excel workbook</span><input type="file" name="workbook" accept=".xlsx" required></label>`, 'Import workbook'));
}

function restoreDialog() {
  restoreCandidate = null;
  openDialog('Restore from backup', form('restore-preview', `
    <p class="subtext">Choose a FinCom JSON backup or a SQLite backup created with the FinCom backup command.</p>
    <label class="field"><span>Backup file</span><input type="file" name="backup" accept=".json,.sqlite3,.db" required></label>`,
  'Preview backup'));
}

function confirmRestore(file, preview) {
  restoreCandidate = {file, revision: preview.revision};
  const {counts} = preview;
  openDialog('Confirm restore', form('restore', `
    <p><strong>${h(file.name)}</strong></p>
    <p class="subtext">${counts.bills - counts.expenses} bills · ${counts.expenses} expense budgets · ${counts.debts} debts ·
      ${counts.items} scheduled entries · ${counts.cash_accounts} cash accounts
      ${counts.income_sources ? ` · ${counts.income_sources} future income sources` : ''}</p>
    ${callout('<p>Restoring replaces the current workspace. FinCom will save the current data as a pre-restore backup you can download in Settings.</p>', 'amber')}
    ${button('Choose a different file', 'restore-select', {style: 'link small'})}`, 'Replace workspace'));
}

function billDialog(id) {
  const row = getBill(id) || {scope: 'paycheck', autopay: 'unknown', active: true};
  const linked = view.state.debts.find(debt => debt.bill_id === id);
  const categoryOptions = [...new Set([...categories, row.category].filter(Boolean))].map(item => [item, item]);
  openDialog(id ? row.name : 'Add recurring bill', form('bill', `<div class="form-grid">
    ${field('Bill name', 'name', row.name, {required: true})}
    ${selectField('Category', 'category', categoryOptions, row.category || 'Other')}
    ${field('Contract due day', 'due_day', row.due_day, {type: 'number', min: 1, max: 31})}
    ${field('Preferred payment day', 'planned_day', row.planned_day, {type: 'number', min: 1, max: 31})}
    ${moneyField('Typical payment', 'typical', row.typical)}
    ${moneyField('Latest statement minimum', 'minimum', row.minimum)}
    ${selectField('Funding', 'scope', Object.entries(scopeNames), row.scope)}
    ${selectField('Autopay', 'autopay', [['unknown', 'Unknown'], ['yes', 'Yes'], ['no', 'No']], row.autopay)}
  </div>
  <p class="subtext">With autopay on, FinCom counts each payment as made once its date passes. To flag a draft that failed,
    open the payment’s Details and set its status to Needs verification, or log the actual amount.</p>
  ${checkbox('Consider this bill for due-date changes', 'movable', row.movable)}
  ${checkbox('Active recurring bill', 'active', row.active)}
  ${memo(row.notes)}
  ${linked ? button('Open linked debt', 'debt', {id: linked.id, style: 'link small'}) : ''}
  <p class="subtext">Recurring changes apply to estimates from the current pay period forward.</p>
  ${id ? button('Delete recurring bill', 'delete-recurring', {id, style: 'link small delete-link'}) : ''}`,
  id ? 'Save bill' : 'Add bill', id));
}

function expenseDialog(id) {
  const row = getBill(id) || {scope: 'paycheck', active: true};
  const expenseCategories = [...new Set(['Groceries', 'Transportation', 'Household', 'Dining', 'Personal care',
    'Subscriptions', 'Savings', 'Flex spending', 'Other', row.category].filter(Boolean))];
  openDialog(id ? row.name : 'Add recurring expense', form('expense', `<div class="form-grid">
    ${field('Expense name', 'name', row.name, {required: true})}
    ${selectField('Category', 'category', expenseCategories.map(item => [item, item]), row.category || 'Groceries')}
    ${moneyField('Budget per occurrence', 'typical', row.typical, {min: '.01', required: true})}
    ${selectField('Frequency', 'frequency', [['biweekly', 'Every two weeks'], ['monthly', 'Monthly'], ['quarterly', 'Quarterly']],
      row.quarterly_from ? 'quarterly' : row.planned_day ? 'monthly' : 'biweekly')}
    <div data-frequency="biweekly">${dateField('First planned date', 'every_two_weeks_from',
      row.every_two_weeks_from || selectedPeriod().start)}</div>
    <div data-frequency="monthly">${field('Day of month', 'planned_day', row.planned_day,
      {type: 'number', min: 1, max: 31})}</div>
    <div data-frequency="quarterly">${dateField('First planned date', 'quarterly_from',
      row.quarterly_from || selectedPeriod().start)}</div>
    ${selectField('Funding', 'scope', Object.entries(scopeNames), row.scope)}
  </div>
  ${checkbox('Active recurring expense', 'active', row.active)}
  ${memo(row.notes)}
  <p class="subtext">FinCom assigns each occurrence to the paycheck window that contains its planned date.</p>
  ${id ? button('Delete recurring expense', 'delete-recurring', {id, style: 'link small delete-link'}) : ''}`,
  id ? 'Save expense' : 'Add expense', id));
  showFrequency(dialog.querySelector('form'));
}

function showFrequency(formElement) {
  for (const group of formElement.querySelectorAll('[data-frequency]')) {
    const active = formElement.elements.frequency.value === group.dataset.frequency;
    group.hidden = !active;
    const input = group.querySelector('input');
    input.disabled = !active;
    input.required = active;
  }
}

function deleteRecurringDialog(id) {
  const row = getBill(id);
  if (!row) return;
  const kind = row.expense ? 'expense' : 'bill';
  const linked = view.state.debts.some(debt => debt.bill_id === id);
  openDialog(`Delete recurring ${kind}?`, form('delete-recurring', `
    <p><strong>${h(row.name)}</strong></p>
    <p class="subtext">This removes the recurrence and upcoming unpaid plans. Saved past entries and logged payments stay in your history.</p>
    ${linked ? '<p class="subtext">The linked account will stay in the Debt tracker with its current minimum.</p>' : ''}
    <div class="actions">${button('Cancel', kind, {id, style: 'small'})}</div>`,
  `Delete recurring ${kind}`, id, {}, 'danger'));
}

function debtDialog(id) {
  const row = getDebt(id) || {kind: 'revolving', scope: 'paycheck', cadence: 'Monthly', active: true, history: [], promos: []};
  const balance = latest(row);
  const linked = view.state.bills.filter(bill => !bill.expense &&
    !view.state.debts.some(debt => debt.id !== id && debt.bill_id === bill.id));
  const detail = id ? `<div class="dialog-section"><h3>Promotional offers</h3>
    ${row.promos.map(promo => `<div class="history-row"><div><strong>${h(promo.label)}</strong>
      <div class="meta">${apr(promo.apr)} · Expires ${dateLabel(promo.expires, true)} · ${money(promo.remaining)} remaining</div></div>
      ${button('Edit', 'promo', {id: id + ',' + promo.id, style: 'small', title: `Edit ${promo.label}`})}</div>`).join('')}
    ${button('Add promotional offer', 'promo', {id, style: 'link small', symbol: 'plus'})}
  </div><div class="dialog-section"><h3>Balance history</h3>
    ${row.history.length ? [...row.history].sort((a, b) => b.date.localeCompare(a.date)).map(point =>
      `<div class="history-row"><span>${dateLabel(point.date, true)} <span class="meta">${h(point.source)}</span></span>
        <strong class="money">${balanceLabel(point.amount)}</strong></div>`).join('') : '<p class="subtext">No dated balance snapshots.</p>'}
  </div>` : '';
  openDialog(id ? row.name : 'Add debt', form('debt', `<div class="form-grid">
    ${field('Account name', 'name', row.name, {required: true})}
    ${selectField('Debt type', 'kind', Object.entries(kindNames), row.kind)}
    ${selectField('Linked bill and minimum', 'bill_id', [['', 'No linked bill'], ...linked.map(bill => [bill.id, bill.name])], row.bill_id || '')}
    ${selectField('Funding if no bill is linked', 'scope', Object.entries(scopeNames), row.scope)}
    ${accountBalanceFields('Statement balance', balance.amount, balance.date)}
    ${moneyField('Standard APR (%)', 'apr', row.apr, {max: 1000})}
    ${moneyField('Statement minimum', 'minimum', row.bill_id ? getBill(row.bill_id)?.minimum : row.minimum)}
    ${moneyField('Regular payment', 'regular', row.regular)}
    ${field('Payment cadence', 'cadence', row.cadence, {required: true})}
  </div>
  ${checkbox('Standard APR verified against my statement', 'apr_verified', row.apr_verified)}
  ${checkbox('Active debt account', 'active', row.active)}
  ${memo(row.notes)}
  <p class="subtext">A linked bill uses the statement minimum in its paycheck schedule.</p>
  ${row.bill_id ? button('Edit linked bill', 'bill', {id: row.bill_id, style: 'link small'}) : ''}`, id ? 'Save debt' : 'Add debt', id) + detail);
}

function promoDialog(target) {
  const [debtId, promoId] = target.split(',');
  const debt = getDebt(debtId);
  const row = debt.promos.find(promo => promo.id === promoId) || {status: 'unverified', deferred: 'unknown'};
  openDialog(promoId ? row.label : 'Add promotional offer', form('promo', `
    <p class="subtext">${h(debt.name)}${row.original != null ? ` · Original transfer ${money(row.original)}` : ''}</p>
    <div class="form-grid">
      ${field('Offer name', 'label', row.label, {required: true})}
      ${moneyField('Promotional APR (%)', 'apr', row.apr, {max: 1000})}
      ${dateField('Expiration date', 'expires', row.expires)}
      ${moneyField('Remaining promo balance', 'remaining', row.remaining)}
      ${selectField('Status', 'status', [['unverified', 'Unverified'], ['confirmed', 'Confirmed'], ['closed', 'Closed']], row.status)}
      ${selectField('Deferred interest', 'deferred', [['unknown', 'Unknown'], ['yes', 'Yes'], ['no', 'No']], row.deferred)}
    </div>${memo(row.notes)}
    <p class="subtext">Enter the balance this offer covers, if your statement shows it. Set the status to Closed when the offer has ended or been paid off.</p>`,
  'Save offer', promoId, {'debt-id': debtId}));
}

function removePlanDialog(id) {
  const row = getItem(id);
  if (!row || row.plan_removed) return;
  openDialog('Remove this planned item?', form('remove-plan', `
    <p><strong>${h(row.name)}</strong> · ${dateLabel(row.planned_on, true)}</p>
    <p class="subtext">Release ${money(row.remaining)} from this pay period and clear this item from bill verification.
      ${row.bill_id ? 'Other occurrences keep their schedules.' : ''} ${row.paid ? `Your logged ${money(row.paid)} stays in payment history.` : ''}
      You can restore this item in Settings under Removed plans.</p>
    ${button('Cancel', 'close', {style: 'small'})}`, 'Remove plan', id, {}, 'danger'));
}

function paymentDialog(id) {
  const row = getItem(id);
  if (!row) return;
  const notes = row.notes ? `<p class="subtext">${h(row.notes)}</p>` : '';
  const title = [dateLabel(row.due_on, true), scopeNames[row.scope]];
  if (row.expense) title[0] = `Budget date ${dateLabel(row.planned_on, true)}`;
  else if (!row.due_on) title[0] = 'Due date unconfirmed';
  openDialog(row.name, `
    <div class="stack">
      <p class="subtext">${title.join(' · ')} ${statusBadge(row.status)}</p>
      <div class="form-grid">
        ${row.expense ? '' : `<div><div class="meta">Statement minimum</div><strong>${money(row.minimum)}</strong></div>`}
        <div><div class="meta">Planned amount</div><strong>${money(row.planned)}</strong></div>
        <div><div class="meta">${row.expense ? 'Spent' : 'Logged paid'}</div><strong>${money(row.paid)}</strong></div>
        <div><div class="meta">${row.expense ? 'Budget remaining' : 'Remaining minimum'}</div>
          <strong>${money(row.expense ? row.remaining : row.remaining_min)}</strong></div>
      </div>
      ${row.verified_on ? `<p class="subtext">Plan verified ${dateLabel(row.verified_on, true)}.</p>` : ''}
      ${row.plan_gap && !row.settled ? callout(`<p>The planned amount is ${money(row.plan_gap)} below the recorded minimum. Check the current statement.</p>`, 'amber') : ''}
      ${row.duplicate ? callout('<p>The workbook lists multiple contributions for this due date. Verify which payments posted before paying again.</p>', 'amber') : ''}
      ${notes}
      ${row.plan_removed ? '<p class="subtext">This plan was removed. Logged payments appear below.</p>' : ''}
      <div class="actions">${row.plan_removed ? '' : button('Edit this plan', 'item', {id, style: 'small'})}
        ${!row.plan_removed ? removePlanButton(id, row.name) : ''}
        ${row.bill_id ? button(row.expense ? 'Edit recurring expense' : 'Edit recurring bill',
          row.expense ? 'expense' : 'bill', {id: row.bill_id, style: 'small'}) : ''}
        ${row.expense && !row.plan_removed ? button(row.expense_closed ? 'Reopen expense' : 'Close expense', 'expense-status',
          {id: row.id, style: 'small'}) : ''}</div>
    </div>
    <div class="dialog-section"><h3>${row.expense ? 'Spending history' : 'Payment history'}</h3>
      ${row.payments.length ? row.payments.map(event => `<div class="history-row"><span>${dateLabel(event.date, true)}
        <strong class="money">${money(event.amount)}</strong>${event.notes ? ` <span class="meta">${h(event.notes)}</span>` : ''}</span>
        ${button('Remove entry', 'remove-payment', {id: id + ',' + event.id, style: 'small'})}</div>`).join('') :
        `<p class="subtext">${row.expense ? 'No spending logged for this occurrence.' : 'No confirmed payments logged for this item.'}</p>`}
    </div>
    ${row.expense_closed || row.plan_removed ? '' : `<div class="dialog-section"><h3>${row.expense ? 'Log an expense' : 'Log a completed payment'}</h3>
      ${form('payment', `<div class="form-grid">
        ${moneyField(row.expense ? 'Amount spent' : 'Amount paid', 'amount', row.expense ? null : row.remaining || null, {required: true, min: '.01'})}
        ${dateField(row.expense ? 'Date spent' : 'Date paid', 'date', view.today, {required: true, max: view.today})}
      </div>${memo('')}`, row.expense ? 'Log spending' : 'Log payment', id)}
    </div>`}`);
}

function itemDialog(id) {
  const row = getItem(id);
  if (!row) return;
  const states = ['Planned', 'Draft', 'Needs verification', 'Unconfirmed'].map(label => [label, label]);
  openDialog('Edit payment plan', form('item', `<p class="subtext">${h(row.name)}</p><div class="form-grid">
    ${dateField('Planned payment date', 'planned_on', row.planned_on, {required: true})}
    ${row.expense ? '' : dateField('Contract due date', 'due_on', row.due_on)}
    ${row.expense ? '' : moneyField('Minimum this cycle', 'minimum', row.minimum)}
    ${moneyField(row.expense ? 'Budget for this occurrence' : 'Planned amount', 'planned', row.planned)}
    ${selectField('Plan status', 'source_status', states, row.source_status === 'Estimate' ? 'Planned' : row.source_status)}
  </div>${memo(row.notes)}`, 'Save plan', id));
}

function oneTimeDialog() {
  openDialog('Add one-time item', form('item', `<div class="form-grid">
    ${field('Item name', 'name', '', {required: true})}
    ${dateField('Planned payment date', 'planned_on', selectedPeriod().start, {required: true})}
    ${dateField('Contract due date', 'due_on')}
    ${moneyField('Amount', 'planned', null, {required: true, min: '.01'})}
    ${moneyField('Minimum required', 'minimum', null)}
    ${selectField('Funding', 'scope', Object.entries(scopeNames), 'paycheck')}
  </div>${memo('')}`, 'Add item'));
}

function cashAccountDialog(id) {
  const account = view.state.cash_accounts.find(row => row.id === id) || {active: true, history: []};
  const snapshot = latest(account);
  openDialog(id ? account.name : 'Add cash account', form('cash-account', `<div class="form-grid">
    ${field('Account name', 'name', account.name, {required: true})}
    ${accountBalanceFields('Balance', snapshot.amount, snapshot.date)}
  </div>${checkbox('Active cash account', 'active', account.active)}`, 'Save account', id) +
  (account.history.length ? `<div class="dialog-section"><h3>Balance history</h3>
    ${[...account.history].sort((a, b) => b.date.localeCompare(a.date)).map(point => `<div class="history-row">
      <span>${dateLabel(point.date, true)}</span><strong class="money">${balanceLabel(point.amount)}</strong></div>`).join('')}</div>` : ''));
}

function salaryDialog() {
  openDialog('Annual gross salary', form('salary', `
    ${moneyField('Annual base salary before taxes', 'salary', view.state.future_income.salary, {min: '.01'})}
    <p class="subtext">FinCom uses this amount for salary-based bonus estimates. Leave it blank to remove it.</p>`, 'Save salary'));
}

function incomeGoalDialog() {
  const goal = view.future_income.goal;
  openDialog('Balance target', form('income-goal', `<div class="form-grid">
    ${moneyField('Target revolving balance', 'balance', goal?.balance, {placeholder: '0.00 for full payoff'})}
    ${dateField('Target date', 'date', goal?.date, {min: view.today})}
    </div><p class="subtext">Enter a balance and date, or clear both fields to remove your target.</p>`, 'Save target'));
}

function incomeDateField(value) {
  return `<div class="income-date-row">${dateField('Expected payment date', 'expected_date', value)}
    ${button('Remove', 'remove-income-date', {style: 'small'})}</div>`;
}

function incomeDatesDialog(id) {
  const source = view.state.future_income.sources.find(row => row.id === id);
  const dates = [...(source.dates || [])];
  if (!dates.some(date => date >= view.today)) dates.push('');
  openDialog(`Payment dates · ${source.name}`, form('income-dates', `
    <p class="subtext">Enter one date per expected deposit. Past dates stay here for reference. Saving dates only updates your forecast.</p>
    <div class="stack" data-date-rows>${dates.map(incomeDateField).join('')}</div>
    ${button('Add another date', 'add-income-date', {symbol: 'plus', style: 'small'})}`, 'Save dates', id));
}

function incomeSourceDialog(id) {
  const source = view.state.future_income.sources.find(row => row.id === id) || {kind: 'contract', active: true};
  openDialog(id ? source.name : 'Add income source', form('income-source', `<div class="form-grid">
    ${field('Source name', 'name', source.name, {required: true})}
    ${selectField('Income type', 'kind', [['contract', 'Variable income'], ['bonus', 'Salary-based annual bonus']], source.kind)}
  </div>
  <div class="form-grid" data-income-kind="contract">
    ${moneyField('Low gross per payment', 'gross_low', source.gross_low, {required: true})}
    ${moneyField('High gross per payment', 'gross_high', source.gross_high, {placeholder: 'Same as low'})}
    ${field('Low payments per year', 'count_low', source.count_low, {type: 'number', min: 0, max: 366, required: true})}
    ${field('High payments per year', 'count_high', source.count_high, {type: 'number', min: 0, max: 366, placeholder: 'Same as low'})}
  </div>
  <div data-income-kind="bonus">
    ${moneyField('Bonus (% of annual salary)', 'bonus_rate', source.bonus_rate, {max: 100, required: true})}
  </div>
  <div class="form-grid">
    ${moneyField('Low cash available per payment', 'available_low', source.available_low, {placeholder: 'After taxes and expenses'})}
    ${moneyField('High cash available per payment', 'available_high', source.available_high, {placeholder: 'Same as low'})}
    ${moneyField('Cash to put toward debt (%)', 'debt_share', source.debt_share, {max: 100})}
  </div>
  ${checkbox('Include this source in scenarios', 'active', source.active)}
  <output class="allocation-preview" aria-live="polite"></output>
  <p class="subtext">Leave cash estimates blank until you know how much you can use. Scenario income stays out of the bill schedule.</p>`,
  id ? 'Save income source' : 'Add source', id));
  showIncomeKind(dialog.querySelector('form'));
  previewAllocation(dialog.querySelector('form'));
}

function previewAllocation(formElement) {
  const values = formElement.elements;
  const cents = input => input.value === '' || !input.validity.valid ? null : Math.round(input.valueAsNumber * 100);
  const low = cents(values.available_low);
  const high = values.available_high.value === '' ? low : cents(values.available_high);
  const share = cents(values.debt_share);
  const output = formElement.querySelector('.allocation-preview');
  if (low == null || high == null || high < low || share == null) {
    output.textContent = 'Enter available cash and a debt share to preview one payment.';
    return;
  }
  const cash = [low, high];
  const debt = cash.map(value => Math.round(value * share / 10000));
  output.textContent = `Per payment: ${incomeRangeLabel(debt)} toward debt · ${incomeRangeLabel(cash.map((value, i) => value - debt[i]))} to keep.`;
}

function showIncomeKind(formElement) {
  for (const group of formElement.querySelectorAll('[data-income-kind]')) {
    group.hidden = group.dataset.incomeKind !== formElement.elements.kind.value;
    for (const input of group.querySelectorAll('input')) input.disabled = group.hidden;
  }
}

function paydayDialog(nominal) {
  const override = view.state.settings.overrides[nominal] || {};
  openDialog('Edit payday', form('payday', `<p class="subtext">Regular payday ${dateLabel(nominal, true)}.
    Changing the deposit date moves the boundary between this pay period and the previous one.</p>
    <div class="form-grid">${dateField('Actual deposit date', 'date', override.date || nominal)}
    ${moneyField('Deposit override', 'income', override.income, {placeholder: 'Use regular deposit'})}</div>
    ${override.date ? '<p class="subtext">Use the regular payday and leave the deposit blank to clear this override.</p>' : ''}`,
  'Save payday', nominal));
}

function reviewDialog(id) {
  const row = view.state.actions.find(action => action.id === id);
  if (!row) return;
  openDialog(row.name, form('action', `<div class="stack">
    <p class="subtext">${h(row.area)}${row.due_on ? ` · Target ${dateLabel(row.due_on, true)}` : ''} · ${scopeNames[row.scope]}</p>
    ${row.next ? `<p>${h(row.next)}</p>` : ''}${row.notes ? `<p class="subtext">${h(row.notes)}</p>` : ''}
    ${selectField('Status', 'status', ['Open', 'Needs verification', 'Done'].map(label => [label, label]), row.status)}
  </div>`, 'Save review', id));
}

function exportDialog() {
  openDialog('Export strategy data', `<div class="stack"><p class="subtext">The JSON file includes financial figures and dates.
    The alias export omits account names and notes.</p>
    <div class="actions"><a download href="/api/export" class="button primary">${icon('download')} Download with aliases</a>
      <a download href="/api/export?names=1" class="button">Download with account names</a></div>
  </div>`);
}

function commands(event) {
  const filterButton = event.target.closest('[data-filter], [data-debt-filter], [data-promo-filter]');
  if (filterButton) {
    if (filterButton.dataset.filter) filter = filterButton.dataset.filter;
    if (filterButton.dataset.debtFilter) debtFilter = filterButton.dataset.debtFilter;
    if (filterButton.dataset.promoFilter) promoFilter = filterButton.dataset.promoFilter;
    draw();
    const {dataset} = filterButton;
    const selector = dataset.filter ? `[data-filter="${dataset.filter}"]` : dataset.debtFilter ?
      `[data-debt-filter="${dataset.debtFilter}"]` : `[data-promo-filter="${dataset.promoFilter}"]`;
    document.querySelector(selector)?.focus();
    return;
  }
  const control = event.target.closest('[data-command]');
  if (!control) return;
  const {command, id} = control.dataset;
  switch (command) {
    case 'period':
      selected = Number(id);
      filter = 'all';
      load();
      break;
    case 'suggestion':
      selectedSuggestion = selectedSuggestion === Number(id) ? undefined : Number(id);
      draw();
      document.querySelector(`[data-command="suggestion"][data-id="${id}"]`)?.focus();
      break;
    case 'reload': load(); break;
    case 'close': dialog.close(); break;
    case 'theme':
      setTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark');
      drawThemeToggle();
      document.querySelector('#theme-toggle button').focus();
      break;
    case 'import': importDialog(); break;
    case 'restore-select': restoreDialog(); break;
    case 'bill': billDialog(id); break;
    case 'expense': expenseDialog(id); break;
    case 'delete-recurring': deleteRecurringDialog(id); break;
    case 'remove-plan': removePlanDialog(id); break;
    case 'restore-plan': queueRowAction(control, 'restore-plan', {id}, 'Payment plan restored.'); break;
    case 'debt': debtDialog(id); break;
    case 'cash-account': cashAccountDialog(id); break;
    case 'balance-zero':
    case 'balance-unknown': {
      const group = control.closest('.account-balance-fields');
      const amount = group.querySelector('input[type=number]');
      amount.value = command === 'balance-zero' ? '0.00' : '';
      dateBalanceChange(group);
      amount.focus();
      break;
    }
    case 'salary': salaryDialog(); break;
    case 'income-goal': incomeGoalDialog(); break;
    case 'income-dates': incomeDatesDialog(id); break;
    case 'add-income-date': {
      const rows = dialog.querySelector('[data-date-rows]');
      rows.insertAdjacentHTML('beforeend', incomeDateField(''));
      rows.lastElementChild.querySelector('input').focus();
      break;
    }
    case 'remove-income-date': {
      const row = control.closest('.income-date-row');
      const next = row.nextElementSibling || row.previousElementSibling;
      row.remove();
      (next?.querySelector('input') || dialog.querySelector('[data-command="add-income-date"]')).focus();
      break;
    }
    case 'paycheck-extra':
      openDialog('Extra debt payment per paycheck', form('paycheck-extra',
        moneyField('Planned extra per paycheck', 'extra', view.state.settings.extra) +
        '<p class="subtext">This also updates your regular extra-payment budget in Settings.</p>', 'Save budget'));
      break;
    case 'income-source': incomeSourceDialog(id); break;
    case 'promo': promoDialog(id); break;
    case 'promo-alert-dismiss':
    case 'promo-alert-restore': {
      const [debtId, promoId] = id.split(',');
      const dismissed = command === 'promo-alert-dismiss';
      queueRowAction(control, 'promo-alert', {id: promoId, debt_id: debtId, dismissed},
        dismissed ? 'Promo alert dismissed.' : 'Promo alert restored.');
      break;
    }
    case 'payment': paymentDialog(id); break;
    case 'quick-item': queueQuickItem(control); break;
    case 'quick-review': queueRowAction(control, 'action', {id, status: 'Done'}, 'Follow-up marked done.'); break;
    case 'item': itemDialog(id); break;
    case 'one-time': oneTimeDialog(); break;
    case 'payday': paydayDialog(selectedPeriod().nominal); break;
    case 'payday-override': paydayDialog(id); break;
    case 'review': reviewDialog(id); break;
    case 'export': exportDialog(); break;
    case 'revert': revertDialog(id); break;
    case 'undo':
      toast.hidden = true;
      queueRowAction(control, 'revert', {to: Number(id)}, 'Change undone.');
      break;
    case 'payoff-strategy':
      payoffStrategy = id;
      draw();
      document.querySelector(`[data-command="payoff-strategy"][data-id="${id}"]`)?.focus();
      break;
    case 'payoff-income':
      payoffIncome = 'low';
      location.hash = 'payoff';
      break;
    case 'payoff-reset':
      payoffExtra = null;
      load();
      break;
    case 'expense-status': {
      const row = getItem(id);
      if (!row) return;
      const closing = !row.expense_closed;
      const title = closing ? 'Close expense' : 'Reopen expense';
      const detail = closing ? 'Closing releases this occurrence’s unspent budget.' :
        'Reopening puts the unspent budget back into its paycheck window.';
      openDialog(title, form('expense-close', `<p>${detail}</p>`, title, id, {closed: closing}));
      break;
    }
    case 'remove-payment': {
      const [itemId, paymentId] = id.split(',');
      openDialog('Remove logged payment', form('undo-payment', '<p>This removes the entry from the payment history.</p>',
        'Remove payment entry', itemId, {'payment-id': paymentId}));
      break;
    }
  }
}

function queueQuickItem(control) {
  const {id, operation, amount, paymentId} = control.dataset;
  const payload = {id, operation, amount: Number(amount), payment_id: paymentId};
  const message = {verify: 'Plan verified.', unverify: 'Verification undone.',
    paid: `${money(payload.amount)} marked paid for today.`, 'undo-paid': 'Quick payment undone.'}[operation];
  queueRowAction(control, 'quick-item', payload, message);
}

function queueRowAction(control, action, payload, successMessage) {
  const {id} = payload;
  if (quickPending.has(id)) return;
  quickPending.add(id);
  control.disabled = true;
  quickQueue = quickQueue.then(async () => {
    let message = successMessage;
    let undo;
    try {
      const result = await readJson(await fetch('/api/mutate', {
        method: 'POST', headers: {'Content-Type': 'application/json', 'X-FinCom-Request': '1'},
        body: JSON.stringify({action, payload, revision: view.state.revision}),
      }));
      view.state.revision = result.revision;
      undo = result.revision - 1;
    } catch (error) {
      message = error.message;
    } finally {
      quickPending.delete(id);
      await load();
      notify(message, undo);
    }
  });
}

const centFields = new Set(['amount', 'income', 'other_income', 'withheld', 'floor', 'cash', 'extra',
  'typical', 'minimum', 'planned', 'balance', 'regular', 'apr', 'remaining', 'salary',
  'gross_low', 'gross_high', 'available_low', 'available_high', 'bonus_rate', 'debt_share']);
const intFields = new Set(['due_day', 'planned_day', 'cadence', 'count_low', 'count_high']);
const nullFields = new Set(['due_on', 'cash_as_of', 'balance_date', 'expires', 'bill_id', 'date',
  'every_two_weeks_from', 'quarterly_from']);
const messages = {
  import: 'Workbook imported.',
  bill: 'Bill saved.',
  expense: 'Recurring expense saved.',
  'delete-recurring': 'Recurring item deleted.',
  'remove-plan': 'Planned item removed.',
  'expense-close': 'Expense updated.',
  debt: 'Debt saved.',
  'cash-account': 'Cash account saved.',
  salary: 'Gross salary saved.',
  'income-source': 'Income source saved.',
  'income-dates': 'Expected payment dates saved.',
  'income-goal': 'Balance target updated.',
  'paycheck-extra': 'Paycheck budget saved.',
  promo: 'Promotional offer saved.',
  item: 'Payment plan saved.',
  payment: 'Payment logged.',
  'undo-payment': 'Payment entry removed.',
  settings: 'Settings saved.',
  payday: 'Payday saved.',
  action: 'Follow-up updated.',
  restore: 'Workspace restored. Your prior data is available as a pre-restore backup.',
  revert: 'Workspace reverted.',
  'quick-item': 'Payment row updated.',
  'promo-alert': 'Promo alert changed.',
  'restore-plan': 'Payment plan restored.',
};

async function submit(event) {
  const submitted = event.target.closest('[data-form]');
  if (!submitted) return;
  event.preventDefault();
  const {form: action, id, debtId, paymentId} = submitted.dataset;
  const submitButton = submitted.querySelector('button[type=submit]');
  const error = submitted.querySelector('.error');
  error.textContent = '';
  if (action === 'payoff-options') {
    const extra = submitted.elements.payoff_extra.value;
    payoffExtra = extra === '' ? 0 : Math.round(Number(extra) * 100);
    payoffInstallment = submitted.elements.payoff_installment.checked;
    payoffIncome = submitted.elements.payoff_income.value || null;
    payoffIncomeRepeat = submitted.elements.payoff_income_repeat.checked;
    load();
    return;
  }
  submitButton.disabled = true;
  const headers = {'X-FinCom-Request': '1'};
  let url = '/api/mutate';
  const data = new FormData(submitted);
  const balance = submitted.querySelector('.account-balance-fields input[type=number]');
  if (balance && balance.value === '' && balance.defaultValue !== '') {
    const date = submitted.querySelector('.account-balance-fields input[type=date]');
    if (!date.value) data.set(date.name, view.today);
  }
  let body;
  if (action === 'import') {
    url = '/api/import';
    body = data.get('workbook');
    headers['Content-Type'] = 'application/octet-stream';
  } else if (action === 'restore-preview' || action === 'restore') {
    const preview = action === 'restore-preview';
    url = preview ? '/api/backup/preview' : '/api/backup/restore';
    body = preview ? data.get('backup') : restoreCandidate?.file;
    if (!body) {
      error.textContent = 'Choose and preview a backup file first.';
      submitButton.disabled = false;
      return;
    }
    headers['Content-Type'] = 'application/octet-stream';
    if (!preview) headers['X-FinCom-Revision'] = String(restoreCandidate.revision);
  } else {
    const payload = {};
    for (const [key, value] of data) {
      if (key === 'expected_date') continue;
      if (centFields.has(key)) payload[key] = value === '' ? null : Math.round(Number(value) * 100);
      else if (intFields.has(key) && !(action === 'debt' && key === 'cadence')) payload[key] = value === '' ? null : Number(value);
      else payload[key] = nullFields.has(key) && !value ? null : value;
    }
    for (const control of submitted.querySelectorAll('input[type=checkbox]')) payload[control.name] = control.checked;
    if (id) payload.id = id;
    if (action === 'income-dates') payload.dates = data.getAll('expected_date').filter(Boolean);
    if (debtId) payload.debt_id = debtId;
    if (paymentId) payload.payment_id = paymentId;
    if (action === 'payday') payload.nominal = id;
    if (action === 'expense-close') payload.closed = submitted.dataset.closed === 'true';
    if (action === 'revert') payload.to = Number(id);
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify({action, payload, revision: view.state.revision});
  }
  try {
    const response = await fetch(url, {method: 'POST', headers, body});
    if (response.status === 409) await load();
    const result = await readJson(response);
    if (action === 'restore-preview') {
      if (dialog.contains(submitted)) confirmRestore(body, result);
      return;
    }
    if (dialog.contains(submitted)) dialog.close();
    if (action === 'settings' || action === 'import' || action === 'restore') {
      selected = null;
      filter = 'all';
    }
    notify(messages[action], action === 'import' || action === 'restore-preview' ? undefined : result.revision - 1);
    if (action === 'import' && page !== 'overview') location.hash = 'overview';
    else await load();
  } catch (failure) {
    error.textContent = failure.message;
    submitButton.disabled = false;
  }
}

document.addEventListener('click', commands);
document.addEventListener('submit', submit);
document.addEventListener('input', event => {
  const group = event.target.closest('.account-balance-fields');
  if (!group) return;
  if (event.target.type === 'date') event.target.dataset.chosen = 'true';
  if (event.target.type === 'number') dateBalanceChange(group);
});
dialog.addEventListener('input', event => {
  if (event.target.form?.dataset.form === 'income-source') previewAllocation(event.target.form);
});
dialog.addEventListener('change', event => {
  const control = event.target;
  if (control.name === 'bill_id' && control.value) {
    control.form.elements.minimum.value = numberValue(getBill(control.value)?.minimum);
  }
  if (control.name === 'frequency') showFrequency(control.form);
  if (control.name === 'kind' && control.form.dataset.form === 'income-source') showIncomeKind(control.form);
});
dialog.addEventListener('close', () => {
  restoreCandidate = null;
  if (previousFocus?.isConnected) previousFocus.focus();
});
window.addEventListener('hashchange', route);
route();

// Payoff plan -------------------------------------------------------------------------------------------------------

const monthYearFormat = new Intl.DateTimeFormat('en-US', {month: 'short', year: 'numeric', timeZone: 'UTC'});
const monthYear = value => value ? monthYearFormat.format(dateValue(value)) : '—';
const monthsLater = (months) => {
  const date = dateValue(view.payoff.as_of);
  const day = date.getUTCDate();
  date.setUTCDate(1);
  date.setUTCMonth(date.getUTCMonth() + months);
  const last = new Date(Date.UTC(date.getUTCFullYear(), date.getUTCMonth() + 1, 0)).getUTCDate();
  date.setUTCDate(Math.min(day, last));
  return date.toISOString().slice(0, 10);
};
const durationLabel = months => {
  const years = Math.floor(months / 12);
  const rest = months % 12;
  return [years && `${years} yr`, rest && `${rest} mo`].filter(Boolean).join(' ') || 'under 1 mo';
};
const perPaycheck = monthly => Math.round(monthly * 12 * view.state.settings.cadence / 365.25);
const names = list => list.map(h).join(', ');

function payoffPage() {
  const plan = view.payoff;
  const head = heading('Payoff plan', 'Compare ways to pay down your debt. FinCom calculates this locally from your balances, APRs, and promo dates.');
  if (!plan.accounts.length) {
    return head + `<section class="panel empty"><h2>No balances to compare</h2>
      <p>Add a dated statement balance to an active credit card in the debt tracker to compare payoff strategies.</p>
      <div class="actions"><a class="button primary" href="#debt">Open debt tracker</a></div></section>`;
  }
  const chosen = plan.strategies.find(row => row.key === (payoffStrategy || plan.recommended)) || plan.strategies[0];
  const total = plan.accounts.reduce((sum, account) => sum + account.balance, 0);
  return head + payoffControls(plan, total) +
    `<div class="strategy-grid section" role="group" aria-label="Payoff strategies">
      ${plan.strategies.map(row => strategyCard(plan, row, row.key === chosen.key)).join('')}
      ${baselineCard(plan.baseline)}
    </div>
    <section class="panel section">${panelHead('Balance over time',
      'Total of the compared balances at the end of each month. Hover or use the arrow keys to read a month.')}
      ${payoffChartMarkup(plan)}
    </section>
    ${incomePanel(plan, chosen)}
    <section class="panel section first-month">${panelHead(`${chosen.label}: what to pay first`,
      `${money(chosen.monthly_budget)} a month, about ${money(perPaycheck(chosen.monthly_budget))} per paycheck. Accounts are listed in the order they are paid off.`)}
      ${firstMonthTable(plan, chosen)}
    </section>
    <div class="layout-two section">
      ${promoWarnings(chosen)}
      ${payoffAssumptions(plan)}
    </div>`;
}

function payoffControls(plan, total) {
  const custom = plan.default_extra != null && plan.extra !== plan.default_extra;
  return `<section class="panel payoff-controls"><div class="panel-body">
    <form class="form payoff-form" data-form="payoff-options">
      <div class="payoff-inputs">
        <div class="payoff-total"><span>Comparing</span><strong class="money">${money(total)}</strong>
          <small>${plan.accounts.length} ${plan.accounts.length === 1 ? 'account' : 'accounts'}${plan.excluded.unknown_balance.length ?
            ` · ${plan.excluded.unknown_balance.length} without a balance` : ''}</small></div>
        ${moneyField('Extra each month, beyond minimums', 'payoff_extra', plan.extra ?? 0)}
        <div class="stack payoff-options">
          ${checkbox('Include installment loans', 'payoff_installment', plan.include_installment)}
          <p class="subtext">${plan.default_extra == null ? 'Set an extra debt budget per paycheck in Settings to start from it here.' :
            `Your ${money(plan.extra_per_paycheck)} extra per paycheck is about ${money(plan.default_extra)} a month.`}</p>
        </div>
        <div class="stack payoff-options payoff-income">
          ${selectField('Future income', 'payoff_income', [['', 'Leave out'], ['low', 'Lower estimate'], ['high', 'Higher estimate']],
            plan.income.scenario || '')}
          ${checkbox('Repeat dated deposits each year', 'payoff_income_repeat', plan.income.repeat)}
          <p class="subtext">${plan.income.active_sources ? 'Adds the debt share of dated contract and bonus deposits in the month each arrives.' :
            'Add contract or bonus income on the Future income page to include it here.'}</p>
        </div>
      </div>
      <p class="error" role="alert"></p>
      <div class="dialog-actions">${custom ? button('Use paycheck budget', 'payoff-reset', {style: 'link small'}) : ''}
        <button type="submit" class="button primary">Compare</button></div>
    </form></div></section>`;
}

function strategyCard(plan, row, active) {
  const saved = plan.baseline.complete ? plan.baseline.interest - row.interest : null;
  return `<button type="button" class="strategy-card" data-command="payoff-strategy" data-id="${row.key}" aria-pressed="${active}">
    <span class="strategy-name"><span class="swatch series-${row.key}" aria-hidden="true"></span>${h(row.label)}
      ${row.key === plan.recommended ? badge('Least interest', 'green') : ''}</span>
    <span class="strategy-value">${row.complete ? monthYear(row.payoff_date) : 'Not paid off'}</span>
    <span class="strategy-detail">${row.complete ? `Debt-free in ${durationLabel(row.months)}` : 'Payments don’t keep up with interest'}</span>
    <span class="strategy-detail"><strong class="money">${money(row.interest)}</strong> interest${saved > 0 ?
      ` · ${money(saved)} less than minimums only` : ''}</span>
    ${incomeEffect(row)}
    <span class="meta">${h(row.description)}${row.promo_misses.length ?
      ` ${row.promo_misses.length} promo ${row.promo_misses.length === 1 ? 'balance' : 'balances'} left at the end date.` : ''}</span>
  </button>`;
}

function incomeEffect(row) {
  const without = row.without_income;
  if (!without || !row.income_used) return '';
  const sooner = without.complete && row.complete ? without.months - row.months : null;
  const saved = without.interest - row.interest;
  return `<span class="strategy-detail income-effect">${icon('income')}<span>Future income adds ${money(row.income_used)}${sooner > 0 ?
    `: debt-free ${durationLabel(sooner)} sooner` : ''}${saved > 0 ? `, ${money(saved)} less interest` : ''}${!without.complete && row.complete ?
    ': paid off only with this income' : ''}.</span></span>`;
}

function baselineCard(row) {
  return `<div class="strategy-card baseline">
    <span class="strategy-name"><span class="swatch series-minimums" aria-hidden="true"></span>Minimums only</span>
    <span class="strategy-value">${row.complete ? monthYear(row.payoff_date) : 'Not paid off'}</span>
    <span class="strategy-detail">${row.complete ? `Debt-free in ${durationLabel(row.months)}` : 'Balances keep growing'}</span>
    <span class="strategy-detail">${row.complete ? `<strong class="money">${money(row.interest)}</strong> interest` : 'Interest outpaces the minimums'}</span>
    <span class="meta">Each account pays only its minimum, which shrinks as the balance falls. Nothing rolls over${
      view.payoff.income.scenario ? ', and future income is left out' : ''}.</span>
  </div>`;
}

function payoffChartMarkup(plan) {
  const lines = plan.strategies.map(row => ({key: row.key, label: row.label, values: row.series}));
  const longest = Math.max(...lines.map(row => row.values.length - 1), 1);
  const domain = Math.max(12, Math.ceil(longest / 12) * 12);
  lines.push({key: 'minimums', label: 'Minimums only', values: plan.baseline.series.slice(0, domain + 1)});
  const top = Math.max(1, ...lines.flatMap(row => row.values));
  const step = niceStep(top / 4);
  const deposits = Object.entries(plan.income.by_month || {}).map(([month, amount]) => [Number(month), amount])
    .filter(([month]) => month <= domain);
  payoffChart = {lines, domain, step, ceiling: Math.ceil(top / step) * step, deposits: Object.fromEntries(deposits)};
  const clipped = plan.baseline.series.length - 1 > domain;
  return `<div class="panel-body">
    <div class="legend" aria-hidden="true">${lines.map(row => `<span><span class="swatch line series-${row.key}"></span>${h(row.label)}</span>`).join('')}
      ${deposits.length ? '<span><span class="deposit-key"></span>Future income deposit</span>' : ''}</div>
    <div class="payoff-chart"></div>
    ${clipped ? `<p class="chart-foot">Minimums only continues past this chart${plan.baseline.complete ? ` to ${monthYear(plan.baseline.payoff_date)}` : ''}.</p>` : ''}
    <details class="section"><summary>Show as a table</summary>
      ${gridTable([['Month'], ...lines.map(row => [row.label, 'numeric'])],
        Array.from({length: Math.floor(domain / 6) + 1}, (_, index) => index * 6).map(month => `<tr><td>${month ? monthYear(monthsLater(month)) : 'Now'}</td>
          ${lines.map(row => `<td class="numeric money">${money(row.values[Math.min(month, row.values.length - 1)] ?? 0)}</td>`).join('')}</tr>`).join(''), '')}
    </details>
  </div>`;
}

function drawPayoffChart() {
  const container = document.querySelector('.payoff-chart');
  if (!container || !payoffChart) return;
  const chart = payoffChart;
  const width = Math.max(280, Math.round(container.clientWidth));
  const height = width < 500 ? 220 : 260;
  const [left, right, upper, lower] = [width < 500 ? 52 : 64, 14, 12, 28];
  const x = month => left + (width - left - right) * month / chart.domain;
  const y = value => upper + (height - upper - lower) * (1 - value / chart.ceiling);
  Object.assign(chart, {x, y, width, left, right});
  const grid = [];
  for (let value = 0; value <= chart.ceiling; value += chart.step) {
    grid.push(`<line class="grid" x1="${left}" x2="${width - right}" y1="${y(value)}" y2="${y(value)}"/>
      <text class="axis" x="${left - 8}" y="${y(value) + 4}" text-anchor="end">${money(value, true)}</text>`);
  }
  const yearStep = 12 * Math.max(1, Math.ceil(chart.domain / 12 / Math.max(2, Math.floor((width - left) / 90))));
  for (let month = 0; month <= chart.domain; month += yearStep) {
    grid.push(`<text class="axis" x="${x(month)}" y="${height - 8}" text-anchor="${month ? 'middle' : 'start'}">${month ? monthYear(monthsLater(month)) : 'Now'}</text>`);
  }
  const paths = chart.lines.map(row => `<polyline class="series-line series-${row.key}" fill="none"
    points="${row.values.map((value, month) => `${x(month).toFixed(1)},${y(value).toFixed(1)}`).join(' ')}"/>`).join('');
  container.innerHTML = `<svg width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" role="img" tabindex="0"
      aria-label="Total balance by month for each strategy. Use the arrow keys to read a month.">${grid.join('')}${paths}
      ${Object.keys(chart.deposits).map(month => `<path class="deposit-mark" d="M${x(Number(month))} ${height - lower - 9}l5 9h-10z"/>`).join('')}
      <line class="crosshair" x1="0" x2="0" y1="${upper}" y2="${height - lower}" hidden/>
      ${chart.lines.map(row => `<circle class="marker series-${row.key}" r="4" hidden/>`).join('')}
    </svg><div class="chart-tip" role="status" aria-live="polite" hidden></div>`;
}

let chartResize;
window.addEventListener('resize', () => {
  clearTimeout(chartResize);
  chartResize = setTimeout(drawPayoffChart, 120);
});

function niceStep(raw) {
  const power = 10 ** Math.floor(Math.log10(Math.max(raw, 1)));
  return [1, 2, 2.5, 5, 10].map(factor => factor * power).find(value => value >= raw);
}

function showChartMonth(svg, month) {
  const chart = payoffChart;
  const tip = svg.parentElement.querySelector('.chart-tip');
  month = Math.max(0, Math.min(chart.domain, month));
  svg.dataset.month = month;
  const position = chart.x(month);
  const crosshair = svg.querySelector('.crosshair');
  crosshair.setAttribute('x1', position);
  crosshair.setAttribute('x2', position);
  crosshair.toggleAttribute('hidden', false);
  const rows = chart.lines.map((row, index) => {
    const value = row.values[Math.min(month, row.values.length - 1)] ?? 0;
    const marker = svg.querySelectorAll('.marker')[index];
    marker.setAttribute('cx', position);
    marker.setAttribute('cy', chart.y(value));
    marker.toggleAttribute('hidden', false);
    return `<div><span class="swatch line series-${row.key}"></span>${h(row.label)}<strong class="money">${money(value)}</strong></div>`;
  });
  const deposit = chart.deposits[month];
  tip.innerHTML = `<p>${month ? monthYear(monthsLater(month)) : 'Now'}</p>${rows.join('')}${deposit ?
    `<div class="tip-income"><span class="deposit-key"></span>Income since last month<strong class="money">${money(deposit)}</strong></div>` : ''}`;
  tip.hidden = false;
  tip.classList.toggle('flip', chart.width - position < tip.offsetWidth + 24);
  tip.style.setProperty('--tip-x', `${position}px`);
}

function hideChartMonth(svg) {
  svg.querySelector('.crosshair').toggleAttribute('hidden', true);
  svg.querySelectorAll('.marker').forEach(marker => marker.toggleAttribute('hidden', true));
  svg.parentElement.querySelector('.chart-tip').hidden = true;
}

document.addEventListener('pointermove', event => {
  const svg = event.target.closest?.('.payoff-chart svg');
  if (!svg || !payoffChart) return;
  const box = svg.getBoundingClientRect();
  const local = event.clientX - box.left;
  const span = payoffChart.width - payoffChart.left - payoffChart.right;
  showChartMonth(svg, Math.round((local - payoffChart.left) / span * payoffChart.domain));
});
document.addEventListener('pointerout', event => {
  const svg = event.target.closest?.('.payoff-chart svg');
  if (svg && !svg.contains(event.relatedTarget) && document.activeElement !== svg) hideChartMonth(svg);
});
document.addEventListener('keydown', event => {
  const svg = event.target.closest?.('.payoff-chart svg');
  if (!svg || !payoffChart) return;
  const moves = {ArrowRight: 1, ArrowLeft: -1, PageUp: 12, PageDown: -12};
  if (event.key === 'Home' || event.key === 'End' || moves[event.key]) {
    event.preventDefault();
    const current = svg.dataset.month === undefined ? -1 : Number(svg.dataset.month);
    const month = event.key === 'Home' ? 0 : event.key === 'End' ? payoffChart.domain : Math.max(0, current) + moves[event.key];
    showChartMonth(svg, month);
  } else if (event.key === 'Escape') {
    hideChartMonth(svg);
  }
});
document.addEventListener('focusout', event => {
  if (event.target.matches?.('.payoff-chart svg')) hideChartMonth(event.target);
});

function firstMonthTable(plan, chosen) {
  const payments = Object.fromEntries(chosen.first_month.map(row => [row.debt_id, row]));
  const order = Object.fromEntries(chosen.order.map(row => [row.debt_id, row]));
  const accounts = [...plan.accounts].sort((a, b) =>
    (order[a.id]?.month ?? Infinity) - (order[b.id]?.month ?? Infinity) || a.name.localeCompare(b.name));
  return gridTable([['Account'], ['Balance', 'numeric'], ['APR', 'numeric'], ['Minimum', 'numeric'], ['Pay this month', 'numeric'], ['Paid off']],
    accounts.map(account => {
      const payment = payments[account.id] || {payment: 0, minimum: 0};
      const extra = payment.payment - payment.minimum;
      const promoNote = account.promos.map(promo => `${apr(promo.apr)} on ${money(promo.balance, true)}${promo.balance_assumed ? '*' : ''} until ${dateLabel(promo.expires, true)}`);
      return `<tr><td><button type="button" class="click-name account-name" data-command="debt" data-id="${h(account.id)}">${h(account.name)}</button>
          ${promoNote.map(note => `<div class="meta">Promo ${h(note)}</div>`).join('')}</td>
        <td class="numeric money">${money(account.balance)}${account.paid_since_snapshot ? `<div class="meta">${dateLabel(account.snapshot_date)} less ${money(account.paid_since_snapshot)}</div>` : ''}</td>
        <td class="numeric">${apr(account.apr)}${account.apr_assumed ? '<div class="meta">Assumed</div>' : ''}</td>
        <td class="numeric money">${money(payment.minimum)}${account.minimum_estimated ? '<div class="meta">Estimated</div>' : ''}</td>
        <td class="numeric money"><strong>${money(payment.payment)}</strong>${extra > 0 ? `<div class="meta">+${money(extra)} extra</div>` : ''}</td>
        <td class="date-cell">${order[account.id] ? monthYear(order[account.id].date) : '—'}</td></tr>`;
    }).join(''), '');
}

function promoWarnings(chosen) {
  if (!chosen.promo_misses.length) {
    return `<section class="panel">${panelHead('Promo deadlines')}
      <div class="panel-body"><p class="subtext">${h(chosen.label)} clears every compared promo balance before its end date.</p></div></section>`;
  }
  return `<section class="panel">${panelHead('Promo deadlines', `${h(chosen.label)} leaves these promo balances unpaid when the offer ends.`)}
    <div class="panel-body stack">${chosen.promo_misses.map(miss => callout(`<p><strong>${h(miss.name)}</strong> · ${h(miss.label)}</p>
      <p>${money(miss.left)} still owed on ${dateLabel(miss.expires, true)}${miss.deferred === 'yes' ?
        `. Deferred interest of about ${money(miss.charged)} would be charged.` :
        miss.deferred === 'unknown' ? '. Check whether the offer charges deferred interest.' : ', then it moves to the standard APR.'}</p>`,
      miss.deferred === 'no' ? '' : 'amber')).join('')}</div></section>`;
}

function incomePanel(plan, chosen) {
  const income = plan.income;
  if (!income.scenario) return '';
  const label = income.scenario === 'low' ? 'lower' : 'higher';
  if (!income.deposits.length) {
    return `<section class="panel section">${panelHead('Future income in this plan')}
      <div class="panel-body"><p class="subtext">No dated deposits with a debt share fall before these plans finish.
        Add expected dates and a share for debt on the <a href="#future-income">Future income</a> page.</p></div></section>`;
  }
  const total = income.deposits.reduce((sum, row) => sum + row.amount, 0);
  const unused = total - chosen.income_used;
  return `<section class="panel section">${panelHead('Future income in this plan',
    `${income.deposits.length} ${income.deposits.length === 1 ? 'deposit' : 'deposits'} at the ${label} estimate add ${money(total)} for debt.
     ${h(chosen.label)} uses ${money(chosen.income_used)}${unused > 0 ? `; ${money(unused)} arrives after the balances are paid` : ''}.`)}
    ${gridTable([['Expected'], ['Source'], ['For debt', 'numeric']], income.deposits.map(row => `<tr>
      <td class="date-cell">${dateLabel(row.date, true)}${row.repeated ? '<div class="meta">Repeats a dated deposit</div>' : ''}</td>
      <td>${h(row.name)}</td><td class="numeric money">${money(row.amount)}</td></tr>`).join(''), '')}
  </section>`;
}

function payoffAssumptions(plan) {
  const flagged = (test) => plan.accounts.filter(test).map(account => account.name);
  const assumedApr = flagged(account => account.apr_assumed);
  const estimated = flagged(account => account.minimum_estimated);
  const promoBalance = flagged(account => account.promos.some(promo => promo.balance_assumed));
  const promoApr = flagged(account => account.promos.some(promo => promo.apr_assumed));
  const {unknown_balance: unknown, paid_off: cleared, lapsed_promos: lapsed, undated_promos: undated} = plan.excluded;
  const notes = [
    assumedApr.length && `APR unknown for ${names(assumedApr)}. FinCom uses ${apr(plan.assumed_apr)}.`,
    estimated.length && `No statement minimum on record for ${names(estimated)}. FinCom estimates one.`,
    promoBalance.length && `Promo balance unknown (marked *) for ${names(promoBalance)}. The card balance counts as promo balance, split evenly between offers.`,
    promoApr.length && `Promo APR missing for ${names(promoApr)}. FinCom uses 0%.`,
    lapsed.length && `End date already passed, so the standard APR applies: ${names(lapsed)}.`,
    undated.length && `No end date, so the standard APR applies: ${names(undated)}.`,
    unknown.length && `Not included because the balance is unknown: ${names(unknown)}.`,
    cleared.length && `Paid off since the last statement: ${names(cleared)}.`,
    plan.income.scenario && `Future income is a scenario until received. It uses each source’s ${plan.income.scenario === 'low' ? 'lower' : 'higher'}
      debt amount and at most its ${plan.income.scenario === 'low' ? 'lower' : 'higher'} yearly payment count from its expected dates${
      plan.income.repeat ? ', repeating those dates every year' : ''}.`,
    plan.income.scenario && plan.income.missing.length && `Not included because they need an expected date or debt share: ${names(plan.income.missing)}.`,
  ].filter(Boolean);
  return `<section class="panel">${panelHead('Assumptions', notes.length ? `${notes.length} to check` : '')}
    <div class="panel-body stack">
      ${notes.length ? `<ul class="assumption-list">${notes.map(note => `<li>${note}</li>`).join('')}</ul>
        <a class="button small" href="#debt">Update balances and APRs</a>` : ''}
      <details><summary>How the comparison works</summary>
        <p class="panel-note">Each account starts from its latest statement balance, less payments logged or assumed by autopay since then.
          Every month interest accrues, then each card pays its minimum: 1% of the balance plus interest, at least ${money(plan.minimum_floor)}
          and never less than the statement minimum on record. Installment loans keep their fixed payment.</p>
        <p class="panel-note">The strategies keep paying the first month’s total, so money freed by a paid-off account rolls to the next one.
          Payments above the minimum go to the highest-APR balance first, as card issuers must apply them, except that a deferred-interest
          balance gets them first in its last two months. Deferred interest is estimated from today. The comparison leaves out new charges,
          fees, and rate changes.</p>
      </details>
      <p class="sources"><a href="https://www.consumerfinance.gov/archive/blog/how-reduce-your-debt/" target="_blank" rel="noopener noreferrer">CFPB payoff methods</a></p>
    </div>
  </section>`;
}
