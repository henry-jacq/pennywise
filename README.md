# Pennywise - Personal Finance Tracker

A simple tool to track subscriptions, budgets, savings and spending.

## Features

- Subscription cost spreader: spreads each subscription payment over the months it covers
- Allocation validator: checks that allocations add up to the total income
- Flexible income tracker: keeps flexible income out of the plan, to assign once the month is closed
- One-off cost spreader: spreads a yearly payment, such as insurance, over the months it is for
- Savings and investments: what they are worth now, with a note for each change of an investment's value
- Account balances: what each account holds now
- Tags and graphs: label transactions, and see your money as bars
- Web page: the same numbers in your browser, on your computer only, with how much each went up or down
- Goal tracker: how close you are to each goal, and when you reach it at your actual pace
- Month-end summary: compares planned with actual, updates envelope balances and locks the month
- Device sync: shares your data between devices through a folder, without a central server
- Email reports: sends payment alerts and monthly summaries, by hand or on a schedule

## Changelog

- **2026-12-27:** Added `savings`, `invest history`, notes for changed values and goals that follow an investment. The
  web page shows changes such as +12% or -5%. Update with `pennywise db init`.
- **2026-12-27:** Commands say when the database needs an update, instead of showing a long error.
- **2026-12-27:** Added `web`, a page that shows everything in your browser. Update with `pennywise db init`.
- **2026-12-27:** Added `assign` for money left over after a close, `tx add --months` to spread a cost, `account`,
  `invest`, `tag`, `graph`, `category`, `plan delete`, and `edit` for goals and envelopes.
- **2026-12-27:** Added `dashboard`, which shows this month so far, payments and goals on one screen.
- **2026-12-27:** The alert email shows the total due. The summary email adds the result, changes since the month
  before, goal progress, large payments ahead and next steps.
- **2026-12-27:** `mail summary` also works for a closed month.
- **2026-12-26:** Added sync between devices through a shared folder.
- **2026-12-26:** Added `db export` and `db import` for backups that hold only your data.
- **2026-12-26:** Added `income`, `envelope list` and `plan show`, and guides for backups, the monthly routine and fixing mistakes.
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

- Accounts, categories, envelopes and goals are added with `db seed`. Commands can only change them
- An investment's value is not looked up. You change it yourself and note why

## Setup

Needs Python 3.14 and an existing, empty PostgreSQL database.

1. Copy the example settings, then replace the made-up values in `.env`. Only `DATABASE_URL` is
   required:

   ```bash
   cp .env.example .env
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

To try every command with more data, run `bash sample/load.sh` on an empty database instead. It adds a year
of made-up plans, payments and savings.

### Use your own data

Start with an empty database, so the example rows do not mix with yours.

```bash
echo "*.local*" >> .git/info/exclude
cp seed.example.toml seed.local.toml
cp plan.example.yaml plan.local.yaml
```

1. Replace the made-up values in both copies. The first line keeps them out of git.
2. Load your data with `pennywise db seed seed.local.toml`.
3. Check your plan with `pennywise plan validate plan.local.yaml`.

To add an account, category or subscription later, add it to `seed.local.toml` and seed again.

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
| `pennywise dashboard` | This month so far, payments that need attention, goal progress and large payments ahead |
| `pennywise dashboard 2026-11` | The summary email of a finished month, on screen |
| `pennywise goal list` | Things you save up to buy, and when you reach each at your actual pace |
| `pennywise savings` | Your savings and investments, what they are worth together and how close their goals are |
| `pennywise goal add "Rainy day fund" 500` | Records money set aside. `goal withdraw` takes it out |
| `pennywise db export` | Saves all data to a private file in your home folder |
| `pennywise db import FILE` | Loads that file into an empty database |
| `pennywise sync status` | The latest shared version, or what differs when two devices disagree |
| `pennywise sync keep NAME` | Settles such a conflict by keeping one version |
| `pennywise income list` | Each income source and whether it counts in monthly plans |
| `pennywise income edit "Example salary" --amount 12000` | Changes the expected amount. `--inactive` leaves it out of plans |
| `pennywise envelope list` | What each envelope holds, and what was spent since the last close |
| `pennywise tx add 250 --category Household` | Records spending. Use `--envelope`, `--income` or `--to` instead for other movements |
| `pennywise tx add 6000 --category Household --months 12` | Spreads one payment over 12 months. Add labels with `--tag` |
| `pennywise tx list 2027-01` | Transactions of a month, with their numbers |
| `pennywise tx delete 12` | Deletes a transaction. A subscription payment it settled becomes unpaid again |
| `pennywise plan validate plan.example.yaml` | Checks that a plan uses exactly the month's income, or shows the gap |
| `pennywise plan save plan.example.yaml` | Checks a plan and stores it for its month |
| `pennywise mail alerts` | Emails what `subs alerts` shows. Sends nothing when nothing is due |
| `pennywise mail summary` | Emails last month next to its saved plan. A closed month shows its final numbers |
| `pennywise mail send "Goals"` | Emails any text piped in, such as `pennywise goal list \| pennywise mail send "Goals"` |
| `pennywise plan show 2027-01` | The plan saved for a month |
| `pennywise plan delete 2027-01` | Deletes the plan of a month that is not closed |
| `pennywise close 2027-01` | Compares a finished month with its saved plan, updates envelopes and locks the month |
| `pennywise assign` | Money left over from closed months, and where you gave it |
| `pennywise assign 500 --goal "Rainy day fund"` | Gives some of it to a goal. Use `--envelope` for an envelope, `--undo NUMBER` to take it back. A linked goal also needs `--account`, where the money comes from |
| `pennywise account list` | What each account holds now |
| `pennywise account edit "Example Bank" --balance 9500` | Corrects what an account holds, except an investment. Also `--name` and `--inactive` |
| `pennywise invest list` | What each investment is worth, and the last change of its value |
| `pennywise invest value "Example Broker" 12500 --note "Market went up"` | Changes what an investment is worth. Option: `--on 2027-01-31` |
| `pennywise invest history "Example Broker"` | Every change of its value, and why |
| `pennywise goal edit "Index fund" --account "Example Broker"` | Links an investment goal to its account. `--unlink` takes the link off |
| `pennywise category list` | Your spending categories. `category edit` changes one |
| `pennywise goal edit "Rainy day fund" --target 20000` | Changes a goal. Also `--monthly`, `--by`, `--priority`, `--name` and `--inactive` |
| `pennywise envelope edit "Repairs" --monthly 300` | Changes an envelope. Also `--target`, `--allow-negative`, `--name` and `--inactive` |
| `pennywise tag add 12 goa-trip` | Labels a transaction. `tag remove` takes the label off |
| `pennywise tag list` | What was spent under each tag. `tag show goa-trip` lists its transactions |
| `pennywise graph months` | Received and spent each month, as bars. Option: `--last 12` |
| `pennywise graph categories 2027-01` | Where the money went in a month. `graph goals` shows goal progress |
| `pennywise web` | Everything on a web page. See [Web page](#web-page) |

A late payment starts a new period on the day you paid, so later due dates move with it. An early
payment keeps them as they were.

If spending may be a subscription payment, `tx add` asks before linking the two.

In a close, subscriptions count at their monthly cost, not when the lump payment was made. A closed
month cannot be changed or reopened.

`goal add` only tracks the goal. If the money moves to another account, record that with `tx add --to`.

What a month leaves over is the income received, less spending and what went to envelopes and goals. Costs count
per month here too, so just after a large yearly payment it can be more than your accounts hold.

An investment is an account of the type `broker` with one value. Put money in with `tx add --to`, which raises the
value by that amount. When the value itself changes, set it with `invest value` and say why.

A goal linked to an investment holds what the investment is worth, so it can also go down. Money you move to the
account then counts for the goal by itself, so `goal add` is not needed.

## Monthly routine

| When | What to do |
|---|---|
| Start of the month | Set `month` in your plan file, then run `plan validate` and `plan save` |
| During the month | Record spending and income with `tx add`, savings with `goal add` and bills with `subs pay` |
| Any time | See what is due with `subs alerts` or `subs upcoming` |
| After the month ends | Check the entries with `tx list`, look at `mail summary`, then run `close` |
| After closing | Give what is left over a purpose with `assign`, then make a backup with `db export` |

## Fix a mistake

| Mistake | Fix |
|---|---|
| Wrong transaction | `tx list` to find its number, `tx delete NUMBER`, then add it again |
| Wrong subscription payment | Delete its transaction. The payment becomes unpaid again and its dates go back |
| Wrong plan | Correct the file and run `plan save` again |
| Wrong goal amount | `goal withdraw` the same amount |
| Money assigned to the wrong place | `assign --undo NUMBER`, until you close another month |
| Wrong investment value | `invest value` again with the same `--on` date |
| Account differs from your bank | Look for a missing entry, or set it with `account edit --balance` |
| Wrong price | `subs price` again with the same `--from` date |
| Paused or cancelled by accident | `subs resume` |
| New salary | `income edit`, then update your plan file |

Tags are only labels, so they can always be changed. Nothing else can change a closed month. The only way back is a backup made before closing.

## Back up and restore

Your records exist only in the database, so make a backup every month and copy it to another device:

```bash
pennywise db export
```

This saves all data to `pennywise-DATE.json` in your home folder. Add a path to save it elsewhere, such
as `pennywise db export ~/backups/january.json`. It never replaces an existing file.

The file holds only data. Pennywise creates the tables itself, so to restore, start with a new, empty
database:

1. Create it with `createdb -h localhost -U USER pennywise_restored`.
2. Put its name in `DATABASE_URL` in `.env`.
3. Create the tables and load the data:

   ```bash
   pennywise db init
   pennywise db import ~/pennywise-2027-02-01.json
   ```

`db import` refuses a database that already has data, so it cannot overwrite your records.

After an update that changes the tables, an older file may be refused. Make a new export after each
update, or keep a full PostgreSQL backup, which also holds the tables:

```bash
pg_dump -h localhost -U USER --format=custom --file="$HOME/pennywise-$(date +%F).dump" DATABASE
pg_restore -h localhost -U USER --no-owner --dbname=pennywise_restored ~/pennywise-2027-02-01.dump
```

Load that kind into an empty database without running `db init` first.

Also copy `.env` and your `*.local*` files. Backups hold your real figures, so keep them private.

## Web page

The page needs many extra packages (about 450 MB), so it is a separate install:

```bash
pip install -e ".[web]"
pennywise web
```

Open the link it prints, usually <http://127.0.0.1:8501>, and stop it with Ctrl+C. The page only shows data. To change
something, use the commands and reload the page. Other devices cannot open it.

The sign shows the direction: +12% is more than before and -5% is less. Green is good and red is bad, so more spending
is red. This month is compared with the same days of last month, a finished month with the whole month before it, and
savings and accounts with the end of last month.

## Email

1. Add your mail account to `.env`, as shown in `.env.example`:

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

An unpaid payment is emailed every day until you pay it. The timers run only while you are logged in.
If one was missed, its email is sent the next time you log in.

### Manage the timers

The timers are `pennywise-alerts.timer` (daily) and `pennywise-summary.timer` (monthly).

| Command | What it does |
|---|---|
| `systemctl --user list-timers 'pennywise*'` | Shows when each one runs next |
| `systemctl --user disable --now pennywise-summary.timer` | Turns one off. Use `enable --now` to turn it on again |
| `systemctl --user start pennywise-mail@alerts.service` | Runs the alerts now, and sends an email if a payment is due |
| `journalctl --user -u "pennywise-mail@*" -n 20` | Shows what was sent, or why it failed |
| `systemctl --user edit pennywise-alerts.timer` | Changes the time |
| `systemctl --user revert pennywise-alerts.timer` | Goes back to the original time |

To send the alerts at 7:30 instead, add this in the editor. The empty line clears the old time:

```ini
[Timer]
OnCalendar=
OnCalendar=*-*-* 07:30
```

For the summary, keep the day of the month: `OnCalendar=*-*-01 07:30`.

### Privacy

The emails contain your real figures, so send them only to people you trust.

## Use it on several devices

Each device has its own database. They share changes through a folder, so no central server is needed.
Before each command Pennywise loads the latest data from the folder, and afterwards it saves your changes
there.

1. Keep one folder in sync between your devices with a tool you trust, such as
   [Syncthing](https://syncthing.net), which sends files directly from device to device.
2. On the device that has your data, set the folder in `.env`, then run `pennywise db init` and
   `pennywise subs list`:

   ```
   SYNC_FOLDER=~/pennywise-sync
   ```

3. On each new device, install Pennywise with an empty database and set `SYNC_FOLDER`. Wait for the folder
   to arrive, then run `pennywise db init`. It loads everything, so do not seed.

### When two devices changed something

- **Different things**, such as an expense on each: Pennywise combines them by itself.
- **The same thing**, such as two different salaries, or one device closed a month: Pennywise stops and
  keeps both versions, because it cannot know which is right.

To settle the second case:

1. `pennywise sync status` shows how the versions differ.
2. `pennywise sync keep NAME` keeps one version on every device.
3. Add what the other version had again.

If you entered the same expense on both devices, it is there twice afterwards. Remove one with `tx delete`.

### Check that the latest data has arrived

Pennywise can only see what has reached the folder. With Syncthing, it can wait for files that are still
arriving, and warn you when no other device is connected. Add the API key to `.env`. You find it in
Syncthing under Actions, Settings, GUI:

```
SYNCTHING_API_KEY=your-api-key
```

Changes on a device that is switched off stay unknown until it connects again, and are combined then.

- Emails are still sent during a conflict, using the data on that device.
- Turn on the email timers on one device only, or you get every email twice.
- Update Pennywise on all devices together, then run `pennywise db init` on each.
- The files hold your real figures and are not encrypted. Do not use a folder that others can read.

## Docker

You can run Pennywise without installing Python. Build the image, then define a shortcut (Linux):

```bash
docker build -t pennywise .
alias pw='docker run --rm -it --network host --env-file .env -v "$PWD:/data:ro" pennywise'
pw db init
pw subs list
```

- Run it from the folder that holds `.env` and your seed and plan files. Values in `.env` must not have quotes.
- `--network host` lets the container reach a database on `localhost`.
- To pipe text into `mail send`, use `-i` instead of `-it`.
- `db export` needs a folder it can write to: leave out `:ro` and use a path such as `/data/backup.json`.
- To sync, mount the sync folder too, and set `SYNC_FOLDER` to its path inside the container.
- The time zone is India. Add `-e TZ=Europe/London` for another one.
- The database, backups and email timers stay outside the image. No private file is copied into it.

## Update, move or remove

**Update** after pulling new code. Make a backup first:

```bash
pip install -e .   # or ".[web]" if you use the web page
pennywise db init
```

If files in `systemd/` changed, copy them again and run `systemctl --user daemon-reload`.

**Move** the project folder, then rebuild the environment, because it remembers the old path:

```bash
rm -r .venv
python -m venv .venv
source .venv/bin/activate
pip install -e .
ln -sfn "$PWD/.venv/bin/pennywise" ~/.local/bin/pennywise
```

**Remove** the timers and the command. Your database stays until you drop it yourself:

```bash
systemctl --user disable --now pennywise-alerts.timer pennywise-summary.timer
rm ~/.config/systemd/user/pennywise-* ~/.local/bin/pennywise
systemctl --user daemon-reload
```

## Development

| Path | Holds |
|---|---|
| `main.py` | Entry point; connects the command groups |
| `app/commands/` | One file per command group, and nothing else |
| `app/cli/` | Options and error messages shared by the commands |
| `app/reports/` | What the reports contain, as text and as styled email |
| `app/web/` | The web page |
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
