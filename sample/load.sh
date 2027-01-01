#!/usr/bin/env bash
# Fill an empty database with made-up data. Run from the project folder: bash sample/load.sh
set -euo pipefail
cd "$(dirname "$0")/.."
pennywise=.venv/bin/pennywise

add() { "$pennywise" tx add "$@" >/dev/null; }
pay() { "$pennywise" subs pay "$@" <<<"y" >/dev/null; }

"$pennywise" db seed sample/seed.toml

plan=$(mktemp)
trap 'rm "$plan"' EXIT
for month in 2026-{02..12} 2027-01; do
    sed "s/^month: .*/month: $month/" sample/plan.yaml >"$plan"
    "$pennywise" plan save "$plan"
done

# October differs from November, so the summary email has something to compare.
add 60000 --income "Main job" --account "Sample Bank" --on 2026-10-01 --note "Salary"
add 8000 --income "Evening job" --account "Sample Bank" --on 2026-10-02
add 7000 --income "Tuition" --account "Sample Bank" --on 2026-10-03
add 18000 --category "House rent" --account "Sample Bank" --on 2026-10-05
add 7200 --category "Groceries" --account "Food Card" --on 2026-10-12
add 2300 --category "Dining out" --account "Credit Card" --on 2026-10-17
add 850 --category "Transport" --account "Metro Card" --on 2026-10-10

for month in 11 12; do
    add 60000 --income "Main job" --account "Sample Bank" --on 2026-$month-01 --note "Salary"
    add 8000 --income "Evening job" --account "Sample Bank" --on 2026-$month-02
    add 7000 --income "Tuition" --account "Sample Bank" --on 2026-$month-03
    add 12000 --income "Online shop" --account "Second Bank" --on 2026-$month-05
    add 18000 --category "House rent" --account "Sample Bank" --on 2026-$month-05
    add 4200 --category "Groceries" --account "Sample Bank" --on 2026-$month-07 --note "Big shop"
    add 3900.50 --category "Groceries" --account "Food Card" --on 2026-$month-19
    add 1450 --category "Dining out" --account "Credit Card" --on 2026-$month-14 --note "Birthday dinner" --tag family
    add 850 --category "Transport" --account "Metro Card" --on 2026-$month-10 --tag travel
    add 1500 --category "Transport" --account "Credit Card" --on 2026-$month-21 --note "Train tickets" --tag hill-trip --tag travel
    add 600 --category "Utilities" --account "Cash Wallet" --on 2026-$month-16 --note "Plumber" --from-reserve
    add 3000 --to "Cash Wallet" --account "Sample Bank" --on 2026-$month-06 --note "Cash withdrawal"
done
add 3100 --category "Shopping" --account "Credit Card" --on 2026-11-23 --note "Over the plan"

# The goal follows its account, so money moved there is recorded only once.
"$pennywise" goal edit "Index fund" --account "Fund Broker" >/dev/null

# Money moved between accounts: top-ups and the credit card bill. A SIP moves money to an investment.
for month in 10 11 12; do
    add 7500 --to "Food Card" --account "Sample Bank" --on 2026-$month-04 --note "Top-up"
    add 1000 --to "Metro Card" --account "Sample Bank" --on 2026-$month-04 --note "Top-up"
    add 2300 --to "Credit Card" --account "Sample Bank" --on 2026-$month-25 --note "Card bill"
    pay "Index fund SIP" --on 2026-$month-06
    pay "Shares SIP" --on 2026-$month-06
done

# Paid once, but meant for several months.
add 6000 --category "Transport" --account "Sample Bank" --on 2026-11-18 --months 12 \
    --note "Scooter insurance" --tag scooter
add 4500 --category "Shopping" --account "Credit Card" --on 2026-12-09 --months 6 \
    --note "Desk chair" --tag home-office

value() { "$pennywise" invest value "$1" "$2" --on "2026-$3-26" --note "$4" >/dev/null; }
value "Fund Broker" 10150 07 "First value from the monthly statement"
value "Fund Broker" 10300 08 "Monthly statement"
value "Fund Broker" 10240 09 "Market fell a little"
value "Fund Broker" 12450 10 "Market went up"
value "Fund Broker" 14700 11 "Monthly statement"
value "Fund Broker" 17150 12 "Good month for the index"
value "Stock Broker" 24600 07 "First value from the app"
value "Stock Broker" 25400 08 "Bank shares went up"
value "Stock Broker" 24100 09 "Results were worse than expected"
value "Stock Broker" 26900 10 "Dividend stayed in the account"
value "Stock Broker" 28050 11 "Sold one share at a loss"
value "Stock Broker" 30600 12 "Festival season sales"

for month in 11 12; do
    "$pennywise" goal add "Rainy day fund" 2500 --on 2026-$month-08 >/dev/null
    for goal in "New laptop" "Camera" "Bicycle" "Gold" "Wedding gift"; do
        "$pennywise" goal add "$goal" 1500 --on 2026-$month-08 >/dev/null
    done
done

# Most of what the reserve gives goes to the emergency fund. A gift always has today's date.
"$pennywise" reserve give 5000 --goal "Rainy day fund" --note "Build this up first" >/dev/null
"$pennywise" reserve give 1000 --invest "Stock Broker" --account "Second Bank" \
    --note "Trying a new share" >/dev/null

pay "Music streaming" --on 2026-12-25
pay "Phone plan" --on 2026-12-26
pay "Water delivery" --on 2026-12-26

echo "Sample data is ready. Try: pennywise subs alerts"
