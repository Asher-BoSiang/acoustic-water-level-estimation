"""Causal empty-start pouring estimator with competing inverse-pitch models.

Percentages neglect the open-end correction and are acoustic approximations,
not calibrated measurements of total capacity. No recording length is used.
"""
from __future__ import annotations
from collections import deque
from dataclasses import dataclass, replace
import numpy as np
from scipy.signal import find_peaks
from scipy.ndimage import median_filter
from stable_rate import StableRate
from pitch_tracking import Model, MultiTrackTracker, PitchFrame, observations, support

@dataclass(frozen=True)
class Config:
    frame_size: int = 2048
    hop_size: int = 512
    min_frequency: float = 300.0
    max_frequency: float = 8000.0
    activity_dbfs: float = -45.0
    tracking_dbfs: float = -60.0
    auto_onset: bool = False
    background_seed_s: float = 0.3
    background_s: float = 1.0
    background_margin_db: float = 3.0
    onset_hold_s: float = 0.15
    calibration_s: float = 1.5
    history_s: float = 2.5
    fit_interval_s: float = 0.25
    match_tolerance: float = 0.06
    minimum_coverage: float = 0.65
    minimum_r_squared: float = 0.65
    maximum_relative_error: float = 0.045
    maximum_rate: float = 0.6
    stable_rate: bool = True
    stable_window_s: float = 8.0
    prediction_hold_s: float = 3.0
    max_hypotheses: int = 4
    confirmation_s: float = 0.5
    association_tolerance: float = 0.1
    association_rate_tolerance: float = 0.25
    model_update_gain: float = 0.35
    switch_margin: float = 0.15
    stale_model_s: float = 0.75

@dataclass(frozen=True)
class Estimate:
    time_s: float
    status: str
    estimated_percent: float | None = None
    pitch_hz: float | None = None
    rate_percent_per_s: float | None = None
    onset_s: float | None = None
    calibration_time_s: float | None = None
    model_id: int | None = None
    model_revision: int = 0
    pool_input_rate_percent_per_s: float | None = None

class OnlineWaterLevelEstimator:
    """Consume mono PCM blocks and emit immutable estimates at frame end times."""

    def __init__(self, sample_rate: int, config: Config | None=None):
        self.config = config or Config()
        c = self.config
        if sample_rate < 8000:
            raise ValueError('Sample rate must be at least 8000 Hz.')
        if c.frame_size < 16 or not 0 < c.hop_size <= c.frame_size:
            raise ValueError('Require frame_size >= 16 and 0 < hop_size <= frame_size.')
        if not 0 < c.min_frequency < min(c.max_frequency, sample_rate / 2):
            raise ValueError('Frequency limits must overlap the available spectrum.')
        if c.calibration_s <= 0 or c.history_s < c.calibration_s:
            raise ValueError('Require history_s >= calibration_s > 0.')
        if not all((np.isfinite(level) and level <= 0 for level in (c.activity_dbfs, c.tracking_dbfs))):
            raise ValueError('Activity thresholds must be finite and at most 0 dBFS.')
        if not np.isfinite(c.background_s) or c.background_s < 0:
            raise ValueError('Background duration must be finite and nonnegative.')
        if 0 < c.background_s < (c.frame_size + 2 * c.hop_size) / sample_rate:
            raise ValueError('Background duration must cover at least three analysis frames, or be zero.')
        if not np.isfinite(c.background_margin_db) or c.background_margin_db <= 0:
            raise ValueError('Background margin must be finite and positive.')
        if not 1 <= c.max_hypotheses <= 8:
            raise ValueError('Use between one and eight hypotheses.')
        if not 0 < c.model_update_gain <= 1 or c.confirmation_s <= 0:
            raise ValueError('Require 0 < model_update_gain <= 1 and confirmation_s > 0.')
        if c.fit_interval_s <= 0 or c.stale_model_s < c.fit_interval_s:
            raise ValueError('Require stale_model_s >= fit_interval_s > 0.')
        if not np.isfinite(c.background_seed_s) or c.background_seed_s < (c.frame_size + 2 * c.hop_size) / sample_rate:
            raise ValueError('Automatic background seed must cover at least three frames.')
        self.background_end = c.background_seed_s if c.auto_onset else c.background_s
        self.onset_detected = None
        self.last_active = None
        self.pool_fit_time = -np.inf
        self.rate_filter = StableRate(c.stable_window_s, c.prediction_hold_s)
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
        self.tracker = MultiTrackTracker(c)
        self.previous_track_id = None
        self.calibration_time = None
        self.pitch_history: deque[float] = deque(maxlen=5)

    def process(self, samples: np.ndarray) -> list[Estimate]:
        """Process any block size; never pad or flush using future samples."""
        samples = np.asarray(samples, dtype=np.float64)
        if samples.ndim != 1 or not np.all(np.isfinite(samples)):
            raise ValueError('Provide finite, one-dimensional mono PCM samples.')
        self.buffer = np.concatenate((self.buffer, samples))
        estimates = []
        c = self.config
        while len(self.buffer) >= c.frame_size:
            frame = self.buffer[:c.frame_size]
            end_time = (self.processed_samples + c.frame_size) / self.sample_rate
            row = self._analyze(frame, end_time)
            candidates = []
            if self.onset is not None and self.last_fit_time > self.pool_fit_time:
                self.pool_fit_time = self.last_fit_time
                recent = [f for f in self.history if f.time_s >= end_time - 0.3]
                band = (self.frequencies >= c.min_frequency) & (self.frequencies <= c.max_frequency)
                power = np.maximum(self.spectrum[band] ** 2, 1e-24) if self.spectrum is not None else np.ones(1)
                flatness = np.exp(np.mean(np.log(power))) / np.mean(power)
                if recent and flatness < 0.6:
                    data = observations(recent, self.onset)
                    for track in self.tracker.tracks:
                        if track.validated_s < c.confirmation_s or end_time - track.last_fit > c.fit_interval_s:
                            continue
                        (scores, _, _, _) = support(track.model.intercept, track.model.slope, *data, c.match_tolerance)
                        if np.mean(scores > 0) >= 0.5:
                            quality = track.model.coverage * max(0, track.model.r_squared) * min(1, float(scores.mean()))
                            candidates.append((100 * track.model.rate, quality, track.identifier))
            result = self.rate_filter.process(row, candidates) if c.stable_rate else row
            if candidates:
                ordered = sorted(candidates, key=lambda candidate: candidate[0])
                weights = np.cumsum([candidate[1] for candidate in ordered])
                middle = np.searchsorted(weights, weights[-1] / 2)
                result = replace(result, pool_input_rate_percent_per_s=ordered[middle][0])
            estimates.append(result)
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
            excess = np.where(above_background, excess, 0)
            band_power = 2 * np.sum(excess[band]) / (c.frame_size * np.sum(self.window ** 2))
            self.excess_dbfs = 10 * np.log10(max(band_power, 1e-24))
            db = 10 * np.log10(np.maximum(excess, 1e-24))
        (peaks, properties) = find_peaks(db, prominence=4.0)
        floor = np.median(db[band])
        keep = band[peaks] & above_background[peaks] & (db[peaks] >= floor + 8) & (db[peaks] >= db[band].max() - 25)
        peaks = peaks[keep]
        prominence = properties['prominences'][keep]
        if not len(peaks):
            return PitchFrame(center_time, np.empty(0), np.empty(0))
        strength = 10 ** ((db[peaks] - db[band].max()) / 40) * np.minimum(prominence / 12, 1)
        order = np.argsort(strength)[-8:][::-1]
        (peaks, strength) = (peaks[order], strength[order])
        (left, middle, right) = (raw_db[peaks - 1], raw_db[peaks], raw_db[peaks + 1])
        curvature = left - 2 * middle + right
        offset = np.divide(0.5 * (left - right), curvature, out=np.zeros_like(curvature), where=np.abs(curvature) > 1e-12)
        refined = (peaks + np.clip(offset, -0.5, 0.5)) * self.sample_rate / c.frame_size
        return PitchFrame(center_time, refined, strength)

    def _analyze(self, frame: np.ndarray, end_time: float) -> Estimate:
        c = self.config
        center_time = end_time - c.frame_size / (2 * self.sample_rate)
        if self.background_end > 0 and self.background_power is None:
            if end_time <= self.background_end:
                magnitude = np.abs(np.fft.rfft((frame - frame.mean()) * self.window))
                self.background_frames.append(magnitude ** 2)
                return Estimate(end_time, 'Background')
            self.background_power = np.quantile(self.background_frames, 0.8, axis=0)
            self.background_power = np.maximum(self.background_power, median_filter(self.background_power, size=5, mode='nearest'))
            self.background_frames.clear()
        rms = np.sqrt(np.mean((frame - frame.mean()) ** 2))
        threshold = c.activity_dbfs if self.model is None else c.tracking_dbfs
        active = 20 * np.log10(max(rms, 1e-12)) >= threshold
        peaks = self._peaks(frame, center_time)
        if self.background_power is not None:
            active = self.excess_dbfs >= c.tracking_dbfs and len(peaks.frequencies) > 0
        if c.auto_onset and self.model is None:
            if active:
                self.last_active = end_time
            if self.onset is not None and self.last_active is not None and (end_time - self.last_active > 0.6):
                self.onset = self.onset_detected = None
                self.activity_start = self.activity_since = None
                self.history.clear()
                self.last_history_time = self.last_fit_time = -np.inf
                self.tracker = MultiTrackTracker(c)
            if self.onset is None and (not active) and (self.activity_start is None):
                gain = 1 - np.exp(-c.hop_size / self.sample_rate / 2.0)
                self.background_power = (1 - gain) * self.background_power + gain * self.spectrum ** 2
        if self.onset is None:
            if active:
                if self.activity_start is None:
                    self.activity_start = max(self.background_end, end_time - c.frame_size / self.sample_rate)
                    self.activity_since = end_time
                confirmation_start = self.activity_since if self.background_power is not None else self.activity_start
                if end_time - confirmation_start >= c.onset_hold_s:
                    self.onset = self.activity_start
                    self.onset_detected = end_time
            else:
                self.activity_start = None
                self.activity_since = None
                self.history.clear()
            if self.activity_start is not None:
                self._remember(peaks)
            if self.onset is None:
                return Estimate(end_time, 'Waiting')
        self._remember(peaks if active else PitchFrame(center_time, np.empty(0), np.empty(0)))
        if end_time - self.onset >= c.calibration_s and end_time - self.last_fit_time >= c.fit_interval_s:
            self.last_fit_time = end_time
            self.tracker.update(list(self.history), self.onset, end_time)
        track = self.tracker.active
        if self.tracker.ready and track is not None:
            self.model = track.model
            if self.previous_track_id != track.identifier:
                self.pitch_history.clear()
                self.previous_track_id = track.identifier
            if self.calibration_time is None:
                self.calibration_time = end_time
        if self.model is None:
            return Estimate(end_time, 'Calibrating', onset_s=self.onset)
        model = self.model
        metadata = dict(rate_percent_per_s=100 * model.rate, onset_s=self.onset, calibration_time_s=self.calibration_time, model_id=self.previous_track_id, model_revision=self.tracker.revision)
        if not active or not len(peaks.frequencies):
            self.pitch_history.clear()
            return Estimate(end_time, 'Uncertain', **metadata)
        if not self.tracker.ready:
            self.pitch_history.clear()
            return Estimate(end_time, 'Recalibrating', **metadata)
        observation = self.tracker.observe(peaks, self.onset)
        if observation is None:
            self.pitch_history.clear()
            return Estimate(end_time, 'Uncertain', **metadata)
        pitch = observation[0]
        self.pitch_history.append(1 / pitch)
        inverse = float(np.median(self.pitch_history))
        percent = 100 * model.rate * (end_time - self.onset)
        acoustic = 100 * (1 - inverse / model.intercept)
        if not 0 <= percent <= 100 or not -5 <= acoustic <= 105:
            return Estimate(end_time, 'Uncertain', pitch_hz=pitch, **metadata)
        return Estimate(end_time, 'Tracking', estimated_percent=float(percent), pitch_hz=pitch, **metadata)

    def _remember(self, peaks: PitchFrame) -> None:
        if peaks.time_s - self.last_history_time >= 0.04:
            self.history.append(peaks)
            self.last_history_time = peaks.time_s
        while self.history and peaks.time_s - self.history[0].time_s > self.config.history_s:
            self.history.popleft()
