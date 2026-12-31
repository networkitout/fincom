# FinCom design system

Read this before changing anything people see. Overview, the Bill directory, the Debt tracker, Spending, and New place follow it today. New pages and changes to older ones should too.

The code is the source of truth for how things work, and this file is the source of truth for how they should look and behave:

| What | Where |
| --- | --- |
| Colors, sizes, and component styles | `static/styles.css` |
| Working tables: columns, amount boxes, editing, stamps, keyboard | `static/tables.js` |
| Pages built on them | `static/billpay.js`, `static/directory.js`, `static/debts.js`, `static/spending.js`, `static/newplace.js` |
| Shortfall warning | `static/lookahead.js` |
| Headings, panels, buttons, badges, dialogs, messages | `static/app.js` |
| Signing in | `static/signin.js` |
| Rules a test can check | `tests/test_design_system.py` |

Words used here: **must** rules have no exceptions. **Should** rules can be broken for a reason worth writing down.

## Principles

1. **Work where you are.** Changing one value must not need a dialog. Show the value, and let people click it and type.
2. **One click or one key.** Count the steps for the most common task and remove one. Suggest the likely value so Enter accepts it.
3. **Make done look done.** Finishing something stamps the row. People should see what's left without reading.
4. **Undo instead of "Are you sure?"** Save right away and offer Undo. Ask first only when something is permanently lost, such as deleting a recurring bill, or looks like a typing slip.
5. **Never hide money.** When FinCom assumes something, such as a drafted autopay or a skipped bill, say so on the row and offer a way out.
6. **Same thing, same place.** Reuse a component before making one. A new pattern gets a section here first.

## Page layout

From top to bottom:

1. **Page heading:** `heading(title, description, actions)`. One sentence on what the page is for. Buttons that add things go here, and one of them is primary.
2. **Summary panel,** if totals help. Overview has its pay period card and **Cash until payday**, and the Debt tracker has `.mini-metrics`.
3. **Working panel:** `<section class="panel table-panel">`, holding in order a panel heading with filters on the right, a status bar, and a table. A page can have more than one.

Wrap everything below the heading in `<div class="work-page">`. It keeps the heading compact.

## Working tables

A working table is a list people act on. Use one for any list whose rows have values to change. Use `gridTable()` only for lists that are read and not changed.

### Columns

Register each table once with `addTable(name, {storage, columns, sorts})`.

- The **first** column must name the row, be locked, and have the role `name`. Build it with `accountCell()`. Clicking the name opens the row's dialog.
- The **last** column must be a **Details** button with the role `action`.
- A column with an amount box must be locked and have the role `amount`. One per table, and only where the next section allows one.
- Money columns must set `numeric: true`.
- Every column except Details must have a sort.
- People can show, hide, move, and resize columns. Add `columnMenu(name)` to the status bar, and never rename a `storage` key, because that loses their layout.
- Start with eight columns or fewer. Give the rest `hidden: true`.

| Role | Holds | On a narrow screen |
| --- | --- | --- |
| `name` | What the row is | Card title, full width |
| `field` (default) | A value | Labeled, two to a line |
| `amount` | The amount box or stamp | Full width, below the values |
| `status` | A badge | Below the amount box |
| `action` | Details | Hidden, because the name opens the same dialog |

Use the same column name for the same thing everywhere: **Due**, **Pay on**, **Minimum**, **Budgeted**, **Autopay**, **Funding**, **Balance**, **As of**, **APR**, **Status**, **Details**.

### Row states

| Class | Look | Use when |
| --- | --- | --- |
| `is-done` | Green tint, green left edge | The row's work is finished |
| `is-partial` | Amber left edge | Work has started |
| `is-muted` | Gray text | Skipped, closed, or archived |

### Status bar

`statusBar()` shows how far along the list is. The title is a count in words, such as "4 of 12 bills paid", and "All 12 bills paid" when finished. The bar turns green when it's full. Controls such as the recording date and the column menu go on its right.

Progress must be something people can finish. Leave out rows that need nothing, such as skipped bills.

### Filters

`filterButton()` pills with a count, such as **To pay 4**. The first pill is the default. Hide a pill whose count is zero if it only matters sometimes, such as Archived.

## Entering values

There are three ways to enter something. **Click to edit is the default.**

| Use | For | Built with |
| --- | --- | --- |
| **Click to edit** | Any value on a row, including balances | `editCell()` |
| **Amount box** | Recording something that just happened, such as a payment. Only Overview has one | `amountForm()` |
| **Dialog** | Adding a record, notes, and rarely changed settings | `openDialog()` and `form()` |

A dialog must never be the only way to change a value that's already shown in a working table. An amount box must never be used for a stored value, such as a balance or a budget, because it looks out of place beside values that are clicked to edit.

### Amount box

- Always visible on unfinished rows. Fill it with the likely answer, such as what's left to pay.
- Focusing it selects the text, so typing replaces it.
- The button says what happens: **Mark paid** or **Log**. It turns primary while the box has focus.
- Enter saves and moves to the next box. Up and down arrows move between boxes. Escape restores the suggestion.
- Zero must mean something sensible. It skips a bill.
- An amount that looks like a slip asks for a second Enter. Use `confirmLarge()`.
- After saving, replace the box with a stamp. Keep what people typed if the save fails.

### Click to edit

- Looks like plain text until pointed at or focused, then gets a dashed outline.
- Types: `money`, `balance` (can be negative), `rate`, `day`, `date`, and `choice`. Add a type to `entryTypes` rather than parsing in a page.
- Enter or clicking away saves. Escape cancels. A choice or calendar opens by itself, and picking a choice saves.
- Focus returns to the value afterward. Up and down arrows move to the same column in the next row.
- If confirming an unchanged value means something, such as a balance that's still right today, set `confirms: true`. Enter then saves it, and clicking away doesn't.
- When a record needs a value to work, pass `null` to show an amber **Add**. Show "—" for a value that's just empty.
- Finished and archived rows show plain text.

### Recording date

When saved values carry a date, put one `recordDateField()` in the status bar instead of a date on every row. It starts at today and never allows a future date.

### Stamps

`stampCell()` replaces the amount box on a finished row. It shows the word, the date, the amount, and one way back.

| Style | Word | Look | Way back |
| --- | --- | --- | --- |
| (none) | Paid, Spent, Closed | Large, green, double outline | Undo or Reopen |
| `assumed` | Autopay | Small, green, dashed outline | Details |
| `skipped` | Skipped | Gray, single outline | Undo or Pay anyway |

Dashed means FinCom assumed it. Only a stamp the person just caused animates.

### Bank matches

When the bank shows something about a row, put one `.bank-match` note under the amount box or stamp, built by `bankNote()`.

- **Payment found:** green text with the amount, the date, and the bank's own description, so people can judge the match. On an unpaid row the amount box is already filled with the bank's amount, and **Mark paid** confirms it with the bank's date. A dashed Autopay stamp gets a **Confirm** button. **Not this bill** always sits beside it.
- **Draft not seen:** amber text under the Autopay stamp, with **It was paid**, **Paid from another account**, and **It didn’t draft**.
- **Purchases for an expense:** green text with the total, the latest date, how many, and where, built by `spendingNote()`. The amount box holds only what isn't logged yet. A spent budget has a stamp and no box, so it gets a **Log** button with the amount.
- **Extra deposit:** a `.hero-note` line in the payment window, built by `depositNotes()`, with **Count it** and **Leave out**. A counted deposit stays visible as "Includes $…", with **Don’t count it**, so the total always explains itself.
- **Logged payment under another name:** the same note inside its row in `unclearedList()`, built by `likelyMatch()`. It asks "Could this be it?", with **Yes, that’s it** and **No**, and opens the list. Apart from a check or spending logged on an expense, an equal amount is never enough to clear a payment without asking.
- FinCom must never mark a bill paid, log spending, or count a deposit from a match by itself.
- When matches belong to rows the list isn't showing, say how many and where in a `.budget-line` under the status bar, with **Show**.

### Sorting

When the person sorts many records once, as with payees on Spending, use a working table with one click-to-edit `choice`.

- Start on a **To sort** filter with the largest amounts first, and show 12 rows with **Show all** below them.
- A sorted row leaves the list, and focus moves to the row that takes its place.
- Show "Not sorted" as plain text. It's a choice and not a gap, so it isn't an amber **Add**.
- When FinCom recognizes a record, put one `link small` button under "Not sorted" that names the answer, such as **Use Dining**. One `.budget-line` above the table accepts them all. A suggestion never saves itself or counts in a total.
- An exception to a sorted record, such as one purchase, is changed in the record's dialog. Its first choice is **Same as payee**.
- What sorting makes possible, such as an average, goes above the table in a `.budget-line` with its one action.

### Totals by category

`categoryPanel()` on Spending answers "how much, on what, from where". The dates are filter pills in the panel heading, and the account is a labeled choice in the status bar. Both apply to the whole table. The status bar gives the total and how much of it isn't sorted.

- Largest first, with **Not sorted** always last and muted. Its button is **Sort**, which goes to the payees.
- A budget is scaled to the dates shown, with "over" in amber or "left" below it. Past dates say "under". Show no budget when only one account is chosen, because the rest of the spending is hidden.
- Say what is left out of a total and why, in the panel note.

### One value in two places

When two records share a value, such as a debt and its bill, show the same value in both and save it once. Never keep two copies that can drift.

- If older data already disagrees, FinCom doesn't choose. A `.budget-line` names both values, with a **Use $…** link for each.
- If one saved payment differs from its bill, `billAmountsNote()` puts a `.budget-offer` under the amount box: what the bill says, **Use $…**, and **Keep $…**.

### Balances with nothing planned

`balanceFlags()` shows a `.budget-line` on Overview and the Debt tracker for a card that owes money with nothing planned: "Card: $… owed, nothing planned". It states the fact and doesn't call it a mistake, because nothing may be due. It always offers both answers, **Plan a payoff** and **Nothing due**.

### Money from another account

A payment from another account settles its bill, but it doesn't use up the paycheck or the spending account. `sourceButton()` says so on one payment and takes it back, in `unclearedList()` and in the payment history. The bill's row says "Paid from another account" under the stamp, or how much came from there when it's only part, because the pay period total leaves the money out.

`fundingOffers()` then asks once, in a `.budget-line`, whether the bill is always paid that way: **Yes, from now on** and **No, just this time**. An answer about one payment must never change a bill without asking. After an answer, `focusAfterAnswer()` moves the keyboard on, because the button is gone.

### Surprises

Something FinCom noticed that no row on the page stands for goes in the **Surprises** panel on Spending, as an `.insight` card. The heading says what happened, with the amount. The line below gives the evidence: the amounts, the dates, and the account. It has at most one action and a way to dismiss it for good. Overview only says how many there are, in a `.budget-line` with a link. Show nothing that is only a guess, because a false alarm makes people ignore the next one.

### Cash until payday

`cashPanel()` on Overview uses `.mini-metrics` as a sum that reads left to right: the balance, what's still to come off it, and what's left. Every amount that changes the answer gets its own figure. A badge gives the verdict in words. Anything left out of the sum is named in the note below it. An old balance shows no answer, only a way to update it. Payments the bank hasn't shown are listed in `unclearedList()`, each with **It cleared** and **Paid from another account**. The list opens by itself when one is late or has a possible match. An unpaid one-time item from an earlier pay period gets a `.budget-line` with **Show**.

### Shortfall warning

`shortfallPanel()` sits above everything else on Overview for as long as the spending account is heading below zero in the next four paydays. It's the only thing in FinCom that may interrupt.

- **Banner:** a `.callout` that names the amount and the payday. It's red, and it says how certain the shortfall is: the bills alone don't fit, the bills and budgets don't fit, or only usual spending doesn't.
- **Which one:** the most certain shortfall, and the earliest payday if several are equally certain. When another one comes sooner, the same sentence names it. A less certain shortfall must never hide a more certain one.
- **Look ahead:** a short table of what's left just before each payday, with **If you keep to your budgets** beside **At your usual spending**. Keep a plan and a habit in separate columns, and never add them into one number. A negative amount says "short" in words.
- **What’s causing it:** a `.sum-list` that adds up to the shortfall, then what usual spending comes to beyond the budgets. Any `.sum-list` must add up line by line.
- **Pop-up:** `announceShortfall()` opens once for each new shortfall. It opens again for the same payday only if the shortfall becomes more certain, or grows by both $100 and a quarter at the same level. It must never open while someone is typing or saving, while an Undo is on screen, or while another dialog is open. It ends with one thing to do, such as how much is safe to spend. The server remembers what was shown, because amounts don't go in the browser's storage.
- **Questions first:** when logged payments may have cleared under another name, there's no pop-up until they're answered. If those payments could explain the whole shortfall, the banner is amber and asks about them.

### Trying things out

New place is a plan beside the real one. Use the same pattern for any page where people try amounts that must not change their records.

- The heading says that nothing here changes the real records, and so does the message after changing a row that stands for one.
- The answer comes first, in `.mini-metrics`, with the value people try most beside it. That value is clicked to edit and keeps a dashed outline, because nothing around it looks editable.
- The sum behind the answer is a `gridTable()` that adds up line by line. Everyday spending is what's budgeted, and the note under the sum says so. Totals use `.total-row`.
- Show today's amount and the tried amount in separate columns. A changed amount gets **Use today’s** below it, and clearing it does the same.
- When FinCom guesses an answer that's likely to be wrong, the row gets **Confirm**, and the status bar counts how many are checked. Changing the row counts as checking it.
- A missing amount is counted in a `.budget-line`, which says which way the answer will move. It's never treated as zero without saying so. An unknown balance gives no verdict, only what's needed and a way to update it.
- Common additions are `link small` buttons in a `.budget-line`. Each adds a row in one click and moves the cursor to its amount.

### Starting trends fresh

A trend is anything FinCom works out from past purchases to say what's normal: averages, suggested budgets, and usual spending. `freshStart()` gives the date the person's trends begin again.

- A trend must not mix purchases from before and after that date. Until there's enough since, say so and name the date.
- While the date is ahead, use budgets for pay periods that begin on or after it, and say so beside the numbers.
- Facts keep the full history: lists of purchases, category totals, and surprises.

### Linking outside accounts

When records from another service feed FinCom accounts, as in Bank sync, show one row per outside account: its name and latest figure on the left, the FinCom account to fill in on the right, and a line saying exactly what FinCom will record. Update that line as choices change, and save all the links with one button.

An unlinked row offers **Create account**, for when FinCom has nothing to link it to. It opens a dialog with the likely name and type filled in and the same line saying what will be recorded. Creating, linking, and recording are one change with one Undo. Keep choices on other rows that haven't been saved.

### Consolidation review

When recording several loan-funded payments, use one dialog with a fieldset for each card. Show the remaining balance on each card and keep the unused proceeds visible in the total. Review the complete batch before saving it. Reuse the same read-only receipt in Debt tracker and Overview. Keep the change together for Undo so that a single payment cannot be removed independently from the funding record.

## Other components

- **Buttons:** one `primary` per page heading. `small` inside panels. `link` for secondary actions in a row. `danger` only for permanent deletion. The label starts with a verb, and the title names the record, such as "Skip Electric", because screen readers read it alone.
- **Badges:** `badge(text, tone)`. Green is fine, amber needs attention, red is overdue or failed, and no tone is neutral. Never rely on the color alone.
- **Messages:** `notify()` at the bottom left, clear of the amount column. Say what was saved, and what it means if that isn't obvious: "Electric: $85.00 marked paid. That's $15.00 under budget."
- **Callouts:** for something to decide or fix, not for tips. Amber is for attention, and red only for money that will run short.
- **Reminders:** something due for the whole workspace, such as a backup, is one amber callout under the Overview heading, with the action and a **Not now** link that hides it for 14 days in that browser. Settings shows the same status all the time.
- **Empty lists:** say what goes there and how to add it, or that nothing needs doing.
- **Icons:** from the `icons` list in `app.js`, always beside a word unless the meaning is universal, such as an arrow or close.

## Saving

- Row changes must go through `queueRowAction()`. It saves one change at a time, disables the control, keeps the version history, and offers Undo.
- The server must check every value. Add the field to `QUICK_FIELDS` in `fincom/data.py` so an edit in place gets the same checks as its dialog.
- Escape everything people typed with `h()` before it goes into HTML.
- Inline `style` attributes and event handlers are blocked by the security policy and fail silently. Use a class, or set the style through the DOM.

## Signing in

- The server answers 401 to anyone who isn't signed in, and `readJson()` then shows the sign-in page. New requests must use `readJson()`.
- Every new address under `/api` is private unless it's added above the sign-in check in `fincom/__main__.py`. Keep it that way.
- The sign-in page is one panel with no navigation. It says nothing about the workspace, not even whether there's data in it.
- Don't write account names, amounts, or passwords into addresses, the browser's storage, or the server log.
- Wrapping a command people type in `<pre class="command">` lets one click select all of it.
- A key FinCom creates, such as the connector key, is shown once in a dialog, in `<pre class="command">`, with a line saying it won't be shown again. Store only its hash, and say in the panel what it opens and when it was last used.

## Writing

- Plain, short, and specific. Sentence case everywhere.
- Name the thing and the amount: "Enter an amount, such as 85.00." and not "Invalid input."
- Errors say how to fix the problem and don't apologize.
- Dates read "Dec 11", or "Dec 11, 2026" when the year matters. Money always shows cents, except in charts.

## Accessibility

- Everything must work from the keyboard, with a visible focus ring.
- Every control needs a name that makes sense alone. Pass one to `amountForm()` and the rest.
- Text must have a contrast of at least 4.5 to 1 in both themes.
- Redraws must not lose focus. Give anything focusable in a table a unique `data-key`.
- Animation must be short and respect reduced motion.

## Small screens

Tables respond to their panel's width, not the screen's. Below 880px buttons drop their icons, and below 700px rows become cards. Nothing may scroll sideways. Amount boxes on cards are 42px tall for thumbs. Check every change at 1280, 1024, and 375 wide, in both themes.

## Tokens

New styles must use these instead of literal values. Every color has a light and a dark value.

| Color | Use for |
| --- | --- |
| `--ink`, `--muted`, `--faint` | Main text, secondary text, and chart lines that should recede. `--faint` isn't for text |
| `--paper`, `--surface`, `--inset`, `--raised` | Page, panels, table and input backgrounds, hover and header backgrounds |
| `--border`, `--focus` | Lines, focus rings |
| `--nav` | Sidebar |
| `--accent`, `--accent-dark`, `--accent-light` | Outlines and highlights, links and accent text, accent backgrounds |
| `--primary`, `--primary-hover`, `--on-primary` | The main button and its text |
| `--green`, `--green-light` | Fine or finished |
| `--amber`, `--amber-light` | Needs attention |
| `--red`, `--red-light` | Overdue, failed, or destructive |
| `--stamp`, `--done-row` | Finished stamps and rows |
| `--edit-hover` | A click-to-edit value being pointed at |
| `--track`, `--bar` | Progress bars |
| `--series-avalanche`, `--series-snowball`, `--series-promo`, `--series-minimums` | Payoff chart lines only. Checked for color blindness |

| Size | Value | Use for |
| --- | --- | --- |
| `--text-xs` | 11px | Second lines, labels on cards |
| `--text-sm` | 12px | Notes, small buttons |
| `--text-md` | 13px | Table text, body |
| `--text-lg` | 15px | Status bar titles |
| `--text-xl` | 17px | Panel headings |
| `--space-1`, `--space-2`, `--space-3`, `--space-4`, `--space-5` | 4, 8, 12, 16, 20px | Gaps and padding |
| `--radius-sm`, `--radius-md`, `--radius-lg` | 5, 7, 11px | Badges and cells, buttons and inputs, panels |
| `--control`, `--control-touch` | 34, 42px | Height of controls in a row, and on cards |
| `--shadow-menu` | | Menus that float over the page |

Numbers that line up use `.money`, which makes digits the same width.

## Adding a working table

1. Register the columns with `addTable()` in the page's own script. Load it after `tables.js` and before `app.js`, and add it to `FILES` in `fincom/__main__.py`.
2. Add the page to `workPages` in `tables.js`.
3. Describe its editable fields in `editors`, and its amount box in `amountForms` if it has one.
4. Write a row function that returns `{state, cells}`, and draw it with `dataTable()`.
5. Add server checks and tests for anything new it saves.
6. Run `python3 -m unittest discover -s tests`. Then try it with the keyboard alone, at all three widths, in both themes.

`static/directory.js` is the smallest example, `static/debts.js` has two tables, and `static/billpay.js` has an amount box.

## Not yet converted

- Future income, Payoff plan, Settings, and Insights still use `gridTable()` and edit in dialogs.
- Some older styles have literal colors and sizes. Replace them with tokens when you change those rules, and lower `OLD_LITERAL_COLORS` in the test.
