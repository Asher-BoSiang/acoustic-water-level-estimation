"""Rate consensus, outlier handling, and causal extrapolation."""

import numpy as np
import pytest

from stable_rate import StableRate
from water_level import Estimate, Config
from test_water_level import process_blocks, synthetic_pour


def row(t, rate, revision, status="Tracking"):
    return Estimate(t, status, estimated_percent=rate*t if status == "Tracking" else None,
                    rate_percent_per_s=rate, onset_s=0)


def candidates_for(sample):
    return [(sample.rate_percent_per_s, 1.0)] if sample.status == "Tracking" else []


@pytest.mark.parametrize("rate", [3, 7, 16])
def test_consensus_uses_observed_rate_not_fixed_target(rate):
    f = StableRate()
    for i in range(4):
        result = f.process(row(1+i*.25, rate, i), candidates_for(row(1+i*.25, rate, i)))
    assert result.status == "Tracking"
    assert result.rate_percent_per_s == pytest.approx(rate)
    assert result.estimated_percent == pytest.approx(1.75*rate)


def test_extreme_values_do_not_change_stable_rate():
    f = StableRate()
    for i in range(6):
        f.process(row(1+i*.25, 7, i), candidates_for(row(1+i*.25, 7, i)))
    before = f.rate * 2.25
    result = f.process(row(2.5, 45, 7), candidates_for(row(2.5, 45, 7)))
    assert result.status == "Predicted"
    assert result.rate_percent_per_s == pytest.approx(7)
    assert result.estimated_percent == pytest.approx(before + 7*.25)


def test_missing_audio_is_predicted_then_expires():
    f = StableRate(hold_s=3)
    for i in range(4):
        f.process(row(1+i*.25, 7, i), candidates_for(row(1+i*.25, 7, i)))
    assert f.process(row(2, 7, 3, "Uncertain"), candidates_for(row(2, 7, 3, "Uncertain"))).status == "Predicted"
    expired = f.process(row(5, 7, 3, "Uncertain"), candidates_for(row(5, 7, 3, "Uncertain")))
    assert expired.status == "Uncertain"
    assert expired.estimated_percent is None


def test_no_new_candidates_cannot_create_confirmation():
    f = StableRate()
    for t in np.arange(1, 3, .05):
        assert f.process(row(t, 7, 1), []).estimated_percent is None


def test_stable_rate_can_adapt_after_sustained_new_evidence():
    f = StableRate()
    emitted = []
    for i in range(32):
        emitted.append(f.process(row(1+i*.25, 7 if i < 8 else 11, i), candidates_for(row(1+i*.25, 7 if i < 8 else 11, i))))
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


def test_duplicate_candidates_cannot_outvote_independent_time_support():
    a, b = StableRate(), StableRate()
    for i in range(8):
        t = 1+i*.25
        ra = a.process(row(t, 7, i), [(7, 1), (20, .1)])
        rb = b.process(row(t, 7, i), [(7, 1)] + [(20, .1) for j in range(100)])
        assert ra == rb
    assert ra.rate_percent_per_s == pytest.approx(7)


def test_wrong_early_level_can_be_corrected_without_rewriting_outputs():
    f = StableRate()
    early = []
    last = None
    for i in range(52):
        last = f.process(row(1+i*.25, 12 if i<8 else 5, i), candidates_for(row(1+i*.25, 12 if i<8 else 5, i)))
        if i<8:
            early.append(last)
    assert early[-1].rate_percent_per_s == pytest.approx(12)
    assert last.rate_percent_per_s == pytest.approx(5, abs=.2)
    assert last.estimated_percent == pytest.approx(5*last.time_s, abs=3)
    assert early[-1].estimated_percent == pytest.approx(12*early[-1].time_s)


def test_lower_background_margin_does_not_emit_fill_for_noise():
    signal = np.random.default_rng(37).normal(0, .02, 5*16000)
    _, rows = process_blocks(signal, config=Config(auto_onset=True, background_margin_db=3))
    assert all(r.estimated_percent is None for r in rows)


@pytest.mark.parametrize("early_rate,new_rate", [(12, 5), (4, 9)])
def test_current_fill_always_uses_current_rate_and_full_elapsed_time(early_rate, new_rate):
    from dataclasses import replace
    f = StableRate()
    emitted = []
    for i in range(48):
        sample = replace(row(3+i*.25, early_rate if i < 8 else new_rate, i), onset_s=2)
        result = f.process(sample, candidates_for(sample))
        if result.estimated_percent is not None:
            assert result.estimated_percent == pytest.approx(
                result.rate_percent_per_s * (result.time_s - 2), abs=1e-10)
        emitted.append(result)
    assert emitted[4].estimated_percent == pytest.approx(early_rate * 2)
    result = f.process(replace(row(15, new_rate, 48), onset_s=2), candidates_for(replace(row(15, new_rate, 48), onset_s=2)))
    if result.estimated_percent is not None:
        assert result.estimated_percent == pytest.approx(result.rate_percent_per_s * 13)
    assert emitted[4].estimated_percent == pytest.approx(early_rate * 2)
