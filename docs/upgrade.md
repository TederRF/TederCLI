# Upgrade guide

## From 0.1.0.dev0 to 0.1.0

- The JSON envelope now includes `schema_version: "2"`, `request_id` and `duration_ms`.
  Existing payload keys are unchanged.
- Runs now include `validation.json` and `manifest.json`. Old runs can be validated on demand
  with `antenna validate --run <id>`; a manifest is only created for new runs.
- `patch-triangular` and `patch-e-shaped` are no longer in the supported catalogue. Their
  geometry code remains for development, but `create`/`recommend` reject them.
- Full Ansys Electronics Desktop is auto-detected before Student. Force a profile with
  `--profile` or `ANTENNA_PROFILE`.
- `antenna tune` uses fine-mesh verification when the S11 spec passes but coarse convergence
  does not. A fine pass is required for a final `pass`.

## Migration

No database migration is required. The store upgrades `PRAGMA user_version` automatically
when a new version opens it. Back up `ANTENNA_HOME` before upgrading across minor versions.
