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

A new FinCom starts empty, with no bills, accounts, or balances. Choose **Set up paydays** to enter your payday schedule and paycheck, then add bills in **Bill directory** and accounts in **Debt tracker**.

To bring in existing records instead, choose **Restore from backup** for a FinCom backup, or **Import workbook** for an Excel workbook that uses FinCom’s tabs and headings: Bill Directory, Paycheck Plan, Debt Tracker, Balance History, Action Log, and Guide & Settings. The importer preserves the workbook’s dated payment plans and balance history. It also carries over unpaid and unverified items for review. Import is available before the first saved change.

Compose makes the web app available only on the computer running it, unless you set `FINCOM_BIND`, and stores the SQLite database in the `fincom-data` named volume. FinCom is single-user, with one password. The app reads and writes your data locally. Strategy downloads go to your browser. Workbooks, statements, backups, and local databases are excluded from the Docker build context and from Git.

### Signing in

Use at least 12 characters, with three of these: lowercase letters, uppercase letters, numbers, and symbols. Each device stays signed in for 7 days. Ten wrong passwords pause sign-in for 15 minutes, and devices already signed in keep working. **Settings → Sign-in** changes the password, signs out this device or all the others, and lists recent sign-ins and wrong passwords. Addresses in that list are the ones FinCom sees, which in Docker can be Docker's own.

**Forgot your password?** Run the command above again. It replaces the password, ends a pause, and signs out every device.

FinCom keeps a scrambled copy of the password in its own file beside the database, such as `fincom.auth.sqlite3`. Backups don't include it, so a restore never changes how you sign in, and moving to a new computer means setting a password there.

FinCom uses plain HTTP, which doesn't hide your password or finances from someone able to capture traffic on your network. If you put FinCom behind an HTTPS proxy that passes along the original host name, set `FINCOM_HTTPS=on` so browsers only send the sign-in cookie over HTTPS. Leave it unset otherwise, because most browsers won't sign in without HTTPS when it's on.

### Other settings

Put settings in a file named `.env`. [.env.example](.env.example) lists them all. `FINCOM_PORT` changes the port from 8080, and `FINCOM_TIMEZONE` changes the time zone from `America/New_York`. `FINCOM_BIND=0.0.0.0` lets other devices on your network reach FinCom. FinCom answers to `localhost` and any private IP address. List other names in `FINCOM_ALLOWED_HOSTS`.

## Plan by payday

- **Overview** opens on the next payday, or today when it is payday. Use the arrows or choose a bar in **Paycheck outlook** to review another period. December 11 through December 24 belongs to the December 11 deposit. December 25 begins the following period. **Edit payday** lets you enter an early or late deposit for an individual check.
- **Bill directory** holds recurring due days, preferred payment days, statement minimums, and typical amounts. An undetermined contractual date can use a planned day. A due day of 29, 30, or 31 falls on the last day in shorter months.
  Click a due day, payment day, minimum, budget, autopay, or funding value to change it in place. Changes apply from the current pay period forward. An amber **Add** marks a detail FinCom needs before it can plan the bill. **Details** has notes, archiving, and how often an expense repeats.
- **Recurring expenses** in the bill directory budget a monthly amount on a chosen day or repeat every two weeks or three calendar months from a first planned date. Quarterly expenses use the last day of shorter months when needed. FinCom assigns each occurrence to the paycheck window containing that date. Log actual spending from Overview, or close an occurrence to release its unused budget. Each occurrence starts with its own budget.
- To delete a recurring bill or expense, open its editor in the bill directory and confirm deletion. This removes the recurrence and upcoming unpaid plans. Saved past entries and logged payments stay in the schedule. Linked accounts stay in the debt tracker with their statement minimums.
- **Payments** are recorded on Overview or from a bill's **Details** dialog. The budget covers the higher of the planned amount and the recorded minimum. It keeps unpaid portions of planned amounts visible when you log partial payments. A workbook plan and an actual payment remain distinct, and entries funded elsewhere are excluded from the spending-account total.
  A bill set to **Autopay: Yes** counts as paid for its planned amount once its date passes, unless you log a payment for it. If a draft fails, open **Details** and set the plan's status to **Needs verification**: FinCom then treats it as unpaid again.
- **Pay bills from Overview.** Each unpaid row has an amount box filled with what's left to pay. Type what you paid and press Enter, or click **Mark paid**. Enter moves to the next unpaid bill, and the up and down arrows move between amounts. **Paid on** sets the date recorded on those payments. A paid row gets a **PAID** stamp, and **Undo** removes that payment. FinCom only records payments; it doesn't send money.
  Paying less than planned still marks the bill paid when it covers the recorded minimum, and releases the difference. Below the minimum, the bill stays open as **Partial**. Raising the plan later reopens it.
  When the amount differs from the plan, the row offers **Use … from now on**. Accepting updates the recurring bill or expense and its upcoming unpaid plans, never below a recorded minimum. **Keep** leaves the budget alone. The offer lasts 14 days. It doesn't appear for one-time items or for a due date split across several plans.
  When nothing is due, click **Skip** or enter 0. That settles the bill for this occurrence without recording a payment, and **Undo** reopens it. FinCom skips a bill by itself when its plan and minimum are $0, or when the linked debt's latest balance is $0 or less. A zero balance covers due dates up to 31 days after it was recorded, so update it in **Debt tracker** each month. A $0 plan on an account that owes money isn't skipped. **Pay anyway** reopens the amount box.
  An amount more than five times the plan needs a second **Mark paid** to confirm. For recurring expenses, **Log** records spending and **Done spending** releases the rest of the budget.
  Click a due date, payment date, minimum, or budgeted amount to change it for that occurrence. Enter saves and Escape cancels. Click a column heading to sort, or drag the line beside it to resize. **Columns** shows, hides, and reorders columns. FinCom remembers the arrangement in that browser.
- Use **Settings → Bill verification** for missing recurring bill details, flagged payment plans, and outstanding minimums. The list identifies the bill and date. A minimum more than 45 days past due with nothing logged, verified, or flagged leaves the list and is counted in a note instead. **Verify plan** confirms the saved plan for that occurrence. Routine future estimates need no verification. Statement follow-ups live in **Insights**.
- **Remove plan** in Bill verification or payment details cancels one dated occurrence and releases its unpaid amount. Logged payments still count. Restore an occurrence under **Settings → Bill verification → Removed plans**. Archiving a recurring bill pauses its upcoming plans. Reactivating it resumes future occurrences.
- **Debt tracker** stores standard APRs, separately tracked promotional offers, and dated balance snapshots. For a recurring payment linked to a debt, update the latest minimum through the linked bill. Enter other savings and cash balances in **Settings**.
  Click a balance, minimum, or APR to change it. Start a balance with a minus sign for a credit. If a balance hasn't changed, click it and press Enter to record it again. **Balances as of** sets the date recorded, and a balance counts as current for 31 days. The up and down arrows move between accounts. A new APR stays flagged until you click **Confirm**.
  In an account editor, **Set to $0** records a confirmed zero balance and **Mark unknown** flags a missing balance. Click **Save** to apply the change. Balance edits default to today. For debt and other cash accounts, each date has one snapshot and earlier dates remain in history.
  In **Promo offers**, click an APR, expiration, balance, or status to change it. **Dismiss alert** hides the reminder while retaining the offer, and **Dismissed** lets you restore it. Editing the offer's financial terms or status resets its dismissal. Closed offers remain visible under **All offers**.
- **Debt tracker → Consolidate debt** records posted payments from a new or existing installment loan. Select the loan, enter the original principal and any fee withheld from the proceeds, and add the cards paid on the same date. Confirm the balance just before each payment, including any charges since the last snapshot. A new loan creates a linked monthly paycheck bill starting on the first payment date. Selecting an existing loan keeps its tracked balance and reuses its linked bill.
  **Review consolidation** previews the card balances, proceeds left, monthly budget change, and four pay periods starting with the current one. **Record consolidation** saves everything together. Use **Undo** immediately or **Settings → Version history** to revert the workspace to before the change. FinCom records the transfer without sending money.
  Full payoffs zero the regular payment, minimum, and linked recurring budget. Partial payoffs keep the card budget in place until you confirm the next statement. Check the next statement for interest and new charges. A new snapshot on the same date replaces the previous one. The receipt keeps the starting balance you entered.
  Open **Consolidation history** for receipts or to record additional payments from the same proceeds. The monthly comparison uses the budgets released on fully paid cards less the loan payment. Each receipt shows the incremental change to your plan when saved. Loan-funded payments appear under **Overview → Other funding** in their posting period. Do not enter them again as one-time items or paycheck payments.
- **Future income** compares lower and higher annual contract and bonus estimates against your tracked revolving principal. Enter optional gross salary for a salary-based bonus, estimate cash after taxes and costs, and choose the share for debt. The source editor previews the dollars for debt and the cash you keep. You can also edit your regular extra-payment budget here.
  The **Payment schedule** shows each active source’s gross income and planned debt payment per deposit, including sources awaiting a date. Choose **Add date** to schedule a deposit, or select a date to edit it. Set a **Balance target** and deadline to see the extra needed per paycheck and any remaining gap at your current pace. The target uses the lower allocation on each dated deposit through the deadline. The annual comparison uses the yearly payment counts independently. Both start from the latest card balances, deduct linked payments logged or assumed by autopay after each snapshot date, then apply the unpaid portions of scheduled card bills through the forecast horizon. Each card’s regular payments are capped at its remaining balance. A same-day snapshot is treated as including that day’s logged payments. Projections assume on-time payments and show balances before interest, fees, and new charges. Expected deposits stay outside the bill budget.
- **Payoff plan** compares avalanche (highest APR first), snowball (smallest balance first), and promo deadline (clear each promo balance before it ends, then highest APR) against paying minimums only. Enter the extra you can pay each month. It starts from your extra-per-paycheck budget converted to a monthly amount. **Include installment loans** adds paycheck-funded loans to active credit cards. Each strategy shows its debt-free date, total interest, a balance-over-time chart, what to pay each account this month, and the order accounts are paid off. Card minimums follow 1% of the balance plus interest (at least $35) and never fall below the statement minimum on record. Payments above the minimum go to the highest-APR balance first, as issuers apply them, except a deferred-interest balance in its last two months. Unknown APRs (24.99%), missing minimums, and unknown promo balances (treated as the whole card balance) are listed under **Assumptions**. Accounts without a balance are left out. The comparison excludes new charges, fees, and rate changes, and runs locally.
  **Future income** adds dated contract and bonus deposits to these plans, at the **Lower** or **Higher estimate**. Each source contributes its matching debt share per payment on its expected dates, keeping at most its matching yearly payment count in each 12-month window. A deposit goes toward debt in the month it arrives, on top of the monthly budget, and follows the chosen strategy. **Repeat dated deposits each year** carries those dates forward annually for longer plans. Sources without an expected date or debt share are listed and left out. Each strategy shows how much sooner and with how much less interest it finishes than without the income. The chart marks deposit months, and **Future income in this plan** lists the deposits used. Minimums only never includes future income. **Apply to payoff plan** on the Future income page opens this view at the lower estimate.
- **Insights** calculates projected outflow locally from bills, recurring expenses, and one-time commitments. It tests individual due-day changes over 16 paychecks. The variability measure shown in dollars is the standard deviation of projected paycheck outflow. Each proposal keeps the same number of scheduled occurrences and avoids increasing the largest projected outflow. No AI service connection is used.
- **Export strategy data** downloads JSON with debt balances, APRs, availability of statement minimums, promo terms, cash planning inputs, and nine paycheck windows. The default download uses aliases and omits notes. It includes a prompt for comparing avalanche, snowball, and promo-deadline approaches. Money fields use cents, APR fields use basis points, and period end dates are exclusive.
  The download includes future income scenarios and leaves out the gross salary input. Full backups include salary and source details.

An imported workbook can include estimates and open verification items. Check the referenced statements and log actual amounts as they post. **After listed items** is the selected deposit less tracked commitments. Add one-time reserves for expenses you want included in a pay period.

## Back up the database

In **Settings → Backup and restore**, select **Download backup**. The full JSON backup includes private account names, notes, and figures. To restore, choose **Restore from backup**, preview the counts, and confirm **Replace workspace**. FinCom keeps a downloadable copy of the workspace from immediately before the latest restore.

Every saved change keeps the version it replaced. After a save, the confirmation offers **Undo** for a few seconds. **Settings → Version history** lists the last 50 changes; **Revert to before this** restores the workspace from just before that change and undoes everything after it. A revert is saved as a new version, so it can be undone too. Before the first change each day, FinCom also writes a restorable `fincom-auto-YYYY-MM-DD.json` backup to a `backups` folder beside the database and keeps the most recent 30. In Docker that folder is `/data/backups` inside the `fincom-data` volume. Set `FINCOM_BACKUP_DIR` to write them elsewhere, such as a mounted folder that is itself backed up. These files hold the same private data as a full backup. Strategy exports are intended for analysis and cannot be restored as backups. FinCom opens in dark mode by default. Use the top bar to switch themes. FinCom remembers your choice in that browser.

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

## Connect FinCom to ChatGPT

**This connection doesn't work now that FinCom needs a password.** The MCP server has no way to sign in yet. Until it does, download a strategy export from Insights and attach it to a chat.

The optional MCP server reads the running planner’s strategy export on demand. ChatGPT can search the nine-paycheck outlook, fetch one pay period with its bill details, review active debt balances and APRs, or read the Future Income projection and balance target. Every result carries its source date and units. Planned payments and manually logged payments are FinCom records. Use connected bank data to confirm posting.

**What ChatGPT receives.** The default uses account aliases and includes financial amounts, dates, and estimates. Notes and the gross salary input are omitted. For comparisons that require your actual bill and account labels, add `--account-names` to the local server command. The tools support read-only search and retrieval. Keep the tunnel private to the ChatGPT account or workspace intended to see these records.

### Private connection on this Mac

1. Start FinCom as usual. Install OpenAI’s `tunnel-client` from Platform tunnel settings. Create a tunnel associated with your intended ChatGPT workspace and Platform organization. Obtain a restricted runtime key with Tunnels Read and Use. [Platform tunnel settings](https://platform.openai.com/settings/organization/tunnels) · [Secure MCP Tunnel guide](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)
2. From the FinCom project directory, run the following in zsh. Replace `YOUR_TUNNEL_ID` with your tunnel ID. Enter the key at the hidden local prompt. The MCP command needs absolute paths: replace `/path/to/uv` with the output of `which uv`, and `/path/to/fincom` with this folder’s path from `pwd`. Add `--port PORT` to that command if you changed the FinCom port.

   ```zsh
   read -rs 'CONTROL_PLANE_API_KEY?Tunnel runtime key: '
   export CONTROL_PLANE_API_KEY
   tunnel-client init --sample sample_mcp_stdio_local --profile fincom \
     --tunnel-id YOUR_TUNNEL_ID \
     --mcp-command "/path/to/uv run --python 3.13 --script /path/to/fincom/fincom_mcp.py"
   tunnel-client doctor --profile fincom --explain
   tunnel-client run --profile fincom
   ```

3. Keep the tunnel client running. On ChatGPT web, open **Plugins → + → Add custom MCP server**, name it **FinCom**, choose **Tunnel**, select that tunnel, and choose **No authentication** for the local stdio server. The tunnel handles transport access. Create it, check that the discovered tools are `search` and `fetch`, and install it for your own use. Availability depends on plan and workspace permissions. [ChatGPT custom MCP setup](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt)
4. In a new chat, select **@FinCom** and ask “What money is left after the bills in my next paycheck?” If your chat also offers **@Finances**, select both and ask “Compare my planned bills with posted payments. Flag uncertain matches.” FinCom is a separate planning source in the conversation. OpenAI documents Plaid and Experian as sources for its built-in Finances dashboard. [Finances in ChatGPT](https://help.openai.com/en/articles/20001222-finances-in-chatgpt)

Stop the tunnel client to take the connector offline. The normal FinCom app continues to work. For a one-time comparison on an account without custom MCP access, download the aliased strategy export from Insights and attach it to the chat.

## Change the design

[DESIGN.md](DESIGN.md) has the rules for how FinCom looks and behaves. The tests check some of them.
