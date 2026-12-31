# FinCom

FinCom is a local Financial Command Center for planning bills by payday, tracking balances, and preparing debt payoff strategies.

## Run with Docker Compose

```sh
git clone https://github.com/networkitout/fincom.git
cd fincom
docker compose up -d --build --wait
```

Set a password, then open [http://localhost:8080](http://localhost:8080) and sign in:

```sh
docker compose exec fincom python -m fincom --set-password
```

To open FinCom from other devices on your network, see [Run FinCom on a Linux server](SERVER.md).

On a phone, add FinCom to the home screen so it opens full screen with its own icon: in Safari on iPhone, tap **Share → Add to Home Screen**; in Chrome on Android, open the menu and choose **Add to Home screen**.

A new FinCom starts empty, with no bills, accounts, or balances. Choose **Set up paydays** to enter your payday schedule and paycheck, then add bills in **Bill directory** and accounts in **Debt tracker**.

To bring in existing records instead, choose **Restore from backup** for a FinCom backup, or **Import workbook** for an Excel workbook that uses FinCom’s tabs and headings: Bill Directory, Paycheck Plan, Debt Tracker, Balance History, Action Log, and Guide & Settings. The importer preserves the workbook’s dated payment plans and balance history. It also carries over unpaid and unverified items for review. Import is available before the first saved change.

Compose makes the web app available only on the computer running it, unless you set `FINCOM_BIND`, and stores the SQLite database in the `fincom-data` named volume. FinCom is single-user, with one password. The app reads and writes your data locally. Strategy downloads go to your browser. Workbooks, statements, backups, and local databases are excluded from the Docker build context and from Git.

### Signing in

Use at least 12 characters, with three of these: lowercase letters, uppercase letters, numbers, and symbols. Each device stays signed in for 7 days. Ten wrong passwords pause sign-in for 15 minutes, and devices already signed in keep working. **Settings → Sign-in** changes the password, signs out this device or all the others, and lists recent sign-ins and wrong passwords. Addresses in that list are the ones FinCom sees, which in Docker can be Docker's own.

**Forgot your password?** Run the command above again. It replaces the password, ends a pause, and signs out every device.

FinCom keeps a scrambled copy of the password in its own file beside the database, such as `fincom.auth.sqlite3`. Backups don't include it, so a restore never changes how you sign in, and moving to a new computer means setting a password there.

FinCom uses plain HTTP, which doesn't hide your password or finances from someone able to capture traffic on your network. If you put FinCom behind an HTTPS proxy that passes along the original host name, set `FINCOM_HTTPS=on` so browsers only send the sign-in cookie over HTTPS. Leave it unset otherwise, because most browsers won't sign in without HTTPS when it's on.

### Other settings

Put settings in a file named `.env`. [.env.example](.env.example) lists them all. `FINCOM_PORT` changes the port from 8080, `FINCOM_BACKUP_REMINDER_DAYS` changes how often FinCom reminds you to download a backup, and `FINCOM_TIMEZONE` changes the time zone from `America/New_York`. `FINCOM_BIND=0.0.0.0` lets other devices on your network reach FinCom. FinCom answers to `localhost` and any private IP address. List other names in `FINCOM_ALLOWED_HOSTS`.

## Plan by payday

- **Overview** opens on the next payday, or today when it is payday. Use the arrows or choose a bar in **Paycheck outlook** to review another period. December 11 through December 24 belongs to the December 11 deposit. December 25 begins the following period. **Edit payday** lets you enter an early or late deposit for an individual check.
- **Cash until payday** on Overview takes your spending account balance, subtracts the bills and budgets still unpaid before your next paycheck, and shows what's left. It warns you when that's below zero or below the cash floor in **Settings**. It works with a balance you enter yourself, up to 7 days old. With bank sync, a payment you logged counts against the balance until the bank shows it, and an autopay draft does for up to 10 days. On payday, the deposit is added until it arrives, for up to 2 days. A balance you type on payday or later, after the last bank sync, is taken to include it. FinCom knows your paycheck by who sent it on earlier paydays, so money moved from savings near payday isn't mistaken for it. Unpaid bills from earlier pay periods are mentioned but not subtracted, except one-time items. A bill with no minimum counts as unpaid until it's paid in full.
- **Bill directory** holds recurring due days, preferred payment days, statement minimums, and typical amounts. An undetermined contractual date can use a planned day. A due day of 29, 30, or 31 falls on the last day in shorter months.
  Click a due day, payment day, minimum, budget, autopay, or funding value to change it in place. Changes apply from the current pay period forward, and finished pay periods stay as they were. If a new due day has already passed in a finished pay period, this month's payment keeps its old date. Unpaid payments saved for those pay periods follow the bill. If you changed a payment's amounts yourself, only its funding follows. If a saved payment still differs from its bill, its row on **Overview** offers **Use …** and **Keep …**. An amber **Add** marks a detail FinCom needs before it can plan the bill. **Details** has notes, archiving, and how often an expense repeats.
  **Funding** says what pays the bill. **This paycheck** counts it against your spending account. **Another account** is for a bill you pay from a different account of yours: it leaves your paycheck and cash totals, and its card stays in **Debt tracker** and **Payoff plan**. FinCom can only find its payments at the bank if the bill's debt is linked to a bank account. **Paid separately** is for something someone else pays, or a charge on a card you already pay, and its debt isn't tracked in your totals. **Payroll deduction** never reaches your account.
- **Recurring expenses** in the bill directory budget a monthly amount on a chosen day or repeat every two weeks or three calendar months from a first planned date. That date can be earlier in the current pay period. Quarterly expenses use the last day of shorter months when needed. FinCom assigns each occurrence to the paycheck window containing that date. Log actual spending from Overview, or close an occurrence to release its unused budget. Each occurrence starts with its own budget.
- To delete a recurring bill or expense, open its editor in the bill directory and confirm deletion. This removes the recurrence and upcoming unpaid plans. Saved past entries and logged payments stay in the schedule. Linked accounts stay in the debt tracker with their statement minimums.
- **Payments** are recorded on Overview or from a bill's **Details** dialog. The budget covers the higher of the planned amount and the recorded minimum. It keeps unpaid portions of planned amounts visible when you log partial payments. A workbook plan and an actual payment remain distinct, and entries funded elsewhere are excluded from the spending-account total.
  A bill set to **Autopay: Yes** counts as paid for its planned amount once its date passes, unless you log a payment for it. If a draft fails, open **Details** and set the plan's status to **Needs verification**: FinCom then treats it as unpaid again.
- **Pay bills from Overview.** Each unpaid row has an amount box filled with what's left to pay. Type what you paid and press Enter, or click **Mark paid**. Enter moves to the next unpaid bill, and the up and down arrows move between amounts. **Paid on** sets the date recorded on those payments. A paid row gets a **PAID** stamp, and **Undo** removes that payment. FinCom only records payments; it doesn't send money.
  Paying less than planned still marks the bill paid when it covers the recorded minimum, and releases the difference. Below the minimum, the bill stays open as **Partial**. Raising the plan later reopens it.
  When the amount differs from the plan, the row offers **Use … from now on**. Accepting updates the recurring bill or expense and its upcoming unpaid plans, never below a recorded minimum. **Keep** leaves the budget alone. The offer lasts 14 days. It doesn't appear for one-time items or for a due date split across several plans.
  When nothing is due, click **Skip** or enter 0. That settles the bill for this occurrence without recording a payment, and **Undo** reopens it. FinCom skips a bill by itself when its plan and minimum are $0, or when the linked debt's latest balance is $0 or less. A zero balance covers due dates up to 31 days after it was recorded, so update it in **Debt tracker** each month. An autopay bill isn't skipped when its draft may be what paid the account off. A $0 plan on an account that owes money isn't skipped. **Pay anyway** reopens the amount box.
  An amount more than five times the plan needs a second **Mark paid** to confirm. For recurring expenses, **Log** records spending and **Done spending** releases the rest of the budget.
  Click a due date, payment date, minimum, or budgeted amount to change it for that occurrence. Enter saves and Escape cancels. Click a column heading to sort, or drag the line beside it to resize. **Columns** shows, hides, and reorders columns. FinCom remembers the arrangement in that browser.
- Use **Settings → Bill verification** for missing recurring bill details, flagged payment plans, and outstanding minimums. The list identifies the bill and date. A minimum more than 45 days past due with nothing logged, verified, or flagged leaves the list and is counted in a note instead. **Verify plan** confirms the saved plan for that occurrence. Routine future estimates need no verification. Statement follow-ups live in **Insights**.
- **Remove plan** in Bill verification or payment details cancels one dated occurrence and releases its unpaid amount. Logged payments still count. Restore an occurrence under **Settings → Bill verification → Removed plans**. Archiving a recurring bill pauses its upcoming plans. Reactivating it resumes future occurrences.
- **Debt tracker** stores standard APRs, separately tracked promotional offers, and dated balance snapshots. A debt linked to a bill shares its minimum and regular payment with that bill, so changing either one changes both. If an older workspace has two different regular payments, a line above the table asks which one is right. Enter other savings and cash balances in **Settings**.
  Click a balance, minimum, or APR to change it. Start a balance with a minus sign for a credit. If a balance hasn't changed, click it and press Enter to record it again. **Balances as of** sets the date recorded, and a balance counts as current for 31 days. The up and down arrows move between accounts. A new APR stays flagged until you click **Confirm**.
  In an account editor, **Set to $0** records a confirmed zero balance and **Mark unknown** flags a missing balance. Click **Save** to apply the change. Balance edits default to today. For debt and other cash accounts, each date has one snapshot and earlier dates remain in history.
  In **Promo offers**, click an APR, expiration, balance, or status to change it. **Dismiss alert** hides the reminder while retaining the offer, and **Dismissed** lets you restore it. Editing the offer's financial terms or status resets its dismissal. Closed offers remain visible under **All offers**.
- **Debt tracker → Consolidate debt** records posted payments from a new or existing installment loan. Select the loan, enter the original principal and any fee withheld from the proceeds, and add the cards paid on the same date. Confirm the balance just before each payment, including any charges since the last snapshot. A new loan creates a linked monthly paycheck bill starting on the first payment date. Selecting an existing loan keeps its tracked balance and reuses its linked bill.
  **Review consolidation** previews the card balances, proceeds left, monthly budget change, and four pay periods starting with the current one. **Record consolidation** saves everything together. Use **Undo** immediately or **Settings → Version history** to revert the workspace to before the change. FinCom records the transfer without sending money.
  Full payoffs zero the regular payment, minimum, and linked recurring budget. Partial payoffs keep the card budget in place until you confirm the next statement. Check the next statement for interest and new charges. A new snapshot on the same date replaces the previous one. The receipt keeps the starting balance you entered.
  Open **Consolidation history** for receipts or to record additional payments from the same proceeds. The monthly comparison uses the budgets released on fully paid cards less the loan payment. Each receipt shows the incremental change to your plan when saved. Loan-funded payments appear under **Overview → Other funding** in their posting period. Do not enter them again as one-time items or paycheck payments.
- **Future income** compares lower and higher annual contract and bonus estimates against your tracked revolving principal. Enter optional gross salary for a salary-based bonus, estimate cash after taxes and costs, and choose the share for debt. The source editor previews the dollars for debt and the cash you keep. You can also edit your regular extra-payment budget here.
  The **Payment schedule** shows each active source’s gross income and planned debt payment per deposit, including sources awaiting a date. Choose **Add date** to schedule a deposit, or select a date to edit it. Set a **Balance target** and deadline to see the extra needed per paycheck and any remaining gap at your current pace. The target uses the lower allocation on each dated deposit through the deadline. The annual comparison uses the yearly payment counts independently. Both start from the latest card balances, deduct linked payments logged or assumed by autopay after each snapshot date, then apply the unpaid portions of scheduled card bills through the forecast horizon. Each card’s regular payments are capped at its remaining balance. A same-day snapshot is treated as including that day’s logged payments. Projections assume on-time payments and show balances before interest, fees, and new charges. Expected deposits stay outside the bill budget.
- **Payoff plan** compares avalanche (highest APR first), snowball (smallest balance first), and promo deadline (clear each promo balance before it ends, then highest APR) against paying minimums only. Avalanche follows each balance's own rate, so it moves on when all a card has left is a low promo balance. Enter the extra you can pay each month. It starts from your extra-per-paycheck budget converted to a monthly amount. **Include installment loans** adds the loans you pay from your paycheck or another account of yours to active credit cards. Each strategy shows its debt-free date, total interest, a balance-over-time chart, what to pay each account this month, and the order accounts are paid off. Card minimums follow 1% of the balance plus interest (at least $35) and never fall below the statement minimum on record. Payments above the minimum go to the highest-APR balance first, as issuers apply them, except a deferred-interest balance in its last two months. Unknown APRs (24.99%), missing minimums, and unknown promo balances (treated as the whole card balance) are listed under **Assumptions**. Accounts without a balance are left out. The comparison excludes new charges, fees, and rate changes, and runs locally.
  **Future income** adds dated contract and bonus deposits to these plans, at the **Lower** or **Higher estimate**. Each source contributes its matching debt share per payment on its expected dates, keeping at most its matching yearly payment count in each 12-month window. A deposit goes toward debt in the month it arrives, on top of the monthly budget, and follows the chosen strategy. **Repeat dated deposits each year** carries those dates forward annually for longer plans. Sources without an expected date or debt share are listed and left out. Each strategy shows how much sooner and with how much less interest it finishes than without the income. The chart marks deposit months, and **Future income in this plan** lists the deposits used. Minimums only never includes future income. **Apply to payoff plan** on the Future income page opens this view at the lower estimate.
- **New place** works out how much is left for rent if you move. See [See what you can spend on rent](#see-what-you-can-spend-on-rent).
- **Spending** shows where the money goes from each account, once your bank is synced. See [See where your money goes](#see-where-your-money-goes).
  It calculates projected outflow locally from bills, recurring expenses, and one-time commitments. It tests individual due-day changes over 16 paychecks. The variability measure shown in dollars is the standard deviation of projected paycheck outflow. Each proposal keeps the same number of scheduled occurrences and avoids increasing the largest projected outflow. No AI service connection is used.
- **Export strategy data** downloads JSON with debt balances, APRs, availability of statement minimums, promo terms, cash planning inputs, and nine paycheck windows. The default download uses aliases and omits notes. It includes a prompt for comparing avalanche, snowball, and promo-deadline approaches. Money fields use cents, APR fields use basis points, and period end dates are exclusive.
  The download includes future income scenarios and leaves out the gross salary input. Full backups include salary and source details.

An imported workbook can include estimates and open verification items. Check the referenced statements and log actual amounts as they post. **After listed items** is the selected deposit less tracked commitments. Add one-time reserves for expenses you want included in a pay period.

### See what you can spend on rent

**New place** works out how much is left for rent if you move. It's a plan beside your real one: nothing you change on this page touches your bills, debts, or Overview, except that **Details** and the names under **Debts and bills** open the real record.

1. **Left for rent** starts with your paycheck, averaged over the year (26 paychecks for a two-week schedule), and takes off what's below. Everyday spending counts as what you've budgeted, so the answer holds if you keep to your budgets. Click **Rent to try** to see what a rent leaves, including in a month with one paycheck fewer than average. Contract and bonus income isn't counted.
2. **Debts and bills** lists what you pay today, by the month. Choose whether each one **Comes with you** or is **Left behind**, and click the amount if it will be different. Items marked **Paid separately** start as left behind. Housing, home equity, and utilities ask you to confirm them.
   - Cards count their next minimum, using the same estimate as the **Payoff plan** when a statement minimum isn't recorded, or when the estimate is higher. The row says when you plan to pay a different amount, and when the end of a promo rate would raise the minimum.
   - Flex spending without a due date counts as everyday money you set aside. With a due date, it counts as a bill.
   - Payroll deductions are named but not subtracted, because they're already out of your pay. Paid-off debts and bills with a zero budget aren't listed.
3. **New place costs** holds what you don't pay today, monthly or once. The links add the usual ones, and you can fill in amounts as you learn them. The page says how many are still missing.
4. **Moving in** adds up the first month's rent and your one-time costs, next to the money you have. The spending account counts what's left after everything planned before your next payday. Choose **Count it** to include other cash accounts. If an account you count has no current balance, the page shows what the move takes and no verdict.

## Sync with your banks

FinCom can fill in balances and find bill payments each morning through [SimpleFIN Bridge](https://beta-bridge.simplefin.org/), a paid service (about $15 a year) that reads your accounts for you. FinCom only reads. It never sees your bank passwords and can't move money.

1. In SimpleFIN Bridge, sign up and connect your banks. Then create a setup token for a new app.
2. In FinCom, open **Settings → Bank sync**, paste the token, and choose **Connect**. A token works once: FinCom swaps it for a private connection. If SimpleFIN says the token was already used and you didn't use it, turn it off in SimpleFIN Bridge. If it says **No connections available**, no bank is connected there yet: connect one, then choose **Sync now**. You don't need a new token.
3. For each bank account, choose the FinCom debt, cash account, or spending account it fills in, then **Save links**. Each row shows what FinCom will record. Banks usually report a card's debt as a negative balance, which FinCom records as what you owe. If a card shows as a credit instead, tick **Flip sign**.
4. If FinCom doesn't have the account yet, choose **Create account** on its row, check the name and type, then **Create and link**. FinCom adds it with its current balance. The bank doesn't share a debt's APR or minimum, so add those in **Debt tracker**.

### Confirm payments your bank shows

FinCom looks for bill payments in the transactions of your linked spending account and debts. When it finds one, the bill on **Overview** shows the bank's amount, date, and description, with the amount already filled in. Click **Mark paid** to record it with the bank's date, or **Not this bill** to turn the suggestion down. FinCom never marks a bill paid by itself. When a match belongs to another pay period, a line above the bills says so and takes you there.

A match comes from the linked debt that received the payment, the payee's name, or an amount that fits only one bill. Confirming one teaches FinCom what your bank calls that payee, for as long as it keeps the transaction. A payment up to 14 days before the planned date or 15 days after the due date can match. A payment you already logged isn't suggested again.

When a payment you logged hasn't shown up under its own name, FinCom looks for a charge up to 14 days later for the same amount. For a charge that looks like a bill payment, it also looks up to 7 days earlier and allows a difference of 1%, or $1 on amounts of $20 or more. A charge that fits an unpaid bill better goes to that bill. It asks about it in **What hasn't cleared**, because a lender can change its name. **Yes, that's it** clears the payment and, for a recurring bill, teaches FinCom the new name. **No** leaves the payment waiting. Apart from a check, FinCom never clears a bill from an equal amount alone.

An **Autopay** bill that your bank hasn't shown 5 days after its date says **No matching draft at your bank yet**. Choose **It was paid**, **Paid from another account**, or **It didn’t draft** to put it back on your list to pay.

FinCom keeps 90 days of posted transactions, only for the spending account and debts you link, in the same private file as the connection. They aren't in backups, exports, the version history, or the Claude connector. A confirmed payment saves only its amount, its date, and a code that marks the transaction as used. Unlinking an account deletes its transactions. How far back they go depends on the bank.

### Count deposits beyond your paycheck

The payment window on **Overview** starts from your paycheck. When your bank shows another deposit of $100 or more in that pay period, such as a transfer from savings, it appears there with **Count it** and **Leave out**. Counting it adds it to that pay period's deposits, and **Don’t count it** takes it back out. FinCom saves only its amount, its date, and a code that marks the transaction as used. Use this rather than **Edit payday** for one-off money, because **Edit payday** changes how large a paycheck FinCom expects.

### Checks and payments that haven't cleared

**Cash until payday** keeps subtracting a payment you logged until your bank shows it, however long that takes. **What hasn’t cleared** lists them, and opens by itself when one is more than 10 days old or has a possible match. Click **It cleared** if the money has left the account under a name FinCom didn't recognize.

Click **Paid from another account** if the money never came from your spending account. The bill stays paid, and the amount no longer counts against your balance or that pay period's deposit. FinCom then asks whether you always pay that bill from another account. **Yes, from now on** changes its funding and what's still unpaid. If you already paid part of a bill from your spending account, the rest of that bill keeps counting there. **No, just this time** leaves the bill alone. The question stays for up to 14 days. To change your mind later, open the bill's **Details**, where each payment shows its account and has **Change to …**. You can also choose the account when you log a payment there.

FinCom recognizes a check for the exact amount for up to 90 days after its date. A late fee, or a charge for half the payment or less, never clears a payment.

An unpaid one-time item, such as a check you've written but not marked paid, also keeps counting after its pay period ends, until you mark it paid or remove its plan. Payments from before your bank's history starts aren't waited for, and neither is everyday spending.

### Get warned before you run short

When your spending account is heading below zero before one of the next four paydays, **Overview** opens with a warning: how much you'd be short, by when, and what's left just before each payday. It works from the balance, the payments that haven't cleared, your paychecks, and the bills due. A pop-up tells you once about each new shortfall, and again only if it becomes more certain, or grows by at least $100 and a quarter. It waits until you've finished typing and the **Undo** for your last change is gone.

There are two answers side by side, because they aren't equally certain:

- **If you keep to your budgets** counts your bills and recurring expense budgets.
- **At your usual spending** uses what you spend instead of what you budgeted. FinCom takes the middle of your last 2 to 6 full pay periods, so one big purchase doesn't change it much. In the current pay period it subtracts what you've already spent, apart from a purchase more than twice as large as any in those pay periods. It leaves out bills, transfers, payments to cards and lenders, and payees sorted as **Not spending**. It needs a linked spending account with at least 4 weeks of transactions, and 2 full pay periods.

If your bills alone won't fit before a later payday, the warning is about that one, and it also names the one that comes sooner. **What's causing it** shows the sum, and how much you usually spend beyond your budgets. When a logged payment may have cleared under another name, FinCom asks about it before it interrupts you, because that alone can look like a shortfall. Future income and extra deposits that haven't arrived aren't counted.

### See where your money goes

**Spending → By category** adds up purchases and bill payments from your spending account and linked cards. Choose **This pay period**, **Last 30 days**, or **All**, and one account or all of them. Each category shows how much came from each account. One that matches a recurring expense also shows its budget, scaled to the dates you chose. **Details** lists the transactions.

**Payees** is where you sort them, largest first. Click **Not sorted** beside a payee and choose one of your recurring expenses, a category, or **Not spending**. You do this once per payee. FinCom suggests a category for the payees it recognizes, and nothing is sorted until you accept with **Use …** or **Use all … suggestions**. Click a payee to add a category of your own, or to change a single purchase that was for something else. A single purchase's choice lasts as long as FinCom keeps the transaction.

Some transactions sort themselves. Bill and loan payments use the bill's category, and interest and fees have a category of their own. Card payments and balance transfers aren't spending, so they stay out of the totals. Otherwise a purchase on a card would count twice.

Once a payee is sorted to a recurring expense, that expense on **Overview** fills in the amount your bank shows beyond what you've logged for that occurrence. Click **Log** to record it with the date of the latest purchase. FinCom never logs spending by itself. An occurrence covers the days from the start of its pay period until the next occurrence's pay period, and refunds come off the total. **Cash until payday** stops setting money aside for purchases that have already left the account.

Each sorted expense also shows what it really costs, averaged over up to 12 weeks. When that's more than 10% away from your budget, **Budget $…** changes the budget to the average, rounded up to the next $5.

Purchases on a linked card count in the category totals. They don't fill in the expense on **Overview** or its average, because that money leaves your spending account when you pay the card.

### Start spending trends fresh

When your spending is about to change, such as when you move, what you spent before says little about what comes next. In **Settings**, enter a date under **Start spending trends fresh on**.

- **Before that date**, averages and usual spending work as they did. The shortfall warning counts your budgets instead of your usual spending in every pay period that begins on or after it.
- **From that date on**, averages and usual spending count only purchases made since. Averages come back after 4 weeks. Usual spending needs 2 full pay periods and at least 4 weeks, and until then the shortfall warning goes by your bills and budgets.

**Spending → By category** also gets a filter for the dates since. Nothing is deleted: older purchases are still listed, and changing or clearing the date brings them back into your trends. Surprises still look at your full history, because an old subscription can keep charging you.

### Balances nobody planned for

When a card's latest balance shows you owe money, but its next bill has no planned amount and no minimum, **Overview** and **Debt tracker** say so. **Plan a payoff** asks for an amount and a date, and saves it as that card's planned payment. If you pay the card from your paycheck, it counts in **Cash until payday** and the paycheck outlook. **Nothing due** skips that bill and hides the line until the card's next due date. Only cards linked to a bill you pay from your paycheck or another account of yours are checked. The bank doesn't share minimums or due dates, so keep those current yourself.

### Surprises

**Spending → Surprises** points out three things, and a line on **Overview** says when there are any:

- **A new monthly charge:** two or more charges from the same payee, 25 to 36 days apart, for about the same amount, that aren't in your Bill directory. **Add as a bill** opens a new bill with the details filled in. A charge on a card is set to **Paid separately**, because you pay it with the card's bill. **Not a bill** hides that payee for good.
- **A price increase:** a monthly charge that held steady at least twice and then rose by at least $1 and 3%. Bills that vary, such as electricity, don't count.
- **A short or missing paycheck:** a deposit near payday that is more than $5 and 1% below the income you entered, or no deposit of at least half of it from 3 days before payday to 3 days after. FinCom checks paydays from the last 45 days, once at least one paycheck has arrived as expected. An income you changed for one payday is used for that payday.

These come from 90 days of transactions at most, so a yearly or quarterly subscription won't show up. How you sort payees and purchases and what you dismiss are kept in the bank file, which isn't in backups. **Disconnect** deletes them.

### When FinCom checks

FinCom checks SimpleFIN once each morning from 6:00, tries again a few hours later if that fails, and **Sync now** checks right away. A balance you typed with a later date is kept. A balance that hasn't changed moves forward instead of adding a new entry. Syncs appear in **Settings → Version history** as **Bank balances synced**, and syncs with nothing else in between share one entry, so **Revert to before this** undoes them together. Problems SimpleFIN reports, such as a bank that needs you to sign in again, show in the panel; fix those in SimpleFIN Bridge.

The connection lives in its own file beside the database, such as `fincom.bank.sqlite3`, readable only by FinCom. Backups don't include it, so a restore or a move to a new server means connecting again with a new token. **Disconnect** forgets the connection; to stop SimpleFIN sharing your data completely, also remove the app in SimpleFIN Bridge. FinCom contacts SimpleFIN over HTTPS and checks its certificate. That is the only time FinCom connects to the internet.

## Back up the database

In **Settings → Backup and restore**, select **Download backup**. Settings shows when you last downloaded one. After 30 days, Overview reminds you; **Not now** hides the reminder for 14 days in that browser. Set `FINCOM_BACKUP_REMINDER_DAYS` to change the 30, or to 0 to turn the reminder off when a scheduled job already copies the backups folder to another disk. The full JSON backup includes private account names, notes, and figures. To restore, choose **Restore from backup**, preview the counts, and confirm **Replace workspace**. FinCom keeps a downloadable copy of the workspace from immediately before the latest restore.

Every saved change keeps the version it replaced. After a save, the confirmation offers **Undo** for a few seconds. **Settings → Version history** lists the last 50 changes, of which up to 10 can be changes to your **New place** plan; **Revert to before this** restores the workspace from just before that change and undoes everything after it. A revert is saved as a new version, so it can be undone too. Before the first change each day, FinCom also writes a restorable `fincom-auto-YYYY-MM-DD.json` backup to a `backups` folder beside the database and keeps the most recent 30. In Docker that folder is `/data/backups` inside the `fincom-data` volume. Set `FINCOM_BACKUP_DIR` to write them elsewhere, such as a mounted folder that is itself backed up. These files hold the same private data as a full backup. Strategy exports are intended for analysis and cannot be restored as backups. FinCom opens in dark mode by default. Use the top bar to switch themes. FinCom remembers your choice in that browser.

For a command-line backup, create a consistent SQLite snapshot and copy it out of the container. Those SQLite snapshots can also be restored through Settings.

```sh
docker compose exec -T fincom python -c "import sqlite3; src = sqlite3.connect('/data/fincom.sqlite3'); dst = sqlite3.connect('/tmp/fincom-backup.sqlite3'); src.backup(dst)"
docker compose cp fincom:/tmp/fincom-backup.sqlite3 ./fincom-backup.sqlite3
```

`docker compose down` keeps the database volume. Removing the volume deletes the running database.

## Run without Docker

Python 3.11 or later with system timezone data is sufficient.

```sh
python3 -m fincom --set-password
python3 -m fincom
python3 -m unittest discover -s tests
```

To seed a new native database at startup, pass `--import-workbook '/path/to/workbook.xlsx'`. Native development defaults to `data/fincom.sqlite3`, with daily backups in `data/backups`.

## Connect FinCom to Claude

Claude Desktop and Claude Code can read FinCom through a small connector, `fincom_mcp.py`, that runs on your computer. Claude can then answer questions such as “What’s left after the bills in my next paycheck?” or “Which card should get my extra payment this month?” The connector only reads: it can’t change FinCom, and it can’t see backups or the sign-in details.

**What Claude receives.** The same data as **Insights → Export strategy data**: the nine-paycheck outlook with each period’s bills, debt balances, APRs and promo offers, and the Future income projection. Account names are replaced by aliases unless you add `--account-names`. Notes and the gross salary input are left out. Everything Claude reads goes to Anthropic as part of the chat.

1. In FinCom, open **Settings → Claude connector** and choose **Create key**. Copy the key; FinCom shows it only once. Creating a new key, turning the connector off, or changing the password stops the old key.
2. Install [uv](https://docs.astral.sh/uv/), which runs the connector and fetches the MCP library it needs. Run `which uv` and `pwd` in this folder to get the two paths below.
3. Add the connector. Replace `http://192.168.1.50:8080` with FinCom’s address, or use `http://127.0.0.1:8080` when FinCom runs on the same computer.

   **Claude Desktop:** open **Settings → Developer → Edit Config** and add FinCom to `claude_desktop_config.json`, then quit and reopen Claude:

   ```json
   {
     "mcpServers": {
       "fincom": {
         "command": "/path/to/uv",
         "args": ["run", "--python", "3.13", "--script", "/path/to/fincom/fincom_mcp.py", "--url", "http://192.168.1.50:8080"],
         "env": {"FINCOM_CONNECTOR_KEY": "paste the key here"}
       }
     }
   }
   ```

   **Claude Code:** run this once. `--scope user` makes FinCom available in every folder.

   ```sh
   claude mcp add fincom --scope user --env FINCOM_CONNECTOR_KEY=paste-the-key-here -- \
     /path/to/uv run --python 3.13 --script /path/to/fincom/fincom_mcp.py --url http://192.168.1.50:8080
   ```

4. Ask Claude “Use FinCom to show what’s due before my next payday.” It uses two tools, `search` and `fetch`.

Both apps keep the key in their settings file on your computer. Treat it like a password: anyone with it can read your finances while they can reach FinCom. Over plain HTTP the key crosses your network unencrypted, like the sign-in cookie. Turn the connector off in Settings when you stop using it; the last time Claude used it is shown there.

## Change the design

[DESIGN.md](DESIGN.md) has the rules for how FinCom looks and behaves. The tests check some of them.
