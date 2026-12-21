# Tutorial: image to antenna

1. Trace a silhouette. Use a high-contrast PNG/JPG or an SVG.

   ```powershell
   antenna image trace logo.png --role radiator --out outline.json
   ```

   `--role slot` cuts the shape out of the ground. `--role ground-cut` is for ground-plane
   cuts. The tracer rejects unsafe SVGs and malformed paths.

2. Create a design with the outline:

   ```powershell
   antenna design new --freq 2.45 --image logo.png --role radiator --family image-radiator --out design.json
   antenna design validate design.json
   ```

3. Simulate and tune:

   ```powershell
   antenna create --image logo.png --role radiator --family image-radiator --freq 2.45 --engine hfss --out runs/logo
   ```

4. Review `runs/logo/REPORT.md`, `validation.json` and the run manifest. The same workflow is
available from the GUI's Design tab.

## Limits

Image families are still planar copper shapes with a microstrip feed. Very thin bridges,
small holes and sharp corners are simplified or rejected by DRC. Check the preview before
solving.
