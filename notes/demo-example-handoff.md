Hand-off: the example's demo story (branch build/demo-example)

Done and committed: demo/sessions/make_example.py (story appended after version 2), demo/sessions/example/ and demo/store/ made again, trycmd.py DEMO section, tests/test_try.py and tests/test_session.py updated, docs, CLAUDE.md, README lines, stills.py (demo.png, newchange-breaks.png).

Known failing tests (after the story, real consequences of priya-claude-2 taking a second task):
- tests/test_pagedata.py::test_in_the_played_example_every_helper_built_its_one_work_before_the_change: priya-claude-2 now has 2 works (Dashboard 'built before the change', Dashboard filters 'built after it heard'); coverage line is 'all 6 pieces' and 87 log records.
- tests/test_pagedata.py::test_a_work_taken_after_the_change_..._through_change: coverage now 'all 7 pieces of work labelled', 90 log records.
- tests/test_person_words.py::test_try_prints_none_of_the_old_words_outside_its_queries: the DEMO section prints '(choice-maya-dashboard)' (from cli._change_line); fix by printing the part title only in trycmd.demo_section (own change line), not by editing cli.py.
- Not yet re-run since the test edits: tests/test_try.py, tests/test_session.py (87 counts), the quick set, the screen tests.
- Stills: demo.png and newchange-breaks.png were never taken; the last run failed on the wait for /api/demo (fixed: it reads demo.steps) and a rerun was killed at the step limit.

Left (if this note is still here, check git log first):
1. Fix remaining tests that count the example: tests/test_pagedata.py (priya-claude-2 now has two works; the "built" lists and "all N pieces of work labelled" lines), tests/test_person_words.py (try output now has a DEMO section; its banned-words check).
2. Run the stills tool (`/opt/miniconda3/bin/python tools/screen-stills/stills.py OUT`), look at demo.png and newchange-breaks.png, copy demo.png to the vault Outbox as `Relate demo check still 2026-12-03.png` (that file only).
3. Run the quick set and the screen tests listed in the brief and paste the last lines.
