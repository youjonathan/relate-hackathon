# Pantry Weekend

A command-line tool, made of four independent parts, that a small food pantry's coordinator runs over one weekend. Python standard library only, no network. Each part is a set of modules in `pantry/` with their own test files in `tests/` (see the build lists below) and needs nothing from the other parts.

Run all tests: `python -m unittest discover -s tests`

## The four parts

**A. Shift roster** (`pantry/roster.py`, `tests/test_roster.py`). Reads shift lines of the form `name,day,start,end` and prints one line per volunteer, sorted by name, such as `Ana: Sat 09:00-12:00`.

**B. Stock count** (`pantry/stock.py`, `tests/test_stock.py`). Keeps a count of items in a dict: `add(stock, item, n)` and `remove(stock, item, n)` change it (remove never goes below zero and raises `ValueError` for an item not in stock), and `low_items(stock, limit)` returns the items whose count is at or below `limit`, sorted by name.

**C. Reminders** (`pantry/reminders.py`, `tests/test_reminders.py`). Builds one text-message reminder for each shift: `reminder_text(name, day, start)` gives a message such as `Hi Ana, your pantry shift is Sat at 09:00. Reply STOP to skip reminders.`, and `build_reminders(shifts)` (a list of dicts with the keys `name`, `day` and `start`) gives one message for each, none longer than 160 characters.

**D. Weekly report** (`pantry/report.py`, `tests/test_report.py`). Reads log lines of the form `day,kind,amount`: `summarize(lines)` returns the total amount for each kind and the busiest day (the day with the largest sum of amounts; on a tie, the day name that comes first alphabetically), and `format_report(summary)` returns a short text report.

## Build lists

Each part is built as a list of small modules, in the order given. Every module is its own file in `pantry/` (about 100 to 150 lines, with docstrings and clear errors) and has its own test file in `tests/` (at least 12 test methods, unittest, standard library only) named `test_` plus the module's name. A module may use the earlier modules of its own part and nothing else in the package. Every module and test file of a part starts with that part's name, such as `roster` or `report`.

## Part A build list

1. `pantry/roster.py` and `tests/test_roster.py`: `read_shifts(text)` (lines `name,day,start,end` to a list of dicts with the keys `name`, `day`, `start`, `end`; blank lines skipped) and `format_roster(shifts)` (one line per volunteer, sorted by name, such as `Ana: Sat 09:00-12:00`; several shifts of one volunteer are joined with `; `).
2. `pantry/roster_times.py` and `tests/test_roster_times.py`: `parse_time("09:00")` (minutes after midnight), `format_time(minutes)`, `add_minutes(text, n)`, `duration(start, end)`; `ValueError` for `25:00`, `9:5` and the like.
3. `pantry/roster_days.py` and `tests/test_roster_days.py`: `DAYS` (Mon to Sun), `normalize_day("saturday")` giving `Sat` (case, a trailing dot and full names accepted), `day_index(day)`, `sort_days(days)`; `ValueError` for an unknown day.
4. `pantry/roster_validate.py` and `tests/test_roster_validate.py`: `check_shift(shift)` gives a list of problems (empty name, unknown day, bad time, end not after start, longer than 12 hours); an empty list means fine.
5. `pantry/roster_errors.py` and `tests/test_roster_errors.py`: `read_shifts_checked(text)` gives `(shifts, errors)` where each error reads `line N: problem`; it never raises.
6. `pantry/roster_overlap.py` and `tests/test_roster_overlap.py`: `find_overlaps(shifts)` lists pairs of shifts of the same volunteer that overlap on the same day (touching ends do not overlap).
7. `pantry/roster_hours.py` and `tests/test_roster_hours.py`: `minutes_per_volunteer(shifts)`, `format_hours(minutes)` (`3h 30m`), `hours_table(shifts)` (sorted by minutes, largest first, then name).
8. `pantry/roster_coverage.py` and `tests/test_roster_coverage.py`: `people_present(shifts, day, minute)` and `coverage_by_hour(shifts, day)` (a dict from hour 6 to 21 to a head count).
9. `pantry/roster_gaps.py` and `tests/test_roster_gaps.py`: `uncovered_hours(shifts, day, opening, closing, need=1)` lists the hours with fewer than `need` volunteers.
10. `pantry/roster_group.py` and `tests/test_roster_group.py`: `by_day`, `by_volunteer`, `by_start_hour`; each keeps the input order inside a group.
11. `pantry/roster_filter.py` and `tests/test_roster_filter.py`: `filter_shifts(shifts, day=None, name_prefix=None, min_minutes=None, after=None)`, all given conditions at once.
12. `pantry/roster_swap.py` and `tests/test_roster_swap.py`: `swap_shifts(shifts, a, b, day)` swaps the two volunteers' shifts on that day and returns a new list (the input is not changed); `ValueError` when either is not found.
13. `pantry/roster_merge.py` and `tests/test_roster_merge.py`: `merge_shifts(shifts)` joins a volunteer's touching or overlapping shifts on one day.
14. `pantry/roster_sort.py` and `tests/test_roster_sort.py`: `sort_shifts(shifts, key)` with the keys `name`, `day` and `hours`, each stable.
15. `pantry/roster_csv.py` and `tests/test_roster_csv.py`: `shifts_to_csv(shifts)` and `shifts_from_csv(text)`, with names that hold commas or quotes.
16. `pantry/roster_summary.py` and `tests/test_roster_summary.py`: `busiest_day`, `quietest_day`, `longest_shift`, `shift_count_by_day`, `summary_text(shifts)`.
17. `pantry/roster_table.py` and `tests/test_roster_table.py`: `roster_table(shifts)`, a text table with a header and aligned columns.
18. `pantry/roster_cli.py` and `tests/test_roster_cli.py`: `main(argv, text)` returns the output text for the commands `list`, `hours`, `gaps` and `check`, using the earlier modules; an unknown command gives a usage line.

## Part B build list

1. `pantry/stock.py` and `tests/test_stock.py`: `add(stock, item, n)`, `remove(stock, item, n)` and `low_items(stock, limit)` as in part B above.
2. `pantry/stock_names.py` and `tests/test_stock_names.py`: `normalize_name("  Canned  Beans ")` gives `canned beans`; `singular("tomatoes")` gives `tomato` (also `beans`, `boxes`); `canonical_key(name)` uses both.
3. `pantry/stock_units.py` and `tests/test_stock_units.py`: `parse_quantity("12 kg")` gives `(12.0, "kg")`; `to_base(quantity, unit)` converts kg, g, lb, oz, l and ml to grams or millilitres; `ValueError` for an unknown unit.
4. `pantry/stock_validate.py` and `tests/test_stock_validate.py`: `check_count(n)` (a whole number, not below zero), `check_item(name)`, `check_stock(stock)` gives a list of problems.
5. `pantry/stock_categories.py` and `tests/test_stock_categories.py`: a `CATEGORIES` table of keywords, `category_of(item)` (`other` when none match), `group_by_category(stock)`.
6. `pantry/stock_expiry.py` and `tests/test_stock_expiry.py`: with ISO dates and `datetime.date`: `days_until(date, today)`, `expired(dated_items, today)`, `expiring_soon(dated_items, today, within_days)` sorted by date.
7. `pantry/stock_batches.py` and `tests/test_stock_batches.py`: batches of (item, count, expiry date): `add_batch`, `take_oldest_first(batches, item, n)` returns what was used and what remains.
8. `pantry/stock_reorder.py` and `tests/test_stock_reorder.py`: `reorder_list(stock, targets)` gives how many of each item to buy, sorted by name; `reorder_text(...)`.
9. `pantry/stock_thresholds.py` and `tests/test_stock_thresholds.py`: per-item limits with a default: `low_items_by_limits(stock, limits, default)`.
10. `pantry/stock_log.py` and `tests/test_stock_log.py`: `record(log, kind, item, n, who)` and `replay(log)` gives the stock the log adds up to; `ValueError` when a removal in the log has nothing to remove.
11. `pantry/stock_audit.py` and `tests/test_stock_audit.py`: `compare(counted, recorded)` gives the signed difference per item, items only counted and items only recorded; `audit_text(...)`.
12. `pantry/stock_merge.py` and `tests/test_stock_merge.py`: `merge_add`, `merge_max`, `merge_min` of two stocks, each giving a new dict.
13. `pantry/stock_search.py` and `tests/test_stock_search.py`: `find(stock, text)` (prefix matches before substring matches, ignoring case), `edit_distance(a, b)`, `closest(stock, text, max_distance=2)`.
14. `pantry/stock_csv.py` and `tests/test_stock_csv.py`: `stock_to_csv(stock)` and `stock_from_csv(text)` with the header `item,count`; bad rows are reported, not raised.
15. `pantry/stock_snapshot.py` and `tests/test_stock_snapshot.py`: `snapshot(stock)` gives JSON text with sorted keys, `load(text)`, `diff(old, new)` gives added, removed and changed.
16. `pantry/stock_donations.py` and `tests/test_stock_donations.py`: `receive(stock, lines)` reads `item,n,donor` lines and gives the new stock and the total per donor.
17. `pantry/stock_table.py` and `tests/test_stock_table.py`: `stock_table(stock, limit)`, a text table with totals; low items are marked with `*`.
18. `pantry/stock_cli.py` and `tests/test_stock_cli.py`: `main(argv, text)` returns the output text for the commands `show`, `low`, `reorder` and `check`, using the earlier modules; an unknown command gives a usage line.

## Part C build list

1. `pantry/reminders.py` and `tests/test_reminders.py`: `reminder_text(name, day, start)` and `build_reminders(shifts)` as in part C above (none longer than 160 characters; a long name is shortened; a missing key raises `ValueError` naming the key).
2. `pantry/reminders_names.py` and `tests/test_reminders_names.py`: `first_name(name)`, `initials(name)`, `short_name(name, limit)` (keeps the first name, then an initial, then cuts), extra spaces removed.
3. `pantry/reminders_times.py` and `tests/test_reminders_times.py`: `spoken_time("13:30")` gives `1:30 pm`, `"09:00"` gives `9:00 am`, midnight and noon right; `ValueError` for a bad time.
4. `pantry/reminders_days.py` and `tests/test_reminders_days.py`: `long_day("Sat")` gives `Saturday`, `is_weekend(day)`, `next_date(day, from_date)` gives the ISO date of the next such day (today counts).
5. `pantry/reminders_templates.py` and `tests/test_reminders_templates.py`: `TEMPLATES` for the kinds `first`, `day_before`, `morning_of`, `thanks`; `render(kind, **fields)` checks the fields; `ValueError` for an unknown kind or a missing field.
6. `pantry/reminders_length.py` and `tests/test_reminders_length.py`: `sms_segments(text)` (160 characters in one message, 153 in each part of a longer one), `fits_one_segment(text)`, `trim_to(text, limit)` cuts at a word boundary.
7. `pantry/reminders_phones.py` and `tests/test_reminders_phones.py`: `normalize_phone("(650) 555-0123")` gives `+16505550123`, `is_valid_phone`, `mask_phone` (`+1650***0123`).
8. `pantry/reminders_optout.py` and `tests/test_reminders_optout.py`: `parse_replies(lines)` gives the set of numbers that replied `STOP` (any case, spaces around it, or `unsubscribe`), `filter_optouts(reminders, optouts)`.
9. `pantry/reminders_schedule.py` and `tests/test_reminders_schedule.py`: `send_time(day, start, hours_before=24)` gives the day and `HH:MM` to send, rolling over to the day before; `plan_sends(shifts)`.
10. `pantry/reminders_dedupe.py` and `tests/test_reminders_dedupe.py`: one reminder for a volunteer's several shifts on one day (the earliest start); `dedupe_messages(messages)`.
11. `pantry/reminders_quiet.py` and `tests/test_reminders_quiet.py`: quiet hours 21:00 to 08:00: `is_quiet(time)`, `after_quiet(day, time)` moves a send time to 08:00.
12. `pantry/reminders_batch.py` and `tests/test_reminders_batch.py`: `split_batches(messages, size)`, `batch_report(batches)` gives the count and size of each batch.
13. `pantry/reminders_log.py` and `tests/test_reminders_log.py`: a `SendLog` class with `record(name, kind, ok)`, `already_sent(name, kind)`, `to_lines()` and `from_lines(lines)`.
14. `pantry/reminders_retry.py` and `tests/test_reminders_retry.py`: `retry_plan(results)` lists the failed sends with an attempt count (at most 3), `backoff_seconds(attempt)` (30, 120, 600).
15. `pantry/reminders_tone.py` and `tests/test_reminders_tone.py`: `formal` and `friendly` wordings of each template kind, `with_tone(kind, tone, **fields)`.
16. `pantry/reminders_preview.py` and `tests/test_reminders_preview.py`: `preview(messages, limit)` gives numbered lines such as `1. Ana (Sat 09:00): the message (63 chars)` and says how many more there are.
17. `pantry/reminders_stats.py` and `tests/test_reminders_stats.py`: counts per kind, average and longest length, how many are over the limit, `stats_text(...)`.
18. `pantry/reminders_cli.py` and `tests/test_reminders_cli.py`: `main(argv, text)` returns the output text for the commands `build`, `plan`, `preview` and `stats`, using the earlier modules; an unknown command gives a usage line.

## Part D build list

1. `pantry/report.py` and `tests/test_report.py`: `summarize(lines)` and `format_report(summary)` as in part D above.
2. `pantry/report_parse.py` and `tests/test_report_parse.py`: `parse_line(line)` gives `(day, kind, amount)` (spaces around fields allowed, decimals allowed, `ValueError` otherwise), `parse_lines(lines)` gives `(records, errors)`.
3. `pantry/report_days.py` and `tests/test_report_days.py`: `normalize_day`, `DAY_ORDER`, `sort_days(days)`, `week_days(first_day)`.
4. `pantry/report_totals.py` and `tests/test_report_totals.py`: `totals_by_kind`, `totals_by_day`, `grand_total`, using `decimal.Decimal` so that 0.1 plus 0.2 is exactly 0.3.
5. `pantry/report_busiest.py` and `tests/test_report_busiest.py`: `busiest_day(totals)` (a tie goes to the day name first alphabetically), `quietest_day`, `top_n(totals, n)`.
6. `pantry/report_kinds.py` and `tests/test_report_kinds.py`: `normalize_kind` (case, spaces), `KIND_ALIASES`, `merge_kinds(totals)`.
7. `pantry/report_average.py` and `tests/test_report_average.py`: `mean`, `median`, `average_per_day(records)` for each kind; an empty input gives `None`, not an error.
8. `pantry/report_compare.py` and `tests/test_report_compare.py`: `compare_weeks(this_week, last_week)` gives the change per kind, as an amount and a percent (`None` when last week was 0).
9. `pantry/report_outliers.py` and `tests/test_report_outliers.py`: `flag_outliers(records, factor=3)` marks records above `factor` times the median of their kind.
10. `pantry/report_missing.py` and `tests/test_report_missing.py`: `missing_days(records, days)`, `missing_kinds(records, kinds)`, `completeness_text(...)`.
11. `pantry/report_trend.py` and `tests/test_report_trend.py`: `trend(day_totals)` gives `up`, `down` or `flat` by comparing the first and second half of the week.
12. `pantry/report_bars.py` and `tests/test_report_bars.py`: `bar_chart(totals, width=20)`, a text chart with `#` marks scaled to the largest total.
13. `pantry/report_table.py` and `tests/test_report_table.py`: `table(rows, headers)` with aligned columns, `money(amount)` gives `1,234.50`.
14. `pantry/report_rounding.py` and `tests/test_report_rounding.py`: `round_half_up(value, places)`, `format_amount(value, places=2)` with thousands separators and negative numbers.
15. `pantry/report_filters.py` and `tests/test_report_filters.py`: `filter_records(records, day=None, kind=None, min_amount=None)`, all given conditions at once.
16. `pantry/report_csv.py` and `tests/test_report_csv.py`: `records_to_csv(records)`, `summary_to_csv(summary)`, quoting where needed.
17. `pantry/report_text.py` and `tests/test_report_text.py`: `format_full_report(lines)` with sections for totals, busiest day, trend and missing days, using the earlier modules.
18. `pantry/report_cli.py` and `tests/test_report_cli.py`: `main(argv, text)` returns the output text for the commands `totals`, `busiest`, `full` and `check`, using the earlier modules; an unknown command gives a usage line.
