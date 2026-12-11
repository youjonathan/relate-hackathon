# Part reports

Every part of the team's plan that ends gets one report: `PartReport`, a record in the plan (switch `part_reports`, off in the shipped `switches.json`). It answers what a person asks when they come back: what was done, what is left in order, where the work is, and what the last test said.

## What a report holds

`end` is `done`, `given-back` or `failed`. `by` is `helper` when the words are the helper's own and `program` when the program wrote them. The other fields are `at`, `title`, `branch`, `commit` (the branch's last commit), `tests` (the last test line, empty when none ran), `text` (at most 2000 characters, the store's field limit) and `note` (the file the words came from, empty for a program's own words). The record says in the plan which part it `REPORTS_ON`, which Agent it was `REPORTED` by, and, for a give-back, which `GiveBack` it is the `REPORT_OF`. One end gets one report: every writer first looks for one already recorded since the helper started on that branch.

## Who writes it, and where

- **A helper's own words.** A helper that finishes commits a file on its branch at `.all-nighter/reports/<part id>.md`. The overnight run reads it at the helper's end and records it with `by` helper and `note` that path. A helper that gives its part back itself (`python -m gatekeeper.hooks give-back`) has its state note, `.all-nighter/given-back/<part id>.md`, recorded as the report.
- **The overnight run** (`overnight/runner.py`, `part_report`) records one report for each helper that ends with a part: `done` when it finished and merged (or finished with no test command, so the work waits on its branch), `given-back` when the run gave the part back, `failed` otherwise (its branch was not merged, its "done when" list was not all met, the run stopped it, it stopped to ask a person, or its process ended with no work list). It saves the report in the helper's `record.json` under `report`.
- **The program's words.** With no file from the helper, the program writes the report from the record only (`partreport.program_report`): the part, the helper, how it ended, the branch, its commits and the test line. No model writes it.
- **A gone holder.** When a helper's holder is gone and the part is given back with a state note (`holdernote.py`), that give-back gets a report too.

## Who reads it

- **Talk.** "Since you last looked" lists the reports first, newest first, one line each (`partreport.line`), then the other news as before. The lines are never given to the model and never counted in the news total. The panel (`talk-next.js`) and the dock's You conversation each show the line with a button that opens the full report; the full report is `GET /api/reports/<id>`.
- **The morning summary** (`overnight/summary.py`, `./all-nighter summary`) has a "Reports" section between the run's lines and "Waiting for you": the same lines in the same order, the full text under each, then the branch, the last commit and the last test line. The text is the plan's, not the run's saved copy, when the plan can be read.
- **A fresh helper** that takes the part on can read the report.

## What stays off

With `part_reports` off no report is recorded, a helper's `record.json` has no `report` key, Talk's news and the dock have no report line, `GET /api/reports/<id>` is an address the server does not know, and the summary has no "Reports" section.

Tests: `tests/test_partreport.py`, `test_part_reports_hooks.py`, `test_part_reports_runner.py`, `test_part_reports_news.py`, `test_part_reports_summary.py`, and `test_part_reports_e2e.py` (one run ends three parts, done with the helper's file, given back with no note, and failed with a refused merge; the plan, Talk and the summary tell the same three).
