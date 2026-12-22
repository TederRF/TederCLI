# Support matrix

| Component | Supported |
|---|---|
| OS | Windows 10/11 with Ansys HFSS for solving; design, DRC and reports also on Linux and macOS |
| Python | 3.12 (verified locally); 3.13 and 3.14 in CI |
| Ansys | Electronics Desktop 2024 R1 or later (`ansys`, newest install auto-detected, `ANTENNA_AEDT_VERSION` to pick), Student 2025 R2 (`student`). See [Ansys compatibility](ansys-compatibility.md) |
| PyAEDT | 1.9.x |
| Solver mode | One job at a time, one AEDT desktop per tune session |
| GUI | Tkinter desktop app; standalone Windows build |
| Output | JSON CLI, Markdown reports, Gerber/drill/DXF/BOM, PNG previews/plots |
| Optional extras | `hfss`, `fab`, `plot`, `mcp`, `optimize`, `docs` |

## Known limits

- Seven validated planar copper families. `slot-switched`, `mimo-patch-2` and the finite-array
  builder are present but not yet real-HFSS accepted. No wire, aperture, DRA or SIW families.
- Far-field gain/efficiency requires a `--farfield` solve. Tuning does not request it by
  default.
- Tolerance/yield and automated certification are not provided.
- HFSS real goldens run only on a licensed Windows machine or self-hosted runner.
- Student mesh caps (64k volume / 8k surface) are enforced before launch.
