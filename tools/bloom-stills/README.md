# bloom-stills

Pictures of the Graph's layout, and the numbers beside them, on any graph, with no page server of the app.

```
/opt/miniconda3/bin/python tools/bloom-stills/stills.py OUT_DIR [--graph FILE.json ...] [--seed N ...] [--awkward NAME ...] [--size WxH] [--view KIND] [--browser PATH]
```

- `--graph FILE.json` is a `/api/graph` answer (`tests/fixtures/graph-example.json` is one); the picture is named after the file.
- `--seed N` is the generated graph with that seed (`seed` in a failing test's message is the number to give); `--awkward NAME` is one of the named awkward graphs (`one-and-one`, `fan-out-6`, `deep-needs-chain`, `deep-part-of`, `sixteen-helpers-fourteen-parts`, `tasks-named-like-parts`, `shared-files`, `no-paths`, `short-names-many-orphans`, `long-names-wide`). Both come from `tests/js/bloom_shapes.cjs`.
- `--size` is the room the layout is made for (912x840 by default). `--view` puts every helper in one state (`stop`, `warned`, `go`, `soon`, `late`); without it the helpers take the five states in turn.

`page.html` loads the app's own `src/gatekeeper/app/bloom.js` and `look.css` (with its font files) from a small static server on a free port, which the tool starts and stops by its process number. It draws with `Bloom.render`, waits for the text face, and takes one PNG per graph. `OUT_DIR/index.json` lists each picture with the layout's `overlaps` and its `crossings` (`path`, `dim`, `all`, and the first pairs), the graph's `extra` (links beyond a spanning forest), `labelProblems`, `outOfFrame` and `doublesBack`, all from the measures in `tests/js/bloom_shapes.cjs`, run in the page on the same layout the picture shows.

The layout's property tests are `tests/js/bloom_shapes.test.cjs` (`node --test tests/js/bloom_shapes.test.cjs`; `BLOOM_SHAPES=N`, `BLOOM_SHARD=i/n` and `BLOOM_SIZES=WxH,...` shrink or split the run; the pytest wrapper `tests/test_bloom_js.py` runs 30 shapes).

`tests/js/bloom_shapes_baseline.json` holds, for each check, shape and size that fails at 30 shapes, the number of problems the check finds. The sweep fails when a count rises or a key that is not listed fails, and prints the keys whose count fell. `BLOOM_SHAPES=30 BLOOM_WRITE_BASELINE=1 node --test tests/js/bloom_shapes.test.cjs` rewrites the file from the run, only lowering counts (a key at 0 is dropped); `BLOOM_WRITE_BASELINE=reset` also adds failing keys and raises counts, to rebuild the file after the layout changes. `BLOOM_PRINT_FAILS=1` prints every failing key with its count.
