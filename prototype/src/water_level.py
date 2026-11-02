"""Causal, empty-start pouring estimator using an initial inverse-pitch slope.

Percentages neglect the open-end correction and are acoustic approximations,
not calibrated measurements of total capacity. No recording length is used.
"""

from __future__ import annotations

import argparse
import csv
from collections import deque
from dataclasses import asdict, dataclass
from pathlib import Path
import time

import numpy as np
from scipy.signal import find_peaks
from scipy.ndimage import median_filter
import soundfile as sf


@dataclass(frozen=True)
class Config:
    frame_size: int = 2048
    hop_size: int = 512
    min_frequency: float = 300.0
    max_frequency: float = 8000.0
    activity_dbfs: float = -45.0
    tracking_dbfs: float = -60.0
    background_s: float = 1.0
    background_margin_db: float = 6.0
    onset_hold_s: float = 0.15
    calibration_s: float = 1.5
    history_s: float = 2.5
    fit_interval_s: float = 0.25
    match_tolerance: float = 0.06
    minimum_coverage: float = 0.65
    minimum_r_squared: float = 0.65
    maximum_relative_error: float = 0.045
    maximum_rate: float = 0.6


@dataclass(frozen=True)
class Estimate:
    time_s: float
    status: str
    estimated_percent: float | None = None
    acoustic_percent: float | None = None
    pitch_hz: float | None = None
    rate_percent_per_s: float | None = None
    onset_s: float | None = None
    calibration_time_s: float | None = None
    fit_r_squared: float | None = None
    reason: str = ""


@dataclass(frozen=True)
class PitchFrame:
    time_s: float
    frequencies: np.ndarray
    strengths: np.ndarray


@dataclass(frozen=True)
class Model:
    intercept: float
    slope: float
    r_squared: float
    coverage: float


def fit_initial_model(frames: list[PitchFrame], onset: float, config: Config) -> Model | None:
    """Find a rising resonance using only the already received calibration buffer.

    Candidate lines join early and late spectral peaks. Score their support
    across all past frames, then reject outliers and refit in inverse Hz.
    A constant harmonic multiple gives the same normalized filling rate.
    """
    if len(frames) < 20:
        return None
    times = np.array([frame.time_s - onset for frame in frames])
    if times[-1] - times[0] < config.calibration_s * 0.8:
        return None
    width = 8
    frequencies = np.full((len(frames), width), np.nan)
    strengths = np.zeros_like(frequencies)
    for i, frame in enumerate(frames):
        size = len(frame.frequencies)
        frequencies[i, :size] = frame.frequencies
        strengths[i, :size] = frame.strengths

    early = np.flatnonzero(times <= times[0] + 0.3 * (times[-1] - times[0]))
    late = np.flatnonzero(times >= times[-1] - 0.3 * (times[-1] - times[0]))
    early = early[np.linspace(0, len(early) - 1, min(5, len(early))).astype(int)]
    late = late[np.linspace(0, len(late) - 1, min(5, len(late))).astype(int)]
    candidates = []
    for i in early:
        for j in late:
            for f0 in frames[i].frequencies:
                for f1 in frames[j].frequencies:
                    slope = (1 / f1 - 1 / f0) / (times[j] - times[i])
                    intercept = 1 / f0 - slope * times[i]
                    if intercept > 0 and 0.005 < -slope / intercept < config.maximum_rate:
                        candidates.append((intercept, slope))
    if not candidates:
        return None

    # Score in batches to bound temporary memory even for a busy spectrum.
    ranked = []
    for start in range(0, len(candidates), 128):
        lines = np.array(candidates[start:start + 128])
        inverse = lines[:, 0, None] + lines[:, 1, None] * times
        valid = np.all(inverse > 0, axis=1)
        predicted = 1 / np.maximum(inverse, 1e-12)
        distance = np.abs(frequencies[None, :, :] / predicted[:, :, None] - 1)
        support = np.where(
            distance <= config.match_tolerance,
            strengths[None, :, :] * (1 - (distance / config.match_tolerance) ** 2),
            0,
        )
        scores = np.max(support, axis=2).mean(axis=1)
        for index in np.argsort(scores)[-8:]:
            if valid[index]:
                ranked.append((scores[index], *lines[index]))

    best = None
    best_score = -np.inf
    for score, intercept, slope in sorted(ranked, reverse=True)[:24]:
        for _ in range(3):
            predicted_inverse = intercept + slope * times
            if np.any(predicted_inverse <= 0):
                break
            distance = np.abs(frequencies * predicted_inverse[:, None] - 1)
            matches = np.where(np.isfinite(distance), distance, np.inf).argmin(axis=1)
            selected = frequencies[np.arange(len(times)), matches]
            error = np.abs(selected * predicted_inverse - 1)
            inliers = np.isfinite(selected) & (error <= config.match_tolerance)
            if np.count_nonzero(inliers) < 15:
                break
            x = times[inliers]
            y = 1 / selected[inliers]
            slope, intercept = np.polyfit(x, y, 1)
        else:
            fitted = intercept + slope * x
            residual = np.sum((y - fitted) ** 2)
            variance = np.sum((y - y.mean()) ** 2)
            r_squared = 1 - residual / max(variance, 1e-24)
            relative_error = np.sqrt(np.mean(((y - fitted) / y) ** 2))
            coverage = float(inliers.mean())
            span = x[-1] - x[0]
            if (
                intercept > 0
                and 0.005 < -slope / intercept < config.maximum_rate
                and -slope * span / intercept >= 0.05
                and span >= config.calibration_s * 0.8
                and coverage >= config.minimum_coverage
                and r_squared >= config.minimum_r_squared
                and relative_error <= config.maximum_relative_error
                and score > best_score
            ):
                best = Model(float(intercept), float(slope), float(r_squared), coverage)
                best_score = score
    return best


class OnlineWaterLevelEstimator:
    """Consume mono PCM blocks and emit immutable estimates at frame end times."""

    def __init__(self, sample_rate: int, config: Config | None = None):
        self.config = config or Config()
        c = self.config
        if sample_rate < 8000:
            raise ValueError("Sample rate must be at least 8000 Hz.")
        if c.frame_size < 16 or not 0 < c.hop_size <= c.frame_size:
            raise ValueError("Require frame_size >= 16 and 0 < hop_size <= frame_size.")
        if not 0 < c.min_frequency < min(c.max_frequency, sample_rate / 2):
            raise ValueError("Frequency limits must overlap the available spectrum.")
        if c.calibration_s <= 0 or c.history_s < c.calibration_s:
            raise ValueError("Require history_s >= calibration_s > 0.")
        if not all(np.isfinite(level) and level <= 0 for level in (c.activity_dbfs, c.tracking_dbfs)):
            raise ValueError("Activity thresholds must be finite and at most 0 dBFS.")
        if not np.isfinite(c.background_s) or c.background_s < 0:
            raise ValueError("Background duration must be finite and nonnegative.")
        if 0 < c.background_s < (c.frame_size + 2 * c.hop_size) / sample_rate:
            raise ValueError("Background duration must cover at least three analysis frames, or be zero.")
        if not np.isfinite(c.background_margin_db) or c.background_margin_db <= 0:
            raise ValueError("Background margin must be finite and positive.")
        self.sample_rate = sample_rate
        self.window = np.hanning(c.frame_size)
        self.frequencies = np.fft.rfftfreq(c.frame_size, 1 / sample_rate)
        self.buffer = np.empty(0)
        self.processed_samples = 0
        self.spectrum = None
        self.background_frames: list[np.ndarray] = []
        self.background_power: np.ndarray | None = None
        self.excess_dbfs = -240.0
        self.onset = None
        self.activity_start = None
        self.activity_since = None
        self.history: deque[PitchFrame] = deque()
        self.last_history_time = -np.inf
        self.last_fit_time = -np.inf
        self.model: Model | None = None
        self.calibration_time = None
        self.pitch_history: deque[float] = deque(maxlen=5)

    def process(self, samples: np.ndarray) -> list[Estimate]:
        """Process any block size; never pad or flush using future samples."""
        samples = np.asarray(samples, dtype=np.float64)
        if samples.ndim != 1 or not np.all(np.isfinite(samples)):
            raise ValueError("Provide finite, one-dimensional mono PCM samples.")
        self.buffer = np.concatenate((self.buffer, samples))
        estimates = []
        c = self.config
        while len(self.buffer) >= c.frame_size:
            frame = self.buffer[:c.frame_size]
            end_time = (self.processed_samples + c.frame_size) / self.sample_rate
            estimates.append(self._analyze(frame, end_time))
            self.buffer = self.buffer[c.hop_size:]
            self.processed_samples += c.hop_size
        return estimates

    def _peaks(self, frame: np.ndarray, center_time: float) -> PitchFrame:
        c = self.config
        magnitude = np.abs(np.fft.rfft((frame - frame.mean()) * self.window))
        alpha = np.exp(-c.hop_size / self.sample_rate / 0.04)
        self.spectrum = magnitude if self.spectrum is None else alpha * self.spectrum + (1 - alpha) * magnitude
        raw_db = 20 * np.log10(np.maximum(self.spectrum, 1e-12))
        band = (self.frequencies >= c.min_frequency) & (self.frequencies <= c.max_frequency)
        db = raw_db
        above_background = np.ones(len(db), dtype=bool)
        if self.background_power is not None:
            power = self.spectrum ** 2
            above_background = power >= self.background_power * 10 ** (c.background_margin_db / 10)
            excess = np.maximum(power - self.background_power, 0)
            # Only energy clearly above the learned noise profile contributes.
            excess = np.where(above_background, excess, 0)
            band_power = 2 * np.sum(excess[band]) / (c.frame_size * np.sum(self.window ** 2))
            self.excess_dbfs = 10 * np.log10(max(band_power, 1e-24))
            db = 10 * np.log10(np.maximum(excess, 1e-24))
        peaks, properties = find_peaks(db, prominence=4.0)
        floor = np.median(db[band])
        keep = band[peaks] & above_background[peaks] & (db[peaks] >= floor + 8) & (db[peaks] >= db[band].max() - 25)
        peaks = peaks[keep]
        prominence = properties["prominences"][keep]
        if not len(peaks):
            return PitchFrame(center_time, np.empty(0), np.empty(0))
        strength = 10 ** ((db[peaks] - db[band].max()) / 40) * np.minimum(prominence / 12, 1)
        order = np.argsort(strength)[-8:][::-1]
        peaks, strength = peaks[order], strength[order]
        # Refine using the original spectrum, not edges created by suppression.
        left, middle, right = raw_db[peaks - 1], raw_db[peaks], raw_db[peaks + 1]
        curvature = left - 2 * middle + right
        offset = np.divide(0.5 * (left - right), curvature,
                           out=np.zeros_like(curvature), where=np.abs(curvature) > 1e-12)
        refined = (peaks + np.clip(offset, -0.5, 0.5)) * self.sample_rate / c.frame_size
        return PitchFrame(center_time, refined, strength)

    def _analyze(self, frame: np.ndarray, end_time: float) -> Estimate:
        c = self.config
        center_time = end_time - c.frame_size / (2 * self.sample_rate)
        if c.background_s > 0 and self.background_power is None:
            if end_time <= c.background_s:
                magnitude = np.abs(np.fft.rfft((frame - frame.mean()) * self.window))
                self.background_frames.append(magnitude ** 2)
                return Estimate(end_time, "Background", reason="Learning background only; do not pour yet.")
            # Frames crossing the boundary never enter the noise profile.
            self.background_power = np.quantile(self.background_frames, 0.8, axis=0)
            # Avoid undersampled low bins in broadband noise without flattening
            # genuine narrow hum peaks in the learned profile.
            self.background_power = np.maximum(
                self.background_power, median_filter(self.background_power, size=5, mode="nearest")
            )
            self.background_frames.clear()
        rms = np.sqrt(np.mean((frame - frame.mean()) ** 2))
        # Keep onset and calibration selective; allow quieter audio once calibrated.
        threshold = c.activity_dbfs if self.model is None else c.tracking_dbfs
        active = 20 * np.log10(max(rms, 1e-12)) >= threshold
        peaks = self._peaks(frame, center_time)
        if self.background_power is not None:
            # Machinery cannot trigger onset merely by being loud: activity must
            # contain in-band peaks above its prior spectrum and an absolute floor.
            active = self.excess_dbfs >= c.tracking_dbfs and len(peaks.frequencies) > 0
        if self.onset is None:
            if active:
                if self.activity_start is None:
                    self.activity_start = max(c.background_s, end_time - c.frame_size / self.sample_rate)
                    self.activity_since = end_time
                confirmation_start = self.activity_since if self.background_power is not None else self.activity_start
                if end_time - confirmation_start >= c.onset_hold_s:
                    self.onset = self.activity_start
            else:
                self.activity_start = None
                self.activity_since = None
                self.history.clear()
            if self.activity_start is not None:
                self._remember(peaks)
            if self.onset is None:
                reason = "Waiting for sustained audio above the learned background." if self.background_power is not None else "Waiting for sustained audio."
                return Estimate(end_time, "Waiting", reason=reason)

        if self.model is None:
            self._remember(peaks if active else PitchFrame(center_time, np.empty(0), np.empty(0)))
            if end_time - self.onset >= c.calibration_s and end_time - self.last_fit_time >= c.fit_interval_s:
                self.last_fit_time = end_time
                self.model = fit_initial_model(list(self.history), self.onset, c)
                if self.model is not None:
                    self.calibration_time = end_time
            if self.model is None:
                return Estimate(end_time, "Calibrating", onset_s=self.onset, reason="Need a stable rising resonance.")

        model = self.model
        metadata = dict(
            rate_percent_per_s=-100 * model.slope / model.intercept,
            onset_s=self.onset,
            calibration_time_s=self.calibration_time,
            fit_r_squared=model.r_squared,
        )
        predicted_inverse = model.intercept + model.slope * (center_time - self.onset)
        if not active or not len(peaks.frequencies):
            self.pitch_history.clear()
            reason = "Insufficient signal above the learned background; prediction withheld." if self.background_power is not None else "No reliable current audio; prediction withheld."
            return Estimate(end_time, "Uncertain", **metadata, reason=reason)
        if predicted_inverse <= 0:
            return Estimate(end_time, "Uncertain", **metadata, reason="Initial model extrapolation is exhausted.")
        distance = np.abs(peaks.frequencies * predicted_inverse - 1)
        matching = np.flatnonzero(distance <= c.match_tolerance)
        if not len(matching):
            self.pitch_history.clear()
            return Estimate(end_time, "Uncertain", **metadata, reason="Current pitch disagrees with the initial model.")
        # Prefer continuity with the fixed initial model over the loudest peak.
        index = matching[np.argmin(distance[matching])]
        pitch = float(peaks.frequencies[index])
        self.pitch_history.append(1 / pitch)
        inverse = float(np.median(self.pitch_history))
        percent = -100 * model.slope * (end_time - self.onset) / model.intercept
        acoustic = 100 * (1 - inverse / model.intercept)
        if not 0 <= percent <= 100 or not -5 <= acoustic <= 105:
            return Estimate(end_time, "Uncertain", pitch_hz=pitch, **metadata, reason="Estimate is outside the physical range.")
        return Estimate(
            end_time, "Tracking", estimated_percent=float(percent),
            acoustic_percent=float(acoustic), pitch_hz=pitch, **metadata,
            reason="Approximate empty-start fill; open-end correction neglected.",
        )

    def _remember(self, peaks: PitchFrame) -> None:
        if peaks.time_s - self.last_history_time >= 0.04:
            self.history.append(peaks)
            self.last_history_time = peaks.time_s
        while self.history and peaks.time_s - self.history[0].time_s > self.config.history_s:
            self.history.popleft()


def format_estimate(result: Estimate) -> str:
    percent = "--" if result.estimated_percent is None else f"{result.estimated_percent:.1f}%"
    pitch = "--" if result.pitch_hz is None else f"{result.pitch_hz:.0f} Hz"
    rate = "--" if result.rate_percent_per_s is None else f"{result.rate_percent_per_s:.2f} pp/s"
    return f"{result.time_s:7.3f} s | {result.status:11s} | approximate fill {percent:>6s} | pitch {pitch:>8s} | rate {rate}"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audio", type=Path, help="Input WAV file, streamed in hop-sized blocks.")
    parser.add_argument("--csv", type=Path, help="Save every emitted frame to CSV.")
    parser.add_argument("--text", type=Path, help="Save the displayed timeline to a text file.")
    parser.add_argument("--interval", type=float, default=0.5, help="Timeline interval in seconds (default: 0.5).")
    parser.add_argument("--realtime", action="store_true", help="Pace input by the audio clock.")
    parser.add_argument("--tracking-dbfs", type=float, default=Config().tracking_dbfs,
                        help="Signal floor in dBFS (default: -60); applies to background-subtracted energy when enabled.")
    parser.add_argument("--background-seconds", type=float, default=Config().background_s,
                        help="Initial background-only duration (default: 1.0); use 0 to disable learning.")
    parser.add_argument("--background-margin-db", type=float, default=Config().background_margin_db,
                        help="Required spectral power margin above background (default: 6 dB).")
    args = parser.parse_args(argv)
    if not np.isfinite(args.interval) or args.interval <= 0:
        parser.error("--interval must be a finite positive number.")
    if not np.isfinite(args.tracking_dbfs) or args.tracking_dbfs > 0:
        parser.error("--tracking-dbfs must be finite and at most 0.")
    output_paths = [path.resolve() for path in (args.csv, args.text) if path is not None]
    if args.audio.resolve() in output_paths or len(output_paths) != len(set(output_paths)):
        parser.error("Input, CSV, and text paths must be different.")

    from contextlib import ExitStack

    with ExitStack() as stack:
        try:
            audio = stack.enter_context(sf.SoundFile(args.audio))
        except (OSError, sf.LibsndfileError) as error:
            parser.error(str(error))
        try:
            estimator = OnlineWaterLevelEstimator(audio.samplerate, Config(
                tracking_dbfs=args.tracking_dbfs, background_s=args.background_seconds,
                background_margin_db=args.background_margin_db,
            ))
        except ValueError as error:
            parser.error(str(error))
        text_file = None
        writer = None
        for path in (args.csv, args.text):
            if path:
                path.parent.mkdir(parents=True, exist_ok=True)
        if args.text:
            text_file = stack.enter_context(args.text.open("w", encoding="utf-8"))
        if args.csv:
            csv_file = stack.enter_context(args.csv.open("w", newline="", encoding="utf-8"))
            writer = csv.DictWriter(csv_file, fieldnames=list(Estimate.__dataclass_fields__))
            writer.writeheader()

        def emit(line: str) -> None:
            print(line, flush=True)
            if text_file:
                print(line, file=text_file, flush=True)

        emit("Assumptions: initially empty cylindrical cup, constant flow, negligible open-end correction.")
        emit("Percentages are model approximations, not ground-truth capacity measurements.")
        emit("Rows use only audio received by their timestamps; calibration does not backfill earlier rows.")
        if estimator.config.background_s > 0:
            emit(f"Background-only learning: first {estimator.config.background_s:g} s. Do not pour during this interval.")
            emit(f"Required excess: {estimator.config.background_margin_db:g} dB above background; residual signal floor {estimator.config.tracking_dbfs:g} dBFS.")
        else:
            emit(f"Activity gates: onset/calibration {estimator.config.activity_dbfs:g} dBFS; tracking {estimator.config.tracking_dbfs:g} dBFS.")
        next_report = 0.0
        clock_start = time.monotonic()
        read_samples = 0
        calibration_reported = False
        for block in audio.blocks(blocksize=estimator.config.hop_size, dtype="float64", always_2d=True):
            read_samples += len(block)
            if args.realtime:
                time.sleep(max(0, clock_start + read_samples / audio.samplerate - time.monotonic()))
            for result in estimator.process(block.mean(axis=1)):
                if writer:
                    writer.writerow(asdict(result))
                calibrated_now = result.calibration_time_s is not None and not calibration_reported
                if calibrated_now:
                    calibration_reported = True
                    emit(f"Calibration available at {result.time_s:.3f} s; inferred onset {result.onset_s:.3f} s; initial rate {result.rate_percent_per_s:.2f} pp/s; fit R^2={result.fit_r_squared:.3f}.")
                if result.time_s >= next_report or calibrated_now:
                    emit(format_estimate(result))
                    if result.time_s >= next_report:
                        next_report += args.interval


if __name__ == "__main__":
    main()
