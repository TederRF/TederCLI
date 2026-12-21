# Compare a simulated run with a measured .s1p

```powershell
antenna compare --run <run-id> --measured board.s1p
```

The command reports the simulated and measured resonances, the resonance delta in MHz and
the RMS S11 error in dB on the simulated frequency grid. The measured trace is linearly
interpolated onto that grid.

For a valid comparison:

- De-embed the fixture/cable or calibrate at the antenna port.
- Use the same reference impedance (50 ohm) and frequency units.
- Keep the same board, substrate and port orientation as the simulation.
- Treat a large delta as a reason to check material properties, fabrication tolerance and
  the port model, not as proof that the simulator is wrong.

Run-vs-run comparisons are available with `antenna compare --run-a A --run-b B`.
