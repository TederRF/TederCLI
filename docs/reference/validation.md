# Validation gates

`validation.json` records five gates. Each check has a measured value, expectation, source
and evidence artifact. Status is `pass`, `fail`, `warn`, `not_run` or `skipped`.

| Gate | What it covers |
|---|---|
| `input` | Spec schema, board size, substrate provenance, type/family mapping |
| `pre_solve` | Fabrication DRC, board containment, port/via rules, mesh budget |
| `solve_quality` | Adaptive convergence, mesh report, finite arrays, passive S11, efficiency and gain/directivity sanity |
| `result` | f0, S11 over the band, gain, axial ratio and other spec checks |
| `robustness` | Fine-mesh repeat, tolerance/yield, simulated-vs-measured comparison |

`overall` is `pass` only when all required gates pass. `not_run` is never promoted to
`pass`, so a missing convergence report cannot silently pass. Robustness is optional and is
`not_run` until enabled.

## Evidence level

- `simulated: true` with `engine: hfss`: a real HFSS solve.
- `simulated: false` with `engine: fake`: a synthetic test response, not a simulation.
- `engine: pre-solve`: a design-only report from `antenna validate design.json`.

## CLI

```powershell
antenna validate design.json
antenna validate --run <run-id>
antenna manifest <run-id>
antenna report <run-id> --out report.md
```

## Physics checks

- All exported frequency/S11 arrays are finite and the frequency grid is strictly increasing.
- `|S11| <= 1` within numerical tolerance. Above 1.05 is a failure, not a warning.
- Radiation efficiency is in `[0, 1]`.
- Realized gain does not exceed the directivity implied by the exported gain/efficiency.
