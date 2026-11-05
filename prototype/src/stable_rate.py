"""Causal, quality-weighted rate clusters and gradual present-level correction."""

from collections import deque
from dataclasses import replace
import numpy as np


class StableRate:
    def __init__(self, window_s=8.0, hold_s=3.0):
        self.window_s, self.hold_s = window_s, hold_s
        self.samples = deque()
        self.revision = None
        self.rate = self.percent = self.last_time = self.last_support = None
        self.pending_rate = self.pending_since = None
        self.group_count = 0
        self.selected_rate = None

    def groups(self, now):
        clusters = []
        for sample in sorted(self.samples, key=lambda s: s[1]):
            if not clusters or sample[1] / np.median([s[1] for s in clusters[-1]]) > 1.15:
                clusters.append([])
            clusters[-1].append(sample)
        result = []
        for cluster in clusters:
            # Correlated candidates in the same quarter-second get only one vote.
            buckets = {}
            for t, rate, quality, source in cluster:
                key = int((t + 1e-8) / 0.25)
                weight = quality * np.exp(-(now-t)/3.0)
                if key not in buckets or weight > buckets[key][2]:
                    buckets[key] = (t, rate, weight)
            values = list(buckets.values())
            if len(values) < 4 or max(v[0] for v in values)-min(v[0] for v in values) < 0.75:
                continue
            if now - max(v[0] for v in values) > 0.4:
                continue
            ordered = sorted(values, key=lambda v: v[1])
            weights = np.array([v[2] for v in ordered])
            median = ordered[np.searchsorted(np.cumsum(weights), weights.sum()/2)][1]
            result.append((median, float(weights.sum())))
        return result

    def process(self, row, candidates=None):
        now = row.time_s
        while self.samples and now-self.samples[0][0] > self.window_s:
            self.samples.popleft()
        fresh = candidates is not None and bool(candidates)
        if candidates is None:
            fresh = row.status == "Tracking" and row.model_revision != self.revision
            candidates = [(row.rate_percent_per_s, 1.0, row.model_id)] if fresh else []
            if fresh:
                self.revision = row.model_revision
        for rate, quality, source in candidates:
            if rate is not None and np.isfinite(rate) and rate > 0 and np.isfinite(quality) and quality > 0:
                self.samples.append((now, float(rate), min(float(quality), 1.0), source))
        groups = self.groups(now) if fresh else []
        if fresh:
            self.group_count = len(groups)
        if groups:
            best = max(groups, key=lambda g: g[1])
            current = min(groups, key=lambda g: abs(g[0]/self.selected_rate-1)) if self.selected_rate else None
            if current and abs(current[0]/self.selected_rate-1) > 0.20:
                current = None
            selected = current
            if self.rate is None:
                selected = best
            elif current is None or (abs(best[0]/current[0]-1) > 0.15 and best[1] > 1.15*current[1]):
                if self.pending_rate is None or abs(best[0]/self.pending_rate-1) > 0.15:
                    self.pending_rate, self.pending_since = best[0], now
                elif now-self.pending_since >= 1.0:
                    selected = best
                    self.pending_rate = self.pending_since = None
            else:
                self.pending_rate = self.pending_since = None
            if selected:
                self.rate = selected[0] if self.rate is None else 0.8*self.rate+0.2*selected[0]
                self.selected_rate = selected[0]
                self.last_support = now
        if self.rate is None:
            if row.estimated_percent is not None:
                return replace(row, status="Calibrating", estimated_percent=None,
                               reason="Waiting for time-supported rate clusters.")
            return row
        dt = 0 if self.last_time is None else now-self.last_time
        target = self.rate*(now-row.onset_s)
        if self.percent is None:
            self.percent = target
        else:
            self.percent += self.rate*dt
            # Correct only the present state, without revising emitted rows.
            if now-self.last_support <= 0.4:
                correction = (target-self.percent)*(1-np.exp(-dt/2.0))
                self.percent += float(np.clip(correction, -2*self.rate*dt, 2*self.rate*dt))
        self.last_time = now
        metadata = dict(rate_percent_per_s=self.rate, rate_pool_groups=self.group_count)
        if now-self.last_support > self.hold_s or not 0 <= self.percent <= 100:
            return replace(row, status="Uncertain", estimated_percent=None, **metadata,
                           reason="Rate support expired or approximation outside 0-100%; withheld.")
        acoustic_support = (row.status == "Tracking" and row.rate_percent_per_s is not None
                            and abs(row.rate_percent_per_s/self.rate-1) <= 0.15)
        return replace(row, status="Tracking" if acoustic_support else "Predicted",
                       estimated_percent=float(self.percent), **metadata,
                       reason=("Approximate fill from weighted rate pool with present-state correction."
                               if acoustic_support else "Extrapolated rate-pool estimate; selected pitch not confirmed."))
