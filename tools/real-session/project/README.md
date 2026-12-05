# Pantry Weekend

A command-line tool, made of four independent parts, that a small food pantry's coordinator runs over one weekend. Python standard library only, no network. Each part is its own module in `pantry/` with its own test file in `tests/` and needs nothing from the other parts.

Run all tests: `python -m unittest discover -s tests`

## The four parts

**A. Shift roster** (`pantry/roster.py`, `tests/test_roster.py`). Reads shift lines of the form `name,day,start,end` and prints one line per volunteer, sorted by name, such as `Ana: Sat 09:00-12:00`.

**B. Stock count** (`pantry/stock.py`, `tests/test_stock.py`). Keeps a count of items in a dict: `add(stock, item, n)` and `remove(stock, item, n)` change it (remove never goes below zero and raises `ValueError` for an item not in stock), and `low_items(stock, limit)` returns the items whose count is at or below `limit`, sorted by name.

**C. Reminders** (`pantry/reminders.py`, `tests/test_reminders.py`). Builds one text-message reminder for each shift: `reminder_text(name, day, start)` gives a message such as `Hi Ana, your pantry shift is Sat at 09:00. Reply STOP to skip reminders.`, and `build_reminders(shifts)` (a list of dicts with the keys `name`, `day` and `start`) gives one message for each, none longer than 160 characters.

**D. Weekly report** (`pantry/report.py`, `tests/test_report.py`). Reads log lines of the form `day,kind,amount`: `summarize(lines)` returns the total amount for each kind and the busiest day (the day with the largest sum of amounts; on a tie, the day name that comes first alphabetically), and `format_report(summary)` returns a short text report.
