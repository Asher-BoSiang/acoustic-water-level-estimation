"""Verify causal listening export, startup muting, and frequency rejection."""

import numpy as np

from filter_audio import PredictedBandFilter
from test_water_level import SAMPLE_RATE, synthetic_pour
from water_level import Config


def filtered(samples):
    processor = PredictedBandFilter(SAMPLE_RATE, Config(stable_rate=False, background_s=0))
    return np.concatenate([processor.process(samples[i:i + 512])
                           for i in range(0, len(samples), 512)])


def test_export_preserves_length_and_is_independent_of_future():
    samples = synthetic_pour(duration=5)
    original = filtered(samples)
    cut = 3 * SAMPLE_RATE + 137
    changed = samples.copy()
    changed[cut:] = np.random.default_rng(12).normal(0, 0.1, len(samples) - cut)
    np.testing.assert_array_equal(original[:cut], filtered(changed)[:cut])
    np.testing.assert_array_equal(original[:cut], filtered(samples[:cut]))
    assert len(original) == len(samples)
    assert np.all(original[:SAMPLE_RATE] == 0)
    assert np.max(np.abs(original[3 * SAMPLE_RATE:])) > 0.01
    assert np.all(np.isfinite(original))


def test_out_of_band_hum_is_attenuated():
    samples = synthetic_pour(duration=5)
    t = np.arange(len(samples)) / SAMPLE_RATE
    samples += 0.05 * np.sin(2 * np.pi * 120 * t)
    output = filtered(samples)
    tail = output[3 * SAMPLE_RATE:]
    reference = samples[3 * SAMPLE_RATE:]
    window = np.hanning(len(tail))
    frequencies = np.fft.rfftfreq(len(tail), 1 / SAMPLE_RATE)
    hum = np.abs(frequencies - 120) < 3
    before = np.sum(np.abs(np.fft.rfft(reference * window))[hum] ** 2)
    after = np.sum(np.abs(np.fft.rfft(tail * window))[hum] ** 2)
    assert after < before * 0.01
    assert np.sqrt(np.mean(tail ** 2)) > 0.01
