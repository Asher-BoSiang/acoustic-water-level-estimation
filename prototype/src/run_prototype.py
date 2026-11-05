"""Edit the settings below, then use Run Python File in VS Code."""

from pathlib import Path

from water_level import main


# Change only AUDIO_FILENAME when testing another file in the same folder.
AUDIO_DIRECTORY = Path(__file__).resolve().parents[1] / "audio"
AUDIO_FILENAME = "watersound2.wav"

# True paces input at audio speed. False runs the same causal algorithm faster.
# This runner analyzes audio; it does not play sound or video.
REALTIME = True
PRINT_INTERVAL_SECONDS = 0.5
# Automatic mode needs only an initial 0.3-second background-only seed.
# The actual pouring onset is detected later from incoming audio.
AUTO_ONSET = True
# Used only when AUTO_ONSET is False.
BACKGROUND_SECONDS = 1.0
BACKGROUND_MARGIN_DB = 3.0
# Minimum residual signal level after background suppression.
# Without background learning, this is the post-calibration activity gate.
TRACKING_THRESHOLD_DBFS = -60.0
OUTPUT_DIRECTORY = Path(__file__).resolve().parents[1] / "output"


def run() -> None:
    audio_path = AUDIO_DIRECTORY / AUDIO_FILENAME
    output_stem = audio_path.stem
    arguments = [
        str(audio_path),
        "--text", str(OUTPUT_DIRECTORY / f"{output_stem}_timeline.txt"),
        "--csv", str(OUTPUT_DIRECTORY / f"{output_stem}_frames.csv"),
        "--interval", str(PRINT_INTERVAL_SECONDS),
        "--tracking-dbfs", str(TRACKING_THRESHOLD_DBFS),
        "--background-seconds", str(BACKGROUND_SECONDS),
        "--background-margin-db", str(BACKGROUND_MARGIN_DB),
    ]
    if AUTO_ONSET:
        arguments.append("--auto-onset")
    if REALTIME:
        arguments.append("--realtime")
    main(arguments)
    from plot_estimates import save_plot
    save_plot(OUTPUT_DIRECTORY / f"{output_stem}_frames.csv",
              OUTPUT_DIRECTORY / f"{output_stem}_estimates.png")


if __name__ == "__main__":
    run()
