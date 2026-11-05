"""Causal rate consensus with outlier rejection and bounded extrapolation."""

from collections import deque
from dataclasses import replace
import numpy as np


class StableRate:
    def __init__(self, window_s=2.5, hold_s=3.0):
        self.window_s = window_s
        self.hold_s = hold_s
        self.samples = deque()
        self.revision = None
        self.rate = None
        self.percent = None
        self.last_time = None
        self.last_support = None

    def process(self, row):
        now = row.time_s
        while self.samples and now - self.samples[0][0] > self.window_s:
            self.samples.popleft()
        fresh = row.status == "Tracking" and row.model_revision != self.revision
        if fresh:
            self.revision = row.model_revision
            value = row.rate_percent_per_s
            if value is not None and np.isfinite(value) and value > 0:
                self.samples.append((now, value))
        if fresh and len(self.samples) >= 4:
            times, rates = np.asarray(self.samples).T
            median = float(np.median(rates))
            # Relative dispersion only: no preferred pouring rate.
            keep = np.abs(rates / median - 1) <= 0.15
            if keep.mean() >= 0.7 and keep.sum() >= 4 and np.ptp(times[keep]) >= 0.75:
                consensus = float(np.median(rates[keep]))
                if abs(row.rate_percent_per_s / consensus - 1) <= 0.15:
                    self.rate = consensus if self.rate is None else 0.8 * self.rate + 0.2 * consensus
                    self.last_support = now
        if self.rate is None:
            if row.estimated_percent is not None:
                return replace(row, status="Calibrating", estimated_percent=None,
                               reason="Waiting for a sustained cluster of similar rates.")
            return row
        if self.percent is None:
            self.percent = self.rate * (now - row.onset_s)
        else:
            # Integrate forward; rate updates do not rescale the whole past pour.
            self.percent += self.rate * (now - self.last_time)
        self.last_time = now
        if now - self.last_support > self.hold_s:
            return replace(row, status="Uncertain", estimated_percent=None,
                           rate_percent_per_s=self.rate,
                           reason="Stable-rate support expired; prediction withheld.")
        if not 0 <= self.percent <= 100:
            return replace(row, status="Uncertain", estimated_percent=None,
                           rate_percent_per_s=self.rate,
                           reason="Integrated approximation is outside 0-100%; no endpoint calibration.")
        acoustic_support = (row.status == "Tracking" and row.rate_percent_per_s is not None
                            and abs(row.rate_percent_per_s / self.rate - 1) <= 0.15)
        return replace(row, status="Tracking" if acoustic_support else "Predicted",
                       estimated_percent=float(self.percent), rate_percent_per_s=self.rate,
                       reason=("Approximate fill integrated from robust rate consensus; current pitch supported."
                               if acoustic_support else
                               "Extrapolating prior stable rate without current acoustic confirmation."))
