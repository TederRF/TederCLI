# Attach to an existing AEDT session

By default the tool starts and owns one AEDT desktop per job/tune session and stops it when
done. To use a desktop you already have open:

```powershell
antenna hfss sessions                 # find the pid
$env:ANTENNA_AEDT_PID = "12345"
antenna tune design.json --engine hfss
Remove-Item Env:ANTENNA_AEDT_PID
```

The attached desktop is never stopped by the tool. Its project is closed after each solve.

If a previous run crashed, inspect and clean up only tool-owned sessions:

```powershell
antenna hfss cleanup                  # dry run
antenna hfss cleanup --yes
```

`--all` also stops sessions the tool did not start; use it only when you mean to close your
own AEDT windows.
