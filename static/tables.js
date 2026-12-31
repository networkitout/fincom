'use strict';

// Working tables: the shared parts for pages where people change values in place. DESIGN.md has the rules for using them.
// Loads before the page files and app.js, and uses app.js helpers such as h(), money(), and queueRowAction().

const tables = {};        // Column tables by name. See addTable().
const editors = {};       // Click-to-edit fields by record kind: {fields, find(id), value(row, field), save(row, field, entry, control)}.
const amountForms = {};   // Amount boxes by kind: {save(form, input, control), skips(id)}.
const workPages = ['overview', 'bills', 'debt', 'spending', 'new-place'];

const drafts = new Map();     // Amounts typed but not saved, by "kind:id".
const reopened = new Set();   // Finished rows showing their amount box again, by "kind:id".
const justSaved = new Set();  // Rows whose stamp should animate on the next draw, by "kind:id".
const recordDates = {};       // Dates chosen for recording, by kind. Missing means today.
let editing = null;
let columnsOpen = null;
let pointerHeld = false;
let drawWaiting = false;
let restoringFocus = false;
let pressedInput = null;
let focusAfterSave = null;     // The cell to return to, because saving disables it for a moment.

// Columns -------------------------------------------------------------------------------------------------------------

// Columns: {title, weight, least, role, numeric, locked, hidden}. Weights are relative widths, and least is in pixels.
// Roles: name, amount, status, action, or field (the default). They decide how a column behaves when rows become cards.
function addTable(name, table) {
  tables[name] = table;
  table.layout = loadLayout(table);
}

function defaultLayout({columns}) {
  const entries = Object.entries(columns);
  return {
    order: entries.map(([key]) => key),
    hidden: entries.filter(([, column]) => column.hidden).map(([key]) => key),
    weights: Object.fromEntries(entries.map(([key, column]) => [key, column.weight])),
    sort: null,
  };
}

function loadLayout(table) {
  const layout = defaultLayout(table);
  try {
    const saved = JSON.parse(localStorage.getItem(table.storage));
    if (!saved) return layout;
    const known = layout.order;
    const order = [...new Set(saved.order)].filter(key => known.includes(key));
    layout.order = [...order, ...known.filter(key => !order.includes(key))];
    layout.hidden = saved.hidden.filter(key => known.includes(key) && !table.columns[key].locked);
    for (const key of known) {
      if (saved.weights[key] > 0 && Number.isFinite(saved.weights[key])) layout.weights[key] = saved.weights[key];
    }
    if (known.includes(saved.sort?.key)) layout.sort = {key: saved.sort.key, down: Boolean(saved.sort.down)};
  } catch {
    return defaultLayout(table);
  }
  return layout;
}

function saveLayout({storage, layout}) {
  try {
    localStorage.setItem(storage, JSON.stringify(layout));
  } catch {
    // The layout still works while this tab is open.
  }
}

const shownColumns = ({layout}) => layout.order.filter(key => !layout.hidden.includes(key));

function moveColumn(table, key, step) {
  const {order} = table.layout;
  const from = order.indexOf(key);
  const to = from + step;
  if (from < 0 || to < 0 || to >= order.length) return;
  [order[from], order[to]] = [order[to], order[from]];
  saveLayout(table);
  draw();
}

function sortTable(table, key) {
  const {sort} = table.layout;
  if (sort?.key !== key) table.layout.sort = {key, down: false};
  else table.layout.sort = sort.down ? null : {key, down: true};
  saveLayout(table);
  draw();
}

// The style attribute is blocked by the page's security policy, so widths are set through the DOM.
function sizeColumns(element) {
  const table = tables[element.dataset.table];
  const shown = shownColumns(table);
  const total = shown.reduce((sum, key) => sum + table.layout.weights[key], 0);
  shown.forEach((key, index) => {
    const share = 100 * table.layout.weights[key] / total;
    element.querySelectorAll('col')[index].style.width = share + '%';
    element.querySelector(`[data-grip="${key}"]`)?.setAttribute('aria-valuenow', Math.round(share));
  });
}

// Returns a function that moves the line between a column and the next one, so the table always fits its panel.
function columnResizer(grip) {
  const element = grip.closest('[data-table]');
  const table = tables[element.dataset.table];
  const {columns, layout} = table;
  const key = grip.dataset.grip;
  const shown = shownColumns(table);
  const next = shown[shown.indexOf(key) + 1];
  const widths = Object.fromEntries(shown.map(name =>
    [name, element.querySelector(`th[data-column="${name}"]`).getBoundingClientRect().width]));
  const weightPerPixel = shown.reduce((sum, name) => sum + layout.weights[name], 0) /
    Object.values(widths).reduce((sum, width) => sum + width, 0);
  return distance => {
    const pair = widths[key] + widths[next];
    const least = Math.min(columns[key].least, widths[key]);
    const most = pair - Math.min(columns[next].least, widths[next]);
    const width = Math.max(least, Math.min(most, widths[key] + distance));
    layout.weights[key] = width * weightPerPixel;
    layout.weights[next] = (pair - width) * weightPerPixel;
    sizeColumns(element);
  };
}

// Table ---------------------------------------------------------------------------------------------------------------

function sortedRows({sorts, layout: {sort}}, rows) {
  const value = sort && sorts[sort.key];
  if (!value) return rows;
  const direction = sort.down ? -1 : 1;
  return [...rows].sort((a, b) => {
    const [first, second] = [value(a), value(b)];
    return direction * (typeof first === 'number' ? first - second : first.localeCompare(second));
  });
}

// renderRow(row, shown) returns {state, cells}: a class for the row, and a function per column key that returns HTML.
function dataTable(name, rows, renderRow, empty = 'There are no items in this view.') {
  if (!rows.length) return `<div class="empty">${h(empty)}</div>`;
  const table = tables[name];
  const {columns, layout, sorts} = table;
  const shown = shownColumns(table);
  const headers = shown.map((key, index) => {
    const {title, numeric} = columns[key];
    const sort = layout.sort?.key === key ? (layout.sort.down ? 'descending' : 'ascending') : 'none';
    const label = !sorts[key] ? `<span class="sr-only">${title}</span>` :
      `<button type="button" class="sort-button" data-command="sort-table" data-id="${key}" data-key="sort:${name}:${key}"
        title="Sort by ${title.toLowerCase()}">${title}<span aria-hidden="true">${{ascending: ' ▲', descending: ' ▼', none: ''}[sort]}</span></button>`;
    const grip = index === shown.length - 1 ? '' : `<span class="column-grip" data-grip="${key}" data-key="grip:${name}:${key}" tabindex="0"
      role="separator" aria-orientation="vertical" aria-valuemin="0" aria-valuemax="100" aria-label="Resize ${title} column"
      title="Drag to resize. Double-click to reset all widths."></span>`;
    return `<th scope="col" data-column="${key}" class="${numeric ? 'numeric' : ''}" aria-sort="${sort}">${label}${grip}</th>`;
  }).join('');
  const body = sortedRows(table, rows).map(row => {
    const {state, cells} = renderRow(row, shown);
    return `<tr class="${state}">${shown.map(key => {
      const {title, numeric, role = 'field'} = columns[key];
      return `<td class="cell-${role}${numeric ? ' numeric money' : ''}" data-label="${title}">${cells[key]()}</td>`;
    }).join('')}</tr>`;
  }).join('');
  return `<div class="table-scroll"><table class="data-table" data-table="${name}">
    <colgroup>${shown.map(() => '<col>').join('')}</colgroup><thead><tr>${headers}</tr></thead><tbody>${body}</tbody></table></div>`;
}

function columnMenu(name) {
  const {columns, layout} = tables[name];
  const last = layout.order.length - 1;
  const choices = layout.order.map((key, index) => {
    const {title, locked} = columns[key];
    const mover = (step, symbol, word, end) => `<button type="button" class="button icon-only small" data-command="move-column"
      data-id="${key}" data-step="${step}" data-key="move:${name}:${key}:${step}" title="Move ${title} ${word}"
      aria-label="Move ${title} ${word}"${end ? ' disabled' : ''}>${icon(symbol)}</button>`;
    return `<div class="column-choice"><label class="check"><input type="checkbox" data-column-toggle="${key}" data-key="toggle:${name}:${key}"
      ${layout.hidden.includes(key) ? '' : 'checked'}${locked ? ' disabled' : ''}> ${title}</label>
      ${mover(-1, 'left', 'left', index === 0)}${mover(1, 'right', 'right', index === last)}</div>`;
  }).join('');
  return `<details class="column-menu" data-table="${name}"${columnsOpen === name ? ' open' : ''}>
    <summary class="button small" data-key="columns:${name}">Columns</summary>
    <div class="column-list">${choices}${button('Reset columns', 'reset-columns', {style: 'link small'})}</div></details>`;
}

// Status bar ----------------------------------------------------------------------------------------------------------

// title and detail are plain text. A full bar turns green.
function statusBar({title, note = '', detail = '', value, max, label, controls = ''}) {
  return `<div class="status-bar${max > 0 && value === max ? ' done' : ''}">
    <div class="status-progress">
      <div><strong>${h(title)}${note ? `<small> · ${h(note)}</small>` : ''}</strong><span class="money">${h(detail)}</span></div>
      <progress max="${Math.max(1, max)}" value="${value}" aria-label="${h(label)}"></progress>
    </div>${controls}</div>`;
}

const recordDate = kind => recordDates[kind] ?? view.today;

function recordDateField(kind, label, title) {
  return `<label class="record-date"><span>${h(label)}</span><input type="date" data-record-date="${kind}" data-key="date:${kind}" required
    value="${recordDate(kind)}" max="${view.today}" title="${h(title)}"></label>`;
}

// Amount box and stamp ------------------------------------------------------------------------------------------------

const centsText = cents => (cents / 100).toFixed(2);

// Cents, null for a blank entry, or NaN when the text isn't an amount.
function parseCents(text) {
  const clean = text.replace(/[$,\s]/g, '');
  if (!clean) return null;
  return /^(\d+\.?\d{0,2}|\.\d{1,2})$/.test(clean) ? Math.round(Number(clean) * 100) : NaN;
}

function parseSignedCents(text) {
  const clean = text.trim().replace(/^−/, '-');
  if (!clean.startsWith('-')) return parseCents(clean);
  return -(parseCents(clean.slice(1)) ?? NaN);
}

// suggested is in cents, or null for a blank box. submit is the button text. extra is HTML after the button.
function amountForm(kind, row, {suggested, label, submit, submitLabel, extra = ''}) {
  const key = `${kind}:${row.id}`;
  const value = drafts.get(key) ?? (suggested == null ? '' : centsText(suggested));
  return `<form class="amount-form" data-amount-form="${kind}" data-id="${h(row.id)}">
      <span class="amount-input"><span aria-hidden="true">$</span><input type="text" inputmode="decimal" autocomplete="off" placeholder="0.00"
        data-amount-input data-key="${h(`amount:${key}`)}" value="${h(value)}" aria-label="${h(label)}"></span>
      <button type="submit" class="button small amount-button" data-key="${h(`save:${key}`)}"
        aria-label="${h(submitLabel)}"${quickPending.has(row.id) ? ' disabled' : ''}>${icon('check')}${h(submit)}</button>${extra}</form>`;
}

// style: '' for done, 'assumed', or 'skipped'. actions is HTML for links beside the stamp.
function stampCell(key, {word, when = '', style = '', amount, actions = ''}) {
  return `<div class="stamp-cell"><span class="stamp ${style}${justSaved.has(key) ? ' fresh' : ''}"><b>${h(word)}</b>${when ? `<small>${h(when)}</small>` : ''}</span>
    <div><strong class="money">${money(amount)}</strong>${actions}</div></div>`;
}

const amountInputs = () => [...main.querySelectorAll('[data-amount-input]')];
const inputKey = input => `${input.form.dataset.amountForm}:${input.form.dataset.id}`;

function refuseAmount(input, message) {
  input.setCustomValidity(message);
  input.reportValidity();
}

// Enter moves on to the next row that needs an amount, so a whole list can be done from the keyboard.
function focusNextAmount(form, input) {
  if (!form.contains(document.activeElement)) return;
  const inputs = amountInputs();
  const next = inputs.slice(inputs.indexOf(input) + 1).find(({form: {dataset}}) =>
    dataset.amountForm === form.dataset.amountForm && !amountForms[dataset.amountForm].skips?.(dataset.id));
  next?.focus({preventScroll: document.activeElement !== input});
}

// Catches slips such as a missing decimal point. Returns true once the same amount is entered twice.
let largeAmount = null;
function confirmLarge(input, amount, isLarge, message) {
  const check = `${inputKey(input)}:${amount}`;
  if (!isLarge || largeAmount === check) {
    largeAmount = null;
    return true;
  }
  largeAmount = check;
  notify(message);
  input.focus();
  input.select();
  return false;
}

// Click-to-edit cells -------------------------------------------------------------------------------------------------

const entryTypes = {
  date: {input: 'type="date"', show: value => value ?? '', read: text => text || null},
  money: {input: 'type="text" inputmode="decimal"', show: value => value == null ? '' : centsText(value), read: parseCents,
    help: 'Enter an amount, such as 85.00.'},
  // A balance can be negative, which means the account has a credit.
  balance: {input: 'type="text" inputmode="text"', show: value => value == null ? '' : centsText(value), read: parseSignedCents,
    help: 'Enter a balance, such as 1250.00, or 0 if it’s paid off.'},
  rate: {input: 'type="text" inputmode="decimal"', show: value => value == null ? '' : centsText(value),
    read: text => parseCents(text.replace('%', '')), help: 'Enter a rate, such as 24.99.'},
  day: {input: 'type="text" inputmode="numeric"', show: value => value == null ? '' : String(value),
    read: text => !text.trim() ? null : /^\s*([1-9]|[12]\d|3[01])\s*$/.test(text) ? Number(text) : NaN, help: 'Enter a day from 1 to 31.'},
  choice: {show: value => value, read: text => text},
};

// shown is the HTML to display. Pass null when the record needs this value, to show an Add prompt instead.
function editCell(kind, row, field, shown) {
  const {label, type, options} = editors[kind].fields[field];
  if (editing?.kind === kind && editing.id === row.id && editing.field === field) {
    const attributes = `data-edit-input data-key="edit" aria-label="${h(`${row.name} ${label}`)}"`;
    return `<form class="cell-form" data-edit-cell>${type === 'choice' ?
      `<select ${attributes}>${options.map(([value, text]) =>
        `<option value="${h(value)}"${value === editing.value ? ' selected' : ''}>${h(text)}</option>`).join('')}</select>` :
      `<input ${attributes} value="${h(editing.value)}" autocomplete="off" ${entryTypes[type].input}>`}</form>`;
  }
  const spoken = shown == null || shown === '—' ? 'not set' : shown.replace(/<[^>]*>/g, '');
  return `<button type="button" class="cell-edit${shown == null ? ' missing' : ''}" data-command="edit-cell" data-kind="${kind}"
    data-id="${h(row.id)}" data-field="${field}" data-key="${h(`cell:${kind}:${row.id}:${field}`)}" title="Change the ${h(label)}"
    aria-label="${h(`Change ${row.name} ${label}`)}, ${spoken}"${quickPending.has(row.id) ? ' disabled' : ''}>${shown ?? 'Add'}</button>`;
}

const editedCell = ({kind, id, field}) => main.querySelector(`[data-key="${CSS.escape(`cell:${kind}:${id}:${field}`)}"]`);

function startEdit({kind, id, field}) {
  const editor = editors[kind];
  const row = editor.find(id);
  if (!row) return;
  const value = entryTypes[editor.fields[field].type].show(editor.value(row, field));
  editing = {kind, id, field, value, before: value};
  draw();
  const input = main.querySelector('[data-edit-input]');
  input?.focus();
  if (input?.type === 'text') input.select();
  else {
    try {
      input?.showPicker();
    } catch {
      // Typing works in browsers that won't open the calendar or list.
    }
  }
}

function endEdit(save, refocus) {
  if (!editing) return;
  const {kind, id, field, value, before} = editing;
  const editor = editors[kind];
  const cell = {kind, id, field};
  editing = null;
  if (workPages.includes(page)) draw();
  if (refocus) editedCell(cell)?.focus();
  const row = editor.find(id);
  // Pressing Enter on an unchanged value confirms it, for fields where that means something.
  if (!save || !row || (value === before && !(refocus && editor.fields[field].confirms))) return;
  const type = entryTypes[editor.fields[field].type];
  const entry = type.read(value);
  if (Number.isNaN(entry)) {
    notify(type.help);
    return;
  }
  if (refocus) focusAfterSave = cell;
  editor.save(row, field, entry, editedCell(cell) ?? document.createElement('button'));
}

// Redraws -------------------------------------------------------------------------------------------------------------
// Redraws happen after every save, so keep the cursor where it was and never replace a button that is being clicked.

function holdDraw() {
  if (!workPages.includes(page) || !pointerHeld) return false;
  drawWaiting = true;
  return true;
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

function finishDraw(restoreFocus) {
  main.querySelectorAll('table[data-table]').forEach(sizeColumns);
  restoreFocus();
  justSaved.clear();
  if (!focusAfterSave) return;
  const cell = editedCell(focusAfterSave);
  if (document.activeElement !== document.body) focusAfterSave = null;
  else if (cell && !cell.disabled) {
    cell.focus({preventScroll: true});
    focusAfterSave = null;
  }
}

// Events --------------------------------------------------------------------------------------------------------------

function tableCommand(control) {
  const {command, id, step} = control.dataset;
  const table = tables[control.closest('[data-table]')?.dataset.table];
  switch (command) {
    case 'edit-cell': startEdit(control.dataset); break;
    case 'sort-table': sortTable(table, id); break;
    case 'move-column': moveColumn(table, id, Number(step)); break;
    case 'reset-columns':
      table.layout = defaultLayout(table);
      saveLayout(table);
      draw();
      break;
    // data-id is "kind:id" of the row to open.
    case 'reopen':
      reopened.add(id);
      draw();
      main.querySelector(`[data-key="${CSS.escape(`amount:${id}`)}"]`)?.focus();
      break;
  }
}

document.addEventListener('click', event => {
  if (event.target === pressedInput) pressedInput.select();
  pressedInput = null;
  const inside = event.target.closest('.column-menu')?.dataset.table;
  const control = event.target.closest('[data-command]');
  if (control) tableCommand(control);
  for (const menu of main.querySelectorAll('.column-menu[open]')) {
    if (menu.dataset.table === inside) continue;
    if (columnsOpen === menu.dataset.table) columnsOpen = null;
    menu.removeAttribute('open');
  }
});
document.addEventListener('submit', event => {
  const form = event.target;
  if (form.matches('[data-amount-form]')) {
    event.preventDefault();
    if (quickPending.has(form.dataset.id)) return;
    amountForms[form.dataset.amountForm].save(form, form.querySelector('input'), form.querySelector('button'));
  } else if (form.matches('[data-edit-cell]')) {
    event.preventDefault();
    endEdit(true, true);
  }
});
document.addEventListener('input', event => {
  const input = event.target;
  if (input.matches('[data-amount-input]')) {
    input.setCustomValidity('');
    drafts.set(inputKey(input), input.value);
  } else if (input.matches('[data-edit-input]') && editing) {
    editing.value = input.value;
  }
});
document.addEventListener('change', event => {
  const control = event.target;
  if (control.matches('[data-record-date]')) {
    if (!control.reportValidity()) return;
    recordDates[control.dataset.recordDate] = control.value === view.today ? undefined : control.value;
  } else if (control.matches('[data-column-toggle]')) {
    const key = control.dataset.columnToggle;
    const table = tables[control.closest('[data-table]').dataset.table];
    table.layout.hidden = table.layout.hidden.filter(name => name !== key);
    if (!control.checked) table.layout.hidden.push(key);
    saveLayout(table);
    draw();
  } else if (control.matches('select[data-edit-input]')) {
    endEdit(true, true);
  }
});
document.addEventListener('focusin', event => {
  const input = event.target;
  if (!input.matches('[data-amount-input]') || restoringFocus) return;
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
  } else if (target.matches('[data-amount-input]') && ['ArrowDown', 'ArrowUp'].includes(event.key)) {
    event.preventDefault();
    const inputs = amountInputs();
    inputs[inputs.indexOf(target) + (event.key === 'ArrowDown' ? 1 : -1)]?.focus();
  } else if (target.matches('td .cell-edit') && ['ArrowDown', 'ArrowUp'].includes(event.key)) {
    // Move to the same column in the next row that can be edited.
    event.preventDefault();
    const index = target.closest('td').cellIndex;
    const step = event.key === 'ArrowDown' ? 'nextElementSibling' : 'previousElementSibling';
    let row = target.closest('tr')[step];
    while (row && !row.cells[index].querySelector('.cell-edit')) row = row[step];
    row?.cells[index].querySelector('.cell-edit').focus();
  } else if (target.matches('[data-amount-input]') && event.key === 'Escape') {
    const key = inputKey(target);
    drafts.delete(key);
    target.setCustomValidity('');
    if (reopened.delete(key)) {
      draw();
      return;
    }
    target.value = target.defaultValue;
    target.select();
  } else if (target.matches('[data-grip]') && ['ArrowLeft', 'ArrowRight'].includes(event.key)) {
    event.preventDefault();
    columnResizer(target)(event.key === 'ArrowRight' ? 16 : -16);
    saveLayout(tables[target.closest('[data-table]').dataset.table]);
  } else if (columnsOpen && event.key === 'Escape') {
    const menu = main.querySelector(`.column-menu[data-table="${columnsOpen}"]`);
    columnsOpen = null;
    menu?.removeAttribute('open');
    menu?.querySelector('summary').focus();
  }
});
document.addEventListener('toggle', event => {
  const menu = event.target;
  if (!menu.matches?.('.column-menu') || !menu.isConnected) return;
  if (menu.open) columnsOpen = menu.dataset.table;
  else if (columnsOpen === menu.dataset.table) columnsOpen = null;
}, true);
document.addEventListener('dblclick', event => {
  if (!event.target.matches('[data-grip]')) return;
  const element = event.target.closest('[data-table]');
  const table = tables[element.dataset.table];
  table.layout.weights = defaultLayout(table).weights;
  saveLayout(table);
  sizeColumns(element);
});
document.addEventListener('pointerdown', event => {
  pointerHeld = true;
  const grip = event.target.closest?.('[data-grip]');
  if (!grip || event.button !== 0) return;
  event.preventDefault();
  grip.setPointerCapture(event.pointerId);
  grip.classList.add('dragging');
  const resize = columnResizer(grip);
  const table = tables[grip.closest('[data-table]').dataset.table];
  const drag = move => resize(move.clientX - event.clientX);
  const finish = () => {
    grip.removeEventListener('pointermove', drag);
    grip.classList.remove('dragging');
    saveLayout(table);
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
