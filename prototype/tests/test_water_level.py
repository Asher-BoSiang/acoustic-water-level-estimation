"""Check physical behavior and prefix causality, without the user's recording."""


import numpy as np
import pytest

from water_level import Config, OnlineWaterLevelEstimator


SAMPLE_RATE = 16000
END_CORRECTION_M = 0.031
EFFECTIVE_HEIGHT_M = 343 / (4 * 700)
CUP_HEIGHT_M = EFFECTIVE_HEIGHT_M - END_CORRECTION_M


def synthetic_pour(duration=6.0, onset=0.5, rate=0.1, harmonic=False):
    """Generate an ideal empty-start resonance with a known linear fill rate."""
    times = np.arange(round(duration * SAMPLE_RATE)) / SAMPLE_RATE
    elapsed = np.maximum(times - onset, 0)
    frequency = 343 / (4 * (CUP_HEIGHT_M * (1 - rate * elapsed) + END_CORRECTION_M))
    phase = 2 * np.pi * np.cumsum(frequency) / SAMPLE_RATE
    signal = 0.12 * np.sin(phase)
    if harmonic:
        signal += 0.25 * np.sin(3 * phase)
    return np.where(times >= onset, signal, 0)


def process_blocks(samples, sizes=(512,), config=None):
    estimator = OnlineWaterLevelEstimator(SAMPLE_RATE, config or Config(stable_rate=False, background_s=0))
    rows = []
    offset = 0
    block = 0
    while offset < len(samples):
        size = sizes[block % len(sizes)]
        rows.extend(estimator.process(samples[offset:offset + size]))
        offset += size
        block += 1
    return estimator, rows


@pytest.mark.parametrize("harmonic", [False, True])
def test_known_initial_rate_and_fill(harmonic):
    estimator, rows = process_blocks(synthetic_pour(harmonic=harmonic))
    valid = [row for row in rows if row.status == "Tracking"]
    assert valid
    assert estimator.calibration_time < 2.5
    assert valid[0].rate_percent_per_s == pytest.approx(10, abs=0.6)
    for row in valid:
        expected = 10 * (row.time_s - 0.5)
        assert row.estimated_percent == pytest.approx(expected, abs=2)
    assert all(row.rate_percent_per_s == pytest.approx(10, abs=0.6) for row in valid)


@pytest.mark.parametrize("radius, expected_rate", [
    (0.05, 10),
    (0, 10 * CUP_HEIGHT_M / EFFECTIVE_HEIGHT_M),
    (1, None),
])
def test_opening_radius_changes_the_rate_pool_and_fill(radius, expected_rate):
    config = Config(auto_onset=True, opening_radius_m=radius)
    _, rows = process_blocks(synthetic_pour(harmonic=True), config=config)
    valid = [row for row in rows if row.estimated_percent is not None]
    inputs = [row.pool_input_rate_percent_per_s for row in rows if row.pool_input_rate_percent_per_s is not None]
    if expected_rate is None:
        assert not valid and not inputs
        assert rows[-1].status == "Uncertain"
        assert rows[-1].rate_percent_per_s is None
        return
    assert valid and inputs
    assert inputs[-1] == pytest.approx(expected_rate, abs=0.6)
    assert valid[-1].rate_percent_per_s == pytest.approx(expected_rate, abs=0.6)
    assert valid[-1].estimated_percent == pytest.approx(expected_rate * (valid[-1].time_s - 0.5), abs=2)


def test_no_backfill_before_calibration():
    estimator, rows = process_blocks(synthetic_pour())
    earlier = [row for row in rows if row.time_s < estimator.calibration_time]
    assert earlier
    assert all(row.estimated_percent is None for row in earlier)
    assert all(row.calibration_time_s is None for row in earlier)


@pytest.mark.parametrize("cut_s", [3.0, 3.237])
def test_prefix_is_identical_with_different_futures(cut_s):
    samples = synthetic_pour()
    cut = int(cut_s * SAMPLE_RATE)
    prefix = samples[:cut]
    _, prefix_rows = process_blocks(prefix)
    _, original_rows = process_blocks(samples)
    replacement = np.random.default_rng(19).normal(0, 0.2, len(samples) - cut)
    _, replaced_rows = process_blocks(np.concatenate((prefix, replacement)))
    assert prefix_rows == original_rows[:len(prefix_rows)]
    assert prefix_rows == replaced_rows[:len(prefix_rows)]
    assert prefix_rows[-1].time_s <= cut / SAMPLE_RATE
    assert any(row.estimated_percent is not None for row in prefix_rows)


def test_chunk_boundaries_do_not_change_results():
    samples = synthetic_pour(duration=4)
    _, expected = process_blocks(samples)
    _, irregular = process_blocks(samples, sizes=(1, 997, 73, 2048, 333))
    _, one_block = process_blocks(samples, sizes=(len(samples),))
    assert irregular == expected == one_block


@pytest.mark.parametrize("mode", ["silence", "constant", "falling", "noise"])
def test_non_pouring_signals_do_not_produce_fill(mode):
    times = np.arange(4 * SAMPLE_RATE) / SAMPLE_RATE
    if mode == "silence":
        samples = np.zeros_like(times)
    elif mode == "noise":
        samples = np.random.default_rng(42).normal(0, 0.1, len(times))
    else:
        frequency = np.full_like(times, 700) if mode == "constant" else 1000 - 70 * times
        samples = 0.12 * np.sin(2 * np.pi * np.cumsum(frequency) / SAMPLE_RATE)
    estimator, rows = process_blocks(samples)
    assert estimator.model is None
    assert all(row.estimated_percent is None for row in rows)


def test_silence_after_calibration_withholds_prediction():
    samples = synthetic_pour()
    samples[4 * SAMPLE_RATE:] = 0
    _, rows = process_blocks(samples)
    assert any(row.status == "Tracking" for row in rows)
    later = [row for row in rows if row.time_s > 4.3]
    assert later
    assert all(row.status == "Uncertain" and row.estimated_percent is None for row in later)


def test_abrupt_pitch_change_is_not_silently_extrapolated():
    samples = synthetic_pour()
    tail_time = np.arange(2 * SAMPLE_RATE) / SAMPLE_RATE
    samples[4 * SAMPLE_RATE:] = 0.12 * np.sin(2 * np.pi * 1800 * tail_time)
    _, rows = process_blocks(samples)
    assert any(row.status == "Tracking" for row in rows)
    assert all(row.status in {"Uncertain", "Recalibrating"} and row.estimated_percent is None
               for row in rows if row.time_s > 4.3)


def test_incomplete_frame_is_not_zero_padded():
    estimator = OnlineWaterLevelEstimator(SAMPLE_RATE)
    assert estimator.process(np.zeros(2047)) == []
    rows = estimator.process(np.zeros(1))
    assert len(rows) == 1
    assert rows[0].time_s == 2048 / SAMPLE_RATE


def test_lower_tracking_gate_accepts_quiet_pour_without_changing_initial_model():
    samples = synthetic_pour()
    samples[3 * SAMPLE_RATE:] *= 0.025
    strict = OnlineWaterLevelEstimator(SAMPLE_RATE, Config(stable_rate=False, tracking_dbfs=-45, background_s=0))
    quiet = OnlineWaterLevelEstimator(SAMPLE_RATE, Config(stable_rate=False, tracking_dbfs=-60, background_s=0))
    strict_rows = strict.process(samples)
    quiet_rows = quiet.process(samples)
    assert strict.onset == quiet.onset
    assert strict.calibration_time == quiet.calibration_time
    assert [r for r in strict_rows if r.time_s <= 3] == [r for r in quiet_rows if r.time_s <= 3]
    assert all(r.status == "Uncertain" for r in strict_rows if r.time_s > 3.5)
    later = [r for r in quiet_rows if r.time_s > 3.5]
    assert later and all(r.status == "Tracking" for r in later)
    for row in later:
        assert row.estimated_percent == pytest.approx(10 * (row.time_s - 0.5), abs=2)


def test_quiet_background_does_not_trigger_early_calibration():
    samples = synthetic_pour(onset=1.0)
    times = np.arange(SAMPLE_RATE) / SAMPLE_RATE
    samples[:SAMPLE_RATE] = 0.002 * np.sin(2 * np.pi * 700 * times)
    estimator, rows = process_blocks(samples)
    assert all(row.status == "Waiting" for row in rows if row.time_s <= 1.0)
    assert estimator.onset >= 0.8
    assert any(row.status == "Tracking" for row in rows)




def machinery_noise(duration):
    times = np.arange(round(duration * SAMPLE_RATE)) / SAMPLE_RATE
    return sum(amplitude * np.sin(2 * np.pi * frequency * times)
               for frequency, amplitude in [(60, 0.1), (120, 0.05), (300, 0.04), (350, 0.03)])


@pytest.mark.parametrize("mode", ["hum", "white_noise", "silence"])
def test_background_only_does_not_start_pouring(mode):
    if mode == "hum":
        samples = machinery_noise(5)
    elif mode == "white_noise":
        samples = np.random.default_rng(37).normal(0, 0.02, 5 * SAMPLE_RATE)
    else:
        samples = np.zeros(5 * SAMPLE_RATE)
    estimator, rows = process_blocks(samples, config=Config(stable_rate=False, background_margin_db=6))
    assert all(r.status == "Background" for r in rows if r.time_s <= 1)
    assert all(r.status == "Waiting" for r in rows if r.time_s > 1)
    assert estimator.onset is None
    assert estimator.model is None
    assert not estimator.background_frames


def test_known_pour_is_detected_over_louder_machinery():
    samples = machinery_noise(6) + 0.25 * synthetic_pour(onset=1.4, rate=0.08)
    estimator, rows = process_blocks(samples, config=Config(stable_rate=False, ))
    valid = [r for r in rows if r.status == "Tracking"]
    assert valid
    assert 1.2 <= estimator.onset <= 1.6
    assert valid[0].rate_percent_per_s == pytest.approx(8, abs=0.6)
    assert all(r.estimated_percent is None for r in rows if r.time_s < estimator.calibration_time)
    for row in valid:
        assert row.estimated_percent == pytest.approx(8 * (row.time_s - 1.4), abs=2)


def test_remaining_hum_does_not_keep_tracking_after_pouring_stops():
    pouring = 0.25 * synthetic_pour(onset=1.2)
    pouring[4 * SAMPLE_RATE:] = 0
    _, rows = process_blocks(machinery_noise(6) + pouring, config=Config(stable_rate=False, ))
    assert any(r.status == "Tracking" for r in rows if r.time_s < 4)
    assert all(r.status == "Uncertain" and r.estimated_percent is None
               for r in rows if r.time_s > 4.4)


@pytest.mark.parametrize("cut_s", [3, 4])
def test_background_profile_and_outputs_are_independent_of_future_and_chunks(cut_s):
    samples = machinery_noise(6) + 0.25 * synthetic_pour(onset=1.2)
    cut = cut_s * SAMPLE_RATE
    prefix_estimator, prefix = process_blocks(samples[:cut], config=Config(stable_rate=False, ))
    full_estimator, full = process_blocks(samples, config=Config(stable_rate=False, ))
    changed = samples.copy()
    changed[cut:] = np.random.default_rng(8).normal(0, 0.3, len(samples) - cut)
    changed_estimator, changed_rows = process_blocks(changed, sizes=(1, 173, 2000), config=Config(stable_rate=False, ))
    assert prefix == full[:len(prefix)] == changed_rows[:len(prefix)]
    if cut_s == 4:
        assert any(r.status == "Tracking" for r in prefix)
    np.testing.assert_array_equal(prefix_estimator.background_power, full_estimator.background_power)
    np.testing.assert_array_equal(prefix_estimator.background_power, changed_estimator.background_power)


def test_background_boundary_excludes_crossing_frames():
    samples = np.zeros(2 * SAMPLE_RATE)
    samples[SAMPLE_RATE:] = synthetic_pour(duration=1, onset=0)
    estimator, rows = process_blocks(samples, sizes=(333, 8192), config=Config(stable_rate=False, ))
    np.testing.assert_array_equal(estimator.background_power, np.zeros(1025))
    assert estimator.onset >= 1.0
    assert all(r.estimated_percent is None for r in rows if r.time_s <= 1.0)


def test_short_recording_does_not_complete_background_learning():
    estimator, rows = process_blocks(machinery_noise(0.8), config=Config(stable_rate=False, ))
    assert rows and all(r.status == "Background" for r in rows)
    assert estimator.background_power is None
    assert estimator.model is None
