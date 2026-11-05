"""Check physical behavior and prefix causality, without the user's recording."""

import csv
from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest
import soundfile as sf

from water_level import Config, OnlineWaterLevelEstimator


SAMPLE_RATE = 16000


def synthetic_pour(duration=6.0, onset=0.5, rate=0.1, harmonic=False):
    """Generate an ideal empty-start resonance with a known linear fill rate."""
    times = np.arange(round(duration * SAMPLE_RATE)) / SAMPLE_RATE
    elapsed = np.maximum(times - onset, 0)
    frequency = 700 / (1 - rate * elapsed)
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
    assert valid[-1].model_revision > valid[0].model_revision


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
    samples[4 * SAMPLE_RATE:] = 0.12 * np.sin(2 * np.pi * 3000 * tail_time)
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


@pytest.mark.parametrize("samples", [np.array([np.nan]), np.array([np.inf]), np.zeros((8, 2))])
def test_invalid_pcm_is_rejected(samples):
    with pytest.raises(ValueError, match="finite, one-dimensional"):
        OnlineWaterLevelEstimator(SAMPLE_RATE).process(samples)


def test_cli_streams_stereo_and_writes_timeline(tmp_path):
    samples = synthetic_pour(duration=4, onset=1.1)
    audio_path = tmp_path / "pour.wav"
    csv_path = tmp_path / "results.csv"
    text_path = tmp_path / "results.txt"
    sf.write(audio_path, np.column_stack((samples, samples)), SAMPLE_RATE, subtype="FLOAT")
    script = Path(__file__).resolve().parents[1] / "src" / "water_level.py"
    result = subprocess.run(
        [sys.executable, str(script), str(audio_path), "--csv", str(csv_path), "--text", str(text_path)],
        check=True, capture_output=True, text=True,
    )
    assert "Calibration available" in result.stdout
    assert "Tracking" in result.stdout
    assert text_path.read_text() == result.stdout
    with csv_path.open() as file:
        rows = list(csv.DictReader(file))
    assert any(row["estimated_percent"] for row in rows)
    assert float(rows[-1]["time_s"]) <= len(samples) / SAMPLE_RATE


def test_cli_refuses_to_overwrite_input(tmp_path):
    audio_path = tmp_path / "pour.wav"
    sf.write(audio_path, synthetic_pour(duration=2), SAMPLE_RATE)
    original = audio_path.read_bytes()
    script = Path(__file__).resolve().parents[1] / "src" / "water_level.py"
    result = subprocess.run(
        [sys.executable, str(script), str(audio_path), "--csv", str(audio_path)],
        capture_output=True, text=True,
    )
    assert result.returncode != 0
    assert audio_path.read_bytes() == original


def test_vscode_runner_switches_files_and_preserves_prefix(tmp_path, monkeypatch, capsys):
    import run_prototype
    import water_level

    audio_directory = tmp_path / "audio"
    audio_directory.mkdir()
    output_directory = tmp_path / "results"
    samples = synthetic_pour(duration=4, onset=1.1)
    sf.write(audio_directory / "first.wav", samples, SAMPLE_RATE, subtype="FLOAT")
    changed = samples.copy()
    changed[3 * SAMPLE_RATE:] = np.random.default_rng(7).normal(0, 0.1, SAMPLE_RATE)
    sf.write(audio_directory / "second.wav", changed, SAMPLE_RATE, subtype="FLOAT")
    sf.write(audio_directory / "prefix.wav", samples[:3 * SAMPLE_RATE], SAMPLE_RATE, subtype="FLOAT")
    monkeypatch.setattr(run_prototype, "AUDIO_DIRECTORY", audio_directory)
    monkeypatch.setattr(run_prototype, "OUTPUT_DIRECTORY", output_directory)
    monkeypatch.setattr(run_prototype, "REALTIME", True)
    monkeypatch.chdir(tmp_path)
    # Exercise the paced path without waiting for three audio replays.
    sleeps = []
    monkeypatch.setattr(water_level.time, "sleep", sleeps.append)
    prefixes = []
    for name in ("first.wav", "second.wav", "prefix.wav"):
        monkeypatch.setattr(run_prototype, "AUDIO_FILENAME", name)
        run_prototype.run()
        with (output_directory / f"{Path(name).stem}_frames.csv").open() as file:
            rows = list(csv.DictReader(file))
        prefixes.append([row for row in rows if float(row["time_s"]) <= 3.0])
        timeline = (output_directory / f"{Path(name).stem}_timeline.txt").read_text()
        assert timeline == capsys.readouterr().out
        if name == "first.wav":
            assert "Tracking" in timeline
    assert prefixes[0] == prefixes[1] == prefixes[2]
    assert prefixes[0]  # Confirmation may still be pending at three seconds.
    assert sleeps and all(delay >= 0 for delay in sleeps)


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


@pytest.mark.parametrize("duration", [-1, float("nan"), float("inf"), 0.01])
def test_invalid_background_duration_is_rejected(duration):
    with pytest.raises(ValueError, match="Background duration"):
        OnlineWaterLevelEstimator(SAMPLE_RATE, Config(stable_rate=False, background_s=duration))
