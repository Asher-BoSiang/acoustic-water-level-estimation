"""Exercise competing physical trajectories without recording-specific labels."""

import numpy as np
import pytest

from pitch_tracking import Model, MultiTrackTracker, PitchFrame, fit_candidate_models, fundamental_model, observations
from water_level import Config


def frame(t, rates=(0.1,), bases=(700,), harmonics=(1,)):
    frequencies = [base / (1 - rate * t) * harmonic
                   for rate, base, harmonic in zip(rates, bases, harmonics)]
    return PitchFrame(float(t), np.array(frequencies), np.ones(len(frequencies)))


def replay(make_frame, duration=6):
    tracker = MultiTrackTracker(Config(background_s=0))
    history, accepted, states = [], [], []
    for step in range(1, round(duration / 0.05) + 1):
        now = step * 0.05
        history.append(make_frame(now))
        history = [f for f in history if now - f.time_s <= 2.5]
        if step % 5 == 0 and now >= 1.5:
            tracker.update(history, 0, now)
            states.append((now, tracker.ready))
            assert len(tracker.tracks) <= tracker.config.max_hypotheses
            if tracker.ready:
                accepted.append((now, tracker.active.identifier, tracker.active.model))
    return tracker, accepted, states


def test_competing_rates_are_retained():
    frames = [frame(t, (0.05, 0.1), (1100, 700), (1, 1))
              for t in np.arange(0.05, 2.51, 0.05)]
    models = fit_candidate_models(frames, 0, Config())
    assert any(m.rate == pytest.approx(0.05, abs=0.002) for m in models)
    assert any(m.rate == pytest.approx(0.1, abs=0.002) for m in models)


def test_intermittent_odd_harmonics_resolve_fundamental():
    frames = [frame(1, (0, 0), (600, 600), (3, 5))] * 4 + [frame(1, (0,), (600,), (3,))] * 8
    times, frequencies, _ = observations(frames, 1)
    model = fundamental_model(Model(1 / 1800, -0.00001, 1, 1), times, frequencies, 0.06)
    assert model.frequency(0) == pytest.approx(600)


def test_old_observations_cannot_confirm_a_model():
    tracker = MultiTrackTracker(Config())
    frames = [frame(t) for t in np.arange(0.05, 1.51, 0.05)]
    for now in (1.5, 1.75, 2, 2.25):
        tracker.update(frames, 0, now)
        assert not tracker.ready
        assert all(t.validated_s == 0 for t in tracker.tracks)


def test_harmonic_changes_preserve_the_fill_rate():
    def signal(t):
        return frame(t, harmonics=(1 if t < 3 else 3 if t < 4.5 else 5,))
    tracker, accepted, _ = replay(signal)
    assert accepted[0][0] >= 2
    assert accepted[-1][0] == 6
    assert all(model.rate == pytest.approx(0.1, abs=0.002) for _, _, model in accepted)
    observation = tracker.observe(signal(6), 0)
    assert observation is not None
    assert observation == pytest.approx(700 / (1 - 0.1 * 6))


def test_wrong_early_trajectory_can_be_replaced_without_rewriting_history():
    def signal(t):
        return frame(t, rates=(0.04,), bases=(1100,)) if t < 2.8 else frame(t)
    _, accepted, states = replay(signal)
    first_time, first_id, first_model = accepted[0]
    assert first_model.rate == pytest.approx(0.04, abs=0.002)
    assert accepted[-1][2].rate == pytest.approx(0.1, abs=0.002)
    assert accepted[-1][1] != first_id
    assert any(not ready for t, ready in states if t > first_time)
    assert first_model.rate == pytest.approx(0.04, abs=0.002)


def test_brief_distractor_does_not_replace_a_supported_model():
    def signal(t):
        if 3 <= t < 3.25:
            return frame(t, (0.1, 0.04), (700, 1100), (1, 1))
        return frame(t)
    _, accepted, _ = replay(signal)
    assert len({identifier for _, identifier, _ in accepted}) == 1
    assert all(model.rate == pytest.approx(0.1, abs=0.002) for _, _, model in accepted)
