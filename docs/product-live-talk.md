# What Talk says about the live Product frame (switches `product_live` and `product_drawn`)

The Product screen's frame can show the team's running product (`docs/product-live.md`). Talk says what happened to it, in
three fixed-word lines in You, the person's own conversation on this laptop. They are plain lines from the program with no model
behind them (`talknext.live_events`, drawn by `talkchat._live_news`).

## The lines
Words are stand-in words (picks page).

- When a product is found, at the time it was found (`found_at`): "Product: found the <kind> <name> (<source>). Not the right one? Name it in .all-nighter/product.toml in the project." The kind is website, command-line tool, phone app's web build or desktop app's page.
- When a needed tool is missing (`found.missing` is not empty), at the same time: "Product: <name> can't run on this laptop: <what is missing>. The Product screen shows the drawing." The frame falls back to the drawing.
- When the frame began showing the product running, at `live_at`: "The Product screen now shows <name> running live (<the live word>). The drawing is one tap away." with a button "Open Product" that goes to `#/product`. The live word is the line under the frame without its "Live: " (`productlive.LINES`).

Each line is set among the other lines by its own time. Its id comes from its kind and that time (`news:productlive:found:<found_at>`, `news:productlive:missing:<found_at>`, `news:productlive:live:<live_at>`), so a read never repeats it, and "Later" and read state work as for any news line. When the product stops, `live_at` is cleared and the live line goes; the found line stays until what is found changes.

## "Since you last looked"
They are the news lines of the docked chat's own read (`talknext.news` with `skip`), which never calls a model. The older summary read of the same news (without `skip`), which can ask a model for a sentence, leaves them out.

## What stays on this laptop
The only input is `<copy>/live/state.json` (`productlive.state_dir`), written by the runner on this laptop. Nothing is recorded or synced, nothing goes to a model, Team never shows them. A missing or unreadable file gives no line and no error. With either switch off, nothing of `live/` is read and Talk is exactly as before.

## How to test
`tests/test_product_live_talk.py` (run on Modal: `checks/modal_tests.py`) writes a `state.json` into a copy's `live/` folder and checks each line's words and time, the button, the stable ids, a missing or broken file, both switches off with the file never read, and that no record is made. `tests/test_pins_talk.py` and `tests/test_talk_chat.py` show the rest of Talk is unchanged.
