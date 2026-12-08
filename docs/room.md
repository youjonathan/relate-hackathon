# Room readings

Behind the `room` switch (off on main). Each laptop reads, locally, how much room its own Claude Code and Codex sign-ins have left and puts only a coarse reading into the plan: one `Room` item per laptop and tool (`tool`, `reading` of `room`, `near` or `unknown`, `left` 0 to 100 in steps of 10 or empty, `at`), linked from the laptop's helper by `READ_ROOM`. No sign-in, token, key, path or file content ever leaves the laptop. The contract between the pieces is `src/gatekeeper/room.py`; `up` writes a reading only when it changes, at most every 5 minutes (`always_on.room_tick`); `GET /api/room` answers `{"rooms": [...]}`; Talk's "Who takes <part>?" orders free helpers by room through `room.for_assign` and `handout.assign`.

The seam holds the switch, the kind, the link, the slip lines and stubs; the readers, the writing and the Talk item are built on top of it.
