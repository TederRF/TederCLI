## What and why

Describe the change and the engineering reason for it.

## Evidence

- [ ] Unit/contract tests added or updated
- [ ] `pytest` passes; solver changes also pass `pytest --run-hfss` on a licensed machine
- [ ] Real-HFSS evidence attached for solver, family or validation changes
- [ ] Documentation/CHANGELOG updated for public behaviour

## Checklist

- [ ] `ruff check .`, `ruff format --check .`, `mypy` and `pytest --cov --cov-fail-under=85` pass
- [ ] No proprietary files (PDF, XLSX, DOCX, AEDT) or credentials are included
- [ ] Public JSON/exit-code/MCP changes include a `schema_version` and migration note
- [ ] GUI changes were checked with `antenna gui`
