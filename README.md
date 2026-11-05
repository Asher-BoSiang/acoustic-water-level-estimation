# Acoustic Water Level Estimation

A Python prototype that estimates approximate water fill from the sound of an
initially empty cylindrical cup being filled at a constant flow rate. WAV input
simulates a live stream: each estimate uses only audio received by that timestamp.
Android development is a later stage.

## Setup

Install Python 3.12, then run from the repository root:

```sh
python3.12 -m venv prototype/.venv
source prototype/.venv/bin/activate
python -m pip install -r prototype/requirements.txt
```

Dependencies: NumPy, SciPy, Matplotlib, SoundFile, and pytest. SoundFile handles
audio files; this prototype does not yet connect to a microphone.

## Run

For VS Code, open `prototype/src/run_prototype.py` and edit these settings at the
top of the file:

```python
AUDIO_DIRECTORY = Path(__file__).resolve().parents[1] / "audio"
AUDIO_FILENAME = "watersound2.wav"
AUTO_ONSET = True
BACKGROUND_SECONDS = 1.0
BACKGROUND_MARGIN_DB = 3.0
```

Put test WAV files in `prototype/audio/` and change only `AUDIO_FILENAME` to test
them. WAV recordings and filtered WAV exports can be tracked in Git. Select `prototype/.venv/bin/python` as the
Python interpreter, then use **Run Python File in Terminal**. No command-line
arguments are needed. Paths are independent of the terminal's working directory.

The runner defaults to `REALTIME = True`: it processes blocks at audio speed and
prints every 0.5 seconds. It does not play audio or synchronize with a video
player. `REALTIME = False` speeds up replay without allowing future samples into
an earlier estimate. Results are saved under `prototype/output/` as
`<audio-name>_timeline.txt` and `<audio-name>_frames.csv`; rerunning the same input
overwrites those two result files.

`AUTO_ONSET = True` (the runner default) learns a short 0.3-second background
seed, then waits for sustained activity above the background at any later time.
Only quiet waiting frames update the background, with a two-second time constant;
a candidate event freezes adaptation. A candidate must last 0.15 seconds, and
its inferred start is reported separately from the time it is detected.
A validated rising-resonance model provides later acoustic confirmation.
An unconfirmed event interrupted for 0.6 seconds is discarded. The first
0.3 seconds must still be background-only: arbitrary shorter prefixes cannot
be reliably distinguished from pouring without prior background information.
This is an acoustic heuristic, not a semantic pouring classifier; sustained
non-pouring sounds can produce candidates. No earlier rows are backfilled.
CSV includes `onset_detected_s` and `onset_confirmed_s` in addition to `onset_s`.
Use CLI `--auto-onset` for this mode. Set `AUTO_ONSET = False` to retain the
manual background behavior described below.

In manual mode, `BACKGROUND_SECONDS = 1.0` reserves the first second for background-only learning.
This interval must contain the running machinery or other background sound, but
no pouring. Change it to match a known background-only prefix; set it to `0.0`
to disable learning when a recording starts pouring immediately. The program
does not automatically verify that the selected interval contains no pouring.

`BACKGROUND_MARGIN_DB = 3.0` requires candidate spectral power to exceed the
learned background by 3 dB (about twice its power). Larger values reject
more background but can also lose weak pouring sounds. With learning enabled,
`TRACKING_THRESHOLD_DBFS = -60.0` is an additional floor on the remaining
in-band signal, used for onset, calibration, and tracking. Loud background alone
cannot satisfy these checks. The frozen background profile is not updated from
later pouring audio; changed machinery noise can still cause failures.

The command-line settings are `--background-seconds 1`,
`--background-margin-db 3`, and `--tracking-dbfs -60`. With
`--background-seconds 0`, the original amplitude-only behavior is available:
onset/calibration use -45 dBFS and tracking uses the configured level. Add
`--tracking-dbfs -45` to reproduce the earlier strict gate. Active settings are
printed at startup. More accepted frames do not establish better fill accuracy.

The original command-line entry point is also available:

```sh
python prototype/src/water_level.py "prototype/audio/pouring.wav" \
  --text prototype/output/timeline.txt \
  --csv prototype/output/frames.csv
```

Terminal and text output show a row every 0.5 seconds, plus the first calibrated
estimate. CSV records every analysis frame, using empty fields for unavailable
estimates. Use `--interval 0.25` for more frequent text output, or `--realtime` to
pace reading at audio speed. The default runs faster with identical causal
processing. No recording duration or final pitch is supplied to the estimator.

For a recording named `Water Sound Effect.wav` in the local audio folder:

```sh
python prototype/src/water_level.py "prototype/audio/Water Sound Effect.wav" \
  --text prototype/output/water_sound_effect.txt \
  --csv prototype/output/water_sound_effect.csv
```

WAV recordings can be tracked in Git; generated text, CSV, and plots are ignored. The module also exposes
`OnlineWaterLevelEstimator(sample_rate).process(mono_samples)` for future capture
integration. Keep the same instance across blocks; create a new one for a new pour.

On the original supplied 48 kHz recording (`Water Sound Effect.wav`), the
original -45 dBFS tracking setting infers onset at 2.955 s and
finishes calibration at 4.459 s, using only audio received by then. The initial rate
is approximately 13.83 percentage points/s (fit R-squared 0.943). Example emitted
estimates are 28.3% at 5.003 s and 56.1% at 7.008 s. The last accepted estimate is
65.1% at 7.659 s; later rows withhold the percentage. The end of the file is never
treated as 100%. No independent measured water levels are available for this clip.
These historical numbers use background learning disabled.

## Background spectrum diagnostics

Run `prototype/.venv/bin/python prototype/src/plot_background.py` to visualize
`AUDIO_FILENAME` and the background settings from `run_prototype.py`. The script
saves full-band (0–8000 Hz) and zoomed (0–2000 Hz) PNG comparisons in
`prototype/output/`: the learned background, spectra before suppression,
power subtraction alone, and subtraction with the background margin gate.
All maps share a fixed power scale. Gray regions have no suppression output
because background learning is still in progress. Before-suppression frames
are unsmoothed during learning and causally smoothed afterward, matching the
estimator. The diagnostic replays the causal estimator; it does not alter its
settings or estimates. These spectra precede additional peak-selection checks.

## Model and meaning of the percentage

For cup height H, water height h, radius R, sound speed c, and open-end correction
coefficient beta, the approximate axial resonance is:

```text
f(t) = c / [4 * (H - h(t) + beta * R)]
y(t) = 1 / f(t) = a + b * (t - t0)       under constant flow
a = 4 * (H + beta * R) / c
b = -4 * (dh/dt) / c
```

The initial slope determines absolute height rise rate if the fundamental and
sound speed are known. Conversion to percent of capacity additionally needs H
or an equivalent calibration. This prototype neglects the end correction:

```text
k = -b / a                               fraction per second
estimated_percent(t) = 100 * k * (t - t0)  current validated rate
acoustic_percent(t) = 100 * [1 - (1/f(t)) / a]
```

For a cylinder, volume fraction equals height fraction. However, the actual
fraction r and the acoustic approximation q satisfy:

```text
r = q * (1 + beta * R / H)
```

Even a perfect pitch track generally underestimates true fill when the end
correction is ignored. Empty start and constant flow alone do not identify true
percentage without additional geometry or calibration. A fixed harmonic multiple
gives the same normalized k; switching harmonics does not. Reported pitch is a
tracked resonance, not a verified fundamental. See the physics and online
time-to-fill discussion in
[The Sound of Water, Section 3](https://arxiv.org/html/2411.11222v2#S3).

## Causal processing

1. Read 512 samples at a time, average stereo to mono, and preserve sample rate.
2. Analyze trailing 2048-sample frames with mean removal, a Hann window, and FFT.
   At 48 kHz this means a 42.7 ms frame and a 10.7 ms hop. Output timestamps mark
   frame availability; internal pitch observations use frame center times.
3. During the configured background interval, collect only frames whose end time
   falls within that interval and emit `Background`, without a percentage. Freeze
   the 80th percentile of power in each frequency bin. A five-bin median floor
   protects against undersampled noise bins while retaining narrow hum peaks.
   Frames crossing the interval boundary never enter the profile.
4. Smooth spectral magnitudes using past frames. Subtract the frozen background
   power and discard bins below the required margin above background. Use the
   residual in-band level and surviving peaks to detect activity sustained for
   0.15 s. The first qualifying frame's start estimates t0, clamped to the end
   of background learning. Detection and smoothing can delay this estimate.
5. Retain up to eight prominent residual peaks; refine frequencies using the
   original spectrum to avoid artificial subtraction edges. After at least
   1.5 s of onset history, search a bounded 2.5 s history for decreasing lines in
   inverse frequency. Consider fundamental, third, and fifth harmonic explanations.
   Reject low coverage, small changes, large residuals, poor fits, or discontinuities.
6. Maintain up to four competing trajectories. Every 0.25 s, search all recent
   peaks independently of the active model. Validate existing candidates against
   newly received observations before refitting. Require at least 0.5 s of
   consecutive prospective support before accepting a candidate. This adds startup
   delay compared with accepting the first fitted line.
7. Update both intercept and slope with a smoothing gain of 0.35. Competing
   trajectories can replace the active model after sustained stronger evidence;
   stale or unsupported models lose confirmation. A replacement produces a
   `Recalibrating` interval. Earlier rows are never rewritten. The inferred onset
   remains fixed, so an incorrect onset can still bias subsequent estimates.
8. Match current peaks to the selected trajectory or its odd harmonics within
   6%. Emit the current rate times elapsed pouring time only when current audio
   supports the model. CSV also records an acoustic estimate using a trailing
   five-value median of inverse pitch. Silence, missing peaks, unconfirmed models,
   or out-of-range predictions withhold the percentage. No final pitch or duration
   is used as a calibration target.

| Status | Meaning |
| --- | --- |
| Background | Learning the initial background-only spectrum; percentage unavailable. |
| Waiting | No sustained audio onset detected yet. |
| Calibrating | Collecting a stable rising resonance; percentage unavailable. |
| Tracking | Current audio supports the validated model; approximate percentage emitted. |
| Recalibrating | Rechecking or replacing a model; percentage withheld. |
| Uncertain | Current evidence is missing or inconsistent; percentage withheld. |

CSV also includes rate in percentage points per second, inferred onset,
calibration availability time, latest supporting fit R-squared, and a reason.
Additional diagnostics include `observed_peak_hz`, inferred `harmonic`, `model_id`,
`model_revision`, `model_updated_s`, and `candidate_count`. Reported `pitch_hz`
is the selected model's harmonic-normalized resonance; it is not a verified
fundamental. R-squared describes the supporting fit before parameter smoothing,
not the probability of a correct water level. The final
incomplete frame is not padded or reported.

Times are relative to the start of the audio file, including leading silence,
not the start of pouring or video playback. An estimate stamped 3.000 s or earlier
uses only samples from the first 3.000 s. Frame boundaries may instead produce a
row such as 3.008 s; that row is labeled 3.008 s and may use audio through that
time. If calibration is not ready, no percentage is emitted or later backfilled.
The displayed percentage uses the currently validated rate multiplied by elapsed
pouring time. Rates can be revised as new evidence arrives, so successive
percentages can jump or decrease during correction even under constant flow.
A persistent wrong resonance or incorrect onset can still bias the estimates. A steady audio/video offset
can affect a visual comparison, but it does not correct those model errors.

Disabling background learning skips its collection and subtraction and restores
the original amplitude-only onset detector. Background-only recordings shorter
than the learning interval do not complete initialization or produce estimates.

The onset detector is an activity heuristic, not a trained pouring classifier.
Smoothing introduces lag, and the peak search can follow the wrong resonance.
Music, speech, changed flow, pauses, and narrow-neck vessels can invalidate this
model. This version adapts the rate but does not automatically restart a pour;
recording gain can also require a different activity threshold. Settings are in `Config`.
No measured capacity accuracy or reliable 90% warning is claimed.

## Verification

```sh
python --version
python -m pip check
python -m pytest prototype/tests -v
```

Tests cover the environment, known synthetic fill rates, stronger third
harmonics, silence, steady and falling tones, white noise, lost tracking,
arbitrary block sizes, stereo WAV output, and input-file protection. Causality
tests compare a prefix processed alone with that prefix followed by different
futures: all already emitted results must match exactly. Synthetic tests validate
implementation under the ideal model, not real-recording percentage accuracy.
Background-specific tests cover machinery-only and noise-only recordings,
known pours under louder hum, exact profile boundaries, short inputs, and
unchanged profiles/results when only future audio or block sizes change.
Tracker tests cover competing rates, recovery from an incorrect early trajectory,
first/third/fifth harmonic changes, brief distractors, and the requirement for
new observations before confirmation. User-provided visual percentages are not
inputs to fitting, candidate selection, or parameter tuning.

## Structure

```text
prototype/
  audio/               # WAV recordings, including filtered/ listening exports
  src/run_prototype.py  # Edit audio filename here and run directly in VS Code
  src/water_level.py    # Streaming estimator and command-line runner
  src/pitch_tracking.py # Competing trajectories and prospective validation
  tests/               # Environment, DSP, causality, and CLI tests
  pytest.ini           # Test discovery and source import path
  requirements.txt     # Pinned direct dependencies
  output/              # Generated local results (ignored by Git)
  .venv/               # Local virtual environment (ignored by Git)
```

Run `deactivate` to leave the virtual environment.

## Predicted-frequency listening export

Run `prototype/.venv/bin/python prototype/src/filter_audio.py` to export the
selected recording to `prototype/audio/filtered/<name>_predicted_band.wav`.
The causal IIR passband follows the model available before each audio block;
its width is 12% of the predicted frequency. Only the predicted resonance is
retained by default. `HARMONICS`, `RELATIVE_BANDWIDTH`, and `OUTPUT_GAIN` in
`filter_audio.py` control the listening experiment. Silence replaces intervals
without supported tracking. Output uses fixed gain, preserves sample count and
sample rate, and is mono PCM16. It filters the original waveform, while the
existing background-suppressed analysis supplies the trajectory. The filtered
audio is not fed back into water-level estimation. A cleaner sound does not
establish correct pitch selection or fill accuracy. WAV exports are Git-eligible.

## Batch recording analysis

Run `prototype/.venv/bin/python prototype/src/analyze_recordings.py` to replay
`watersound3.wav` through `watersound9.wav` with automatic onset. It writes
per-frame CSV, half-second text timelines, and `new_recordings_summary.json`
under `prototype/output/`. Tracking fraction counts available estimates among
all frames from the inferred onset through file end, including calibration and
any trailing silence. It is availability, not percentage accuracy. No recording
end is treated as full, and no fixed 10-percentage-point rate is supplied.

## Per-harmonic trajectory consistency

Each candidate now fits separate inverse-frequency tracks for observed peaks
interpreted as the fundamental, third harmonic, and fifth harmonic. Frequencies
are divided by their harmonic order before fitting. Association uses a 10%
frequency neighborhood around the candidate; this is candidate-conditioned
evidence, not independent identification of the true fundamental.

Each branch needs at least 12 observations spanning 0.6 seconds and at least
3% predicted inverse-frequency change before its slope is considered informative.
A branch is incoherent if its relative fit residual exceeds 4.5%; a nonpositive
rate or more than 30% relative disagreement with the candidate is a conflict.
Individually consistent branches must also agree with each other's normalized
rates within a factor of 1.30. These are consistency tolerances, not a target
pouring rate. No 10 pp/s target, final level, or recording duration is used.

Harmonic checks are diagnostic only by default (`harmonic_consistency = False`);
contradictory branches no longer block candidate confirmation. Missing branches remain `insufficient`; single-branch evidence
can still produce an approximate estimate after the existing prospective checks.
All checks use only the current trailing history and affect future emissions.
A coherent but incorrect resonance family can still pass these checks.

CSV fields `harmonic_check`, `harmonic_details`, and `harmonic_model_id` expose
joint status, per-order status/sample count/span/rate/residual, and the candidate
being checked. Per-branch rates are fractions per second. During model switching,
this candidate ID may differ from `model_id`, which describes the last accepted
water-level model. No uncertainty percentage or measured accuracy is implied.

## Weighted rate-pool inference

The output uses multiple quality-weighted rate clusters over the last eight
seconds. New observations come from prospectively validated acoustic candidates,
including candidates other than the currently selected pitch model. Candidates
must have current spectral support; broad, flat spectra (power spectral flatness
at least 0.6) do not contribute pool evidence. This noise check is heuristic,
not a trained classifier. Background margin defaults to 3 dB; the residual
energy floor remains -60 dBFS. Pure noise can trigger an onset candidate without
necessarily producing a water-level estimate.

Rates within about 15% form groups. Quality combines spectral support, coverage,
and fit quality; weights decay exponentially with a three-second time constant.
Each group gets at most one weighted vote per quarter-second, so correlated
candidates and harmonic duplicates cannot win by count alone. A group needs at
least four time bins spanning 0.75 seconds and recent evidence. A challenger
must persist for one second and exceed a supported current group's score by
15% before replacing it. No preferred rate or endpoint level is supplied.

The selected group updates the output rate with gain 0.2. Each current fill
estimate is calculated directly as `current_rate_pps * (now - inferred_onset)`.
Previously estimated percentages are not accumulated or used to smooth fill.
A newly accepted rate therefore corrects the present level immediately, while
the rate itself still uses the pool's smoothing and switching safeguards. The
current approximation may jump upward or downward; past rows are never rewritten.
An incorrect inferred onset or persistent rate bias can still affect all outputs. Geometry remains
the cylindrical approximation; taper correction is not implemented.

`Tracking` denotes agreement with the selected acoustic pitch model; `Predicted`
includes alternative-candidate consensus and extrapolation. Predictions expire
three seconds after the last accepted consensus. Out-of-range values are withheld,
not clamped to a full endpoint. A stable but wrong resonance can still produce
biased output. The CSV `rate_pool_groups` field counts recently evaluated eligible
groups. Batch summaries separate tracking, predicted, and total availability;
none is measured accuracy. `Config.stable_rate = False` exposes the underlying
acoustic estimator for diagnostics and regression tests.
