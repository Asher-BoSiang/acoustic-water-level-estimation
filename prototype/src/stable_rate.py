#smooth the rate -> rate*100% get percentage
"""Group similar rates and estimate the current level."""
from collections import deque
from dataclasses import replace
import numpy as np

class StableRate:

    def __init__(self, window_s=8.0, hold_s=3.0):
        (self.window_s, self.hold_s) = (window_s, hold_s)
        self.samples = deque()
        self.rate = self.last_support = None
        self.pending_rate = self.pending_since = None
        self.selected_rate = None

    def groups(self, now):
        clusters = []
        for sample in sorted(self.samples, key=lambda s: s[1]):
            if not clusters or sample[1] / np.median([s[1] for s in clusters[-1]]) > 1.15:
                clusters.append([])
            clusters[-1].append(sample)
        result = []
        for cluster in clusters:
            buckets = {}
            for t, rate, quality in cluster:
                key = int((t + 1e-08) / 0.25)
                #速率池的時間衰減權重 how we chage the weight of a sample based on how long ago it was received
                weight = quality * np.exp(-(now - t) / 3.0)
                if key not in buckets or weight > buckets[key][2]:
                    buckets[key] = (t, rate, weight)
            values = list(buckets.values())
            if len(values) < 4 or max((v[0] for v in values)) - min((v[0] for v in values)) < 0.75:
                continue
            if now - max((v[0] for v in values)) > 0.4:
                continue
            ordered = sorted(values, key=lambda v: v[1])
            weights = np.array([v[2] for v in ordered])
            median = ordered[np.searchsorted(np.cumsum(weights), weights.sum() / 2)][1]
            result.append((median, float(weights.sum())))
        return result

    def process(self, row, candidates):
        now = row.time_s
        while self.samples and now - self.samples[0][0] > self.window_s:
            self.samples.popleft()
        self.samples.extend((now, float(rate), float(quality)) for rate, quality in candidates)
        groups = self.groups(now) if candidates else []
        if groups:
            best = max(groups, key=lambda g: g[1])
            current = min(groups, key=lambda g: abs(g[0] / self.selected_rate - 1)) if self.selected_rate else None
            if current and abs(current[0] / self.selected_rate - 1) > 0.2:
                current = None
            selected = current
            if self.rate is None:
                selected = best
            elif current is None or (abs(best[0] / current[0] - 1) > 0.15 and best[1] > 1.15 * current[1]):
                if self.pending_rate is None or abs(best[0] / self.pending_rate - 1) > 0.15:
                    (self.pending_rate, self.pending_since) = (best[0], now)
                elif now - self.pending_since >= 1.0:
                    selected = best
                    self.pending_rate = self.pending_since = None
            else:
                self.pending_rate = self.pending_since = None
            if selected:
                #to smooth the rate, we use a weighted average of the old rate and the selected rate. The formula is r_new = 0.8 * r_old + 0.2 * r_selected. This helps to reduce sudden changes in the estimated rate and provides a more stable estimate over time.
                #r_new = 0.8 * r_old + 0.2 * r_selected to smooth the rate
                self.rate = selected[0] if self.rate is None else 0.8 * self.rate + 0.2 * selected[0]
                self.selected_rate = selected[0]
                self.last_support = now
        if self.rate is None:
            if row.estimated_percent is not None:
                return replace(row, status='Calibrating', estimated_percent=None)
            return row
        #final percent estimate based on the current rate and the time since the last onset. If the time since the last support is greater than the hold time or if the estimated percent is outside the range of 0 to 100, we return an 'Uncertain' status. Otherwise, we check if there is acoustic support for the current estimate and return a 'Tracking' or 'Predicted' status accordingly.
        percent = self.rate * (now - row.onset_s) #%=r*delta t
        if now - self.last_support > self.hold_s or not 0 <= percent <= 100:
            return replace(row, status='Uncertain', estimated_percent=None, rate_percent_per_s=self.rate)
        acoustic_support = row.status == 'Tracking' and row.rate_percent_per_s is not None and (abs(row.rate_percent_per_s / self.rate - 1) <= 0.15)
        return replace(row, status='Tracking' if acoustic_support else 'Predicted', estimated_percent=float(percent), rate_percent_per_s=self.rate)
