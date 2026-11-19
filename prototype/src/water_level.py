"""Estimate water level from pouring sounds."""
from __future__ import annotations
from collections import deque
from dataclasses import dataclass, replace
import numpy as np
from scipy.signal import find_peaks
from scipy.ndimage import median_filter
from stable_rate import StableRate
from pitch_tracking import Model, MultiTrackTracker, PitchFrame, fundamental_model, observations, support

SOUND_SPEED = 343.0
END_CORRECTION_FACTOR = 0.62

@dataclass(frozen=True)
class Config:
    frame_size: int = 2048
    hop_size: int = 512 #sample size of the blocks
    min_frequency: float = 300.0
    max_frequency: float = 8000.0
    activity_dbfs: float = -45.0 # threshold for detecting activity
    tracking_dbfs: float = -60.0 # threshold for tracking pitch
    auto_onset: bool = False #  auto detect the onset of the pouring sound
    background_seed_s: float = 0.3 # duration of the initial background segment
    background_s: float = 1.0 # duration of the background segment
    background_margin_db: float = 3.0 #origin-background> 3db : active
    onset_hold_s: float = 0.15 # duration to background noise before onset is confirmed
    calibration_s: float = 1.5 # after this start to estimate the model
    history_s: float = 2.5 # duration of the history buffer
    fit_interval_s: float = 0.25 # interval for fitting the model
    match_tolerance: float = 0.06 #error <6% means match 
    minimum_coverage: float = 0.65# >65% of history are support current model 
    minimum_r_squared: float = 0.65 # >65% of variance is explained by the model
    maximum_relative_error: float = 0.045 # maximum relative error allowed
    maximum_rate: float = 0.6 # maximum rate for water level estimation
    stable_rate: bool = True # whether to use a stable rate estimation
    stable_window_s: float = 8.0 # duration of the stable rate window
    prediction_hold_s: float = 3.0 # duration to hold the prediction after the last observation
    max_hypotheses: int = 4 # maximum number of hypotheses to track
    confirmation_s: float = 0.5 # duration to confirm a hypothesis
    association_tolerance: float = 0.1 # tolerance for associating pitches
    association_rate_tolerance: float = 0.25 # tolerance for associating rates
    model_update_gain: float = 0.35 # gain for updating the model with new observations
    switch_margin: float = 0.15 # margin for switching between hypotheses
    stale_model_s: float = 0.75 # duration after which a model is considered stale if not updated
    opening_radius_m: float = 0.05

@dataclass(frozen=True)
class Estimate:
    time_s: float
    status: str
    estimated_percent: float | None = None
    pitch_hz: float | None = None
    rate_percent_per_s: float | None = None
    onset_s: float | None = None
    calibration_time_s: float | None = None
    pool_input_rate_percent_per_s: float | None = None

class OnlineWaterLevelEstimator:
    """Read mono audio and estimate the water level."""

    def __init__(self, sample_rate: int, config: Config | None=None):
        self.config = config or Config()
        c = self.config
        self.end_correction_inverse = 4 * END_CORRECTION_FACTOR * c.opening_radius_m / SOUND_SPEED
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
        """Use only the audio received so far."""
        samples = np.asarray(samples, dtype=np.float64)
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
                power = np.maximum(self.spectrum[band] ** 2, 1e-24)
                flatness = np.exp(np.mean(np.log(power))) / np.mean(power)
                if recent and flatness < 0.6:
                    data = observations(recent, self.onset)
                    history_times, history_peaks, _ = observations(self.history, self.onset)
                    for track in self.tracker.tracks:
                        if track.validated_s < c.confirmation_s or end_time - track.last_fit > c.fit_interval_s:
                            continue
                        scores, _ = support(track.model.intercept, track.model.slope, *data, c.match_tolerance)
                        if np.mean(scores > 0) >= 0.5:
                            model = fundamental_model(track.model, history_times, history_peaks, c.match_tolerance)
                            rate = self._fill_rate(model)
                            if rate is None or rate * (end_time - self.onset) > 100:
                                continue
                            quality = track.model.coverage * max(0, track.model.r_squared) * min(1, float(scores.mean()))
                            candidates.append((rate, quality))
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
        #fft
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
        peaks = self._peaks(frame, center_time)
        if self.background_power is not None:
            active = self.excess_dbfs >= c.tracking_dbfs and len(peaks.frequencies) > 0
        else:
            rms = np.sqrt(np.mean((frame - frame.mean()) ** 2))
            threshold = c.activity_dbfs if self.model is None else c.tracking_dbfs
            active = 20 * np.log10(max(rms, 1e-12)) >= threshold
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
        fitted = end_time - self.onset >= c.calibration_s and end_time - self.last_fit_time >= c.fit_interval_s
        if fitted:
            self.last_fit_time = end_time
            self.tracker.update(list(self.history), self.onset, end_time)
        track = self.tracker.active
        if fitted and self.tracker.ready and track is not None:
            times, frequencies, _ = observations(self.history, self.onset)
            model = fundamental_model(track.model, times, frequencies, c.match_tolerance)
            if (self.model is None or self.previous_track_id != track.identifier or
                    abs(model.intercept / self.model.intercept - 1) > 0.25):
                self.pitch_history.clear()
            self.model = model
            self.previous_track_id = track.identifier
            if self.calibration_time is None:
                self.calibration_time = end_time
        if self.model is None:
            return Estimate(end_time, 'Calibrating', onset_s=self.onset)
        model = self.model
        rate = self._fill_rate(model)
        metadata = dict(rate_percent_per_s=rate, onset_s=self.onset, calibration_time_s=self.calibration_time)
        if not active or not len(peaks.frequencies):
            self.pitch_history.clear()
            return Estimate(end_time, 'Uncertain', **metadata)
        if not self.tracker.ready:
            self.pitch_history.clear()
            return Estimate(end_time, 'Recalibrating', **metadata)
        pitch = self.tracker.observe(peaks, self.onset, model)
        if pitch is None:
            self.pitch_history.clear()
            return Estimate(end_time, 'Uncertain', **metadata)
        self.pitch_history.append(1 / pitch)
        if rate is None:
            return Estimate(end_time, 'Uncertain', pitch_hz=pitch, **metadata)
        inverse = float(np.median(self.pitch_history))
        percent = rate * (end_time - self.onset)
        acoustic = 100 * (model.intercept - inverse) / (model.intercept - self.end_correction_inverse)
        if not 0 <= percent <= 100 or not -5 <= acoustic <= 105:
            return Estimate(end_time, 'Uncertain', pitch_hz=pitch, **metadata)
        return Estimate(end_time, 'Tracking', estimated_percent=float(percent), pitch_hz=pitch, **metadata)

    def _fill_rate(self, model: Model) -> float | None:
        # Subtract the open-end length from the empty air column.
        empty_air = model.intercept - self.end_correction_inverse
        return float(-100 * model.slope / empty_air) if empty_air > 0 else None

    def _remember(self, peaks: PitchFrame) -> None:
        if peaks.time_s - self.last_history_time >= 0.04:
            self.history.append(peaks)
            self.last_history_time = peaks.time_s
        while self.history and peaks.time_s - self.history[0].time_s > self.config.history_s:
            self.history.popleft()
