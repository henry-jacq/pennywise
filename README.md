# Pennywise - Finance Tracker

A Personal Finance Knowledge Base

## Changelog

- **2026-12-26:** Added setup steps and the `db init`, `db seed` and `subs list` commands.

## Notes

amortize_over_months - not fitted into single month expense

Need graph visualizer

need tags 

sinking funds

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

Run the tests with `python -m unittest`. The database tests are skipped unless `TEST_DATABASE_URL`
points to an empty, disposable database.

After changing a model, create a migration with
`alembic revision --autogenerate -m "what changed"`, then run `pennywise db init`.

Keep real figures in a separate file that is never committed.

## Features:

- Prepaid expense amortizer: Requires amount, months to amortize
- Allocation validator: validate the allocations sum to total income
- Flexible pool: untagged incomes lands here, not precommited assigned at month-end
- Goal Tracker: Emergency Fund Target, other contributions
- Monthly close: reconciles the planned vs actual, rolls over leftover and print one screen summary
