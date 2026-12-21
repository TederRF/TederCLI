# Support matrix

| Component | Supported |
|---|---|
| OS | Windows 10/11 for HFSS; CLI/fake engine on Windows, Linux, macOS |
| Python | 3.12, 3.13 |
| Ansys | Electronics Desktop 2024 R1 (`ansys`), Student 2025 R2 (`student`) |
| PyAEDT | 1.9.x |
| Solver mode | One job at a time, one AEDT desktop per tune session |
| GUI | Tkinter desktop app; standalone Windows build |
| Output | JSON CLI, Markdown reports, Gerber/drill/DXF/BOM, PNG previews/plots |
| Optional extras | `hfss`, `fab`, `plot`, `mcp`, `optimize`, `docs` |

## Known limits

- Planar copper families only. No wire, aperture, DRA, SIW, array or MIMO families.
- Far-field gain/efficiency requires a `--farfield` solve. Tuning does not request it by
  default.
- Tolerance/yield and automated certification are not provided.
- HFSS real goldens run only on a licensed Windows machine or self-hosted runner.
- Student mesh caps (64k volume / 8k surface) are enforced before launch.
