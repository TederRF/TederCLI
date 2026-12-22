# HFSS capabilities: compact spec

Status: P1-P4 code in progress; every real-HFSS acceptance test still has to run on a licensed machine. Baseline: PyAEDT 1.9 on Ansys EDT 2024 R1, 7 planar families with
real-HFSS goldens. Each item ships only when its real-HFSS acceptance test passes. Solver-free
tests may use geometry, schemas and recorded HFSS files; no fake engine and no mocked PyAEDT.

## Rules (all items)

| ID | Rule |
|---|---|
| G-1 | HFSS is the only solver. Every reported number names its HFSS source and is in the run manifest. |
| G-2 | Licence-gated features (Optimetrics, SBR+, SAR) are probed once and cached; a missing licence is `not_available`, never a pass or crash. |
| G-3 | Student mesh caps (64k volume / 8k surface) are checked before launch. |
| G-4 | Documented scripting interface only (PyAEDT, HFSS Scripting Guide); no binary reverse engineering. |
| G-5 | Schema changes are additive or bumped with a v1 reader and an `upgrade.md` note. CLI, MCP and GUI share `service.py`; JSON v2 envelope. |

## Phases and acceptance

`T*` tests are real-HFSS acceptance tests in `tests/integration`, run with `--run-hfss`.

| ID | Feature (PyAEDT calls) | Acceptance | Phase | Built |
|---|---|---|---|
| F1 | Capability probe + cache; `hfss capabilities`; `FEATURE_NOT_LICENSED` refusal | F1-T1: one AEDT start, every probe reports a state, second call is cached < 1 s | P1 | yes |
| C3 | Far-field metrics from `get_antenna_data`: directivity, gain, realized gain, radiation/total efficiency, F/B, HPBW, axial ratio (IEEE 145 names); physics order realized <= gain <= directivity | C3-T1: dipole D 1.8-2.6 dBi; C3-T2: patch D 5.5-8 dBi, eta 0.3-0.9, broadside +/-15 deg; C3-T3: order holds on every integration run | P1 | yes |
| C10 | Q and Q-bandwidth from input impedance (Yaghjian-Best, IEEE TAP 53(4), 2005); `enable_adaptive_setup_broadband` when band > 20 % | C10-T1: `patch-shorted` Q-bandwidth within 30 % of measured -10 dB BW; C10-T2: 400 MHz `dipole-printed` converges, f0 within 1 % | P1 | yes |
| F4 | HFSS variables `acli_er`, `acli_tand`, `acli_h`, `acli_scale` (scale about feed); nominal model equals literal model | F4-T1: `patch-rect` nominal f0 within 0.2 %, S11 within 0.5 dB | P2 | yes |
| C1 | Optimetrics: `antenna sweep --var scale=0.95:1.05:5`, `yield --hfss-parametric`, `optimize --hfss`; per-variation run records; fall back to per-solve loop if unavailable | C1-T1: 8-sample yield matches per-solve f0 within 0.3 %, S11 within 1 dB, less wall time; C1-T2: f0 falls with scale; C1-T3: off-target patch reaches spec after fine verify | P2 sweep; yield pending |
| F2 | Design schema v2: `ports[]` (lumped/wave/floquet, impedance, reference), `lumped[]` RLC with states, `boundary` (radiation/pml/febi, symmetry, lattice); v1 files migrate | F2-T1: all 7 goldens replay unchanged | P3 | yes |
| F3 | N-port: `results.sNp`, per-port return loss, worst isolation | F3-T1: 50 ohm through line, two wave ports, |S21| within 0.5 dB of line loss, |S11| < -25 dB, 1-6 GHz | P3 | yes |
| C2 | Wave ports (microstrip rule: ~10x trace width, ~6x substrate height, de-embedded), coax probe feed, Floquet only for unit cells; DRC `PORT_SHEET_INVALID` | C2-T1: F3-T1; C2-T2: patch edge wave port f0 within 1 % of lumped golden; C2-T3: `patch-rect-probe` golden tuned and fine-verified | P3 | yes |
| C5 | `assign_lumped_rlc_to_sheet` with named states, `assign_impedance_to_sheet`; `--state`, `--all-states`; per-state report | C5-T1: `slot-switched` on/off shifts f0 > 5 %; C5-T2: 377 ohm/sq sheet lowers efficiency | P3 geometry + states; family pending goldens |
| C4 | Symmetry (mirror area < 0.1 %), PML, FE-BI; impedance multiplier; mesh estimate per recipe | C4-T1: half-model f0 within 0.5 %, S11 within 1 dB, mesh 40 % smaller; C4-T2: PML/FE-BI f0 within 0.5 %, gain within 0.5 dB | P4 | yes |
| C9 | Gerber/DXF import through gerbonara; `export model --format step|sat|a3dcomp` | C9-T1: fab export -> import -> solve f0 within 0.5 %; C9-T2: `.a3dcomp` opens and solves within 0.5 % | P4 | yes |
| C7 | `mimo-patch-2` (two patch elements, spacing knob); isolation, ECC from S-parameters (Blanch, Electron. Lett. 39(9), 2003) and patterns, TARC; spec `isolation_min_db`, `ecc_max` | C7-T1: 0.5 lambda spacing, |S21| < -15 dB, ECC < 0.1, pattern/S-param ECC agree within 0.05 | P5 family + N-port; pending real HFSS |
| C6 | Finite arrays from 3D components, phased ports, Floquet unit cell, active reflection, mesh refusal | C6-T1 (full licence): 1x4 patch, 0.5 lambda, realized gain +4.5-7 dB, scanned beam within 3 deg at 20 deg; C6-T2: unit-cell active S11 within 2 dB of finite-array centre element | P5 geometry + ports; scan weighting pending |
| C8 | Near-field rectangle, tissue phantoms (IT'IS), `sar_setup`, 1 g/10 g peak SAR at stated power | C8-T1: SAR doubles within 2 % when power doubles; C8-T2: 10 g SAR at 1 W reported with mass and power | P6 phantom + SAR; pending real HFSS |
| C11 | SBR+ installed performance, only if F1 finds it | C11-T1: patch on 1 m PEC plate, installed broadside gain within 1 dB | P6 | no |
| P7 | Hardening: full `--run-hfss --cov` >= 85 %, docs and upgrade notes per feature, release checklist | Release 1.0 | P7 |

Dependencies: F1 gates C1/C8/C11; F4 before C1; F2 + F3 before C2/C5/C6/C7; C3 before
C4-T2, C5-T2, C6, C7, C11; C2 (Floquet) before C6; C9 and C10 are independent.

## Definition of done

1. Acceptance tests pass on AEDT 2024 R1; new goldens and recorded curves (with run id,
   AEDT and PyAEDT versions in `tests/data/hfss/index.json`) are committed.
2. Solver-free tests pass in hosted CI; CLI/MCP/GUI expose the capability through
   `service.py`; exit codes follow `exit-codes.md`.
3. Validation gates and the manifest cover the new numbers; licence paths refuse cleanly.
4. ruff, ruff format, mypy strict, mkdocs strict and zizmor are clean.

## Risks

| Risk | Plan |
|---|---|
| Optimetrics/SAR/SBR+ not licensed | F1 probe; per-solve fallback or `FEATURE_NOT_LICENSED` |
| Student mesh cap for arrays/phantoms | Unit-cell mode, symmetry (C4), pre-launch refusal |
| PyAEDT 1.9 report API fails on parametric designs (2024 R1) | Per-variation Touchstone fallback |
| F4 geometry variables change meshing | F4 nominal-equivalence test before C1 |
| Schema v2 breaks saved designs | v1 reader plus golden replay (F2-T1) |

Open decisions (defaults): C6 arrays full licence only; C11 only if probed available;
first MIMO family `mimo-patch-2`, first reconfigurable family `slot-switched`.
