# Acoustic Water Level Estimation

Causal audio-based water-level estimation for an initially empty cylindrical cup
with constant flow. Percentages are approximations, not measured capacity.

## Run

Use Python 3.12 and `prototype/.venv/`. Install `prototype/requirements.txt`.
Put WAV files in `prototype/audio/`, change `AUDIO_FILENAME` in
`prototype/src/run_prototype.py`, and run that file in VS Code.

The program prints time, status, and percentage. It saves one image to
`prototype/output/<name>_estimates.png`:

- Top: estimated water percentage over time.
- Bottom: adopted rate and the weighted median of rates entering the pool.

The pool receives all candidates; the median is only for plotting.
Missing estimates remain gaps. No CSV, text log, or filtered audio is written.

`REALTIME = True` paces processing at audio speed. `False` runs the same causal
calculation faster. Automatic onset needs the first 0.3 seconds to contain
background only. Background and activity thresholds are in the same runner file.

## Calculation

Background suppression feeds frequency tracking and an eight-second rate pool.
The current level is `current_rate * (time - inferred_onset)`, not a sum of
previous estimates. Only samples already received are used. Rate changes can
move the current percentage up or down; past outputs are unchanged.

`Tracking` has current pitch support. `Predicted` uses pool consensus or brief
extrapolation, which expires after three seconds without accepted rate evidence.
Other states provide no percentage. Wrong onset or resonance can still bias results.

## Files

- `run_prototype.py`: settings, audio reading, printing, and plotting.
- `water_level.py`: background suppression, onset, and estimation.
- `pitch_tracking.py`: frequency models.
- `stable_rate.py`: rate pool.
- `plot_estimates.py`: water-level and rate plot, directly from memory.
- `plot_background.py`: optional background spectrum plots; run separately.

WAV files can be tracked in Git. Outputs and the virtual environment are ignored.
Old generated files are retained but are not used by the program.

Run tests with `prototype/.venv/bin/python -m pytest prototype/tests`.
