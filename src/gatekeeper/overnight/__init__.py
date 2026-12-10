"""The All-Nighter run: AI coding helpers that work through parts of a team's plan while the person
sleeps. Each helper gets its own git worktree and branch of the project; a helper's branch is merged
into the run's own integration branch only when the person's test command passes. Calls that belong to
a person are refused or become cards, and a morning summary says what happened. The command is
`./all-nighter`; the rest of the package is split by job (see `layout` for the run folder)."""
