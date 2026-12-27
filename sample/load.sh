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
    add 1500 --envelope "Holidays" --account "Credit Card" --on 2026-$month-21 --note "Train tickets" --tag hill-trip --tag travel
    add 600 --envelope "Repairs" --account "Cash Wallet" --on 2026-$month-16
    add 3000 --to "Cash Wallet" --account "Sample Bank" --on 2026-$month-06 --note "Cash withdrawal"
done
add 3100 --category "Shopping" --account "Credit Card" --on 2026-11-23 --note "Over the plan"

# Money moved between accounts: top-ups, the credit card bill and investments.
for month in 10 11 12; do
    add 7500 --to "Food Card" --account "Sample Bank" --on 2026-$month-04 --note "Top-up"
    add 1000 --to "Metro Card" --account "Sample Bank" --on 2026-$month-04 --note "Top-up"
    add 2300 --to "Credit Card" --account "Sample Bank" --on 2026-$month-25 --note "Card bill"
    add 2000 --to "Fund Broker" --account "Sample Bank" --on 2026-$month-06
    add 1500 --to "Stock Broker" --account "Second Bank" --on 2026-$month-06
done

# Paid once, but meant for several months.
add 6000 --category "Transport" --account "Sample Bank" --on 2026-11-18 --months 12 \
    --note "Scooter insurance" --tag scooter
add 4500 --category "Shopping" --account "Credit Card" --on 2026-12-09 --months 6 \
    --note "Desk chair" --tag home-office

value() { "$pennywise" invest value "$1" "$2" --on "$3" >/dev/null; }
funds=(10150 10300 10240 12450 14700 17150)
stocks=(24600 25400 24100 26900 28050 30600)
for index in {0..5}; do
    month=$(printf "%02d" $((index + 7)))
    value "Fund Broker" "${funds[index]}" "2026-$month-26"
    value "Stock Broker" "${stocks[index]}" "2026-$month-26"
done

for month in 11 12; do
    "$pennywise" goal add "Rainy day fund" 2500 --on 2026-$month-08 >/dev/null
    for goal in "New laptop" "Camera" "Bicycle" "Index fund" "Gold" "Wedding gift"; do
        "$pennywise" goal add "$goal" 1500 --on 2026-$month-08 >/dev/null
    done
done

pay "Music streaming" --on 2026-12-25
pay "Phone plan" --on 2026-12-26
pay "Water delivery" --on 2026-12-26

echo "Sample data is ready. Try: pennywise subs alerts"
