#main:audio,cotrol
from pathlib import Path
import time
import soundfile as sf

from water_level import Config, OnlineWaterLevelEstimator
from plot_estimates import save_plot

AUDIO_DIRECTORY = Path(__file__).resolve().parents[1] / "audio"
AUDIO_FILENAME = "watersound2.wav" # choose which audio we test
OUTPUT_DIRECTORY = Path(__file__).resolve().parents[1] / "output"
REALTIME = True
PRINT_INTERVAL_SECONDS = 0.5
AUTO_ONSET = True
BACKGROUND_SECONDS = 1.0
BACKGROUND_MARGIN_DB = 3.0
TRACKING_THRESHOLD_DBFS = -60.0
OPENING_RADIUS_M = Config.opening_radius_m  # Set to 0 to skip the end correction.


def run():
    rows = []
    with sf.SoundFile(AUDIO_DIRECTORY / AUDIO_FILENAME) as audio:
        estimator = OnlineWaterLevelEstimator(audio.samplerate, Config(
            auto_onset=AUTO_ONSET, background_s=BACKGROUND_SECONDS,
            background_margin_db=BACKGROUND_MARGIN_DB, tracking_dbfs=TRACKING_THRESHOLD_DBFS,
            opening_radius_m=OPENING_RADIUS_M))
        started = time.monotonic()
        received = 0
        next_print = 0
        for block in audio.blocks(blocksize=estimator.config.hop_size, always_2d=True):
            received += len(block)
            if REALTIME:
                time.sleep(max(0, started + received/audio.samplerate - time.monotonic()))
            #sends them to the estimator
            for row in estimator.process(block.mean(axis=1)):
                rows.append(row)
                if row.time_s >= next_print:
                    level = "--" if row.estimated_percent is None else f"approx. {row.estimated_percent:.1f}%"
                    print(f"{row.time_s:.3f} s | {row.status} | {level}")
                    next_print += PRINT_INTERVAL_SECONDS
    #save results for plotting
    save_plot(rows, OUTPUT_DIRECTORY / f"{Path(AUDIO_FILENAME).stem}_estimates.png")
    return rows


if __name__ == "__main__":
    run()
