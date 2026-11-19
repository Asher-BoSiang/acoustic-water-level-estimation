
#linear regression to find a,b, calculate -b/a-> get percentage-> stable_rate.py smooth
"""Track several possible pitch lines."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from water_level import Config


HARMONICS = np.array([1.0, 3.0, 5.0]) #f0,3f0,5f0
HARMONIC_WEIGHTS = np.array([1.0, 0.8, 0.65])
EQUIVALENT_SCALES = np.array([1 / 5, 1 / 3, 3 / 5, 1, 5 / 3, 3, 5])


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
    score: float = 0.0

    @property
    def rate(self) -> float:
        #k=b/a to calculate rate of change of frequency
        return -self.slope / self.intercept

    def frequency(self, elapsed: float) -> float:
        inverse = self.intercept + self.slope * elapsed
        return 1 / inverse if inverse > 0 else float("nan")


def observations(frames: Collection[PitchFrame], onset: float):
    times = np.array([frame.time_s - onset for frame in frames])
    frequencies = np.full((len(frames), 8), np.nan)
    strengths = np.zeros_like(frequencies)
    for i, frame in enumerate(frames):
        n = len(frame.frequencies)
        frequencies[i, :n] = frame.frequencies
        strengths[i, :n] = frame.strengths
    return times, frequencies, strengths


def fundamental_model(model: Model, times, frequencies, tolerance: float) -> Model:
    """Resolve the fundamental before using an absolute frequency."""
    inverse = model.intercept + model.slope * times
    peaks = frequencies[:, :, None] * inverse[:, None, None] / HARMONICS
    best = (0, 0)
    best_scale = 1
    for scale in (1, 3 / 5, 5 / 3, 1 / 3, 3, 1 / 5, 5):
        seen = (np.abs(peaks * scale - 1) <= tolerance).any(axis=1)
        pairs = np.count_nonzero(seen.sum(axis=1) >= 2)
        direct = np.count_nonzero(seen[:, 0])
        # A harmonic pair can be visible for only part of the pour.
        if pairs < 4 or 4 * pairs < len(times):
            pairs = 0
        if 2 * direct < len(times):
            direct = 0
        if (pairs, direct) > best:
            best = (pairs, direct)
            best_scale = scale
    return replace(model, intercept=model.intercept * best_scale, slope=model.slope * best_scale)


def support(intercept, slope, times, frequencies, strengths, tolerance):
    """Score peaks near each pitch line."""
    inverse = intercept + slope * times
    error = np.abs(frequencies[:, :, None] * inverse[:, None, None] / HARMONICS - 1)
    weights = strengths[:, :, None] * HARMONIC_WEIGHTS
    values = np.where((error <= tolerance) & (inverse[:, None, None] > 0),
                      weights * (1 - (error / tolerance) ** 2), 0)
    # Use the weaker peaks too.
    per_harmonic = values.max(axis=1)
    scores = per_harmonic.max(axis=1) + 0.15 * (per_harmonic.sum(axis=1) - per_harmonic.max(axis=1))
    flat_index = values.reshape(len(times), -1).argmax(axis=1)
    peak_index, harmonic_index = np.divmod(flat_index, len(HARMONICS))
    chosen = frequencies[np.arange(len(times)), peak_index] / HARMONICS[harmonic_index]
    return scores, chosen


def align_model(candidate: Model, reference: Model, elapsed: float, config: Config) -> Model | None:
    """Match pitch lines at different multiples."""
    ratio = candidate.frequency(elapsed) / reference.frequency(elapsed)
    if not np.isfinite(ratio) or ratio <= 0:
        return None
    scale = EQUIVALENT_SCALES[np.argmin(np.abs(np.log(ratio / EQUIVALENT_SCALES)))]
    if abs(ratio / scale - 1) > config.association_tolerance:
        return None
    if abs(candidate.rate / reference.rate - 1) > config.association_rate_tolerance:
        return None
    return replace(candidate, intercept=candidate.intercept * scale, slope=candidate.slope * scale)


def fit_candidate_models(frames: list[PitchFrame], onset: float, config: Config,
                         previous: tuple[Model, ...] = ()) -> list[Model]:
    """Find new lines from recent peaks."""
    if len(frames) < 20:
        return []
    times, frequencies, strengths = observations(frames, onset)
    span = times[-1] - times[0]
    if span < config.calibration_s * 0.8:
        return []
    expanded = (frequencies[:, :, None] / HARMONICS).reshape(len(times), -1)
    expanded[(expanded < config.min_frequency) | (expanded > config.max_frequency)] = np.nan
    early = np.flatnonzero(times <= times[0] + 0.25 * span)
    late = np.flatnonzero(times >= times[-1] - 0.25 * span)
    early = early[np.linspace(0, len(early) - 1, min(3, len(early))).astype(int)]
    late = late[np.linspace(0, len(late) - 1, min(3, len(late))).astype(int)]
    seeds = [(m.intercept, m.slope) for m in previous]
    for i in early:
        for j in late:
            first = expanded[i, np.isfinite(expanded[i])]
            last = expanded[j, np.isfinite(expanded[j])]
            slopes = (1 / last[None, :] - 1 / first[:, None]) / (times[j] - times[i])
            intercepts = 1 / first[:, None] - slopes * times[i]
            rates = -slopes / np.maximum(intercepts, 1e-24)
            keep = (intercepts > 0) & (rates > 0.005) & (rates < config.maximum_rate)
            seeds.extend(zip(intercepts[keep], slopes[keep]))
    if not seeds:
        return []

    ranked = []
    weights = (strengths[:, :, None] * HARMONIC_WEIGHTS).reshape(len(times), -1)
    # Check 64 lines at a time.
    for start in range(0, len(seeds), 64):
        lines = np.asarray(seeds[start:start + 64])
        inverse = lines[:, 0, None] + lines[:, 1, None] * times
        error = np.abs(expanded[None, :, :] * inverse[:, :, None] - 1)
        values = np.where((error <= config.match_tolerance) & (inverse[:, :, None] > 0),
                          weights[None, :, :] * (1 - (error / config.match_tolerance) ** 2), 0)
        harmonic_support = values.reshape(len(lines), len(times), 8, 3).max(axis=2)
        scores = (harmonic_support.max(axis=2) + 0.15 * (
            harmonic_support.sum(axis=2) - harmonic_support.max(axis=2))).mean(axis=1)
        ranked.extend((float(score), float(a), float(b)) for score, (a, b) in zip(scores, lines))

    # Keep different lines to compare.
    diverse = []
    for score, a, b in sorted(ranked, reverse=True):
        model = Model(a, b, 0, 0, score)
        if any(abs(model.frequency(times[-1]) / m.frequency(times[-1]) - 1) < 0.025
               and abs(model.rate / m.rate - 1) < 0.08 for m in diverse):
            continue
        diverse.append(model)
        if len(diverse) >= 36:
            break

    fitted_models = []
    for seed in diverse:
        a, b = seed.intercept, seed.slope
        for _ in range(3):
            scores, chosen = support(a, b, times, frequencies, strengths, config.match_tolerance)
            valid = (scores > 0) & np.isfinite(chosen)
            if np.count_nonzero(valid) < 15:
                break

        # linear regression on the inverse frequencies,to find a,b
            b, a = np.polyfit(times[valid], 1 / chosen[valid], 1, w=np.sqrt(scores[valid]))
        else:
            scores, chosen = support(a, b, times, frequencies, strengths, config.match_tolerance)
            valid = (scores > 0) & np.isfinite(chosen)
            if np.count_nonzero(valid) < 15:
                continue
            x, y = times[valid], 1 / chosen[valid]
            predicted = a + b * x
            variance = np.sum((y - y.mean()) ** 2)
            r_squared = 1 - np.sum((y - predicted) ** 2) / max(variance, 1e-24)
            relative_error = np.sqrt(np.mean(((y - predicted) / y) ** 2))
            coverage = float(valid.mean())
            recent = times >= times[-1] - 0.5
            jump_error = np.abs(np.diff(np.log(y)) - np.diff(np.log(np.maximum(predicted, 1e-24))))
            continuity = float(np.mean(jump_error <= config.match_tolerance))
            if not (
                a > 0 and 0.005 < -b / a < config.maximum_rate
                and np.all(predicted > 0)
                and -b * (x[-1] - x[0]) / a >= 0.05
                and x[-1] - x[0] >= config.calibration_s * 0.8
                and coverage >= config.minimum_coverage
                and valid[recent].mean() >= 0.5
                and continuity >= 0.8
                and r_squared >= config.minimum_r_squared
                and relative_error <= config.maximum_relative_error
            ):
                continue
            score = float(scores.mean() * np.sqrt(coverage) * (0.5 + 0.5 * r_squared) * continuity)
            fitted_models.append(Model(float(a), float(b), float(r_squared), coverage, score))

    selected = []
    for model in sorted(fitted_models, key=lambda m: m.score, reverse=True):
        if any(abs(model.rate / other.rate - 1) < 0.06
               and align_model(model, other, times[-1], config) is not None for other in selected):
            continue
        selected.append(model)
        if len(selected) == config.max_hypotheses:
            break
    return selected


@dataclass
class Hypothesis:
    identifier: int
    model: Model
    last_fit: float
    validated_s: float = 0.0
    evidence: float = 0.0


class MultiTrackTracker:
    """Check pitch lines with new audio before switching."""

    def __init__(self, config: Config):
        self.config = config
        self.tracks: list[Hypothesis] = []
        self.active_id: int | None = None
        self.ready = False
        self.last_update = -np.inf
        self.next_identifier = 1
        self.pending_id: int | None = None
        self.pending_since: float | None = None

    @property
    def active(self) -> Hypothesis | None:
        return next((track for track in self.tracks if track.identifier == self.active_id), None)

    def update(self, frames: list[PitchFrame], onset: float, now: float) -> None:
        c = self.config
        # Test old lines with new audio first.
        new_frames = [frame for frame in frames if frame.time_s > self.last_update]
        if self.tracks and new_frames:
            data = observations(new_frames, onset)
            elapsed = min(now - self.last_update, c.fit_interval_s * 2)
            for track in self.tracks:
                scores, _ = support(track.model.intercept, track.model.slope, *data, c.match_tolerance)
                supported = np.mean(scores > 0) >= 0.5
                track.validated_s = track.validated_s + elapsed if supported else 0.0
                track.evidence = 0.6 * track.evidence + 0.4 * float(scores.mean())
        self.last_update = now

        candidates = fit_candidate_models(frames, onset, c, tuple(t.model for t in self.tracks))
        used = set()
        for candidate in candidates:
            matches = []
            for track in self.tracks:
                if track.identifier in used:
                    continue
                aligned = align_model(candidate, track.model, now - onset, c)
                if aligned is not None:
                    distance = abs(aligned.rate / track.model.rate - 1)
                    matches.append((distance, track.identifier, track, aligned))
            if matches:
                _, _, track, aligned = min(matches, key=lambda item: (item[0], item[1]))
                gain = c.model_update_gain
                track.model = replace(aligned,
                    intercept=(1 - gain) * track.model.intercept + gain * aligned.intercept,
                    slope=(1 - gain) * track.model.slope + gain * aligned.slope)
                track.last_fit = now
            else:
                track = Hypothesis(self.next_identifier, candidate, now)
                self.next_identifier += 1
                self.tracks.append(track)
            used.add(track.identifier)
        self.tracks = [track for track in self.tracks if now - track.last_fit <= c.stale_model_s]
        self.tracks.sort(key=lambda track: track.model.score + track.evidence, reverse=True)
        self.tracks = self.tracks[:c.max_hypotheses]
        confirmed = [track for track in self.tracks if track.validated_s >= c.confirmation_s]
        old_id = self.active_id
        active = self.active
        if not confirmed:
            self.ready = False
            self.pending_id = None
            return
        best = max(confirmed, key=lambda track: track.model.score + track.evidence)
        if active not in confirmed:
            self.active_id = best.identifier
            self.pending_id = None
        elif best.identifier != active.identifier:
            advantage = best.model.score + best.evidence > (active.model.score + active.evidence) * (1 + c.switch_margin)
            if advantage:
                if self.pending_id != best.identifier:
                    self.pending_id, self.pending_since = best.identifier, now
                elif now - self.pending_since >= c.confirmation_s:
                    self.active_id = best.identifier
                    self.pending_id = None
            else:
                self.pending_id = None
        else:
            self.pending_id = None
        self.ready = True
        # Wait briefly after switching lines.
        if old_id is not None and old_id != self.active_id:
            self.ready = False

    def observe(self, frame: PitchFrame, onset: float, model: Model | None = None):
        """Return the pitch if it matches."""
        active = self.active
        if not self.ready or active is None or not len(frame.frequencies):
            return None
        model = model or active.model
        data = observations([frame], onset)
        scores, chosen = support(
            model.intercept, model.slope, *data, self.config.match_tolerance)
        if scores[0] <= 0:
            return None
        return float(chosen[0])
