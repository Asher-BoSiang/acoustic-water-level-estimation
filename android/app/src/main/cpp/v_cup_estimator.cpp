#include "estimator.h"
#include <algorithm>
#include <cmath>

// We reuse the same peak detector for both cups. The tapered cup fits r^3 over time.
Estimate Estimator::analyzeVCup(double time, const PitchFrame& peaks, bool active) {
    Estimate row;
    row.time = time;
    row.bottomRadiusRatio = vTracker_.bottomRatio();
    if (active) { lastActive_ = time; row.pitch = peaks.peaks.front().hz; }
    if (rate_ == 0 && onset_ >= 0 && time - lastActive_ > .6) {
        onset_ = activityStart_ = activitySince_ = lastFit_ = lastHistory_ = -1;
        history_.clear();
        vTracker_.reset();
    }
    if (onset_ < 0 && !active && activityStart_ < 0) {
        const double gain = 1 - std::exp(-double(hopSize) / sampleRate_ / 2);
        for (int i = 0; i < bins; ++i)
            background_[i] = (1 - gain) * background_[i] + gain * smoothed_[i] * smoothed_[i];
    }
    if (onset_ < 0) {
        if (active) {
            if (activityStart_ < 0) {
                activityStart_ = std::max(.3, time - double(frameSize) / sampleRate_);
                activitySince_ = time;
            }
            if (time - activitySince_ >= .15) onset_ = activityStart_;
            remember(peaks);
        } else {
            activityStart_ = activitySince_ = -1;
            history_.clear();
        }
        if (onset_ < 0) { row.status = Status::Waiting; return row; }
    }
    remember(active ? peaks : PitchFrame{peaks.time, {}});
    const bool fitted = time - onset_ >= 1.5 && time - lastFit_ >= .25;
    if (fitted) {
        lastFit_ = time;
        vTracker_.update(history_, onset_, time);
    }
    while (!rates_.empty() && time - rates_.front().time > 8) rates_.pop_front();
    const Match observation = active ? vTracker_.observe(peaks, onset_) : Match{};
    const double candidate = vTracker_.rate();
    // Add the rate only after recent audio backs up the fit. Both cup types use this rate pool.
    if (fitted && flatness_ < .6 && vTracker_.ready() && observation.score > 0 && candidate > 0) {
        const auto& fit = *vTracker_.model();
        rates_.push_back({time, candidate, fit.coverage * std::max(0.0, fit.rSquared) * observation.score});
        selectRate(time);
    }
    row.status = vTracker_.model() ? Status::Uncertain : Status::Calibrating;
    if (rate_ <= 0) return row;
    row.rate = rate_;
    // rate_ is our adopted rate in percentage points per second. Count from when the pour began.
    const double percent = rate_ * (time - onset_);
    if (time - lastSupport_ > 3 || !std::isfinite(percent) || percent < 0 || percent > 100) {
        row.status = Status::Uncertain;
        return row;
    }
    const bool supported = observation.score > 0 && candidate > 0 && std::abs(candidate / rate_ - 1) <= .15;
    row.status = supported ? Status::Tracking : Status::Predicted;
    row.percent = percent;
    if (observation.score > 0) row.pitch = observation.pitch;
    row.waterHeightFraction = vTracker_.heightFraction(percent);
    row.bottomRadiusRatio = vTracker_.bottomRatio();
    return row;
}
