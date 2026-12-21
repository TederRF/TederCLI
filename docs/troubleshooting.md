# Troubleshooting by sub-code

| Sub-code | Meaning | Next command |
|---|---|---|
| `STUDENT_MESH_LIMIT` | Mesh estimate or solver exceeds the licence cap | Simplify the outline, reduce the band/size, or use a full Ansys profile |
| `STUDENT_LICENSE` | FlexNet error such as -5,357 | Check the Student flags; try `--profile student` explicitly |
| `AEDT_RUNNING` | Another AEDT session is open | Close it, or attach with `ANTENNA_AEDT_PID=<pid>`; `antenna hfss sessions` |
| `AEDT_CONNECTION_BROKEN` | gRPC client/port problem | `antenna hfss cleanup --yes`, then retry |
| `ONEDRIVE_LOCK` | OneDrive locked `.prof`/`.s2p` | Move `ANTENNA_HOME` outside OneDrive or pause sync |
| `PYTHON_RUNTIME_MISSING` | Frozen app has no Python with PyAEDT | Set `ANTENNA_PYTHON` to a Python 3.12 with `antenna-cli[hfss]` |
| `SIZE_TOO_SMALL` | Family needs a larger board | Increase `--size`, choose another family/substrate |
| `UNSUPPORTED_FAMILY` | Family failed real-HFSS validation | Choose a supported family from `antenna families list` |
| `DRC_VIOLATION` | Trace/gap/port/via rule failed | `antenna design validate design.json` |
| `PROJECT_EXISTS` | `antenna.yaml` already exists | Use `--force` or another `--out` |
| `PATH_ESCAPE` | Project artifact path leaves the project | Fix `artifacts.directory` in `antenna.yaml` |
| `OPTUNA_MISSING` | Optuna backend requested | `pip install "antenna-cli[optimize]"` or use `--optimizer nelder-mead` |

## Logs

```powershell
antenna sim logs <job-id> --follow
antenna runs show <run-id>
antenna hfss sessions
```

Only AEDT sessions the tool started are stopped automatically.
