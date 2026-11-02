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
# Lower values accept quieter audio after calibration; onset stays at -45 dBFS.
# Set -45.0 to reproduce the original gate, or -65.0 to try even quieter audio.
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
    ]
    if REALTIME:
        arguments.append("--realtime")
    main(arguments)


if __name__ == "__main__":
    run()
