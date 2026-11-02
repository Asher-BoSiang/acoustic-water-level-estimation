"""Smoke tests for the prototype development environment."""

import sys

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import soundfile as sf
from scipy.fft import rfft, rfftfreq


def test_python_environment():
    assert sys.version_info[:2] == (3, 12)
    assert sys.prefix != sys.base_prefix


def test_numerical_and_spectral_operations():
    sample_rate = 8000
    time = np.arange(sample_rate) / sample_rate
    signal = np.sin(2 * np.pi * 1000 * time)
    frequencies = rfftfreq(signal.size, d=1 / sample_rate)
    peak = frequencies[np.argmax(np.abs(rfft(signal)))]
    assert peak == 1000
    np.testing.assert_allclose(np.mean(signal**2), 0.5)


def test_wav_round_trip(tmp_path):
    signal = np.linspace(-0.5, 0.5, 800)
    path = tmp_path / "smoke.wav"
    sf.write(path, signal, 8000, subtype="FLOAT")
    restored, sample_rate = sf.read(path)
    assert sample_rate == 8000
    np.testing.assert_allclose(restored, signal, atol=1e-7)


def test_plot_generation(tmp_path):
    path = tmp_path / "smoke.png"
    figure, axes = plt.subplots()
    axes.plot([0, 1], [0, 1])
    figure.savefig(path)
    plt.close(figure)
    assert path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
