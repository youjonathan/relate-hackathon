"""Find the project's own test command (docs/overnight.md)."""


def find(project) -> tuple[str | None, str]:
    """The test command found in the project folder and where it came from, as (command or None, one plain clause). Order: a Makefile `test` target (`make test`), a package.json `scripts.test` that is not npm's placeholder (`npm test`), Python tests (pyproject.toml with a [tool.pytest...] table, or pytest.ini, or setup.cfg [tool:pytest], or a tests/ folder of test_*.py: `<python> -m pytest -q` where <python> is the project's own .venv/bin/python when it exists, else python3), then a one-line `run:` step of a GitHub Actions workflow (.github/workflows/*.yml|yaml) that runs pytest, npm test, make test, go test or cargo test. The clause names the source, e.g. 'from the Makefile's test target'. With none: (None, 'no test command was found in a Makefile, package.json, the Python settings or a CI file')."""
    raise NotImplementedError
