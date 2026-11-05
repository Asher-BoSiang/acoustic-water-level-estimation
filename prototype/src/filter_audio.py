"""Export a causal, model-guided narrow-band listening diagnostic."""

from pathlib import Path

import numpy as np
from scipy.signal import iirpeak, lfilter
import soundfile as sf

import run_prototype as settings
from water_level import Config, OnlineWaterLevelEstimator

# Keep the predicted resonance only. Add 3 and 5 to audition odd harmonics.
HARMONICS = (1,)
RELATIVE_BANDWIDTH = 0.12
OUTPUT_GAIN = 2.0


class PredictedBandFilter:
    """Filter the next block using only the model available before that block."""

    def __init__(self, sample_rate, config=None):
        self.estimator = OnlineWaterLevelEstimator(sample_rate, config)
        self.sample_rate = sample_rate
        self.states = [np.zeros(2) for _ in HARMONICS]
        self.gain = 0.0
        self.samples_received = 0
        self.last_status = None

    def process(self, samples):
        samples = np.asarray(samples, dtype=float)
        if len(samples) > self.estimator.config.hop_size:
            raise ValueError("Supply at most one analysis hop per block.")
        estimator = self.estimator
        enabled = self.last_status == "Tracking" and estimator.tracker.ready
        frequency = None
        if enabled and estimator.model is not None:
            elapsed = self.samples_received / self.sample_rate - estimator.onset
            frequency = estimator.model.frequency(elapsed)
        valid = frequency is not None and np.isfinite(frequency) and frequency > 0
        filtered = np.zeros(len(samples))
        if valid:
            for i, harmonic in enumerate(HARMONICS):
                center = frequency * harmonic
                if center < self.sample_rate * 0.45:
                    b, a = iirpeak(center, Q=1 / RELATIVE_BANDWIDTH, fs=self.sample_rate)
                    branch, self.states[i] = lfilter(b, a, samples, zi=self.states[i])
                    filtered += branch / len(HARMONICS)
        else:
            for state in self.states:
                state.fill(0)
        target = float(valid)
        # Short attack limits clicks when a supported trajectory becomes available.
        envelope = self.gain + (target - self.gain) * (1 - np.exp(
            -np.arange(1, len(samples) + 1) / (0.01 * self.sample_rate)))
        if len(samples):
            self.gain = float(envelope[-1])
        output = np.clip(filtered * envelope * OUTPUT_GAIN, -1, 1)
        # The current block may change only the filter used by subsequent blocks.
        rows = estimator.process(samples)
        if rows:
            self.last_status = rows[-1].status
        self.samples_received += len(samples)
        return output


def run():
    source = settings.AUDIO_DIRECTORY / settings.AUDIO_FILENAME
    destination = source.parent / "filtered" / f"{source.stem}_predicted_band.wav"
    destination.parent.mkdir(parents=True, exist_ok=True)
    config = Config(auto_onset=settings.AUTO_ONSET, background_s=settings.BACKGROUND_SECONDS,
                    background_margin_db=settings.BACKGROUND_MARGIN_DB,
                    tracking_dbfs=settings.TRACKING_THRESHOLD_DBFS)
    with sf.SoundFile(source) as audio:
        processor = PredictedBandFilter(audio.samplerate, config)
        with sf.SoundFile(destination, "w", samplerate=audio.samplerate,
                          channels=1, subtype="PCM_16") as output:
            for block in audio.blocks(blocksize=config.hop_size, always_2d=True):
                output.write(processor.process(block.mean(axis=1)))
    print(f"Saved: {destination}")
    print("Mono; original duration; fixed gain; silence while tracking is unavailable.")
    print("Listening diagnostic only: a wrong model can suppress the actual water resonance.")


if __name__ == "__main__":
    run()
