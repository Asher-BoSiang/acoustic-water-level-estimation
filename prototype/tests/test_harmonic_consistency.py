"""Harmonic checks depend on trajectory agreement, never a target fill rate."""

import numpy as np
import pytest

from pitch_tracking import Model, PitchFrame, MultiTrackTracker, check_harmonic_tracks
from water_level import Config


def observations(rate, orders=(1, 3, 5), conflict=False):
    frames = []
    for t in np.arange(0.05, 2.51, 0.05):
        frequencies = [h * 700 / (1 - (rate / 2 if conflict and h == 3 else rate) * t)
                       for h in orders]
        frames.append(PitchFrame(float(t), np.array(frequencies), np.ones(len(orders))))
    return frames


@pytest.mark.parametrize("rate", [0.03, 0.07, 0.15])
def test_different_pouring_rates_with_agreeing_harmonics(rate):
    result = check_harmonic_tracks(Model(1/700, -rate/700, 1, 1), observations(rate), 0, Config())
    assert [e.status for e in result] == ["consistent"] * 3
    assert all(e.rate == pytest.approx(rate) for e in result)


def test_drifting_third_harmonic_is_not_hidden_by_strong_fundamental():
    result = check_harmonic_tracks(Model(1/700, -0.08/700, 1, 1),
                                   observations(0.08, conflict=True), 0, Config())
    assert result[0].status == "consistent"
    assert result[1].status == "conflict"
    assert result[2].status == "consistent"


def test_missing_harmonics_do_not_count_as_contradictions():
    result = check_harmonic_tracks(Model(1/700, -0.08/700, 1, 1),
                                   observations(0.08, orders=(1,)), 0, Config())
    assert [e.status for e in result] == ["consistent", "insufficient", "insufficient"]


def test_short_observations_do_not_claim_consistency():
    result = check_harmonic_tracks(Model(1/700, -0.08/700, 1, 1),
                                   observations(0.08)[:8], 0, Config())
    assert all(e.status == "insufficient" for e in result)


def test_conflicting_branch_is_diagnostic_only(monkeypatch):
    import pitch_tracking
    model = Model(1/700, -0.08/700, 1, 1, 1)
    monkeypatch.setattr(pitch_tracking, "fit_candidate_models", lambda *args: [model])
    tracker = MultiTrackTracker(Config())
    frames = observations(0.08, conflict=True)
    for now in (1.5, 1.75, 2, 2.25, 2.5):
        tracker.update([f for f in frames if f.time_s <= now], 0, now)
    assert tracker.tracks[0].validated_s >= 0.5
    assert tracker.ready
    assert any(e.status == "conflict" for e in tracker.active.harmonics)
