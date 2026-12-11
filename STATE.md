# change-in-talk (planner state)
Row: New change merges into Talk (Jonathan 10:21 "Yes, merge").
Pieces: A engine/block (worktree change-in-talk-block, branch build/change-in-talk-block); B wiring (this worktree, branch build/change-in-talk).
Then: merge A into B, stills on Modal, review, gates.

## piece B (wiring)
Done and committed: app.js (topRight empty, key C, newRoute redirect, judgment card link), screen-demo/notes/firstplan, Python hrefs and copy
(queuestate, start, noteswrites, appwrites, talkwrites, assistant, endings, video/routes, firstplan), docs, harness (location.replace), tests for these.
Left until row talk-dock-decided (tip 2a120012) lands on origin/main: talkchat.py (_drafted, DRAFTED, OPEN_CHANGE, said_msg/_clean_said carry `change`),
talkchatwrites.py _drafted (question/<id>), screen-event.js links, talk-chat.js hook, talk-dock.js (ctx pass-through, "Write a change yourself" lines),
Talk tests (test_talk_chat*.py, test_ask_items.py, test_talk_*.py, test_screen_event.py:348, judgment cards), new tests for the hook.
Outside my list, left alone: screen-product.js:603 (New change button in the empty state), screen-video.js:489 (App.go('#/new/suggested/..'), redirected),
assistant_contract.json + relay/src/contract.json ("confirms it in New change", byte-equal copies).

## piece C (finish, 12:35)
Checked: talk-chat.js hook, talk-dock.js ctx, talkchat.py/_drafted, talkchatwrites.py question drafts, screen-event.js links are all done and match the engine (App.changeBlock.attach(host, key, ctx)).
Done now: screen-product.js empty state (quiet link "Write a change yourself"), screen-video.js (#/talk/change/suggested/ with talk on), contract JSONs say "in Talk" (byte-equal), tests/talk_standin.py + two test pins follow, tools/change-check/ (stills.py, modal_check.py, README.md), CLAUDE.md line.
Left: Modal gates, stills (after in scratchpad change-in-talk/stills/after, before with CHANGE_CHECK_COMMIT=origin/main --only bars), look at pictures, Windows run, merge origin/main if it moved (row talk-dock-decided).

## after piece C (13:00)
Also fixed from the stills and gates: act_of (talkacts.py) leaves a message with `change` out of groups and _drafted drops its act; talk-chat.js `.tc-change{width:100%}` (the block collapsed in a flex column); App.talkChat.changes + talk-dock re-attach on every draw (a block's own redraw never reached it); app.js newRoute redirects only when the talk screen is loaded (+ talk stub in test_pageserver STUBS); talkchatwrites said.get("change"); product fixture product_off_1e74243a.json edited by string (empty-state link); tests updated.
Review findings 1-9 from the reviewer (message 12:5x): NONE done (out of steps). Start with 1 to 4 (screen-new.js/talk-chat.js), then 5 to 9.
Gates: Modal sets A/B/C in scratchpad change-in-talk (mA.log mB.log mC.log). Windows run 48873071106 on the push of 72d34905 (later commits are Python and test only).

## review fixes 1-6 (13:10)
Done in screen-new.js/.css, talk-chat.js and the two test files: 1 (hashchange forgets the '' block when the person leaves #/talk/change or it is settled), 2 (handOpen exact: #/talk/change or #/talk/change/<own key>),
3 (talk-chat draw lifts .cb out before the write, restores focus/caret/scroll), 5 (Enter/Space on .cb-link/.cb-part/.cb-opt/.cb-bn and data-go), 6 (plain block "Based on" toggles, .cb-bn).
4 half: an automatic draft is made only for a block in the page (parentNode). The older unsigned draft is NOT discarded by a request: no such server route exists for change drafts
(POST /api/drafts/<id>/drop takes listing drafts only, appwrites.py _listing_draft; the screen's discard() only goes back). Needs a Python route outside this brief.
