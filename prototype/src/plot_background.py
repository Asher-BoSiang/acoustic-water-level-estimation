"""Plot the configured recording using the estimator's actual causal spectra."""

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import soundfile as sf

import run_prototype as settings
from water_level import Config, OnlineWaterLevelEstimator


def run():
    path = settings.AUDIO_DIRECTORY / settings.AUDIO_FILENAME
    config = Config(auto_onset=settings.AUTO_ONSET, background_s=settings.BACKGROUND_SECONDS,
                    background_margin_db=settings.BACKGROUND_MARGIN_DB,
                    tracking_dbfs=settings.TRACKING_THRESHOLD_DBFS)
    if not config.auto_onset and config.background_s <= 0:
        raise ValueError("Set BACKGROUND_SECONDS to a background-only interval before plotting.")
    times, before, after, gated = [], [], [], []
    with sf.SoundFile(path) as audio:
        estimator = OnlineWaterLevelEstimator(audio.samplerate, config)
        # One hop per call ensures each stored spectrum belongs to its emitted row.
        for block in audio.blocks(blocksize=config.hop_size, always_2d=True):
            for row in estimator.process(block.mean(axis=1)):
                times.append(row.time_s)
                if row.status == "Background":
                    power = estimator.background_frames[-1].copy()
                    before.append(power)
                    after.append(np.full_like(power, np.nan))
                    gated.append(np.full_like(power, np.nan))
                else:
                    power = estimator.spectrum ** 2
                    residual = np.maximum(power - estimator.background_power, 0)
                    keep = power >= estimator.background_power * 10 ** (config.background_margin_db / 10)
                    before.append(power.copy())
                    after.append(residual)
                    gated.append(np.where(keep, residual, 0))
    if estimator.background_power is None:
        raise ValueError("Recording does not extend beyond the background learning interval.")
    # Fixed FFT normalization: common dB scale, never normalize panels individually.
    scale = 2 / (config.frame_size * np.sum(estimator.window ** 2))
    def db(power):
        return 10 * np.log10(np.maximum(np.asarray(power) * scale, 1e-12))

    settings.OUTPUT_DIRECTORY.mkdir(parents=True, exist_ok=True)
    for maximum, suffix in ((8000, "full"), (2000, "zoom")):
        fig, axes = plt.subplots(4, 1, figsize=(13, 11), layout="constrained")
        frequencies = estimator.frequencies
        band = frequencies <= maximum
        axes[0].plot(frequencies[band], db(estimator.background_power)[band],
                     label="Learned background (80th percentile + median floor)", color="#277da1")
        axes[0].plot(frequencies[band], db(estimator.background_power)[band] + config.background_margin_db,
                     label=f"Acceptance threshold (+{config.background_margin_db:g} dB)", color="#f9844a", linestyle="--")
        axes[0].set(xlim=(0, maximum), ylim=(-110, -10), xlabel="Frequency (Hz)",
                    ylabel="Power / bin (dBFS)", title=("Background profile at end of causal replay" if config.auto_onset else f"Background profile: first {estimator.background_end:g} s"))
        axes[0].legend(fontsize=9, loc="upper right")
        axes[0].grid(alpha=0.2)
        titles = ["Before suppression (causally smoothed after background learning)",
                  "After power subtraction only (diagnostic intermediate)",
                  f"After subtraction AND +{config.background_margin_db:g} dB gate (used for peak selection)"]
        cmap = plt.get_cmap("magma").copy()
        cmap.set_bad("#d9dfe5")
        for ax, values, title in zip(axes[1:], (before, after, gated), titles):
            mesh = ax.pcolormesh(times, frequencies[band], db(values).T[band],
                                 shading="nearest", cmap=cmap, vmin=-100, vmax=-20, rasterized=True)
            ax.axvline(estimator.background_end, color="#46dfed", linestyle="--", linewidth=1)
            ax.axhline(config.min_frequency, color="white", linestyle=":", linewidth=0.8)
            ax.set(xlim=(0, times[-1]), ylim=(0, maximum), ylabel="Frequency (Hz)", title=title)
            fig.colorbar(mesh, ax=ax, label="Power / bin (dBFS)", pad=0.01)
        axes[-1].set_xlabel("Audio time at frame availability (s)")
        fig.suptitle(f"{path.name} | Background suppression comparison\n"
                     "Same color scale in all maps; gray = learning, no suppression output; dotted line = 300 Hz search floor",
                     fontsize=13)
        output = settings.OUTPUT_DIRECTORY / f"{path.stem}_background_{suffix}.png"
        fig.savefig(output, dpi=160)
        plt.close(fig)
        print(output)


if __name__ == "__main__":
    run()
