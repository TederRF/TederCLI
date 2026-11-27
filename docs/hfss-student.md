# Running with HFSS Student

antenna-cli targets **Ansys Electronics Desktop Student 2025 R2** through PyAEDT 1.9.x.
`antenna doctor` checks everything below before you submit a job.

## How a solve is controlled

```
antenna sim submit / tune / create
  -> job queue (one worker, one job at a time)
     -> HfssEngine (supervisor, in the worker)
        -> hfss_runner child process      (python -m antenna_cli.engine.hfss_runner <run_dir>)
           -> ansysedtsv.exe -grpcsrv <port> -ng   (launched by PyAEDT, owned by this job)
```

PyAEDT gRPC calls hold the Python GIL, so a hung AEDT call cannot be interrupted from a
thread in the same process. Each solve therefore runs in its own child process. The
supervisor streams the child's log into the job log and enforces:

* **Cancel** (`antenna sim cancel <job>`): stops the child and the AEDT process it launched.
* **Timeout** (`ANTENNA_HFSS_TIMEOUT_S`, default 3 h): same, reported as `SOLVE_TIMEOUT`.
* **Crash recovery**: if the worker dies, the next worker marks the job `INTERRUPTED` and
  stops the AEDT session that job launched.

The child records the AEDT pid and gRPC port it launched in `aedt_session.json`. Only
those processes are ever stopped, and only after confirming the pid is still an AEDT
process (pids can be reused).

## What every solve does

1. Mesh-budget estimate against the Student caps (64,000 volume / 8,000 surface elements).
   Over budget: simplify, shrink the air box, or stop with `STUDENT_MESH_LIMIT`.
2. Refuse to start if another AEDT session is running (`AEDT_RUNNING`). Student allows one.
3. Launch with `version="2025.2"`, `student_version=True`, `remove_lock=True`,
   `non_graphical=True`, `new_desktop=True`; `settings.grpc_secure_mode=False`;
   `settings.release_on_exception=False` (PyAEDT 1.9.0 defaults it to True, which would
   let PyAEDT release AEDT on its own).
4. Build a fresh project in the job's run directory. The runner's working directory is
   the run directory, so AEDT's `batch.log` stays with the job.
5. `validate_simple`, then `validate_full_design`. An invalid design is never solved.
6. Solve on 4 cores / 1 task. Coarse pass: max ΔS 0.03. Fine verification: max ΔS 0.01.
7. Save the AEDT message manager (info, warning, error, fatal) to `messages.json`.
8. Read S11 with `get_solution_data`, also export HFSS's own `hfss_native.s1p`, and read
   mesh statistics and convergence. Unreadable values stay `null`. Nothing is invented.
9. Release AEDT (`close_projects=True, close_desktop=True`) in `finally`.

## Run directory contents

| File | Content |
|---|---|
| `design.json`, `options.json` | job input |
| `hfss/AntennaCLI.aedt` | the HFSS project (open it in AEDT to inspect) |
| `results.s1p`, `s11.csv`, `hfss_native.s1p` | S-parameters |
| `metrics.json`, `verdict.json` | f0, S11, bandwidth, gain, pass/fail checks |
| `messages.json`, `validation.txt` | AEDT messages and validation output |
| `mesh_stats.mstat`, `convergence.conv` | mesh size and adaptive passes |
| `aedt_session.json` | AEDT pid and port this job launched |
| `job.log`, `hfss_runner.log`, `batch.log` | logs |

## Sessions

```powershell
antenna hfss sessions            # pid, gRPC port, Student flag, version, owning run
antenna hfss cleanup             # dry run: lists orphaned sessions this tool started
antenna hfss cleanup --yes       # stops those orphaned sessions
antenna hfss cleanup --yes --all # also stops sessions this tool did NOT start (yours)
```

To use an AEDT session you already have open, set `ANTENNA_AEDT_PID=<pid>`. The tool
attaches to it and leaves it open afterwards.

## Error sub-codes

| Sub-code | Meaning | What to do |
|---|---|---|
| `STUDENT_MESH_LIMIT` | estimate or solver exceeded the Student mesh caps | simplify the outline, lower the frequency span, or use a smaller board |
| `STUDENT_LICENSE` | FlexNet error such as -5,357 | the Student flags are missing or the licence is unavailable |
| `AEDT_RUNNING` | another AEDT session is open | close it, attach with `ANTENNA_AEDT_PID`, or `antenna hfss cleanup` |
| `AEDT_CONNECTION_BROKEN` | `WinError 127`, gRPC unavailable | `antenna hfss cleanup --yes`, then retry |
| `ONEDRIVE_LOCK` | OneDrive locked `.prof`/`.s2p` files | pause OneDrive or set `ANTENNA_HOME` outside OneDrive |
| `VALIDATION_FAILED`, `PORT_FAILED` | HFSS rejected the model | see `validation.txt` |
| `SOLVE_TIMEOUT` | the solve exceeded `ANTENNA_HFSS_TIMEOUT_S` | raise the limit or simplify |
| `RUNNER_CRASHED` | the runner exited without a result | see `hfss_runner.log` |

## Tests

Real solves are marked `hfss` and run only with `pytest --run-hfss`. Without that flag
the runner refuses to launch AEDT (`HFSS_FORBIDDEN`), so the normal test suite can never
start a session by accident.

## Credits

Session discovery, the psutil process-lookup patch and the process isolation design are
adapted from [PyAEDT-MCP](https://github.com/ansys/pyaedt-mcp) (Apache-2.0). See `NOTICE`.
