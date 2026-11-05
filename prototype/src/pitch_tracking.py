"""Causal multi-hypothesis tracking of linear inverse-frequency trajectories."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from water_level import Config


HARMONICS = np.array([1.0, 3.0, 5.0])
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
        return -self.slope / self.intercept

    def frequency(self, elapsed: float) -> float:
        inverse = self.intercept + self.slope * elapsed
        return 1 / inverse if inverse > 0 else float("nan")


def observations(frames: list[PitchFrame], onset: float):
    times = np.array([frame.time_s - onset for frame in frames])
    frequencies = np.full((len(frames), 8), np.nan)
    strengths = np.zeros_like(frequencies)
    for i, frame in enumerate(frames):
        n = len(frame.frequencies)
        frequencies[i, :n] = frame.frequencies
        strengths[i, :n] = frame.strengths
    return times, frequencies, strengths


def support(intercept, slope, times, frequencies, strengths, tolerance):
    """Score observed peaks and their odd-harmonic interpretations per frame."""
    inverse = intercept + slope * times
    error = np.abs(frequencies[:, :, None] * inverse[:, None, None] / HARMONICS - 1)
    weights = strengths[:, :, None] * HARMONIC_WEIGHTS
    values = np.where((error <= tolerance) & (inverse[:, None, None] > 0),
                      weights * (1 - (error / tolerance) ** 2), 0)
    # Extra harmonic evidence contributes, but a strong isolated peak can still
    # seed a candidate. Such a candidate must pass later prospective validation.
    per_harmonic = values.max(axis=1)
    scores = per_harmonic.max(axis=1) + 0.15 * (per_harmonic.sum(axis=1) - per_harmonic.max(axis=1))
    flat_index = values.reshape(len(times), -1).argmax(axis=1)
    peak_index, harmonic_index = np.divmod(flat_index, len(HARMONICS))
    chosen = frequencies[np.arange(len(times)), peak_index] / HARMONICS[harmonic_index]
    return scores, chosen, peak_index, harmonic_index


def align_model(candidate: Model, reference: Model, elapsed: float, config: Config) -> Model | None:
    """Align constant harmonic multiples; never treat a rate change as a harmonic."""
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
    """Search all recent candidates independently of the currently active model."""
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
    # A bounded batch avoids large temporary arrays with many harmonic candidates.
    for start in range(0, len(seeds), 64):
        lines = np.asarray(seeds[start:start + 64])
        inverse = lines[:, 0, None] + lines[:, 1, None] * times
        error = np.abs(expanded[None, :, :] * inverse[:, :, None] - 1)
        weights = (strengths[:, :, None] * HARMONIC_WEIGHTS).reshape(len(times), -1)
        values = np.where((error <= config.match_tolerance) & (inverse[:, :, None] > 0),
                          weights[None, :, :] * (1 - (error / config.match_tolerance) ** 2), 0)
        harmonic_support = values.reshape(len(lines), len(times), 8, 3).max(axis=2)
        scores = (harmonic_support.max(axis=2) + 0.15 * (
            harmonic_support.sum(axis=2) - harmonic_support.max(axis=2))).mean(axis=1)
        ranked.extend((float(score), float(a), float(b)) for score, (a, b) in zip(scores, lines))

    # Refine diverse seeds, so many near-identical seeds cannot crowd out another
    # resonance. This does not use the active model as a candidate gate.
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
            scores, chosen, _, _ = support(a, b, times, frequencies, strengths, config.match_tolerance)
            valid = (scores > 0) & np.isfinite(chosen)
            if np.count_nonzero(valid) < 15:
                break
            b, a = np.polyfit(times[valid], 1 / chosen[valid], 1, w=np.sqrt(scores[valid]))
        else:
            scores, chosen, _, _ = support(a, b, times, frequencies, strengths, config.match_tolerance)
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


@dataclass(frozen=True)
class HarmonicEvidence:
    harmonic: int
    status: str
    count: int
    span_s: float
    rate: float | None = None
    relative_error: float | None = None


def check_harmonic_tracks(model: Model, frames: list[PitchFrame], onset: float,
                          config: Config) -> tuple[HarmonicEvidence, ...]:
    """Fit each harmonic separately; never splice different orders into one fit.

    Associations are conditional on a candidate resonance, not independent proof
    of a fundamental. Missing or short branches are unknown, not contradictions.
    """
    if not frames:
        return ()
    times, frequencies, strengths = observations(frames, onset)
    inverse = model.intercept + model.slope * times
    evidence = []
    for harmonic in (1, 3, 5):
        error = np.abs(frequencies * inverse[:, None] / harmonic - 1)
        # A wider diagnostic gate exposes disagreement hidden by the emission gate.
        weights = np.where((error <= config.association_tolerance) & (inverse[:, None] > 0),
                           strengths * (1 - (error / config.association_tolerance) ** 2), 0)
        indices = weights.argmax(axis=1)
        selected_weights = weights[np.arange(len(times)), indices]
        valid = selected_weights > 0
        x = times[valid]
        span = float(x[-1] - x[0]) if len(x) else 0.0
        if len(x) < 12 or span < 0.6:
            evidence.append(HarmonicEvidence(harmonic, "insufficient", len(x), span))
            continue
        y = harmonic / frequencies[np.arange(len(times)), indices][valid]
        b, a = np.polyfit(x, y, 1, w=np.sqrt(selected_weights[valid]))
        predicted = a + b * x
        residual = float(np.sqrt(np.mean(((y - predicted) / y) ** 2)))
        rate = float(-b / a) if a > 0 else None
        # A branch must show enough predicted change to distinguish slopes.
        # This threshold is relative pitch change, not a target pouring rate.
        change = abs(model.slope) * span / float(np.median(y))
        if change < 0.03:
            status = "insufficient"
        elif residual > config.maximum_relative_error:
            status = "incoherent"
        elif rate is None or rate <= 0 or abs(rate / model.rate - 1) > 0.30:
            status = "conflict"
        else:
            status = "consistent"
        evidence.append(HarmonicEvidence(harmonic, status, len(x), span, rate, residual))
    # Compare independently fitted normalized rates as well as each to the model.
    reliable = [e for e in evidence if e.status == "consistent"]
    if len(reliable) > 1 and max(e.rate for e in reliable) / min(e.rate for e in reliable) > 1.30:
        evidence = [replace(e, status="conflict") if e in reliable else e for e in evidence]
    return tuple(evidence)


@dataclass
class Hypothesis:
    identifier: int
    model: Model
    last_fit: float
    validated_s: float = 0.0
    evidence: float = 0.0
    harmonics: tuple[HarmonicEvidence, ...] = ()


class MultiTrackTracker:
    """Maintain competing models, validate on new audio, and switch with hysteresis."""

    def __init__(self, config: Config):
        self.config = config
        self.tracks: list[Hypothesis] = []
        self.active_id: int | None = None
        self.ready = False
        self.revision = 0
        self.updated_s: float | None = None
        self.last_update = -np.inf
        self.next_identifier = 1
        self.pending_id: int | None = None
        self.pending_since: float | None = None

    @property
    def active(self) -> Hypothesis | None:
        return next((track for track in self.tracks if track.identifier == self.active_id), None)

    def update(self, frames: list[PitchFrame], onset: float, now: float) -> None:
        c = self.config
        # Validate each *previous* model on only frames that arrived since its
        # last fit. An excellent fit to old observations alone is not confirmation.
        new_frames = [frame for frame in frames if frame.time_s > self.last_update]
        if self.tracks and new_frames:
            data = observations(new_frames, onset)
            elapsed = min(now - self.last_update, c.fit_interval_s * 2)
            for track in self.tracks:
                scores, _, _, _ = support(track.model.intercept, track.model.slope, *data, c.match_tolerance)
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
        for track in self.tracks:
            track.harmonics = check_harmonic_tracks(track.model, frames, onset, c)
        confirmed = [track for track in self.tracks if track.validated_s >= c.confirmation_s
                     and not (c.harmonic_consistency and any(
                         e.status in {"conflict", "incoherent"} for e in track.harmonics))]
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
        self.updated_s = now
        self.revision += 1
        # A switch is exposed as a recalibration interval instead of emitting an
        # unexplained jump in the same row. Previously emitted rows are immutable.
        if old_id is not None and old_id != self.active_id:
            self.ready = False

    def observe(self, frame: PitchFrame, onset: float):
        """Return inferred resonance, raw peak, and harmonic number for current audio."""
        active = self.active
        if not self.ready or active is None or not len(frame.frequencies):
            return None
        data = observations([frame], onset)
        scores, chosen, peaks, harmonics = support(
            active.model.intercept, active.model.slope, *data, self.config.match_tolerance)
        if scores[0] <= 0:
            return None
        return float(chosen[0]), float(frame.frequencies[peaks[0]]), int(HARMONICS[harmonics[0]])
