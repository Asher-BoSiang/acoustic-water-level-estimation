"""Automatic onset timing and causal confirmation under varied leading noise."""

import numpy as np
import pytest

from test_water_level import SAMPLE_RATE, machinery_noise, process_blocks, synthetic_pour
from water_level import Config


@pytest.mark.parametrize("onset", [0.5, 1.7, 3.2])
def test_variable_background_length(onset):
    signal = machinery_noise(7) + 0.25 * synthetic_pour(duration=7, onset=onset, rate=0.08)
    estimator, rows = process_blocks(signal, config=Config(stable_rate=False, auto_onset=True))
    assert estimator.onset == pytest.approx(onset, abs=0.2)
    assert estimator.onset_detected > estimator.onset
    assert estimator.calibration_time > estimator.onset_detected
    assert any(r.status == "Tracking" for r in rows)
    assert all(r.estimated_percent is None for r in rows if r.time_s < estimator.calibration_time)


def test_interrupted_event_does_not_anchor_later_pour():
    signal = machinery_noise(8) + 0.25 * synthetic_pour(duration=8, onset=4, rate=0.08)
    t = np.arange(round(0.35 * SAMPLE_RATE)) / SAMPLE_RATE
    start = SAMPLE_RATE
    signal[start:start + len(t)] += 0.08 * np.sin(2 * np.pi * 900 * t)
    estimator, rows = process_blocks(signal, config=Config(stable_rate=False, auto_onset=True))
    assert estimator.onset == pytest.approx(4, abs=0.2)
    assert any(r.status == "Tracking" for r in rows)
    assert all(r.estimated_percent is None for r in rows if r.time_s < 4)


def test_auto_onset_prefix_and_chunks_are_identical():
    signal = machinery_noise(7) + 0.25 * synthetic_pour(duration=7, onset=1.7)
    cut = round(4.3 * SAMPLE_RATE)
    _, prefix = process_blocks(signal[:cut], config=Config(stable_rate=False, auto_onset=True))
    _, full = process_blocks(signal, config=Config(stable_rate=False, auto_onset=True))
    signal[cut:] = 0
    _, changed = process_blocks(signal, sizes=(73, 3000, 1), config=Config(stable_rate=False, auto_onset=True))
    assert prefix == full[:len(prefix)] == changed[:len(prefix)]
    assert any(r.status == "Tracking" for r in prefix)


def test_background_only_never_confirms_pouring():
    estimator, rows = process_blocks(machinery_noise(6), config=Config(stable_rate=False, auto_onset=True))
    assert estimator.onset is None
    assert all(r.estimated_percent is None for r in rows)
