# Desktop GUI

`antenna-gui` (or `antenna gui`) is a desktop front-end over the same service layer as the
CLI. It does not block while HFSS runs: jobs execute in a worker thread and the window polls
their progress.

## Tabs

- **Design & Tune** — target frequency, bandwidth, board size, substrate, family, engine,
  tolerance and far-field. `Recommend` ranks candidates, `Design & Preview` draws the copper,
  and `Run / Tune` starts the job. The preview and log update when it finishes.
- **Project** — create or open `antenna.yaml` from the current form, then run the whole
  project pipeline. The lock file records the run id and design/spec hashes.
- **Runs & Evidence** — run history with f0, S11 and pass/fail. Double-click a run to see its
  validation gates and manifest integrity, write a Markdown report, export the evidence or
  open its folder.
- **Log** — timestamped progress, cache hits, AEDT desktop reuse and errors.

## Engine choice

- `hfss`: real Ansys Electronics Desktop or HFSS Student. The active profile is auto-detected;
  override with `--profile` or `ANTENNA_PROFILE`.
- `fake`: a synthetic resonator model for demos and tests. It is not a simulation and is
  labelled as such in every result.

## Cancellation

`Cancel solve` requests cancellation for queued and running jobs. The worker stops the
child solver and the AEDT session that job owns. A session you started yourself is never
stopped.

## Standalone app

The release zip contains `antenna-gui.exe` and `antenna.exe`. HFSS solves need a Python with
PyAEDT; set `ANTENNA_PYTHON` to that interpreter before launching, or use a source install
with `pip install "antenna-cli[hfss]"`.
