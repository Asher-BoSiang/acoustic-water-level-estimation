"""Check plotted values, missing estimates, and saved figures."""

import csv
import numpy as np

from plot_estimates import read_plot_data, save_plot


def test_plot_preserves_emitted_values_and_missing_results(tmp_path):
    path = tmp_path / "sample_frames.csv"
    with path.open("w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["time_s", "estimated_percent", "rate_percent_per_s", "pool_input_rate_percent_per_s"])
        writer.writerows([[1, "", 7, 8], [2, 14, 7, ""], [3, "", 7, ""], [4, 32, 8, 9]])
    times, levels, rates, inputs = read_plot_data(path)
    np.testing.assert_equal(times, [1, 2, 3, 4])
    np.testing.assert_equal(levels, [np.nan, 14, np.nan, 32])
    np.testing.assert_equal(rates, [np.nan, 7, np.nan, 8])
    np.testing.assert_equal(inputs, [8, np.nan, np.nan, 9])
    image = save_plot(path, tmp_path / "plot.png")
    assert image.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")


def test_empty_csv_still_produces_a_plot(tmp_path):
    path = tmp_path / "empty_frames.csv"
    path.write_text("time_s,estimated_percent,rate_percent_per_s,pool_input_rate_percent_per_s\n")
    assert save_plot(path, tmp_path / "empty.png").is_file()
