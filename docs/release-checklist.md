# Releasing TederCLI 0.1.0

This is the release checklist for the product in this repository. The design roadmaps in
`roadmap.md` and `industry-cli-plan.md` describe future capability, not a claim that 0.1.0
contains it.

## Verified in this workspace

- `pytest`: 261 passed, 5 skipped, 86% coverage. Skips are the real-HFSS lane (needs
  `--run-hfss`) and the MCP end-to-end test (needs `mcp` with its Windows dependencies).
- `mypy --strict`: clean. `ruff check` and `ruff format --check`: clean.
- `mkdocs build --strict`: clean.
- Real HFSS on full Ansys Electronics Desktop 2024 R1:
  - `pytest --run-hfss` passes in about 51 s and leaves no AEDT session running.
  - Fresh goldens pass for `patch-rect`, `patch-shorted` and `patch-u-slot` in
    `tests/golden/families/`.
  - A standalone CLI solve completed in 68 s and stopped its desktop.
- Standalone Windows build: `dist-standalone/antenna/antenna.exe` and
  `dist-standalone/antenna-gui/antenna-gui.exe`. The GUI window opens and responds.
- The GUI runs design, project, runs, validation, report and export through the same
  service layer as the CLI.

## Before tagging

1. Review the diff and commit in the `TederRF/TederCLI` repository.
2. Confirm the version in `pyproject.toml`, `src/antenna_cli/__init__.py`, `CITATION.cff`
   and the top of `CHANGELOG.md`.
3. Decide what to do with `docs/image.png` and `docs/solver-comparison-spike.md`, which are
   local untracked files. `image.png` is not referenced by the documentation.
4. Regenerate the family goldens on the release solver version and review their tolerance
   bands. A fake-engine pass is not simulation evidence.
5. Run `python -m build`, `twine check dist/*` and install the wheel in a clean environment.
6. Code-sign `antenna.exe` and `antenna-gui.exe` if you want to avoid SmartScreen warnings.

## Publishing

```powershell
python -m pip install build twine
python -m build
python -m twine check dist/*
git tag v0.1.0
git push origin v0.1.0
```

The release workflow builds and tests on Windows, creates the standalone zip, generates an
SBOM, attests provenance, publishes to PyPI and attaches the artifacts to a GitHub release.
Before the first release:

- Create a `pypi` environment in the repository settings (optionally with required
  reviewers), then add a PyPI trusted publisher for this repository, workflow
  `release.yml`, environment `pypi`.
- Enable GitHub Pages for the `gh-pages` branch used by the docs workflow.
- Add a self-hosted runner labelled `[self-hosted, Windows, hfss]` with a licensed AEDT
  install, then run the `hfss` workflow by hand (optionally with `aedt_version`). Enable its
  schedule when it is green.
- The tag must equal `v` + the `version` in `pyproject.toml`; the release workflow checks it.
- Confirm `CODEOWNERS`, security contact and support channels.

## Not in 0.1.0

- One solve at a time; one AEDT desktop per tune session.
- Planar families only. Three families have published real-HFSS goldens; the rest are
  experimental.
- `antenna tune` uses scale/match; `antenna optimize` adds N-parameter Nelder-Mead/Optuna.
- Tolerance/yield, arrays, MIMO, 3D/wave-port types, remote/multi-user control plane and
  automated certification are not included.
- Far-field gain/efficiency requires `--farfield` (or the project `solver.farfield` flag).
