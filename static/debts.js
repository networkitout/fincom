'use strict';

// Debt tracker, built from the shared parts in tables.js.

const balanceDays = 31;  // Matches ZERO_BALANCE_DAYS in planning.py: how long a recorded balance counts as current.
const promoStatuses = {unverified: 'Unverified', confirmed: 'Confirmed', closed: 'Closed'};

addTable('debts', {
  storage: 'fincom-debt-columns',
  columns: {
    debt: {title: 'Debt', weight: 23, least: 120, locked: true, role: 'name'},
    asOf: {title: 'As of', weight: 10, least: 62},
    minimum: {title: 'Minimum', weight: 12, least: 72, numeric: true},
    regular: {title: 'Regular payment', weight: 12, least: 72, numeric: true, hidden: true},
    apr: {title: 'APR', weight: 10, least: 66, numeric: true},
    balance: {title: 'Balance', weight: 31, least: 150, locked: true, role: 'amount'},
    promos: {title: 'Promos', weight: 10, least: 66},
    details: {title: 'Details', weight: 11, least: 84, role: 'action'},
  },
  sorts: {
    debt: row => row.name.toLowerCase(), asOf: row => latest(row).date ?? '', minimum: row => debtMinimum(row) ?? -1,
    regular: row => row.regular ?? -1, apr: row => row.apr ?? -1, balance: row => latest(row).amount ?? -Infinity,
    promos: row => openPromos(row).length,
  },
});

addTable('promos', {
  storage: 'fincom-promo-columns',
  columns: {
    offer: {title: 'Offer', weight: 22, least: 120, locked: true, role: 'name'},
    debt: {title: 'Debt', weight: 20, least: 90},
    apr: {title: 'Promo APR', weight: 14, least: 84, numeric: true},
    expires: {title: 'Expires', weight: 13, least: 84},
    remaining: {title: 'Remaining', weight: 13, least: 80, numeric: true},
    status: {title: 'Status', weight: 17, least: 100, role: 'status'},
    details: {title: 'Details', weight: 11, least: 84, role: 'action'},
  },
  sorts: {
    offer: row => row.name.toLowerCase(), debt: row => row.debt.toLowerCase(), apr: row => row.apr ?? -1,
    expires: row => row.expires ?? '9999', remaining: row => row.remaining ?? -1, status: row => promoState(row)[0],
  },
});

editors.debt = {
  fields: {
    minimum: {label: 'minimum', type: 'money'}, regular: {label: 'regular payment', type: 'money'}, apr: {label: 'APR', type: 'rate'},
  },
  find: id => getDebt(id),
  value: (row, field) => field === 'minimum' ? debtMinimum(row) : row[field],
  save: (row, field, value, control) => queueRowAction(control, 'quick-edit', {kind: 'debt', id: row.id, field, value},
    `${row.name} ${editors.debt.fields[field].label} saved.${field === 'apr' && value != null ? ' Confirm it against your statement.' : ''}`),
};

editors.promo = {
  fields: {
    apr: {label: 'promo APR', type: 'rate'}, expires: {label: 'expiration date', type: 'date'},
    remaining: {label: 'remaining balance', type: 'money'}, status: {label: 'status', type: 'choice', options: Object.entries(promoStatuses)},
  },
  find: id => allPromos().find(row => row.id === id),
  value: (row, field) => row[field],
  save: (row, field, value, control) => queueRowAction(control, 'quick-edit',
    {kind: 'promo', id: row.id, debt_id: row.debt_id, field, value}, `${row.name} ${editors.promo.fields[field].label} saved.`),
};

amountForms.balance = {save: saveBalance};

const debtMinimum = debt => debt.bill_id ? getBill(debt.bill_id)?.minimum ?? null : debt.minimum;
const openPromos = debt => debt.promos.filter(promo => promo.status !== 'closed');
const allPromos = () => view.state.debts.flatMap(debt =>
  debt.promos.map(promo => ({...promo, name: promo.label, debt: debt.name, debt_id: debt.id})));

function balanceCurrent(debt) {
  const {amount, date} = latest(debt);
  return amount != null && date >= dateShift(view.today, -balanceDays);
}

function debtPage() {
  const {debt} = view.dashboard;
  const all = [...view.state.debts].sort((a, b) =>
    (latest(b).amount ?? -Infinity) - (latest(a).amount ?? -Infinity) || a.name.localeCompare(b.name));
  const active = all.filter(row => row.active);
  const groups = {
    active, update: active.filter(row => !balanceCurrent(row)), cards: active.filter(row => row.kind === 'revolving'), all,
  };
  const current = active.length - groups.update.length;
  const oldest = active.map(row => latest(row).date).filter(Boolean).sort()[0];
  return heading('Debt tracker', 'Track statement balances, minimums, and promotional offers.',
    button('Add debt', 'debt', {symbol: 'plus', style: 'primary'})) +
    `<div class="work-page">
      <div class="panel mini-metrics">
        <div><span>Tracked revolving card debt</span><strong class="money">${debt.known ? money(debt.revolving) : '—'}</strong></div>
        <div><span>Cards with known balances</span><strong>${debt.known} of ${debt.known + debt.unknown}</strong></div>
        <div><span>Balance reduction across comparable cards</span><strong>${debt.comparable ? money(debt.change) : '—'}</strong></div>
      </div>
      <section class="panel table-panel section">
        ${panelHead('Accounts', 'Type a new balance and press Enter. Press Enter alone if it hasn’t changed.',
          `<div class="actions">${[['active', 'Active'], ['update', 'To update'], ['cards', 'Credit cards'], ['all', 'All']]
            .map(([key, title]) => filterButton(`${title} ${groups[key].length}`, 'debt-filter', key, debtFilter)).join('')}</div>`)}
        ${statusBar({
          title: !active.length ? 'No active debts' : current === active.length ? `All ${active.length} balances current` : `${current} of ${active.length} balances current`,
          detail: oldest ? `Oldest from ${dateLabel(oldest)}` : '', value: current, max: active.length, label: 'Balances current',
          controls: recordDateField('balance', 'Balances as of', 'Date to record on balances you save') + columnMenu('debts'),
        })}
        ${dataTable('debts', groups[debtFilter], debtRow, debtFilter === 'update' ? 'Every balance is current.' : 'No debts match this view.')}
      </section>
      ${promoPanel(debt.promos)}
    </div>`;
}

function debtRow(row) {
  const point = latest(row);
  const saved = row.active && balanceOn(row);
  const edit = (field, text) => row.active ? editCell('debt', row, field, text) : text;
  const confirm = row.active && row.apr != null && !row.apr_verified ? `<button type="button" class="button link small" data-command="confirm-apr"
    data-id="${h(row.id)}" title="Mark this APR as checked against your statement" aria-label="${h(`Confirm ${row.name} APR`)}"${
    quickPending.has(row.id) ? ' disabled' : ''}>Confirm</button>` : '';
  return {
    state: !row.active ? 'is-muted' : saved && !reopened.has(`balance:${row.id}`) ? 'is-done' : '',
    cells: {
      debt: () => accountCell(row.name, row.active ? kindNames[row.kind] : `${kindNames[row.kind]} · Archived`, row.id, 'debt'),
      asOf: () => point.date ? dateLabel(point.date) + (row.active && !balanceCurrent(row) ? '<div class="meta">Needs update</div>' : '') : '—',
      minimum: () => edit('minimum', money(debtMinimum(row))),
      regular: () => edit('regular', money(row.regular)),
      apr: () => edit('apr', apr(row.apr)) + confirm,
      balance: () => row.active ? balanceCell(row, saved) : `<strong class="money">${balanceLabel(point.amount)}</strong>`,
      promos: () => String(openPromos(row).length || '—'),
      details: () => button('Details', 'debt', {id: row.id, style: 'small', title: `Open ${row.name} details`}),
    },
  };
}

// The balance recorded on the chosen date, if there is one.
const balanceOn = debt => debt.history.find(point => point.date === recordDate('balance') && point.amount != null);

function balanceCell(row, saved) {
  const key = `balance:${row.id}`;
  if (saved && !reopened.has(key)) {
    const before = row.history.filter(point => point.date < saved.date && point.amount != null)
      .sort((a, b) => b.date.localeCompare(a.date))[0];
    const change = before ? saved.amount - before.amount : 0;
    return stampCell(key, {
      word: 'Updated', when: dateLabel(saved.date), style: 'saved', amount: saved.amount,
      note: change ? `${change < 0 ? 'Down' : 'Up'} ${money(Math.abs(change))}` : before ? 'No change' : '',
      actions: `<button type="button" class="button link small" data-command="reopen" data-id="${h(key)}"
        aria-label="${h(`Change ${row.name} balance`)}"${quickPending.has(row.id) ? ' disabled' : ''}>Change</button>`,
    });
  }
  return amountForm('balance', row, {
    suggested: (saved || latest(row)).amount, label: `${row.name} balance`, submit: 'Save', submitLabel: `Save ${row.name} balance`,
  });
}

function saveBalance(form, input, control) {
  const {id} = form.dataset;
  const row = getDebt(id);
  if (!row) return;
  const amount = parseSignedCents(input.value);
  if (amount == null || Number.isNaN(amount)) {
    refuseAmount(input, 'Enter a balance, such as 1250.00, or 0 if it’s paid off.');
    return;
  }
  const before = latest(row).amount;
  if (!confirmLarge(input, amount, before > 0 && amount > 5 * before && amount - before > 100000,
    `${money(amount)} is far above the last balance of ${money(before)} for ${row.name}. Save it again to confirm.`)) return;
  focusNextAmount(form, input);
  const date = recordDate('balance');
  const key = `balance:${id}`;
  queueRowAction(control, 'balance', {id, amount, date}, `${row.name}: ${money(amount)} as of ${dateLabel(date)}.`, () => {
    drafts.delete(key);
    reopened.delete(key);
    justSaved.add(key);
  });
}

// Promotional offers --------------------------------------------------------------------------------------------------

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
  const offers = allPromos();
  const open = offers.filter(promo => promo.status !== 'closed');
  const confirmed = open.filter(promo => promo.status === 'confirmed').length;
  const next = open.map(promo => promo.expires).filter(date => date >= view.today).sort()[0];
  const groups = {
    alerts: alerts.map(alert => offers.find(promo => promo.id === alert.id)),
    dismissed: open.filter(promo => promo.alert_dismissed), all: offers,
  };
  const alertIds = new Set(alerts.map(promo => promo.id));
  return `<section class="panel table-panel section">
    ${panelHead('Promo offers', 'Alerts are unverified offers, past dates, and offers ending within 90 days.',
      `<div class="actions">${[['alerts', 'Alerts'], ['dismissed', 'Dismissed'], ['all', 'All']]
        .map(([key, title]) => filterButton(`${title} ${groups[key].length}`, 'promo-filter', key, promoFilter)).join('')}</div>`)}
    ${statusBar({
      title: !open.length ? 'No open offers' : `${confirmed} of ${open.length} ${open.length === 1 ? 'offer' : 'offers'} confirmed`,
      detail: next ? `Next ends ${dateLabel(next, true)}` : '', value: confirmed, max: open.length, label: 'Offers confirmed',
      controls: columnMenu('promos'),
    })}
    ${dataTable('promos', groups[promoFilter], row => promoRow(row, alertIds.has(row.id)), {
      alerts: 'No promotional offers need review.', dismissed: 'No promo alerts dismissed.',
      all: 'Add a promotional offer from its debt account.'}[promoFilter])}
  </section>`;
}

function promoRow(row, alerting) {
  const id = `${row.debt_id},${row.id}`;
  const dismissed = row.alert_dismissed && row.status !== 'closed';
  const label = dismissed ? 'Restore alert' : 'Dismiss alert';
  const alertLink = dismissed || alerting ? button(label, dismissed ? 'promo-alert-restore' : 'promo-alert-dismiss', {
    id, style: 'link small', title: `${label} for ${row.name}`, disabled: quickPending.has(row.id),
  }) : '';
  return {
    state: row.status === 'closed' ? 'is-muted' : '',
    cells: {
      offer: () => accountCell(row.name, shownColumns(tables.promos).includes('debt') ? 'Promotional offer' : row.debt, id, 'promo'),
      debt: () => `<button type="button" class="click-name" data-command="debt" data-id="${h(row.debt_id)}">${h(row.debt)}</button>`,
      apr: () => editCell('promo', row, 'apr', apr(row.apr)),
      expires: () => editCell('promo', row, 'expires', row.expires ? dateLabel(row.expires, true) : null),
      remaining: () => editCell('promo', row, 'remaining', money(row.remaining)),
      status: () => editCell('promo', row, 'status', badge(...promoState(row))) + alertLink,
      details: () => button('Details', 'promo', {id, style: 'small', title: `Open ${row.name} details`}),
    },
  };
}

document.addEventListener('click', event => {
  const control = event.target.closest('[data-command="confirm-apr"]');
  const row = control && getDebt(control.dataset.id);
  if (row) queueRowAction(control, 'quick-edit', {kind: 'debt', id: row.id, field: 'apr_verified', value: true}, `${row.name} APR confirmed.`);
});
