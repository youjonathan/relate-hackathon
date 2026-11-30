# Bloom: the Graph screen's drawing area

`src/gatekeeper/app/bloom.js` draws the graph inside the `.gwrap` area (912 x 840) in one layout, Bloom: the signed change in the middle, the parts it reaches around it, the tasks further out, the AI helpers on the outer ring. It is a classic script that sets `window.Bloom` (and `module.exports` under node). `Bloom.render(gwrap, data)` draws and returns `{overlaps, lit, dark, late, labels}`; `Bloom.layout(graph, version, measure, size)` is the pure part with no DOM and returns marks, label boxes, the card, the tags and `lines(view)`.

## What is drawn
- The card: "Change" with its version tag (counted down the version's REPLACES chain), the sentence, a selection ring when `view.cardSelected`, `lit` while any line is lit and nothing is focused.
- Every Choice is a part mark (`mk stays|goes|new`, also given the classes `kept`, `dropped`); every Work a task mark; every Agent a helper (first letter of its name) with a two-line label: its name, then a dot and `view.helpers[id].line` as given. A "dropped" tag is red and stands before the name on left-side labels and after it on right-side ones; "new" is in the light colour; kept has none.
- Not drawn: older versions, the idea, people, heard items, files. A File inside a path becomes the bend of one curve with a "shares a file" tag. A NEEDS step carries a small "needs" text beside its curve.
- A task named like the part it serves has no label.
- Each helper's mark (`.bh`) and its label (`.bl`) carry `data-helper="<the Agent id>"`. The card keeps the class `gcard`.

## Where things go
The ellipse is centred at (456, 428) with radii 372 and 318. Parts sit at 0.42 of it (a part with no direct link to the version and a PART_OF link to another part sits at 0.58), tasks at 0.72 (0.78 under a part at 0.58), helpers on the full ellipse. Helpers whose paths share their first part are placed next to each other, with a gap between such groups. A part stands at the middle of the angles of the helpers whose paths pass through it, a task at the angle of the helper that took it. Parts and tasks on no helper's path go into the widest free gaps of their ring. Marks on one ring are kept at least 34 px apart (44 px for helpers).

Labels sit outside their mark: to the right on the right half, to the left on the left half, above or below and centred within about 20 degrees of straight up or down.

## Readability
After placing, no two labels overlap, no label covers a mark, the card, a tag or a "needs" text, and no label crosses the area's edge (a margin of 6 px at the sides, 52 px above and 56 px below, where the frame's tools sit). The layout fixes this in order: first each label takes the first free place when its mark moves along the ring (up to 30 degrees) and its label changes side; then a seeded search (the same answer every time) moves marks and changes sides at random where something still overlaps; then the ellipse shrinks a step at a time (to 0.52 of its size). If it still cannot be met, the arrangement with the fewest overlaps is kept and `render` returns their number in `overlaps` (0 when met). Font sizes never change (13 px names, 11 px second lines). The layout is kept between polls and worked out again only when the graph changes.

## The lines
For each path the route from the card to its task is lit from signing; the step from task to helper depends on the helper's `view` kind: heard (`stop`, `warned`, `go`) lit; `soon` half lit with a white dot at the middle and the rest dashed grey; `late` dashed amber. A link between drawn items that is on no path is the dim "not affected" line. Lit lines are a wide blurred stroke (glow, `#38C6F4`) under a bright core (`#E8FAFF`). With `view.focus`, that helper's route has glow and a slightly heavier core, other lit lines are half strength with no glow, and other heard helpers are `dim`.

## Motion
Done with `element.animate`, never with CSS. When `view.justSigned` on the first render of a version, each lit line draws along its length, one step after another, 0.35 s a step. A helper that turns heard while on screen: its last step fills from task to helper in 0.6 s and its second line changes; a late helper that turns heard does the same while the amber dash fades. The white dot pulses (opacity, 1.6 s a cycle). With `reducedMotion` nothing moves. A re-render keeps every element whose drawing has not changed and never restarts a motion.
