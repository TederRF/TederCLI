# Contributing

Thanks for helping. Please read this before opening a pull request.

## Ground rules
- Be kind. See [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).
- Discuss large changes in an issue first.
- Keep changes focused. One topic per pull request.

## Setup
```powershell
pip install -e .[dev,fab,plot,mcp]
pre-commit install
```

## Checks (CI runs the same)
```powershell
ruff check . ; ruff format --check .
mypy
pytest --cov
```

Tests that need HFSS use `@pytest.mark.hfss` and run only on a machine with HFSS Student
(`pytest --run-hfss`). Public CI uses the fake engine and recorded fixtures.

## Commits and versions
Conventional Commits (`feat:`, `fix:`, `docs:`, `test:`, `chore:`). Releases follow
SemVer. The JSON output of every command and every MCP tool is a public contract, so
schema changes need a `schema_version` bump and an entry in `CHANGELOG.md`.

## Adding an antenna family
Implement `antenna_cli.families.base.Family`, register it under the
`antenna_cli.families` entry-point group, and make it pass `tests/unit/test_family_contract.py`.
See `examples/plugin/`.

## Adding knowledge-base data
Every substrate, feed and antenna type needs a `source` (URL), and substrates need the
test frequency and retrieval date. Values you cannot verify against a manufacturer
datasheet must be marked `verified: false`; they are excluded from recommendations.

## Never commit
Ansys projects (`*.aedt`, `*.aedtresults`), PDFs, spreadsheets, Word files, logs, or
anything you do not have the right to redistribute. A test enforces this.
