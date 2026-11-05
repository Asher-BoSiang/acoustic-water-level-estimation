"""Plot water level and rate history from the emitted CSV."""

import csv
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


def read_plot_data(csv_path):
    with Path(csv_path).open(newline="") as file:
        rows = list(csv.DictReader(file))
    def column(name):
        return np.array([float(row[name]) if row.get(name) else np.nan for row in rows])
    times = column("time_s")
    levels = column("estimated_percent")
    rates = column("rate_percent_per_s")
    rates[~np.isfinite(levels)] = np.nan
    return times, levels, rates, column("pool_input_rate_percent_per_s")


def save_plot(csv_path, output_path):
    times, levels, rates, inputs = read_plot_data(csv_path)
    figure, axes = plt.subplots(2, 1, figsize=(11, 7), sharex=True, layout="constrained")
    axes[0].plot(times, levels, color="#167d9a", linewidth=2, label="Estimated fill")
    axes[0].set(ylabel="Approximate fill (%)", ylim=(0, 100), title="Water level")
    axes[0].legend(loc="upper left")
    if not np.any(np.isfinite(levels)):
        axes[0].text(.5, .5, "No available estimate", transform=axes[0].transAxes, ha="center")

    # Inputs arrive only when a model updates. Break the line across long gaps.
    input_times, input_rates = [], []
    for t, rate in zip(times, inputs):
        if np.isfinite(rate):
            if input_times and t - input_times[-1] > 0.5:
                input_times.append(t)
                input_rates.append(np.nan)
            input_times.append(t)
            input_rates.append(rate)
    axes[1].plot(input_times, input_rates, color="#dc8640", linewidth=1.2,
                 marker=".", markersize=3, label="Pool input (weighted median)")
    axes[1].plot(times, rates, color="#167d9a", linewidth=2, label="Current adopted rate")
    axes[1].set(xlabel="Audio time (s)", ylabel="Rate (percentage points/s)", title="Rise rate", ylim=(0, None))
    axes[1].legend(loc="upper left")
    for ax in axes:
        ax.grid(alpha=.2)
        if len(times):
            ax.set_xlim(0, max(times[-1], .1))
    figure.suptitle(Path(csv_path).stem.removesuffix("_frames"))
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(output_path, dpi=160)
    plt.close(figure)
    return output_path


def run():
    from run_prototype import AUDIO_FILENAME, OUTPUT_DIRECTORY
    name = Path(AUDIO_FILENAME).stem
    print(save_plot(OUTPUT_DIRECTORY / f"{name}_frames.csv",
                    OUTPUT_DIRECTORY / f"{name}_estimates.png"))


if __name__ == "__main__":
    run()
