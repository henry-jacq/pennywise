# Pennywise - Personal Finance Tracker

A simple tool to track subscriptions, budgets, savings and spending.

## Features

- Subscription cost spreader: spreads each subscription payment over the months it covers
- Allocation validator: checks that allocations add up to the total income
- Flexible income tracker: keeps flexible income out of the plan and shows its total at month-end
- Goal tracker: emergency fund target and other contributions
- Month-end summary: compares planned with actual, updates envelope balances and locks the month
- Email reports: sends payment alerts and monthly summaries, by hand or on a schedule

## Changelog

- **2026-12-26:** Added `mail` to email alerts and summaries, with timers to send them.
- **2026-12-26:** Added `subs price`, `subs pause`, `subs resume` and `subs cancel`.
- **2026-12-26:** Added savings goals, `subs review`, `subs alerts` and `subs edit`.
- **2026-12-26:** Added `close`, `plan save`, `tx list` and `tx delete`.
- **2026-12-26:** Added `tx add` to record transactions. `subs pay` now records one too.
- **2026-12-26:** Moved the code into `app/`, with commands in `app/commands/`.
- **2026-12-26:** Added `plan validate` to check a monthly plan.
- **2026-12-26:** Added `subs pay` to mark payments as paid.
- **2026-12-26:** Added the `subs upcoming`, `subs calendar` and `subs accrual` commands.
- **2026-12-26:** Added setup steps and the `db init`, `db seed` and `subs list` commands.

## Notes

- `amortize_over_months`: for expenses that do not fit into a single month
- Needs a graph visualizer
- Needs tags
- Sinking funds

## Setup

Needs Python 3.14 and an existing, empty PostgreSQL database.

1. Create a `.env` file with your own values:

   ```
   DATABASE_URL=postgresql+psycopg://USER:PASSWORD@localhost:5432/DATABASE
   ```

2. Install, create the tables and load the example data:

   ```bash
   python -m venv .venv
   source .venv/bin/activate
   pip install -e .
   pennywise db init
   pennywise db seed seed.example.toml
   pennywise subs list
   ```

`db seed` can be run again safely: it adds new rows and leaves existing ones alone.

## Commands

| Command | What it does |
|---|---|
| `pennywise subs list` | The monthly cost of each active subscription |
| `pennywise subs upcoming --days 60` | Payments due soon or overdue |
| `pennywise subs pay "Magazine"` | Marks the oldest unpaid payment as paid and records the transaction. Options: `--amount 1300`, `--on 2027-01-05` |
| `pennywise subs calendar 2027` | Cash needed each month, with expensive months flagged |
| `pennywise subs accrual 2027` | Cost of each month, with payments spread over what they cover |
| `pennywise subs review` | Yearly cost of each subscription, next to how much you use it |
| `pennywise subs alerts` | Payments that need attention now, worst consequence first |
| `pennywise subs price "Magazine" 1300 --from 2027-06-01` | Changes the price of payments due from that date |
| `pennywise subs pause "Magazine"` | Stops billing for now and skips missed payments |
| `pennywise subs resume "Magazine"` | Starts again after a pause or cancellation, once paid time runs out |
| `pennywise subs cancel "Magazine" --on 2027-03-01` | Stops billing from that date and keeps the history |
| `pennywise subs edit "Magazine" --use 2` | Sets details for review and alerts. Also `--lapse`, `--remind` and `--grace` |
| `pennywise goal list` | Progress of each goal and when you reach it at your actual pace |
| `pennywise goal add "Rainy day fund" 500` | Records money set aside. `goal withdraw` takes it out |
| `pennywise tx add 250 --category Household` | Records spending. Use `--envelope`, `--income` or `--to` instead for other movements |
| `pennywise tx list 2027-01` | Transactions of a month, with their numbers |
| `pennywise tx delete 12` | Deletes a transaction. A subscription payment it settled becomes unpaid again |
| `pennywise plan validate plan.example.yaml` | Checks that a plan uses exactly the month's income, or shows the gap |
| `pennywise plan save plan.example.yaml` | Checks a plan and stores it for its month |
| `pennywise mail alerts` | Emails what `subs alerts` shows. Sends nothing when nothing is due |
| `pennywise mail summary` | Emails last month next to its saved plan. Works until you close that month |
| `pennywise mail send "Goals"` | Emails any text piped in, such as `pennywise goal list \| pennywise mail send "Goals"` |
| `pennywise close 2027-01` | Compares a finished month with its saved plan, updates envelopes and locks the month |

A late payment starts a new period on the day you paid, so later due dates move with it. An early
payment keeps them as they were.

If spending may be a subscription payment, `tx add` asks before linking the two.

In a close, subscriptions count at their monthly cost, not when the lump payment was made. A closed
month cannot be changed or reopened.

`goal add` only tracks the goal. If the money moves to another account, record that with `tx add --to`.

`subs upcoming`, `pay`, `calendar`, `accrual` and `alerts` also plan payments 18 months ahead and save that plan.
So do `mail alerts` and `mail summary`.

## Email

1. Add your mail account to `.env`:

   ```
   MAIL_USER=you@example.com
   MAIL_PASSWORD=your-app-password
   MAIL_TO=you@example.com, someone@example.org
   ```

   For Gmail, turn on 2-Step Verification, create an app password at
   <https://myaccount.google.com/apppasswords> and enter it without spaces.

   `MAIL_USER` is the account that sends. `MAIL_TO` is who receives: one or more addresses, at any
   provider. Without it, emails go to `MAIL_USER`.

   To send from another provider, set `MAIL_HOST` to a server
   that accepts SSL on port 465.

2. Send a test:

   ```bash
   echo "It works" | pennywise mail send "Test"
   ```

3. To send alerts every morning at 9 and the summary on the 1st, install the timers (Linux with systemd):

   ```bash
   mkdir -p ~/.local/bin ~/.config/systemd/user
   ln -s "$PWD/.venv/bin/pennywise" ~/.local/bin/pennywise
   cp systemd/* ~/.config/systemd/user/
   systemctl --user daemon-reload
   systemctl --user enable --now pennywise-alerts.timer pennywise-summary.timer
   ```

An unpaid payment is emailed every day until you pay it. If the computer was off, the email is sent
the next time you log in. To see why one was not sent, run `journalctl --user -u "pennywise-mail@*"`.

The emails contain your real figures, so send them only to people you trust.

## Development

| Path | Holds |
|---|---|
| `main.py` | Entry point; connects the command groups |
| `app/commands/` | One file per command group, and nothing else |
| `app/cli/` | Options and error messages shared by the commands |
| `app/reports/` | What the reports contain, as text and as styled email |
| `app/services/` | The logic: billing, planning, seeding, transactions, closing, goals, alerts |
| `app/core/` | What everything else builds on: config, database, money, email |
| `systemd/` | Timers that send the emails |
| `app/schemas.py` | Checks for seed and plan files |
| `app/models/` | Database tables |

Run the tests with `python -m unittest`. The database tests are skipped unless `TEST_DATABASE_URL`
points to an empty, disposable database.

After changing a model, create a migration with
`alembic revision --autogenerate -m "what changed"`, then run `pennywise db init`.

Keep real figures in a separate file that is never committed.
