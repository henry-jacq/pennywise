# Getting Started with Pennywise

Pennywise is a personal finance tracker that helps you plan each month, keep track of bills and subscriptions, and grow your savings without complicated spreadsheets.

## Changelog

- **2027-01-01:** First version of the beginner guide.

---

## 1. Set up Pennywise (once)

You need **Python 3.14** and an **empty PostgreSQL database**.

1. Copy the settings file and put your database URL in `.env`:

   ```bash
   cp .env.example .env
   ```

2. Create a Python environment, install Pennywise, and create the tables:

   ```bash
   python -m venv .venv
   source .venv/bin/activate
   pip install -e .
   pennywise db init
   ```

---

## 2. Load data (pick one)

### Option A: Try it with sample data first

If you want to explore before entering your own numbers, load the made-up sample data into your empty database:

```bash
bash sample/load.sh
pennywise dashboard
```

### Option B: Start with your own data

1. Keep your personal files out of git:

   ```bash
   echo "*.local*" >> .git/info/exclude
   cp seed.example.toml seed.local.toml
   cp plan.example.yaml plan.local.yaml
   ```

2. Edit `seed.local.toml` with your own accounts, income sources, categories, subscriptions, and goals.
   - If you already have savings, put the amount under `[reserve]`. Otherwise, delete that `[reserve]` block to start at zero.
3. Load your setup:

   ```bash
   pennywise db seed seed.local.toml
   ```

> **Tip:** You can run `pennywise db seed seed.local.toml` again later whenever you add a new account, category, or goal. It only adds new items and leaves existing ones alone.

---

## 3. Your monthly routine

You only need a handful of commands for day-to-day use.

### Start of the month: make a plan

Edit `plan.local.yaml` so your planned spending, goals, and `reserve` add up to your monthly income. Then check and save it:

```bash
pennywise plan validate plan.local.yaml
pennywise plan save plan.local.yaml
```

### During the month: log what happens

| What happened | Command to run |
|---|---|
| Bought something | `pennywise tx add 250 --category Household --account "Example Bank"` |
| Paid a big surprise expense from savings | `pennywise tx add 800 --category Household --account "Example Bank" --from-reserve` |
| Paid a subscription or bill | `pennywise subs pay "Music streaming"` |
| Set money aside for a goal | `pennywise goal add "Rainy day fund" 500` |
| Received regular income | `pennywise tx add 50000 --income "Example salary"` |

> **Tip:** If you only have one active bank account, you can leave out `--account`.

### Any time: check where you stand

- **Quick overview:** `pennywise dashboard`
- **Bills due soon or overdue:** `pennywise subs alerts`
- **All savings, emergency fund, and investments:** `pennywise savings`
- **Visual view in your browser:** install once with `pip install -e ".[web]"`, then run `pennywise web`

### End of the month: close and save

Once the month is over and all transactions are entered:

```bash
pennywise close 2027-01
```

Closing locks the month and moves whatever money was left over into your **reserve**. Then check what to do with it:

```bash
pennywise reserve show
```

Make a quick backup right after closing:

```bash
pennywise db export
```

---

## 4. How savings work (in plain words)

- **Reserve:** Your unallocated savings. Every closed month adds what was left over (or subtracts if you spent more than you earned).
- **Emergency fund:** Fill this first using `pennywise reserve give 500 --goal "Rainy day fund"`.
- **Goals:** Things you save up for (like a laptop or a trip). Check your progress with `pennywise goal list`.
- **Subscriptions & SIPs:** Prepaid bills (like a yearly plan) are automatically spread across the months they cover so one big payment doesn't distort a single month.

---

## 5. Fixing common mistakes

| Mistake | How to fix it |
|---|---|
| Entered a wrong transaction | Run `pennywise tx list 2027-01` to find its number, then `pennywise tx delete NUMBER` |
| Added too much to a goal | Run `pennywise goal withdraw "Rainy day fund" 500` |
| Gave reserve money to the wrong place | Run `pennywise reserve history` to find its number, then `pennywise reserve undo NUMBER` |
| Changed your mind on the month's plan | Edit `plan.local.yaml` and run `pennywise plan save plan.local.yaml` again (before closing) |

For the full list of commands, device sync, email alerts, and Docker setup, see [README.md](README.md).
