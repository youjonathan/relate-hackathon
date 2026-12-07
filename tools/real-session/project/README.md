# Pantry Weekend

A command-line tool, made of four independent parts, that a small food pantry's coordinator runs over one weekend. Python standard library only, no network. Each part is a set of modules in `pantry/` with their own test files in `tests/` (see the build lists below) and needs nothing from the other parts.

Run all tests: `python -m unittest discover -s tests`

## The four parts

**A. Shift roster** (`pantry/roster.py`, `tests/test_roster.py`). Reads shift lines of the form `name,day,start,end` and prints one line per volunteer, sorted by name, such as `Ana: Sat 09:00-12:00`.

**B. Stock count** (`pantry/stock.py`, `tests/test_stock.py`). Keeps a count of items in a dict: `add(stock, item, n)` and `remove(stock, item, n)` change it (remove never goes below zero and raises `ValueError` for an item not in stock), and `low_items(stock, limit)` returns the items whose count is at or below `limit`, sorted by name.

**C. Reminders** (`pantry/reminders.py`, `tests/test_reminders.py`). Builds one text-message reminder for each shift: `reminder_text(name, day, start)` gives a message such as `Hi Ana, your pantry shift is Sat at 09:00. Reply STOP to skip reminders.`, and `build_reminders(shifts)` (a list of dicts with the keys `name`, `day` and `start`) gives one message for each, none longer than 160 characters.

**D. Weekly report** (`pantry/report.py`, `tests/test_report.py`). Reads log lines of the form `day,kind,amount`: `summarize(lines)` returns the total amount for each kind and the busiest day (the day with the largest sum of amounts; on a tie, the day name that comes first alphabetically), and `format_report(summary)` returns a short text report.

## Build lists

Each part is built as a list of 30 small modules, in the order given. Every module is its own file in `pantry/` and has its own test file in `tests/` named `test_` plus the module's name. Every function in a module checks its inputs and raises `ValueError` with a clear message for the bad inputs its item names. Each test file tests every function, every named error case and at least one edge case. A module may use the earlier modules of its own part and nothing else in the package. Every module and test file of a part starts with that part's name, such as `roster` or `report`.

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
19. `pantry/roster_breaks.py` and `tests/test_roster_breaks.py`: `add_breaks(shifts, after_minutes=240, break_minutes=30)` splits a shift longer than `after_minutes` into two shifts around a break.
20. `pantry/roster_rotation.py` and `tests/test_roster_rotation.py`: `rotate(names, days, slots)` hands out slots to volunteers round-robin, one list of shifts per day.
21. `pantry/roster_availability.py` and `tests/test_roster_availability.py`: `parse_availability(text)` reads lines such as `Ana:Sat,Sun`, `available_on(avail, day)`, `who_can_work(avail, day)` sorted by name.
22. `pantry/roster_assign.py` and `tests/test_roster_assign.py`: `assign(avail, needs)` fills `{day: head count}` from the availability, giving shifts to the volunteer with the fewest so far; `ValueError` when a day cannot be filled.
23. `pantry/roster_conflicts.py` and `tests/test_roster_conflicts.py`: `conflict_report(shifts)` gives one text line per overlap found by `roster_overlap`, or `no conflicts`.
24. `pantry/roster_limits.py` and `tests/test_roster_limits.py`: `check_limits(shifts, max_day_minutes, max_week_minutes)` lists each volunteer and day that is over.
25. `pantry/roster_names.py` and `tests/test_roster_names.py`: `clean_name(name)` (spaces, case), `same_person(a, b)`, `dedupe_names(shifts)` joins spellings of one volunteer.
26. `pantry/roster_ical.py` and `tests/test_roster_ical.py`: `shift_to_ical(shift, date)` gives the lines of one calendar event (`BEGIN:VEVENT` to `END:VEVENT`) for a shift on an ISO date.
27. `pantry/roster_week.py` and `tests/test_roster_week.py`: `week_grid(shifts)` gives a text grid with a column per day and a row per hour, each cell the head count.
28. `pantry/roster_diff.py` and `tests/test_roster_diff.py`: `diff_rosters(old, new)` gives the added, removed and changed shifts.
29. `pantry/roster_fairness.py` and `tests/test_roster_fairness.py`: `spread(shifts)` gives the least, most and mean minutes per volunteer, `fairness_text(shifts)`.
30. `pantry/roster_json.py` and `tests/test_roster_json.py`: `export_json(shifts)` and `import_json(text)`, which checks every field and raises `ValueError` naming the bad one.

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
19. `pantry/stock_shelf_life.py` and `tests/test_stock_shelf_life.py`: `SHELF_LIFE_DAYS` by category, `expiry_for(item, received)` gives the ISO expiry date.
20. `pantry/stock_locations.py` and `tests/test_stock_locations.py`: shelf codes such as `A3`: `valid_location(code)`, `place(locations, item, code)`, `items_in(locations, code)`, `move(locations, item, code)`.
21. `pantry/stock_alerts.py` and `tests/test_stock_alerts.py`: `alerts(stock, limits, dated_items, today)` gives text lines, each starting `HIGH`, `MEDIUM` or `LOW`, most urgent first.
22. `pantry/stock_usage.py` and `tests/test_stock_usage.py`: `usage_rate(log, item, days)` gives the average removed per day, `days_left(stock, item, rate)`.
23. `pantry/stock_forecast.py` and `tests/test_stock_forecast.py`: `forecast(stock, rates, days)` gives the projected counts (never below zero), `first_stockout(stock, rates)`.
24. `pantry/stock_prices.py` and `tests/test_stock_prices.py`: `parse_prices(text)` reads `item,cents` lines, `total_value(stock, prices)`; `ValueError` for an item with no price.
25. `pantry/stock_budget.py` and `tests/test_stock_budget.py`: `plan_purchases(shortfalls, prices, budget_cents)` buys the cheapest items first and gives what to buy and what is left.
26. `pantry/stock_donors.py` and `tests/test_stock_donors.py`: `donor_summary(donations)`, `top_donors(donations, n)`, `thanks_lines(donations)`.
27. `pantry/stock_transfers.py` and `tests/test_stock_transfers.py`: `transfer(from_stock, to_stock, item, n)` gives two new dicts; `ValueError` when there is not enough.
28. `pantry/stock_count_sheet.py` and `tests/test_stock_count_sheet.py`: `count_sheet(stock)` gives printable lines such as `beans ____ (recorded 12)`, `parse_sheet(text)` reads the filled sheet back.
29. `pantry/stock_dietary.py` and `tests/test_stock_dietary.py`: tags such as `halal`, `vegan`, `gluten-free`: `tag_items(tags, item, tag)`, `items_with_tag(tags, tag)`, `tag_report(stock, tags)`.
30. `pantry/stock_history.py` and `tests/test_stock_history.py`: `monthly_history(log)` gives added and removed totals per month (`YYYY-MM`) for each item.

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
19. `pantry/reminders_dates.py` and `tests/test_reminders_dates.py`: `format_date(iso)` gives `Sat Dec 12`, `days_between(a, b)`, `ValueError` for a bad date.
20. `pantry/reminders_groups.py` and `tests/test_reminders_groups.py`: `group_by_day(reminders)` and `group_by_hour(reminders)`, each keeping the input order in a group.
21. `pantry/reminders_contacts.py` and `tests/test_reminders_contacts.py`: `parse_contacts(text)` reads `name,phone` lines, `phone_for(contacts, name)`, `missing_phones(contacts, names)`.
22. `pantry/reminders_notes.py` and `tests/test_reminders_notes.py`: `add_note(message, note)` puts a coordinator's note before the STOP sentence and keeps the whole message within 160 characters, `ValueError` when it cannot.
23. `pantry/reminders_escalation.py` and `tests/test_reminders_escalation.py`: `next_kind(kind, replied)` goes `first` to `day_before` to `morning_of` when there is no reply, and gives `None` after a reply.
24. `pantry/reminders_replies.py` and `tests/test_reminders_replies.py`: `classify_reply(text)` gives `confirm` (`Y`, `yes`, `ok`), `cancel` (`N`, `no`, `can't`) or `unknown`, ignoring case and punctuation.
25. `pantry/reminders_confirmations.py` and `tests/test_reminders_confirmations.py`: `confirmations(shifts, replies)` gives who confirmed, who cancelled and who has not answered.
26. `pantry/reminders_cost.py` and `tests/test_reminders_cost.py`: `cost_cents(messages, cents_per_segment=1)` uses `reminders_length`, `cost_text(messages)`.
27. `pantry/reminders_rate.py` and `tests/test_reminders_rate.py`: `schedule_with_limit(messages, per_minute)` gives each message a send offset in seconds so that no minute has more than `per_minute`.
28. `pantry/reminders_audit.py` and `tests/test_reminders_audit.py`: `audit(messages, shifts)` lists missing, duplicate and over-length messages as text lines.
29. `pantry/reminders_csv.py` and `tests/test_reminders_csv.py`: `messages_to_csv(messages)` and `messages_from_csv(text)`, with quoting for commas and quotes.
30. `pantry/reminders_digest.py` and `tests/test_reminders_digest.py`: `digest(shifts, messages)` gives a short text for the coordinator: how many messages, how many people, the longest message.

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
19. `pantry/report_weeks.py` and `tests/test_report_weeks.py`: `week_of(iso_date)` gives the Monday of that week, `split_weeks(dated_records)`.
20. `pantry/report_percent.py` and `tests/test_report_percent.py`: `share_of_total(totals)` gives each kind's percent of the total, rounded half up; an empty or zero total gives `{}`.
21. `pantry/report_ranking.py` and `tests/test_report_ranking.py`: `rank(totals)` ranks largest first, equal totals share a rank (1, 2, 2, 4).
22. `pantry/report_running.py` and `tests/test_report_running.py`: `running_totals(day_totals)` in day order, `cumulative_percent(day_totals)`.
23. `pantry/report_peaks.py` and `tests/test_report_peaks.py`: `peak_day_by_kind(records)` gives the day with most of each kind (a tie goes to the day name first alphabetically).
24. `pantry/report_goals.py` and `tests/test_report_goals.py`: `check_goals(totals, goals)` gives met, missed and the shortfall for each kind; `ValueError` for a negative goal.
25. `pantry/report_budget.py` and `tests/test_report_budget.py`: `budget_lines(spent, budget)` gives text lines such as `food: 120.00 of 150.00 (80%)`, `OVER` when above.
26. `pantry/report_duplicates.py` and `tests/test_report_duplicates.py`: `find_duplicate_lines(lines)` and `drop_duplicates(lines)`, keeping the first of each in order.
27. `pantry/report_units.py` and `tests/test_report_units.py`: `convert_amount(value, from_unit, to_unit)` for kg, g, lb and oz; `ValueError` for an unknown unit.
28. `pantry/report_notes.py` and `tests/test_report_notes.py`: `parse_notes(text)` reads `day: text` lines, `attach_notes(summary, notes)`.
29. `pantry/report_html.py` and `tests/test_report_html.py`: `render_html(summary)` gives a small table with every value escaped.
30. `pantry/report_check.py` and `tests/test_report_check.py`: `validate_report(lines)` gives one list of problems: bad lines, negative amounts, unknown kinds, days out of order.
