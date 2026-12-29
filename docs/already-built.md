# Someone already built that

Two agents on one team can do the same thing twice without knowing: each laptop sets up the database its own way, with its own library and its own file. This feature records what each helper adds and creates, tells the other helpers about it at their next step, and puts one question to a person when two helpers have added different things of the same kind. No helper ever drops another helper's work; a person decides. The code is in `src/gatekeeper/alreadybuilt.py` (the switch, the manifests, the categories, the text a helper hears, and the hook side that records and hears), `builtstate.py` (the read-only graph reads), `queuestate.py` (the card) and small additions in `hooks.py` and `always_on.py`.

## One story, start to end
The team is the shop's: Emma's helper works on the part "Laptop link" and Matthew's helper on "History", on two laptops. The `built` switch is on.

1. Emma's helper adds `sqlalchemy` to `requirements.txt` and creates `src/db.py`. After each of those two tool calls its hook records it under the task it took for Laptop link: the work ADDED the dependency `pypi:sqlalchemy` and CREATED the file `src/db.py`.
2. Matthew's helper's next step. Its hook asks its gatekeeper what the other helpers built and adds this to what the helper reads:

```
From the team's other helpers since this helper last heard:
- "sqlalchemy", a database library, was added by Emma's helper "shop-1a2b3c4d" for Laptop link.
- "src/db.py" was created by Emma's helper "shop-1a2b3c4d" for Laptop link.
```

   Matthew's helper uses them. It is told once; the next step says nothing more about these two.
3. Both helpers edit `src/clipboard.py`. The helper that edits second records it, and at their next steps each hears the other named. Matthew's helper:

```
- Your task, History, changes "src/clipboard.py", which Emma's helper "shop-1a2b3c4d" (for Laptop link) also changes.
```

   Emma's helper hears the same line the other way round: `Your task, Laptop link, changes "src/clipboard.py", which Matthew's helper "shop-5e6f7a8b" (for History) also changes.`
4. Matthew's helper adds `peewee` anyway. At their next steps both helpers hear one line, since one pair of work is one fact. Matthew's helper:

```
- Your task, History, added "peewee", and Emma's helper "shop-1a2b3c4d" (for Laptop link) added "sqlalchemy" and created "src/db.py": both are about the database. A person on the team is asked whether they are the same thing.
```

   Emma's helper hears `Your task, Laptop link, added "sqlalchemy" and created "src/db.py", and Matthew's helper "shop-5e6f7a8b" (for History) added "peewee": both are about the database. A person on the team is asked whether they are the same thing.`
5. The same moment, an item of kind `same-thing` is in `GET /api/queue` for each person (kept by the queue, so each person answers or leaves it for themselves). It has no screen:

```
Is this the same thing? Emma's helper added "sqlalchemy" and created "src/db.py" for Laptop link, and Matthew's helper added "peewee" for History. Both are about the database.
```

   Its reason line is "Whether two helpers' work is the same thing is the team's call". Emma presses "Same thing: make a change", New change opens, and she writes the change that says which one stays; both helpers hear it as they hear any change. Had she pressed "Not the same", the card would have left her queue and nothing else would have changed. When both helpers had added libraries only, the card ends "Both are database libraries."
6. A third helper, on the part "Settings page", creates `src/pages/about.py` and edits `src/ui.py`. Neither file is one Emma's or Matthew's helper also touched, and neither is the kind of file all helpers share (see "Which created files count as shared"). Nobody hears anything about it, and Emma's and Matthew's helpers' blocks of lines stay as they were.

## The switch
`src/gatekeeper/app/switches.json` has `"built": false`. `alreadybuilt.switched_on()` reads it by the rule of `pageserver.switches()`: the file's line, then every name in `RELATE_SWITCHES_ON` turned on (`RELATE_SWITCHES_ON=built`); a file that cannot be read switches nothing on. It is a copy of that rule in our own module.

With the switch off nothing a person sees or a helper hears changes. The hooks record no `Dependency`, `ADDED` or `CREATED`, ask `up` nothing new and add no text, and `GET /api/queue` has no such item (the read is not made). The only changes with it off are the kinds file and the helper slip lines: `./start` offers the kinds upgrade and a newer helper slip, as it did for research notes (`docs/start.md`, step 6).

## What is recorded
Three additions to `kinds/team.toml` (`docs/kinds.md`), none of them signed: the kind `Dependency` (`name`, written `<manager>:<name>`, such as `pypi:sqlalchemy` or `npm:pg`; one item per name), and the links `ADDED` from Work to Dependency and `CREATED` from Work to File. The File item and its `CHANGED` link are made as for any changed file. The slip lines are `alreadybuilt.SLIP_LINES`: `add Dependency (name)`, `link Work ADDED Dependency` and `link Work CREATED File`, appended to `hooks.SLIP_LINES`.

After a tool call, after the hook has recorded the changed files, with the switch on and the last `built` answer from `up` saying the copy and the slip allow it (`docs/always-on.md`):

- A file the call made gets `CREATED` from the session's current Work: Claude Code's `Write` whose `tool_response.type` is `create`, a Codex patch's `*** Add File:`, and a shell call's file that git shows untracked (`??`).
- A changed manifest gives each library the call added a `Dependency` item (added only if absent) and `ADDED` from the Work. The manifests are a file named `requirements*.txt` in any folder and a `.txt` directly in a `requirements/` folder at the working folder's top (pypi names; a line that is not a requirement, where after the name only extras in `[...]`, a version operator, `;`, `@`, `#` or the end may follow, gives no name), `pyproject.toml` (`[project] dependencies`, `optional-dependencies`, `dependency-groups`, and Poetry's `dependencies`, `dev-dependencies` and groups; pypi names) and `package.json` (`dependencies`, `devDependencies`, `peerDependencies`, `optionalDependencies`; npm names). Names are lower case and pypi names follow PEP 503 (`_`, `.` and `-` runs become `-`). Versions, extras, markers, comments, `-r`, `-e`, URLs and paths are dropped, and a requirement that is a URL or a path is skipped. At most 200 names are read from a file, and a manifest is read only up to its size cap, never the whole file first. A file that cannot be parsed gives none.
- "Added by this call" is the names after minus the names before. The text before is exact where the hook's input carries it: Claude Code's `Edit` (the file as it is, with `new_string` put back to `old_string`), `MultiEdit` (each edit undone in reverse) and a `Write` whose `tool_response` has `originalFile` (a created file had nothing before). Otherwise it is the names in git's `HEAD` version of the file plus the names the session last saw there (kept in the session state); in a folder without git the first sight of a manifest records nothing and its names become the baseline. This is best effort.
- A session folder below the top of its git repository works out git's paths against the folder: `git show HEAD:./<path>` for the text before, and the paths of `git status --porcelain` taken off the folder's prefix (from `git rev-parse --show-prefix`).
- Nothing is recorded before a task is taken, as for files, or twice for one Work. A gatekeeper that is down is noted as for files (`client.note`) and taken in later. While the hook does not yet know whether the copy and the slip allow recording, the created paths and added library names it finds are kept as pending in the session state under the Work's id, and the manifest's baseline is not moved past them. At the first step where recording is known to be allowed they are recorded (or noted again if `up` is down); where it is known not to be, they are dropped. Waiting marks are kept for each Work separately: after a new task is taken, the marks of the earlier Work are still recorded under that earlier Work, each once, and the session state keeps no waiting list once they are all in.
- A line of a requirements file that is one bare word is a library name, because a bare name is the commonest requirement line; a page of prose in a top-level `requirements/` folder is not handled.

## What a helper hears, and when
- Only in `tell` and `stop` modes, and only with the switch on. Never in `record` mode, to a helper that `stop` mode is stopping, or at Codex's `Stop` moment (the block waits for the next step).
- The block comes after the version blocks and the session-start text, inside the same context limit (9,000 characters; Codex 6,000). One that does not fit waits for the next step and nothing is marked told. A new helper hears at its session start what others set up before it came, in the same cap.
- The hook asks `up` with `{"op": "built", "agent": id, "since": n}`, once for each hook run: recording and hearing share the one answer, and only `record` mode asks with `"facts": false` and gets only whether it may record (`tell` and `stop` modes ask for the facts and share that one answer with the recording). An `up` that does not know the question gives no block and records nothing; the hook says once on stderr that `up` needs a restart. A slow or lost answer costs the hook nothing else: the block adds nothing, nothing is marked told, and the hook's other text is unchanged.
- A block is one heading line, at most four fact lines, and at most one "And N more" line, such as `And 3 more: 2 shared files and 1 library.`. Every fact counted in the block, shown or in "And N more", is told once and never again, and a same-kind line marks as told only the things it names (at most two on a side): the other things of that pair keep lines of their own in the same block, shown or counted in "And N more", and like every fact there are told once. A pair that lands only in "And N more" names nothing, so none of its things is marked told; the keys are kept per Agent in the session state as `told_built` (the newest 2,000). No new facts, no block.
- The order is: same kind, then same file, then libraries, then files; newest first inside each. A same-kind line is one for each pair of pieces of work and category, however many things each side added.
- The lines state facts and give no order. Library and file names are shown cleaned to one line and cut to 40 characters, part titles as the opening sentence shows them; the time is not given. A person's name starts with a capital: "Emma's helper". Without a person the line says `the helper "x"`; without parts it drops the "for ..." words; several tasks of the listener read "Your tasks, A and B, change ...". A created file in a same-kind line reads `created "src/auth/login.py"` where a library reads `added "sqlalchemy"`; a side with several things names at most two, then "and N more". When every thing on both sides is a library the line ends "both are database libraries", else "both are about the database" (the words below).
- A helper's own work is never told to it, and an inner helper shares its session's Work, so it is not an "other" either. Neither is an Agent that works for the same person as the listener and whose Work serves a part the listener's Work serves: a person's own helpers on one part, including a new session started in the same folder after `/clear`, are that person's to sort out, and the Agents screen marks two agents on one part (with the switch `no_double_take` on, a second claim on a held part is turned away, and the mark gets one line saying why the part is held by two: [holders.md](holders.md)). An Agent with no person is never "the same person".

## Which created files count as shared
A file another helper created is told when (a) that helper's work serves a part this helper's work serves, or (b) the file has a category, or (c) it is a file all work tends to share: its name (without the extension) or its folder's name, lower-cased with `-`, `_`, `.` and spaces removed, is one of `config`, `settings`, `constants`, `utils`, `util`, `helpers`, `common`, `shared`, `lib`, `core`, `types`; or it is `Dockerfile`, `docker-compose.yml`, `docker-compose.yaml`, `compose.yaml`, `compose.yml`, `Makefile`, `.env.example`, `tsconfig.json`, or a `vite.config.*`, `next.config.*` or `tailwind.config.*`. Any other file another helper created on another part is not told, which keeps two helpers on different parts quiet. A lock file (`package-lock.json`, `npm-shrinkwrap.json`, `yarn.lock`, `pnpm-lock.yaml`, `bun.lockb`, `bun.lock`, `poetry.lock`, `uv.lock`, `Pipfile.lock`, `pdm.lock`, `Cargo.lock`, `go.sum`) is never told as a created shared file and never as a file both changed. A file that two helpers each changed is told as "also changes", except manifests: what was added to a manifest is told as libraries, and two helpers each adding to their own `requirements.txt` is ordinary.

## The categories
"The same kind of thing" is one table in `alreadybuilt.CATEGORIES`. A library is in a category by its name (some by prefix, shown with `*`); a created file by its name without the extension, or its folder's name, matching a file word after the lower-casing above (`src/auth/login.py` and `app/sign_in.tsx` are sign-in; `src/db_helpers.py` is nothing). Only created files get a category. The folder only decides whether a file is told as shared: `src/db/pins.py` is told. For pairing, a created file's category comes from its own name alone, so `src/db/pins.py` and `src/db/history.py` are no pair, while `src/auth.py` and `app/login.tsx` are. `signup` is no file word: login and signup are two parts of one sign-in.

| Category | A helper hears | A person reads | Libraries (pypi, npm) | File words |
| --- | --- | --- | --- | --- |
| `database` | a database library | the database | sqlalchemy, sqlmodel, peewee, pony, tortoise-orm, psycopg, psycopg2, asyncpg, pymongo, motor, redis, duckdb, supabase, neo4j and more; pg, mysql2, better-sqlite3, mongoose, prisma, drizzle-orm, typeorm, sequelize, knex, kysely and more | db, database, schema, migrations |
| `sign-in` | a sign-in library | sign-in | authlib, flask-login, django-allauth, fastapi-users, msal and more; next-auth, passport, `passport-*`, `@clerk/*`, `@auth0/*`, lucia, better-auth and more | auth, login, signin, oauth, authentication |
| `web framework` | a web framework | the web server | flask, fastapi, django, starlette, sanic, tornado and more; express, koa, fastify, hono, `@nestjs/core` | none |
| `http client` | an HTTP client | calling other services | requests, httpx, aiohttp; axios, got, node-fetch, ky, superagent, undici | none |
| `charts` | a chart library | charts | matplotlib, plotly, altair, bokeh; recharts, chart.js, d3, echarts, `@nivo/*` and more | none |

The full lists are in the module. A library that is in no category is told as "a Python package" (pypi) or "an npm package" (npm).

### What makes a pair
Two pieces of work are a pair when each added or created something of one category and two of those things are really different, by these rules (`builtstate.pairs_with`):

- A created file's category, for pairing, comes from its own name only, never its folder (`src/auth/login.py` and `src/auth/signup.py` are no pair, nor are `migrations/001_reminders.sql` and `migrations/002_shifts.sql`).
- A library pairs with a library and a created file with a created file, never a library with a file: a helper that heard of `sqlalchemy` and wrote its own `src/models/db.py` on top of it did what it was told.
- Things that go together are one thing, never a pair: `prisma` and `@prisma/client`, `chart.js` and `react-chartjs-2`, `next-auth` and `@auth/core`, and every name of one prefix group (`passport` and `passport-*`, `@clerk/*`, `@auth0/*`, `supertokens-*`, `@kinde-oss/*`, `@nivo/*`, `d3` and `d3-*`).
- Database libraries have a role: `driver` (psycopg, psycopg2, psycopg2-binary, asyncpg, pymysql, mysqlclient, mysql-connector-python, aiosqlite, pymongo, motor, pg, mysql2, mysql, better-sqlite3, sqlite3, sqlite, mongodb, `@libsql/client`, `@neondatabase/serverless`, neo4j, neo4j-driver), `cache` (redis, ioredis) or `library` (the rest). Two database libraries pair only within one role, so `sqlalchemy` and `peewee` pair, `pg` and `mysql2` pair, and `sqlalchemy` with `psycopg2-binary` or with `redis` is no pair.
- Adding the same Dependency item alone is no pair, and two files of one category are a pair only when they are two different files.

The family and role tables are in `builtstate.py`.

## The card
With the `built` switch on, `GET /api/queue` has one item of kind `same-thing` for each pair of pieces of work from `builtstate.same_kind` (`docs/page-data.md`). It has no screen (`docs/app-screens.md`, "The queue"). Leaving is kept for the person on this laptop (`POST /api/queue/seen` with `{"dismiss": id}`); it is not shared, and it changes nothing the helpers hear. A new pair of work is a new card. A store whose kinds have no `Dependency` gives no card; any other read error is raised, never read as "nothing built".

## The reads
`builtstate.facts_for(conn, agent_id)` returns four lists for one Agent, newest first, at most 200 each: `dependencies`, `files`, `same_file` and `same_kind`. "Others" are the Agents that are not the listener, share no Work with it, and are not the same person on a part the listener's Work serves (the first line under "What a helper hears"). Pairs from `same_kind` leave out two pieces of work whose Agents share a person and a part in the same way. `builtstate.same_kind(conn)` returns every pair across the team, once for each category and pair of pieces of work, which is what the card reads. Both are read-only, a handful of queries each, with no lock, and work while `up` runs. They answer with nothing only for a store whose kinds lack `Dependency` (it still answers a read of its Agents); a store that fails any other read raises the error.

## Limits
- Dependency parsing is best effort. A manifest that does not parse names nothing; a call whose text before cannot be told compares with git's `HEAD` and what the session last saw, so a library added by hand outside any hook is told to nobody until a hook next sees the manifest.
- Helpers sharing one working folder see each other's files as their own changes; the records follow whichever session's tool call changed the file.
- A file is judged by its name and folder only, never by what is in it, so `src/db_helpers.py` is nothing and `src/login.py` that has no sign-in in it is sign-in.
- No time window: a fact is told once, however old. A helper that starts later hears everything that others set up before it came, within the cap.
- The names a helper wrote (file paths, library names) are cleaned to one line and cut to 40 characters before they go in a hook's text.
- Five categories only. Two helpers adding different things in no category are not asked about.
- Nothing here calls a model or the network.

## Tests and checks
- `tests/test_already_built.py` (manifests, names, categories, the text, the cap), `tests/test_already_built_hooks.py` (the hooks against a real running `up`), `tests/test_built_reads.py` (`facts_for` and `same_kind`), and `tests/test_queue_same_thing.py` (the card in the queue's answer).
- `tools/already-built-check/` (`README.md`): `heard.py` plays the story with real hooks against a real `up` and saves the text each helper hears at each step as `heard.txt`, also with the switch off.

## Notes for agents (from CLAUDE.md)

- Someone already built that (`docs/already-built.md`): `src/gatekeeper/alreadybuilt.py` (pure, the hooks' side: the `built` switch, the manifests and the libraries one edit added, the five categories, which created files count as shared, the text a helper hears, `record` and `hear`) and `builtstate.py` (the read-only graph reads, `facts_for` and `same_kind`); the card is `queuestate._same_thing_items`, and `always_on.py` answers the `built` op.
- The already-built test files: `tests/test_already_built.py`, `test_already_built_hooks.py`, `test_built_reads.py` and `test_queue_same_thing.py`.

### The already-built switch
With `built` off nothing a person sees or a helper hears changes: the hooks record no `Dependency`, `ADDED` or `CREATED` and ask `up` nothing new. `RELATE_SWITCHES_ON=built` turns it on for a run. The "Is this the same thing?" card has no screen; it is an item in `GET /api/queue`. `tools/already-built-check/` (`README.md`): `.venv/bin/python tools/already-built-check/heard.py OUT_DIR` plays the same story with a real `up` and the real hooks, switch on and then off, writes what each helper hears to `OUT_DIR/heard.txt` and exits 1 when an expectation fails.
