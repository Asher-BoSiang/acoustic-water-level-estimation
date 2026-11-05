# Acoustic Water Level Estimation

A causal Python prototype for an initially empty cylindrical cup filled at a
constant flow rate. Percentages are acoustic approximations, not measured capacity.

## Setup

Use Python 3.12. From the repository root:

```sh
python3.12 -m venv prototype/.venv
source prototype/.venv/bin/activate
python -m pip install -r prototype/requirements.txt
```

## Run in VS Code

Put a WAV in `prototype/audio/`. Open `prototype/src/run_prototype.py`, change
`AUDIO_FILENAME`, select `prototype/.venv/bin/python`, and run the file.

- `REALTIME = True` replays at audio speed without playing sound.
- `AUTO_ONSET = True` learns the first 0.3 seconds of background, then waits for pouring.
- `BACKGROUND_MARGIN_DB = 3.0` controls how far peaks must exceed background.
- `TRACKING_THRESHOLD_DBFS = -60.0` sets the residual signal floor.
- With automatic onset disabled, `BACKGROUND_SECONDS` sets the learning interval.

The initial learning interval must contain background only. Setting `REALTIME`
to `False` runs faster without allowing future audio into earlier estimates.

Each run writes these files under `prototype/output/`:

- `<name>_timeline.txt`: readable estimates every half second.
- `<name>_frames.csv`: every emitted estimate.
- `<name>_estimates.png`: water level above, two rate lines below.

The orange rate line is the quality-weighted median of all candidates entering
the pool at that update. The blue line is the rate used for available water-level
estimates. The pool still receives every candidate, not just the plotted median.
Gaps indicate unavailable results; input gaps longer than 0.5 seconds are not joined.
Plots summarize emitted values and never feed back into the estimator.

Run `prototype/src/plot_estimates.py` to redraw the selected file's existing CSV.
Run `prototype/src/plot_background.py` for before/after background spectrograms.
Run `prototype/src/analyze_recordings.py` to analyze watersound3 through watersound9,
including plots and a JSON summary. Availability is not measured accuracy.

The CLI is also available:

```sh
python prototype/src/water_level.py prototype/audio/watersound2.wav --auto-onset \
  --csv prototype/output/watersound2_frames.csv --text prototype/output/watersound2_timeline.txt
```

## Estimation

1. Analyze trailing FFT frames and suppress learned background power.
2. Detect sustained activity, then confirm a rising resonance from later received audio.
3. Track several inverse-frequency lines. Odd-harmonic matching remains part of
   pitch selection; standalone harmonic diagnostics and filtered WAV export are removed.
4. Add supported candidate rates to an eight-second pool. Similar rates form groups.
   Weight them by signal support, fit quality, and age. Limit duplicate votes per
   quarter-second. Sustained new evidence can replace an earlier group.
5. Calculate the current percentage directly:

```text
fill_percent = current_rate_pps * (current_time - inferred_pouring_start)
```

No earlier percentage is accumulated. Rate changes can move the current estimate
up or down; earlier outputs are never rewritten. No fixed rate, final pitch, or
recording duration is used as a calibration target.

`Tracking` means current pitch supports the adopted rate. `Predicted` uses pool
consensus or extrapolation without that confirmation. Predictions expire after
three seconds without accepted consensus. `Background`, `Waiting`, `Calibrating`,
`Recalibrating`, and `Uncertain` provide no percentage. Values outside 0–100% are
withheld rather than clamped.

The model neglects cup-mouth end correction and taper. A wrong onset or a stable
wrong resonance can still bias the estimate. Silence and real pauses can cause
brief overprediction. See [the reference paper](https://arxiv.org/html/2411.11222v2#S3)
for the underlying acoustic model.

## Files

```text
prototype/src/
  run_prototype.py       # Settings and single-file run
  water_level.py         # Streaming audio analysis and CLI
  pitch_tracking.py     # Frequency candidates and model selection
  stable_rate.py        # Rate pool and current percentage
  plot_estimates.py     # Water-level and rate chart
  plot_background.py    # Background spectrum charts
  analyze_recordings.py # Seven-recording batch run
```

WAV files can be tracked in Git. Results, caches, and the virtual environment are
ignored. Original recordings and previously exported WAV files are retained.

## Tests

```sh
prototype/.venv/bin/python -m pytest prototype/tests
```

Tests cover onset detection, known synthetic rates, model recovery, rate outliers,
noise, file output, plots, and identical prefixes when future audio changes.
