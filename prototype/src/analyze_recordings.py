"""Replay new recordings causally and summarize availability, not accuracy."""

from collections import Counter
import csv
from dataclasses import asdict
import json

import numpy as np
import soundfile as sf

from run_prototype import AUDIO_DIRECTORY, OUTPUT_DIRECTORY
from plot_estimates import save_plot
from water_level import Config, OnlineWaterLevelEstimator, format_estimate


def run():
    OUTPUT_DIRECTORY.mkdir(parents=True, exist_ok=True)
    summaries = []
    for number in range(3, 10):
        path = AUDIO_DIRECTORY / f"watersound{number}.wav"
        rows = []
        with sf.SoundFile(path) as audio:
            estimator = OnlineWaterLevelEstimator(audio.samplerate, Config(auto_onset=True))
            for block in audio.blocks(blocksize=512, always_2d=True):
                rows.extend(estimator.process(block.mean(axis=1)))
            duration = audio.frames / audio.samplerate
        with (OUTPUT_DIRECTORY / f"{path.stem}_frames.csv").open("w") as file:
            writer = csv.DictWriter(file, fieldnames=list(asdict(rows[0])))
            writer.writeheader()
            writer.writerows(asdict(row) for row in rows)
        save_plot(OUTPUT_DIRECTORY / f"{path.stem}_frames.csv",
                  OUTPUT_DIRECTORY / f"{path.stem}_estimates.png")
        valid = [r for r in rows if r.estimated_percent is not None]
        after = [r for r in rows if estimator.onset is not None and r.time_s >= estimator.onset]
        summary = dict(file=path.name, duration_s=duration, onset_s=estimator.onset,
                       onset_detected_s=estimator.onset_detected,
                       confirmed_s=estimator.calibration_time,
                       tracking_fraction_after_onset=sum(r.status == "Tracking" for r in after)/len(after) if after else 0,
                       output_fraction_after_onset=len(valid)/len(after) if after else 0,
                       predicted_fraction_after_onset=sum(r.status == "Predicted" for r in after)/len(after) if after else 0,
                       median_rate_pps=float(np.median([r.rate_percent_per_s for r in valid])) if valid else None,
                       last_output_s=valid[-1].time_s if valid else None,
                       last_approximate_percent=valid[-1].estimated_percent if valid else None,
                       statuses=dict(Counter(r.status for r in rows)))
        summaries.append(summary)
        timeline = ["Automatic onset; approximate acoustic percentages, not measured accuracy.", json.dumps(summary)]
        next_report = 0
        for row in rows:
            if row.time_s >= next_report:
                timeline.append(format_estimate(row))
                next_report += 0.5
        (OUTPUT_DIRECTORY / f"{path.stem}_timeline.txt").write_text("\n".join(timeline) + "\n")
        print(json.dumps(summary), flush=True)
    (OUTPUT_DIRECTORY / "new_recordings_summary.json").write_text(json.dumps(summaries, indent=2) + "\n")


if __name__ == "__main__":
    run()
