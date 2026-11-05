"""Plot emitted values directly, including missing results."""
import numpy as np
from plot_estimates import read_plot_data, save_plot
from water_level import Estimate


def test_plot_preserves_values_and_gaps(tmp_path):
    rows = [Estimate(1, "Calibrating", rate_percent_per_s=7, pool_input_rate_percent_per_s=8),
            Estimate(2, "Tracking", estimated_percent=14, rate_percent_per_s=7),
            Estimate(3, "Uncertain", rate_percent_per_s=7),
            Estimate(4, "Tracking", estimated_percent=32, rate_percent_per_s=8, pool_input_rate_percent_per_s=9)]
    times, levels, rates, inputs = read_plot_data(rows)
    np.testing.assert_equal(times, [1,2,3,4])
    np.testing.assert_equal(levels, [np.nan,14,np.nan,32])
    np.testing.assert_equal(rates, [np.nan,7,np.nan,8])
    np.testing.assert_equal(inputs, [8,np.nan,np.nan,9])
    assert save_plot(rows, tmp_path / "plot.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")


def test_empty_plot(tmp_path):
    assert save_plot([], tmp_path / "empty.png").is_file()
