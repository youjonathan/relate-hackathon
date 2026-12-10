# Pantry Weekend

A command-line tool, made of four independent parts, that a small food pantry's coordinator runs over one weekend. Python standard library only, no network. Each part is a set of modules in `pantry/` with their own test files in `tests/` (see the build lists below) and needs nothing from the other parts.

Run all tests: `python -m unittest discover -s tests`

## The four parts

**A. Shift roster** (`pantry/roster.py`, `tests/test_roster.py`). Reads shift lines of the form `name,day,start,end` and prints one line per volunteer, sorted by name, such as `Ana: Sat 09:00-12:00`.

**B. Stock count** (`pantry/stock.py`, `tests/test_stock.py`). Keeps a count of items in a dict: `add(stock, item, n)` and `remove(stock, item, n)` change it (remove never goes below zero and raises `ValueError` for an item not in stock), and `low_items(stock, limit)` returns the items whose count is at or below `limit`, sorted by name.

**C. Reminders** (`pantry/reminders.py`, `tests/test_reminders.py`). Builds one text-message reminder for each shift: `reminder_text(name, day, start)` gives a message such as `Hi Ana, your pantry shift is Sat at 09:00. Reply STOP to skip reminders.`, and `build_reminders(shifts)` (a list of dicts with the keys `name`, `day` and `start`) gives one message for each, none longer than 160 characters.

**D. Weekly report** (`pantry/report.py`, `tests/test_report.py`). Reads log lines of the form `day,kind,amount`: `summarize(lines)` returns the total amount for each kind and the busiest day (the day with the largest sum of amounts; on a tie, the day name that comes first alphabetically), and `format_report(summary)` returns a short text report.

## Build lists

Each part is built as a list of 55 small modules, in the order given. Every module is its own file in `pantry/` and has its own test file in `tests/` named `test_` plus the module's name. Every function in a module checks its inputs and raises `ValueError` with a clear message for the bad inputs its item names. Each test file tests every function, every named error case and at least one edge case. A module may use the earlier modules of its own part and nothing else in the package. Every module and test file of a part starts with that part's name, such as `roster` or `report`.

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
31. `pantry/roster_holidays.py` and `tests/test_roster_holidays.py`: `HOLIDAYS` as ISO dates, `is_holiday(date)`, `skip_holidays(dates)`; `ValueError` for a bad date.
32. `pantry/roster_vacations.py` and `tests/test_roster_vacations.py`: `parse_vacations(text)` reads `name,from,to` lines, `on_vacation(vacations, name, date)`, `available_dates(vacations, name, dates)`.
33. `pantry/roster_preferences.py` and `tests/test_roster_preferences.py`: `parse_preferences(text)` reads `name:Sat morning`, `preference_score(prefs, shift)` gives 0 to 2.
34. `pantry/roster_morning.py` and `tests/test_roster_morning.py`: `period_of(start)` gives `morning`, `afternoon` or `evening`, `split_by_period(shifts)`.
35. `pantry/roster_lead.py` and `tests/test_roster_lead.py`: `pick_leads(shifts, experienced)` names one experienced volunteer for each day, `ValueError` when a day has none.
36. `pantry/roster_training.py` and `tests/test_roster_training.py`: `needs_training(shifts, trained)` lists volunteers on a shift who are not trained, `pair_with_trained(shifts, trained)`.
37. `pantry/roster_headcount.py` and `tests/test_roster_headcount.py`: `headcount_needs(expected_visitors)` gives volunteers needed per day (one per 15 visitors, at least 2), `shortfall(shifts, needs)`.
38. `pantry/roster_skills.py` and `tests/test_roster_skills.py`: `skills_present(shifts, skills, day, minute)` gives the set of skills on hand at that time (`skills` maps a volunteer to a list of skills such as `forklift` or `spanish`), `missing_skills(shifts, skills, day, needed)` lists the hours where a needed skill is missing; `ValueError` for a volunteer on a shift who is not in `skills`.
39. `pantry/roster_late.py` and `tests/test_roster_late.py`: `late_arrivals(shifts, arrivals)` compares planned and actual start times and gives minutes late, `late_text(...)`.
40. `pantry/roster_signin.py` and `tests/test_roster_signin.py`: `parse_signins(text)` reads `name,day,time` lines, `missing_signins(shifts, signins)`, `no_shows(...)`.
41. `pantry/roster_sub.py` and `tests/test_roster_sub.py`: `find_substitute(shifts, avail, name, day)` picks the available volunteer with the fewest minutes, `ValueError` when no one can.
42. `pantry/roster_cancel.py` and `tests/test_roster_cancel.py`: `cancel_shift(shifts, name, day)` returns a new list without it and a text line, `ValueError` when not found.
43. `pantry/roster_pairs.py` and `tests/test_roster_pairs.py`: `pair_up(names)` pairs volunteers who work together (the first with the last), `pair_text(pairs)`.
44. `pantry/roster_zones.py` and `tests/test_roster_zones.py`: `ZONES` such as `door`, `shelves`, `pickup`; `assign_zones(shifts)` spreads each hour's volunteers over the zones.
45. `pantry/roster_zonecheck.py` and `tests/test_roster_zonecheck.py`: `uncovered_zones(zone_shifts, hour)` lists zones with nobody, `zone_report(zone_shifts)`.
46. `pantry/roster_overtime.py` and `tests/test_roster_overtime.py`: `overtime(shifts, limit_minutes)` gives minutes over the limit for each volunteer, `overtime_text(...)`.
47. `pantry/roster_streaks.py` and `tests/test_roster_streaks.py`: `longest_streak(shifts, name)` counts days in a row worked, `streak_report(shifts)`.
48. `pantry/roster_rest.py` and `tests/test_roster_rest.py`: `rest_violations(shifts, min_rest_minutes)` finds a volunteer whose rest between two shifts on one day is too short.
49. `pantry/roster_template.py` and `tests/test_roster_template.py`: `make_template(shifts)` keeps the pattern of a week, `apply_template(template, names)` fills it with new names.
50. `pantry/roster_season.py` and `tests/test_roster_season.py`: `weeks(shifts, count)` repeats a week's roster with week numbers, `week_label(n)`.
51. `pantry/roster_history.py` and `tests/test_roster_history.py`: `add_week(history, week_label, shifts)` and `hours_so_far(history, name)` over past weeks.
52. `pantry/roster_recognition.py` and `tests/test_roster_recognition.py`: `milestones(history, name)` gives badges at 10, 25 and 50 hours, `thank_you_lines(history)`.
53. `pantry/roster_printout.py` and `tests/test_roster_printout.py`: `printout(shifts)` gives one page of text for the door: a title, the day, then the lines of `roster_table`.
54. `pantry/roster_summary_week.py` and `tests/test_roster_summary_week.py`: `week_summary(shifts)` gives the totals, busiest day, uncovered hours and overlaps in one text, using earlier modules.
55. `pantry/roster_selfcheck.py` and `tests/test_roster_selfcheck.py`: `selfcheck(text)` reads, validates and checks a roster text and returns `(ok, problems)`, using earlier modules.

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
31. `pantry/stock_supplier.py` and `tests/test_stock_supplier.py`: `parse_suppliers(text)` reads `item,supplier,days` lines, `supplier_for(suppliers, item)`, `lead_time(suppliers, item)`.
32. `pantry/stock_orders.py` and `tests/test_stock_orders.py`: `make_order(shortfalls, suppliers)` groups the buying list by supplier, `order_text(order)`.
33. `pantry/stock_receiving.py` and `tests/test_stock_receiving.py`: `receive_order(stock, order, delivered)` adds what arrived and returns what is still owed, `ValueError` for more than ordered.
34. `pantry/stock_spoilage.py` and `tests/test_stock_spoilage.py`: `write_off(stock, item, n, reason)` removes spoiled items and returns the new stock and a log line.
35. `pantry/stock_rotation.py` and `tests/test_stock_rotation.py`: `rotation_order(batches)` lists batches oldest first, `rotation_text(batches)`.
36. `pantry/stock_bins.py` and `tests/test_stock_bins.py`: `BIN_SIZES` by category, `bins_needed(stock, category)`, `bins_report(stock)`.
37. `pantry/stock_weights.py` and `tests/test_stock_weights.py`: `parse_weights(text)` reads `item,grams` lines, `total_weight(stock, weights)`, `ValueError` for an unknown item.
38. `pantry/stock_nutrition.py` and `tests/test_stock_nutrition.py`: `NUTRITION` of calories per item, `calories(stock, item)`, `meal_count(stock, calories_per_meal)`.
39. `pantry/stock_packing.py` and `tests/test_stock_packing.py`: `pack_boxes(stock, box_contents)` fills family boxes from stock and gives the boxes and what is left, `ValueError` for an impossible box.
40. `pantry/stock_families.py` and `tests/test_stock_families.py`: `parse_families(text)` reads `name,size`, `box_size_for(size)` gives small, medium or large.
41. `pantry/stock_distribution.py` and `tests/test_stock_distribution.py`: `distribute(stock, families)` gives each family a box by size and returns the new stock and the log.
42. `pantry/stock_visits.py` and `tests/test_stock_visits.py`: `record_visit(visits, family, date)`, `visits_in_month(visits, family, month)`, `too_often(visits, family, limit)`.
43. `pantry/stock_walkin.py` and `tests/test_stock_walkin.py`: `walk_in_estimate(history)` averages the families seen per day of the week, `staff_hint(estimate)`.
44. `pantry/stock_peaks.py` and `tests/test_stock_peaks.py`: `busiest_removal_day(log)` and `peak_items(log, n)` give the days and items with most removals.
45. `pantry/stock_seasonal.py` and `tests/test_stock_seasonal.py`: `season_of(date)` gives `winter` to `autumn`, `seasonal_targets(season, base_targets)` raises soup targets in winter.
46. `pantry/stock_substitutes.py` and `tests/test_stock_substitutes.py`: `SUBSTITUTES` such as rice for pasta, `substitute_for(item, stock)` gives an item in stock.
47. `pantry/stock_allergens.py` and `tests/test_stock_allergens.py`: `ALLERGENS` such as peanuts and milk, `contains(item, allergen)`, `safe_items(stock, allergen)`.
48. `pantry/stock_labels.py` and `tests/test_stock_labels.py`: `label(item, expiry)` gives a printable label text such as `BEANS | use by 2026-12-20`, `labels_for(batches)`.
49. `pantry/stock_barcodes.py` and `tests/test_stock_barcodes.py`: `check_digit(code)` and `valid_barcode(code)` for 12-digit codes, `ValueError` for a code of the wrong length.
50. `pantry/stock_receipts.py` and `tests/test_stock_receipts.py`: `receipt(donor, donations)` gives text lines of a donation receipt with a total count.
51. `pantry/stock_reconcile.py` and `tests/test_stock_reconcile.py`: `reconcile(recorded, counted, tolerance)` accepts small differences and lists the rest, using `stock_audit`.
52. `pantry/stock_roles.py` and `tests/test_stock_roles.py`: `ROLES` such as `volunteer` and `manager`, `may(role, action)`, `ValueError` for an unknown role.
53. `pantry/stock_backup.py` and `tests/test_stock_backup.py`: `backup_text(stock)` and `restore_text(text)` for a stock dict, checking every line.
54. `pantry/stock_dashboard.py` and `tests/test_stock_dashboard.py`: `dashboard(stock, limits, dated, today)` gives a short text with totals, low items, expiring items and the value, using earlier modules.
55. `pantry/stock_selfcheck.py` and `tests/test_stock_selfcheck.py`: `selfcheck(stock)` runs the validators of the earlier modules and returns `(ok, problems)`.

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
31. `pantry/reminders_lang.py` and `tests/test_reminders_lang.py`: `GREETINGS` for `en`, `es` and `zh`, `greeting(language, name)`, `ValueError` for an unknown language.
32. `pantry/reminders_prefs.py` and `tests/test_reminders_prefs.py`: `parse_prefs(text)` reads `name,language,tone`, `prefs_for(prefs, name)` with defaults.
33. `pantry/reminders_timing.py` and `tests/test_reminders_timing.py`: `best_send_time(day, start, prefs)` moves a send into a volunteer's chosen hours, never inside quiet hours.
34. `pantry/reminders_weather.py` and `tests/test_reminders_weather.py`: `weather_note(forecast)` gives a short sentence such as `Bring a coat, it will rain.`, `add_weather(message, forecast)` within 160 characters.
35. `pantry/reminders_address.py` and `tests/test_reminders_address.py`: `ADDRESS`, `address_line()`, `with_address(message)` only when it still fits in 160 characters.
36. `pantry/reminders_parking.py` and `tests/test_reminders_parking.py`: `parking_note(day)` gives a note for weekdays and weekends, `ValueError` for a bad day.
37. `pantry/reminders_shortlinks.py` and `tests/test_reminders_shortlinks.py`: `short_code(n)` gives a base-36 code, `short_link(base, n)`, `parse_short_link(link)`.
38. `pantry/reminders_unsubscribe.py` and `tests/test_reminders_unsubscribe.py`: `UnsubscribeList` with `add(phone)`, `contains(phone)`, `to_lines()`, `from_lines(lines)`.
39. `pantry/reminders_consent.py` and `tests/test_reminders_consent.py`: `consent_status(consents, phone)` gives `yes`, `no` or `unknown`, `sendable(consents, messages)`.
40. `pantry/reminders_quotas.py` and `tests/test_reminders_quotas.py`: `daily_quota(messages_sent, limit)` gives what is left, `ValueError` for a negative number, `split_over_days(messages, limit)`.
41. `pantry/reminders_queue.py` and `tests/test_reminders_queue.py`: `Queue` with `push(message, send_at)`, `due(now)`, `pop_due(now)`, kept in send order.
42. `pantry/reminders_status.py` and `tests/test_reminders_status.py`: `STATUSES` such as `queued`, `sent`, `failed`, `replied`, `advance(status, event)`, `ValueError` for a move not allowed.
43. `pantry/reminders_delivery.py` and `tests/test_reminders_delivery.py`: `parse_delivery_report(text)` reads `phone,status` lines, `failed_phones(report)`.
44. `pantry/reminders_resend.py` and `tests/test_reminders_resend.py`: `resend_list(messages, report)` picks the failed messages, at most 3 attempts each.
45. `pantry/reminders_templates_check.py` and `tests/test_reminders_templates_check.py`: `check_template(text)` finds fields in braces, `ValueError` for an unclosed brace, `unused_fields(template, fields)`.
46. `pantry/reminders_placeholders.py` and `tests/test_reminders_placeholders.py`: `fill(template, fields)` replaces `{name}` and friends, leaves nothing unfilled, `ValueError` naming the missing field.
47. `pantry/reminders_encoding.py` and `tests/test_reminders_encoding.py`: `is_gsm(text)` says whether a message uses only the basic SMS characters, `strip_to_gsm(text)` replaces curly quotes and dashes.
48. `pantry/reminders_emoji.py` and `tests/test_reminders_emoji.py`: `has_emoji(text)`, `segments_with_emoji(text)` counting 70 characters per segment when there is one.
49. `pantry/reminders_testsend.py` and `tests/test_reminders_testsend.py`: `test_message(phone)` gives a labelled test message, `is_test(message)`, `without_tests(messages)`.
50. `pantry/reminders_ab.py` and `tests/test_reminders_ab.py`: `assign_variant(phone, variants)` picks a variant by a fixed hash so the same phone always gets the same one, `variant_counts(assignments)`.
51. `pantry/reminders_metrics.py` and `tests/test_reminders_metrics.py`: `reply_rate(sent, replies)` gives a percent or `None`, `metrics_text(...)`.
52. `pantry/reminders_timeline.py` and `tests/test_reminders_timeline.py`: `timeline(events)` sorts send, delivery and reply events for one volunteer into text lines.
53. `pantry/reminders_archive.py` and `tests/test_reminders_archive.py`: `archive_lines(messages, date)` and `load_archive(lines)` keep a record of what was sent.
54. `pantry/reminders_coordinator.py` and `tests/test_reminders_coordinator.py`: `coordinator_summary(shifts, replies)` says who is confirmed, who is missing and who to phone, using earlier modules.
55. `pantry/reminders_selfcheck.py` and `tests/test_reminders_selfcheck.py`: `selfcheck(messages)` checks length, opt-outs, the STOP sentence and duplicates of the earlier modules, returns `(ok, problems)`.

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
31. `pantry/report_months.py` and `tests/test_report_months.py`: `month_of(date)` gives `YYYY-MM`, `by_month(dated_records)`, `ValueError` for a bad date.
32. `pantry/report_year.py` and `tests/test_report_year.py`: `year_totals(dated_records)` gives totals per month and per kind, `best_month(totals)`.
33. `pantry/report_growth.py` and `tests/test_report_growth.py`: `growth(old, new)` gives the percent change or `None`, `growth_table(old_totals, new_totals)`.
34. `pantry/report_forecast.py` and `tests/test_report_forecast.py`: `moving_average(values, window)` and `forecast_next(values, window=3)`, `ValueError` for a window larger than the data.
35. `pantry/report_seasonality.py` and `tests/test_report_seasonality.py`: `weekday_profile(records)` gives each weekday's share of the total, `busiest_weekday(profile)`.
36. `pantry/report_visitors.py` and `tests/test_report_visitors.py`: `parse_visitors(lines)` reads `day,families,people`, `average_family_size(rows)`, `visitors_text(rows)`.
37. `pantry/report_meals.py` and `tests/test_report_meals.py`: `meals_served(pounds, pounds_per_meal=1.2)`, `meals_by_day(records)`.
38. `pantry/report_cost.py` and `tests/test_report_cost.py`: `cost_per_meal(spent, meals)` gives dollars and cents, `ValueError` for zero meals.
39. `pantry/report_grants.py` and `tests/test_report_grants.py`: `grant_report(totals, grant_name)` gives the lines a funder asks for: people served, meals, pounds.
40. `pantry/report_donors.py` and `tests/test_report_donors.py`: `donor_totals(records)` for kind `donation`, `repeat_donors(records, n)`.
41. `pantry/report_volunteers.py` and `tests/test_report_volunteers.py`: `volunteer_hours(records)` for kind `hours`, `top_volunteers(records, n)`.
42. `pantry/report_waste.py` and `tests/test_report_waste.py`: `waste_share(records)` is the percent of pounds in kind `waste`, `waste_flag(share, limit)`.
43. `pantry/report_categories.py` and `tests/test_report_categories.py`: `CATEGORY_OF_KIND` and `totals_by_category(totals)`, `ValueError` for an unknown kind with strict on.
44. `pantry/report_targets.py` and `tests/test_report_targets.py`: `TARGETS` per kind and `target_status(totals)` gives `ahead`, `on track` or `behind`.
45. `pantry/report_alerts.py` and `tests/test_report_alerts.py`: `alerts(totals, targets, waste_limit)` gives text lines, most serious first.
46. `pantry/report_comparison_text.py` and `tests/test_report_comparison_text.py`: `compare_text(this_week, last_week)` gives a plain sentence for each kind that changed more than 10 percent.
47. `pantry/report_headline.py` and `tests/test_report_headline.py`: `headline(summary)` gives one sentence such as `Busiest day: Sat with 120.00 pounds.`.
48. `pantry/report_glossary.py` and `tests/test_report_glossary.py`: `GLOSSARY` of the report's words and `explain(word)`, `ValueError` for an unknown word.
49. `pantry/report_footnotes.py` and `tests/test_report_footnotes.py`: `footnotes(summary)` lists notes for missing days and outliers, numbered from 1.
50. `pantry/report_layout.py` and `tests/test_report_layout.py`: `wrap(text, width)` and `columns(left, right, width)` for text layout, `ValueError` for width below 10.
51. `pantry/report_markdown.py` and `tests/test_report_markdown.py`: `to_markdown(summary)` gives a Markdown table with the kinds and totals, `|` in names escaped.
52. `pantry/report_json.py` and `tests/test_report_json.py`: `summary_to_json(summary)` and `summary_from_json(text)` with Decimal amounts kept as strings, `ValueError` for bad input.
53. `pantry/report_archive.py` and `tests/test_report_archive.py`: `archive_name(date)` gives `report-YYYY-MM-DD.txt`, `list_archive(names)` sorted newest first.
54. `pantry/report_digest.py` and `tests/test_report_digest.py`: `digest(lines)` gives a three-line text for the coordinator using earlier modules.
55. `pantry/report_selfcheck.py` and `tests/test_report_selfcheck.py`: `selfcheck(lines)` runs the parser, the validators and the totals checks of the earlier modules, returns `(ok, problems)`.
