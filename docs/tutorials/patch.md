# Tutorial: 2.45 GHz patch from zero

This tutorial uses the CLI. The same fields are available in the GUI.

1. Check the environment:

   ```powershell
   antenna doctor --json
   ```

2. Create a project. `patch-rect` on FR-4 needs about 46 x 42 mm, so give it 50 x 50 mm:

   ```powershell
   mkdir patch-demo; cd patch-demo
   antenna init --freq 2.45 --bandwidth 100 --size 50x50 --substrate fr4 --type patch-rect
   ```

3. Check the design and mesh without launching HFSS:

   ```powershell
   antenna run --dry-run
   ```

4. Run the pipeline in HFSS:
   ```powershell
   antenna run
   ```

5. Inspect the evidence:

   ```powershell
   antenna validate --run <run-id>
   antenna manifest <run-id>
   antenna report <run-id> --out report.md
   ```

   `validation.json` separates input, pre-solve, solve-quality, result and robustness gates.
   `manifest.json` records the design hash, solver profile, materials, mesh, timing and
   artifact hashes. `antenna manifest` verifies those hashes again.

6. Export fabrication files only if the verdict and validation pass:

   ```powershell
   antenna export fab --run <run-id> --out fab
   ```

## What "pass" means

A pass requires the spec checks, a converged adaptive mesh, finite/passive S-parameters and
pre-solve DRC/mesh checks. Robustness checks are reported as `not_run` until you run
them: `antenna yield --run <run-id>` for tolerance yield and
`antenna compare --run <run-id> --measured board.s1p` for a measured comparison.
