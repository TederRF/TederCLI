# Change status: completed, proposed and omitted

Status date: 22 December 2026. Baseline: commit `793398f` on `main`. Scope: the
`antenna-cli` (TederCLI) package in this repository.

This document reconciles the original roadmap, the HFSS capability spec and the code that
is actually present. The [changelog](https://github.com/TederRF/TederCLI/blob/main/CHANGELOG.md) records individual changes; the
[capability spec](hfss-capabilities-plan.md) records acceptance criteria.

## Status meanings

| Status | Meaning |
|---|---|
| **Verified complete** | The code is on `main` and the stated solver-free or real-HFSS check passed. |
| **Built, acceptance pending** | The code exists, but the complete real-HFSS acceptance run has not passed. Do not treat it as validated product functionality. |
| **Proposed** | Work that remains to be done; it is not a delivered feature. |
| **Omitted** | Removed from the product, unavailable in this release, or explicitly left out of the current scope. |

Real HFSS means Ansys Electronics Desktop 2024 R1 with PyAEDT 1.9.0 unless stated
otherwise. Solver-free tests and recorded Touchstone files are useful regression checks,
but they are not substitutes for a new solver run.

## Executive summary

- The product direction is **real Ansys HFSS only**. The fake engine, mocked PyAEDT tests,
  unsimulated-result switches and legacy families without real-HFSS goldens were removed.
  The two newer families still awaiting goldens are listed separately below.
- Seven planar families have real-HFSS goldens. All seven passed in the latest golden run.
- Schema v2, N-port results, wave ports, far-field metrics, Q metrics, alternate boundaries,
  reconfigurable states, finite arrays, MIMO and Gerber/model transfer are built. Their
  complete acceptance run is not green.
- The latest capability acceptance attempt was stopped at the user's request. Its partial
  log contains failures and no final traceback summary. The failure causes still need to be
  captured and fixed before these capabilities can be accepted.
- The product is a **supervised engineering prototype**, not a production-ready or
  fabrication-certified release.

## 1. Verified complete

### Real-only solver policy

| Change | Result |
|---|---|
| Removed `engine/fake.py`, the `fake` engine choice and solver-selecting `--engine` options | HFSS is the only solver path. The remaining `runs list --engine` option filters stored runs by metadata. |
| Removed `--allow-unsimulated` and `--simulated-only` | Fabrication export cannot use an unsimulated run; `runs best` ranks HFSS runs only. |
| Removed tests that mocked PyAEDT or replaced the HFSS runner | Solver-free tests use geometry, schemas and recorded HFSS curves; solving tests require `--run-hfss`. |
| Removed legacy families without a real-HFSS golden | The validated catalogue is the seven families below. `slot-switched` and `mimo-patch-2` are new, explicitly unaccepted additions. |
| Removed the plugin example without HFSS validation | No unvalidated example family is shipped. |

### Seven real-HFSS family goldens

The following values are the stored golden references in `tests/golden/families/`. They
are not newly measured values from the latest run. The latest run of
`tests/integration/test_family_goldens.py` passed all seven tests in 30 minutes 50 seconds.

| Family | f0 (GHz) | S11 at f0 (dB) | -10 dB bandwidth (MHz) |
|---|---:|---:|---:|
| `patch-rect` | 2.471 | -30.20 | 63 |
| `patch-shorted` | 2.450 | -16.78 | 42 |
| `patch-u-slot` | 2.478 | -31.29 | 56 |
| `slot` | 2.450 | -12.53 | 238 |
| `dipole-printed` | 2.436 | -21.44 | 420 |
| `image-slot` | 2.478 | -12.29 | 56 |
| `image-ground-cut` | 2.471 | -19.19 | 49 |

The image-slot repair is included in this verified set: the feed crosses the slot and ends
approximately lambda_g/4 beyond the far edge over ground, the long axis crosses the feed,
and the ground is sized to the slot. The tuner rejects sweep-edge minima, performs a wide
scan when needed, selects the fundamental and corrects coarse-mesh frequency bias on the
fine mesh.

### HFSS builder and test-infrastructure fixes

| Change | Evidence |
|---|---|
| Corrected the HFSS sheet point format | The previous `IndexError` in `_pl_point` is fixed; all seven goldens pass. |
| Restored vias and finite-conductivity assignment in the v2 builder | The previous `0 conductors touch lumped port 'P1'` failure is fixed. |
| Corrected the via origin to a three-element list | The previous origin `ValueError` is fixed. |
| Added a per-file HFSS runner and workflow | `scripts/run_hfss_suite.ps1` and `.github/workflows/hfss.yml` let Windows reclaim AEDT memory between test files. |
| Recorded real HFSS curves under `tests/data/hfss/` | Solver-free tests use measured solver output rather than synthetic curves. |
| Set the temporary coverage gate to 65% | This is the current project decision, not the final release target. |

The last recorded solver-free baseline was **241 passed, 32 skipped, about 67% coverage**.
Ruff, Ruff format, mypy and `mkdocs build --strict` were also clean at that baseline.

## 2. Built, acceptance pending

These items are present in code. They are not yet accepted as complete real-HFSS product
features.

| ID | Implemented scope | Remaining acceptance issue |
|---|---|---|
| F4 | HFSS variables `acli_er`, `acli_tand`, `acli_h` and feed-centred `acli_scale`; parametric model builder | Nominal parametric versus literal model needs a passing real-HFSS test. |
| F2 | Design schema v2: ports, lumped RLC/impedance elements, named states and boundary recipes; v1 reader | Replay all seven goldens unchanged after the v2 changes. |
| F3 | N-port Touchstone output, per-port return loss and worst isolation | Validate a two-port network against a known through-line result. |
| C1 | `antenna sweep` with one independent HFSS solve per variation | Confirm monotonic resonance movement in the real sweep test. |
| C2 | Wave-port construction in the HFSS builder | Confirm edge-wave-port resonance against the lumped-port reference. |
| C3 | Directivity, gain, realized gain, radiation/total efficiency, front-to-back ratio and E/H-plane HPBW from one far-field grid | Confirm physical ordering and absolute values on real HFSS. |
| C4 | Perfect-H symmetry, PML and FE-BI boundary recipes | Confirm resonance and match against the full radiation-boundary model. |
| C5 | Named switch states and `sim submit --state on|off`; `slot-switched` family | Pass the on/off acceptance test and add a real-HFSS family golden, or remove the family. |
| C6 | Finite-array builder (`antenna array build --grid`) with one port per element | Pass the multiport solve; scan weighting is not implemented. |
| C7 | `mimo-patch-2`, two-port S-matrix and isolation analysis | Pass the isolation test and add a real-HFSS family golden, or remove the family. |
| C9 | Gerber/DXF import through gerbonara and STEP/SAT model export paths | Complete the real export/import/solve round trip. |
| C10 | Yaghjian-Best Q and Q-derived -10 dB bandwidth | The Q calculation passed in the interrupted acceptance attempt; complete the remaining acceptance checks. |

### Latest acceptance-run record

On 22 December 2026, `test_family_goldens.py` completed with seven passes. The following
`test_hfss_capabilities.py` run was stopped before completion. Its partial log
(`hfss-test-logs/test_hfss_capabilities.log`) contains `FF.FFFF` — **six failures and one pass
among the first seven tests**; pytest did not reach its final failure report, so the causes are
not yet documented. No claim of acceptance is made from this run.

## 3. Proposed work, in order

### P0: make the acceptance evidence usable

1. Re-run the capability tests one at a time, or stop at the first failure, so every failure
   has a traceback and an associated run directory.
2. Fix the F4/C2/C3/C4 failures first, then C5/C6/C7 and C9/C10. Do not mark a capability
   complete from a solver-free test alone.
3. Run `test_hfss_real.py` and `test_hfss_pipeline.py`, including submit, results, validate,
   manifest, report, plots, cache replay, compare, fabrication export, tune, yield, bench,
   optimize and image design.
4. Re-run all seven family goldens after any HFSS builder change.

### P1: finish or remove partially shipped scope

1. Give `slot-switched` and `mimo-patch-2` real-HFSS goldens, or remove them from the
   shipped family registry.
2. Implement C6 scan weighting, or remove scan claims and keep the array builder limited to
   unweighted multiport geometry.
3. Update the support matrix and capability table from the actual acceptance evidence.
4. Keep the 65% coverage gate for now. Revisit the spec's 85% release target only after the
   real-HFSS suite is stable.

### P2: release and physical validation

1. Configure the self-hosted Windows HFSS runner, PyPI trusted publisher and GitHub Pages.
2. Verify a clean-machine wheel install and the standalone Windows build.
3. Fabricate and measure at least two or three representative boards, then compare the
   measured Touchstone data with the HFSS runs.
4. Tag `v0.1.0` only after the acceptance and release checks above are complete.

## 4. Omitted or removed

### Removed to enforce the real-only policy

- Fake engine, solver-selecting `--engine` options, and fake-engine CLI/MCP paths and tests.
- `--allow-unsimulated` and `--simulated-only`.
- Mock-based PyAEDT tests and synthetic curves presented as solver evidence.
- The unvalidated families `patch-triangular`, `patch-e-shaped`, `patch-circular`,
  `patch-cp-truncated`, `monopole-printed`, `monopole-meander`, `ifa-printed`, `bowtie`,
  `fractal-sierpinski`, `monopole-disc-uwb`, `vivaldi-antipodal` and `image-radiator`.
- Knowledge-base-only `pifa`, `mimo-pair` and `monopole-cpw` entries that the tool could
  not generate and validate.

### Removed after the first real-HFSS capability attempt

| Item | Decision and reason |
|---|---|
| F1 `antenna hfss capabilities` probe | Removed after the first Optimetrics check hung AEDT 2024 R1. |
| Optimetrics sweep backend | Removed. `antenna sweep` is per-solve only. |
| `yield --hfss-parametric` | Removed with the Optimetrics backend. |
| C8 SAR (`antenna sar`) | Removed; the solver path was not verified. Not scheduled. |
| C11 SBR+ (`antenna install`) | Removed; the solver path was not verified. Not scheduled. |

### Explicitly outside the current release

- C6 scan weighting and accepted array-pattern validation.
- Goldens for `slot-switched` and `mimo-patch-2` until their acceptance tests pass.
- openEMS, NEC and Palace solver backends and cross-solver certification.
- Wire, aperture, DRA, SIW, metasurface, pixel and electrically large antenna families.
- Automated certification and fabrication-ready claims based only on simulation.
- Reverse engineering of Ansys binaries and committing proprietary Ansys files. PyAEDT and
  the shipped scripting documentation are the supported interfaces.

## 5. Reproduction commands

Run from the repository root with AEDT closed in your Python 3.12+ virtual environment:

```powershell
$env:ANTENNA_PROFILE = "ansys"
$python = ".\.venv-hfss\Scripts\python.exe"
```

Solver-free regression suite:

```powershell
& $python -m pytest -q -p no:cacheprovider --cov --cov-fail-under=65
```

All real-HFSS test files, each in its own Python process:

```powershell
.\scripts\run_hfss_suite.ps1 -Python $python
```

Only the seven family goldens:

```powershell
.\scripts\run_hfss_suite.ps1 -Python $python -Only test_family_goldens.py -CoverageGate 0
```

Logs are written to `hfss-test-logs/`. A passing shell exit code is not enough: the test
counts, acceptance metrics and generated artifacts must also be checked.

## Production-readiness conclusion

The current release candidate is suitable for supervised engineering experiments with the
seven validated planar families. It is not production-ready because the newer solver paths
have not passed acceptance, two shipped families lack goldens, array scan weighting is
missing, and clean-machine release and measured-board validation are incomplete.