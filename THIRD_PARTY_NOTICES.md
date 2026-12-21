# Third-party notices

## Ansys HFSS and PyAEDT
Ansys Electronics Desktop (HFSS) is commercial software owned by Ansys, Inc. It is **not**
distributed with this project and requires its own license (this project supports full
AEDT 2024 R1 or later and the Student edition 2025 R2). PyAEDT is an optional dependency
(`pip install antenna-cli[hfss]`) under its own license. This project is not affiliated
with or endorsed by Ansys.

## Ansys Antenna Toolkit (referenced, not included)
`examples/ansys-toolkit/run_toolkit_model.py` imports the
[Ansys Antenna Toolkit](https://github.com/ansys/pyaedt-toolkits-antenna) (MIT, Copyright
(C) Synopsys, Inc. and ANSYS, Inc.) from a separate checkout or install supplied by the
user. No toolkit code is copied into this repository. `docs/ansys-compatibility.md`
describes its architecture and how its models run on AEDT 2024 R1.

## PyAEDT-MCP (adapted code)
Parts of `src/antenna_cli/engine/aedt_session.py` are adapted from
[PyAEDT-MCP](https://github.com/ansys/pyaedt-mcp), Copyright (C) 2026 Synopsys, Inc. and
ANSYS, Inc., Apache License 2.0: psutil-based AEDT session discovery with Student
detection, gRPC port detection, the psutil replacement for PyAEDT's `tasklist` PID lookup,
pid liveness and process-tree helpers, and atomic JSON writes. Design ideas also taken
from it: `validate_simple` before solving, reading the AEDT message manager
(`GetMessages`) after a solve, `release_on_exception=False`, and isolating long AEDT calls
in a separate process because PyAEDT gRPC calls hold the Python GIL. See `NOTICE`.

## Python libraries
psutil (BSD-3), numpy (BSD-3), pydantic (MIT), Pillow (HPND), Shapely (BSD-3), PyYAML (MIT),
click (BSD-3), contourpy (BSD-3), matplotlib (PSF-based), gerbonara (Apache-2.0),
ezdxf (MIT), mcp (MIT).

## Reference material
Substrate and design data in `kb/data/` cite manufacturer datasheets and textbooks by
URL. No third-party documents, papers or datasheets are redistributed.
