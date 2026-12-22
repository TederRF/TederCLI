# Contributing to TederCLI

Thanks for helping. TederCLI is an evidence-first engineering tool: a claim is only as good
as its test, golden run, citation or documented limitation.

## Ground rules

- Be kind and follow [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).
- Discuss large changes in an issue before writing code.
- Keep one topic per pull request. Do not mix refactors with behaviour changes.
- Never commit Ansys projects (`*.aedt`, `*.aedtresults`), PDFs, spreadsheets, Word files,
  logs, credentials or anything you do not have the right to redistribute. A hygiene test
  enforces this.

## Development setup

Windows with Python 3.12+:

```powershell
git clone https://github.com/TederRF/TederCLI.git
cd TederCLI
python -m pip install -e ".[dev,hfss,fab,plot,mcp,optimize]"
pre-commit install
```

For a workspace with a vendored PyAEDT, set `PYTHONPATH` to the vendored directory and the
`src` folder instead of installing PyAEDT globally.

## Checks (CI runs the same)

```powershell
ruff check .
ruff format --check .
mypy
pytest --cov --cov-fail-under=85
```

- Unit and contract tests must run without Ansys.
- Real-solver tests use `@pytest.mark.hfss` and run only on a licensed Windows machine:

  ```powershell
  pytest --run-hfss
  pytest tests/integration/test_family_goldens.py --run-hfss
  ```

- The GUI is a thin adapter over `service`. Test form/state logic headlessly; manually check
  `antenna gui` before changing the window.
- A base install (no extras) must keep working: `pip install .` then
  `python scripts/smoke_install.py`.

### Workflows

| Workflow | When | What |
|---|---|---|
| `ci.yml` | Every push to `main` and every pull request | Lint, mypy, tests on Windows/Linux (Python 3.12–3.14) and macOS, base-install smoke, docs build, wheel build and smoke, workflow security audit (zizmor) |
| `nightly.yml` | Daily | Tests at the lowest and the newest allowed dependency versions |
| `hfss.yml` | By hand, on the self-hosted `[self-hosted, Windows, hfss]` runner | Real-HFSS test and family goldens, with `aedt_version` and `profile` inputs. Never runs on pull requests |
| `docs.yml` | Docs changes on `main` | Publishes the mkdocs site |
| `release.yml` | `v*` tags | Tests, builds, SBOM, PyPI (trusted publishing), attestations and GitHub release |

Workflows start from `permissions: {}` and pin actions to commit SHAs. Keep both rules
when you add a step; `zizmor .github` checks them locally.

## Pull request checklist

- [ ] Tests added or updated. New validation/optimizer code should keep coverage at or above
  85%.
- [ ] `ruff`, `mypy` and `pytest` pass locally.
- [ ] Public CLI, JSON, MCP or plugin changes are documented in `CHANGELOG.md`.
- [ ] Evidence claims have an artifact: test, golden run, cited source or stated limitation.
- [ ] No proprietary files or solver output directories are included.
- [ ] The PR description explains the engineering reason, not only the code change.

## Commits and releases

Use Conventional Commits (`feat:`, `fix:`, `docs:`, `test:`, `chore:`). Releases follow
[SemVer](https://semver.org/). Public contracts — CLI JSON, exit codes, MCP tool schemas and
the family plugin API — require a version bump and a migration note.

Maintainers cut releases with `v*` tags. The release workflow builds and tests the wheel,
sdist and Windows standalone app, publishes to PyPI through trusted publishing, signs
artifacts and creates the GitHub release.

## Adding an antenna family

1. Implement `Family` using `antenna_cli.sdk`, not internal modules.
2. Register it under the `antenna_cli.families` entry-point group in your package.
3. Provide the six parts: knowledge, synthesis, geometry, simulation recipe, validation and
   fabrication rules.
4. Run `antenna families test <id>`.
5. Add geometry tests, then produce a real-HFSS golden with
   `scripts/run_family_goldens.py`. A family ships only after its golden passes.

See [docs/plugin-sdk.md](docs/plugin-sdk.md).

## Adding knowledge-base data

Every substrate, feed and antenna type needs a `source` and, where applicable, test
frequency and retrieval date. Values you cannot verify against a manufacturer datasheet
must be marked `verified: false`; they are excluded from recommendations.

## Reporting issues

Use the issue templates. Include the command, `--json` output, `antenna doctor --json`,
OS, Python, Ansys and PyAEDT versions, and the run's `validation.json` when relevant.
Redact paths, credentials and proprietary designs.
