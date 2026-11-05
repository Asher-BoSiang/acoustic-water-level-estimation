"""Rate consensus, outlier handling, and causal extrapolation."""

import numpy as np
import pytest

from stable_rate import StableRate
from water_level import Estimate, Config
from test_water_level import process_blocks, synthetic_pour


def row(t, rate, revision, status="Tracking"):
    return Estimate(t, status, estimated_percent=rate*t if status == "Tracking" else None,
                    rate_percent_per_s=rate, model_revision=revision, onset_s=0)


@pytest.mark.parametrize("rate", [3, 7, 16])
def test_consensus_uses_observed_rate_not_fixed_target(rate):
    f = StableRate()
    for i in range(4):
        result = f.process(row(1+i*.25, rate, i))
    assert result.status == "Tracking"
    assert result.rate_percent_per_s == pytest.approx(rate)
    assert result.estimated_percent == pytest.approx(1.75*rate)


def test_extreme_values_do_not_change_stable_rate():
    f = StableRate()
    for i in range(6):
        f.process(row(1+i*.25, 7, i))
    before = f.percent
    result = f.process(row(2.5, 45, 7))
    assert result.status == "Predicted"
    assert result.rate_percent_per_s == pytest.approx(7)
    assert result.estimated_percent == pytest.approx(before + 7*.25)


def test_missing_audio_is_predicted_then_expires():
    f = StableRate(hold_s=3)
    for i in range(4):
        f.process(row(1+i*.25, 7, i))
    assert f.process(row(2, 7, 3, "Uncertain")).status == "Predicted"
    expired = f.process(row(5, 7, 3, "Uncertain"))
    assert expired.status == "Uncertain"
    assert expired.estimated_percent is None


def test_repeated_same_model_does_not_create_confirmation():
    f = StableRate()
    for t in np.arange(1, 3, .05):
        assert f.process(row(t, 7, 1)).estimated_percent is None


def test_stable_rate_can_adapt_after_sustained_new_evidence():
    f = StableRate()
    emitted = []
    for i in range(32):
        emitted.append(f.process(row(1+i*.25, 7 if i < 8 else 11, i)))
    assert emitted[-1].rate_percent_per_s > 10
    assert emitted[4].rate_percent_per_s == pytest.approx(7)
    percentages = [r.estimated_percent for r in emitted if r.estimated_percent is not None]
    assert all(b >= a for a,b in zip(percentages,percentages[1:]))


def test_integrated_pipeline_is_prefix_causal():
    signal = synthetic_pour(duration=7, rate=.07)
    cut = 5*16000 + 37
    _, prefix = process_blocks(signal[:cut], config=Config(background_s=0))
    _, full = process_blocks(signal, config=Config(background_s=0))
    signal[cut:] = 0
    _, changed = process_blocks(signal, sizes=(71, 3072), config=Config(background_s=0))
    assert prefix == full[:len(prefix)] == changed[:len(prefix)]
    valid = [r for r in prefix if r.estimated_percent is not None]
    assert valid and all(abs(r.rate_percent_per_s-7)<.6 for r in valid)
