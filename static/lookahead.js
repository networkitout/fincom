'use strict';

// The shortfall warning on Overview: a banner with the next few paydays, and a pop-up when a new shortfall appears.

let causesOpen = false;
let announcing = null;              // The shortfalls in the open pop-up.
const announced = new Set();        // Pop-ups already shown, until the server has saved that.

const sumRow = (label, value) => `<div><dt>${h(label)}</dt><dd class="money">${value}</dd></div>`;

// The first pay period up to `payday` that counts budgets instead of usual spending, because trends start fresh by then.
// Each row's pay period begins on the payday of the row before it.
function budgetsFrom(payday) {
  const {date, ahead} = freshStart();
  const rows = ahead ? view.ahead.rows : [];
  return rows.find((row, index) => row.payday >= date && rows[index + 1]?.payday <= payday)?.payday;
}

// The sum behind a shortfall, in the order it happens.
function shortfallSum({payday, level, amount, available, income, bills, spending}) {
  const {clearing_count: count, uncleared} = view.cash;
  const account = view.state.settings.account;
  const mixed = level === 'usual' && budgetsFrom(payday);
  const once = !count ? 'now' : count === 1 && uncleared.length === 1 ? `once ${uncleared[0].name} clears` : `once ${plural(count, 'payment')} ${count === 1 ? 'clears' : 'clear'}`;
  return `<dl class="sum-list">
    ${sumRow(`In ${account} ${once}`, money(available))}
    ${income ? sumRow(`Pay before ${dateLabel(payday)}`, `+ ${money(income)}`) : ''}
    ${sumRow(`Bills due before ${dateLabel(payday)}`, `− ${money(bills)}`)}
    ${spending ? sumRow(mixed ? `Your usual spending, then your budgets from ${dateLabel(mixed)}` : level === 'usual' ? 'Your usual spending' : 'Your budgeted spending', `− ${money(spending)}`) : ''}
    ${sumRow('Short by', money(amount))}</dl>`;
}

function shortfallReason({level, spending}) {
  if (level === 'bills') return `Your bills alone come to more than ${view.state.settings.account} will hold.`;
  if (level === 'budgets') return `Your bills are covered, but not the ${money(spending)} you budgeted for spending as well.`;
  return 'At your usual spending. Your bills and budgets are covered until then.';
}

const soonerNote = sooner => sooner ? ` ${sooner.level === 'usual' ? 'At your usual spending' : 'If you spend what you budgeted'}, you’d be ${money(sooner.amount)} short even sooner, before ${dateLabel(sooner.payday)}.` : '';

function shortfallAdvice({before_spending: left, days, payday}) {
  if (!left) {
    return callout(`<p><strong>Your bills use everything in ${h(view.state.settings.account)}</strong></p>
      <p>Add money before you spend, or move a payment to a later payday.</p>`, 'amber');
  }
  if (left < 0) {
    return callout(`<p><strong>Your bills need ${money(-left)} more before ${dateLabel(payday)}</strong></p>
      <p>Add money to ${h(view.state.settings.account)}, or move a payment to a later payday.</p>`, 'amber');
  }
  const daily = Math.floor(left / days / 100) * 100;
  return callout(`<p><strong>To stay above zero, spend up to ${money(left)}</strong></p>
    <p>${daily ? `That’s about ${money(daily, true)} a day until ${dateLabel(payday)}.` : `That has to last until ${dateLabel(payday)}.`}</p>`, 'amber');
}

function shortfallCallout(short) {
  const {payday, amount, questions, likely} = short;
  const many = questions !== 1;
  const ask = questions ? `<div class="actions">${button(`Answer ${plural(questions, 'question')}`, 'shortfall-questions', {style: 'small'})}</div>` : '';
  const logged = `${plural(questions, 'payment')} you logged may have cleared already under another name`;
  if (questions && !likely) {
    return callout(`<p><strong>You may not be short before ${dateLabel(payday)}</strong></p>
      <p>${h(view.state.settings.account)} looks ${money(amount)} short, but ${logged}. Check ${many ? 'them' : 'it'} first.</p>${ask}`, 'amber', 'alert');
  }
  return callout(`<p><strong class="callout-title">${money(amount)} short before ${dateLabel(payday)}</strong></p>
    <p>${h(shortfallReason(short) + soonerNote(short.sooner))}${questions ? ` It could be less, because ${logged}.` : ''}</p>${ask}`, 'red', 'alert');
}

function shortfallPanel() {
  const {shortfall: short, rows, usual, budget} = view.ahead ?? {};
  if (!short) return '';
  const left = value => value < 0 ? `<strong class="warning-text">${money(-value)} short</strong>` : money(value);
  const extra = usual ? usual.amount - budget : 0;
  const {date: fresh, ahead: changes} = freshStart();
  const account = h(view.state.settings.account);
  const switched = usual && budgetsFrom(rows.at(-1).payday);
  const usualNote = !usual ? `When your bank has shown two full pay periods and at least 4 weeks of purchases from ${account}, this also shows where your usual spending leads.
      ${fresh && !changes ? `Only purchases since ${dateLabel(fresh, true)} count, because your trends started fresh then.` : ''}` :
    `Usual spending is the middle of your last ${usual.periods} pay periods. It leaves out bills, transfers, and card payments.
      ${switched ? `Your trends start fresh on ${dateLabel(fresh, true)}, so from ${dateLabel(switched)} on it counts your budgets instead.` : ''}
      <a href="#spending">See it on Spending</a>`;
  const headers = [['Payday'], ['If you keep to your budgets', 'numeric'], ...(usual ? [['At your usual spending', 'numeric']] : [])];
  return `<section class="panel shortfall-panel" aria-labelledby="ahead-title">
    ${shortfallCallout(short)}
    <h2 id="ahead-title">What’s left just before each payday</h2>
    ${gridTable(headers, rows.map(row => `<tr><td class="date-cell">${dateLabel(row.payday)}</td><td class="numeric money">${left(row.left_on_budget)}</td>
      ${usual ? `<td class="numeric money">${left(row.left_as_usual)}</td>` : ''}</tr>`).join(''), '')}
    <details class="shortfall-causes"${causesOpen ? ' open' : ''}><summary data-key="shortfall-causes">What’s causing it</summary>
      ${shortfallSum(short)}
      ${extra > 0 ? `<dl class="sum-list">
        ${sumRow('Usual spending each pay period', money(usual.amount))}
        ${sumRow('Your budgets for a pay period', `− ${money(budget)}`)}
        ${sumRow('Beyond your budgets', money(extra))}</dl>` : ''}
      <p class="cash-note">${usualNote}</p>
    </details></section>`;
}

// Interrupts once for each new shortfall, and never while someone is typing, saving, or able to undo.
function announceShortfall() {
  const main = view?.ahead?.shortfall;
  const short = main?.announce ? main : main?.sooner;
  if (page !== 'overview' || !short?.announce || dialog.open || quickPending.size || pointerHeld) return;
  if (!toast.hidden && toast.querySelector('[data-command="undo"]')) return;
  if (document.activeElement?.matches('input, select, textarea')) return;
  const key = `${short.payday} ${short.level} ${short.amount}`;
  if (announced.has(key)) return;
  announced.add(key);
  openDialog(`You could run short before ${dateLabel(short.payday)}`, `<div class="shortfall-dialog">
    <p class="shortfall-amount money">${money(short.amount)} short</p>
    <p class="subtext">${h(shortfallReason(short) + soonerNote(short.sooner))}</p>
    ${shortfallSum(short)}
    ${shortfallAdvice(short)}
    <div class="dialog-actions">${button('Got it', 'close')}${button('See what’s ahead', 'shortfall-ahead', {style: 'primary'})}</div></div>`);
  announcing = [main, main.sooner].filter(found => found?.announce).map(({payday, level, amount}) => ({payday, level, amount}));
}

// Closing the pop-up in any way counts as having seen it.
function shortfallSeen() {
  if (!announcing) return;
  const shown = announcing;
  announcing = null;
  // If this fails, the pop-up shows again next time, which is the safe way round.
  postBank('/api/bank/shortfall', {shown}).catch(() => {});
}

// The questions sit in Cash until payday, which only shows with the current pay period.
async function showQuestions() {
  if (!main.querySelector('.uncleared')) {
    selected = view.cash.index;
    await load();
  }
  const list = main.querySelector('.uncleared');
  if (!list) return;
  list.open = true;
  list.scrollIntoView({block: 'center'});
  list.querySelector('[data-command="likely-match"]')?.focus({preventScroll: true});
}

document.addEventListener('toggle', event => {
  if (event.target.matches?.('.shortfall-causes') && event.target.isConnected) causesOpen = event.target.open;
}, true);
document.addEventListener('click', event => {
  const command = event.target.closest('[data-command]')?.dataset.command;
  if (command === 'shortfall-ahead') {
    previousFocus = null;       // Closing would otherwise jump back to the row that was being edited.
    dialog.close();
    const causes = main.querySelector('.shortfall-causes');
    causes.open = true;
    main.querySelector('.shortfall-panel').scrollIntoView({block: 'center'});
    causes.querySelector('summary').focus({preventScroll: true});
  }
  if (command === 'shortfall-questions') showQuestions();
});
