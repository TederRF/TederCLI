# Exit codes

Every `antenna` command and every MCP tool call returns one stable exit code, defined once in
`antenna_cli.errors.ExitCode` and shared by the CLI and the MCP server. Scripts and agents
should branch on this number, not on message text. With `--json`, the same information is
also in the response body: `error.exit_code` and `error.subcode`.

| Code | Name | Meaning |
|---|---|---|
| 0 | `OK` | The command did what it was asked and the result meets any stated spec. |
| 2 | `INVALID_INPUT` | The request itself cannot be carried out: bad arguments, an infeasible spec, a missing or unreadable file, an unknown id. Fix the input and retry; nothing was simulated. |
| 3 | `DRC_VIOLATION` | The design fails a fabrication design rule (clearance, trace width, feed attachment, merged-conductor check). Adjust the geometry or substrate. |
| 4 | `SOLVER_ERROR` | The solver (or the mesh-budget estimator, or fabrication export) failed or refused to run: HFSS error, Student mesh limit exceeded, AEDT session problem, Gerber read-back mismatch. |
| 5 | `NOT_FOUND` | The thing referenced does not exist: unknown job, run, task, family, feed, substrate, type, or knowledge-base collection. |
| 6 | `BUSY_OR_CANCELLED` | The operation could not proceed because something else is in progress, timed out, or was cancelled: a job is already running, a wait timed out, a solve was stopped. |
| 7 | `SPEC_NOT_MET` | The design was built and simulated (or tuned) successfully, but the achieved performance does not meet the spec. This is an honest "ran fine, didn't pass" result, not a tool failure. |

## Sub-codes

`error.subcode` narrows the exit code to a specific, machine-matchable reason. New sub-codes
may be added over time; code never changes meaning for sub-codes already shipped. This list
is representative, not exhaustive; always branch on `exit_code` for control flow and treat
`subcode` as a detail for logging or targeted handling.

| Exit code | Sub-codes |
|---|---|
| `INVALID_INPUT` (2) | `BAD_INPUT`, `BAD_DESIGN`, `BAD_SPEC`, `BAD_OUTLINE`, `BAD_SPARAMS`, `BAD_RUN_ID`, `BAD_PLOT_FORMAT`, `BAD_PLOT_KIND`, `EMPTY_DESIGN`, `NO_SHAPE`, `NO_CANDIDATE`, `SPEC_INFEASIBLE`, `SIZE_TOO_SMALL`, `OUTLINE_REQUIRED`, `OUTLINE_FAMILY`, `OUTLINE_TOO_FINE`, `UNSUPPORTED_SPEC`, `UNKNOWN_ENGINE`, `UNKNOWN_PROFILE`, `IMAGE_NOT_FOUND`, `IMAGE_UNREADABLE`, `IMAGE_UNSUPPORTED`, `IMAGE_TOO_LARGE`, `SVG_MALFORMED`, `SVG_UNSAFE`, `SVG_UNSUPPORTED`, `PATH_ESCAPE`, `MISSING_DEPENDENCY`, `PROFILE_FLAGS_MISSING`, `NOT_SIMULATED` |
| `DRC_VIOLATION` (3) | `FEED_ATTACH_FAILED`, and the unnamed-subcode default (merged-conductor and clearance failures from `check_design`) |
| `SOLVER_ERROR` (4) | `HFSS_ERROR` (the default for any unclassified HFSS failure), `HFSS_FORBIDDEN`, `PORT_FAILED`, `SETUP_FAILED`, `SOLVE_FAILED`, `SOLVE_TIMEOUT`, `RUNNER_CRASHED`, `LAUNCH_FAILED`, `STUDENT_MESH_LIMIT`, `STUDENT_LICENSE`, `AEDT_CONNECTION_BROKEN`, `ONEDRIVE_LOCK`, `GERBER_READBACK_MISMATCH`, `UNEXPECTED` |
| `NOT_FOUND` (5) | `NOT_FOUND`, `DESIGN_NOT_FOUND`, `JOB_NOT_FOUND`, `RUN_NOT_FOUND`, `TASK_NOT_FOUND`, `KB_NOT_FOUND`, `NO_FARFIELD`, `NO_RESULTS`, `UNKNOWN_FAMILY`, `UNKNOWN_FEED`, `UNKNOWN_SUBSTRATE`, `UNKNOWN_TYPE`, `UNKNOWN_COLLECTION` |
| `BUSY_OR_CANCELLED` (6) | `JOB_RUNNING`, `TIMEOUT`, `INTERRUPTED` |
| `SPEC_NOT_MET` (7) | no further sub-code; see the `verdict.checks` list in the result for which specific check failed (`f0_within_tolerance`, `lower_edge`, `s11_over_band`, `s11_at_target`, `gain`, `axial_ratio`) |

## Using this from a script or an agent

```bash
antenna sim submit design.json --engine hfss --json
echo $?            # one of the codes above
```

```python
from antenna_cli.errors import AntennaError, ExitCode

try:
    ...
except AntennaError as exc:
    if exc.code == ExitCode.SPEC_NOT_MET:
        ...  # ran fine, performance fell short: look at exc.details["verdict"]
    elif exc.code == ExitCode.SOLVER_ERROR and exc.subcode == "STUDENT_MESH_LIMIT":
        ...  # simplify the design or switch substrate/size before retrying
    raise
```

`SPEC_NOT_MET` is the only code that implies the pipeline ran correctly end to end. Every
other non-zero code means the run did not produce a trustworthy simulation result at all.
