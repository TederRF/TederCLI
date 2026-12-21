# Fix `STUDENT_MESH_LIMIT`

The Student cap is 64,000 volume elements (about 8,000 surface elements). The tool estimates
the mesh before launch and either simplifies the design, reduces the air margin, or stops
with `STUDENT_MESH_LIMIT`.

Try, in order:

1. Simplify thin arms, slots and outlines; avoid features below the fab-class minimum.
2. Reduce the board size or the requested frequency span.
3. Use a coarser fab class only if you can actually manufacture it.
4. Use a full Ansys profile (`--profile ansys`) if you have one.

Check what changed:

```powershell
antenna design validate design.json
```

The `mesh_changes` field lists simplifications the tool applied. An estimate is a guard
rail, not a guarantee; the solver's reported mesh and convergence are recorded in the run
manifest.
