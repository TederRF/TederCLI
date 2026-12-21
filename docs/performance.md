# Performance

Real HFSS solves dominate everything else in antenna-cli. On a full Ansys Electronics Desktop
2024 R1 install (16 logical cores, one 2.45 GHz patch solve):

| Phase | Time |
|---|---:|
| Launch AEDT and open gRPC | about 18 s |
| Build and validate the model | about 2 s |
| Adaptive solve | about 40 to 50 s |
| Save, export Touchstone, mesh and convergence data | about 0.5 s |

The CLI attacks the two avoidable parts.

## 1. One AEDT desktop per tune session

`antenna tune` and `antenna create` start an AEDT desktop for the first iteration and attach
the remaining iterations to it. A cold launch costs 18 s; an attached solve skips it. The
desktop is stopped when the tune ends, including on cancellation or failure. A session you
already own is used through `ANTENNA_AEDT_PID` and is never stopped by the tool.

## 2. A content-addressed solve cache

Every solve is keyed by the complete design JSON, the solver profile (version, licence,
cores), the mesh settings, the sweep size, and the far-field/fine flags. An identical job
returns the stored result immediately and never starts HFSS. Cache entries live in the run
store's `runs/.solve_cache/`. Delete that folder, or pass `--no-cache` (or
`ANTENNA_NO_CACHE=1`), to force a fresh solve. Changing the solver setup requires bumping
`CACHE_VERSION` in `engine/hfss.py`.

Measured with three identical tuning iterations on this machine: 165 s for the first uncached
run, 1.1 s when all three were cached, and no AEDT process started.

## 3. Solver settings

- Full Ansys profiles use up to 16 cores, bounded by `os.cpu_count()`; the Student profile
  stays at 4 cores and its licence caps.
- A tuning run uses the coarse adaptive mesh. The strict 0.01 final solve runs only after the
  coarse verdict passes, so failed candidates do not pay for a fine mesh.
- Tune sweeps use 281 points. Reducing that to 141 saved only 0.5 s in measurement, so the
  denser sweep is kept for frequency resolution.

## 4. What is not optimised

- A solve is serial: one Ansys licence, one solver worker, one job at a time.
- A first-time design cannot avoid the AEDT launch. Run `antenna tune` once, then iterate with
  cached runs or change only the parameters that matter.
- Far-field solves (`--farfield`) add time because HFSS computes radiation fields. They are
  never run during tuning unless explicitly requested.

## Progress output

`antenna tune` and `antenna create` print each iteration, its f0/S11/verdict, AEDT desktop
reuse, and cache hits to stderr. With `--json`, stdout stays a single JSON result.
