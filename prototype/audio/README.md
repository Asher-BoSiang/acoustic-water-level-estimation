# Test audio

Place WAV files here and select `AUDIO_FILENAME` in `../src/run_prototype.py`.
WAV files, including `filtered/` exports, are eligible for Git version control.
Generated timelines, plots, and CSV files remain in the ignored `../output/` folder.

Run `../src/filter_audio.py` with the project Python environment to export
`filtered/<source-name>_predicted_band.wav`. It preserves duration and sample rate,
downmixes to mono, and applies a causal IIR bandpass around the previous block's
validated predicted resonance. Relative bandwidth is 12%; fixed output gain is 2.
Unavailable tracking produces silence. The export does not use future audio,
whole-file normalization, or feed its filtered signal back into the estimator.
This is a listening diagnostic: a wrong trajectory can remove the correct sound.
