#include "estimator.h"

#include <algorithm>
#include <cmath>
#include <map>
#include <numeric>

namespace {
constexpr double backgroundSeconds = 0.3;
constexpr double backgroundMargin = 1.9952623149688795;  // 3 dB in power.
constexpr double fitInterval = 0.25;
constexpr double soundSpeed = 343.0;  // Meters per second.
constexpr double endCorrectionFactor = 0.62;

double quantile(std::vector<double> values, double fraction) {
    const double position = fraction * (values.size() - 1);
    const auto middle = values.begin() + int(position);
    std::nth_element(values.begin(), middle, values.end());
    if (middle + 1 == values.end()) return *middle;
    return *middle + (position - int(position)) *
        (*std::min_element(middle + 1, values.end()) - *middle);
}
}  // namespace

Estimator::Estimator(int sampleRate, double openingRadiusMeters, bool vCup)
    : sampleRate_(sampleRate),
      vCup_(vCup), vTracker_(openingRadiusMeters, 97),
      lowBin_(int(std::ceil(300.0 * frameSize / sampleRate))),
      highBin_(std::min(bins - 1, int(8000.0 * frameSize / sampleRate))),
      smoothing_(std::exp(-double(hopSize) / sampleRate / 0.04)),
      endCorrectionInverse_(4 * endCorrectionFactor * openingRadiusMeters / soundSpeed) {
    const double pi = std::acos(-1.0);
    for (int i = 0; i < frameSize; ++i) {
        window_[i] = 0.5 - 0.5 * std::cos(2 * pi * i / (frameSize - 1));
        windowEnergy_ += window_[i] * window_[i];
        reversed_[i] = reversed_[i / 2] / 2 + (i % 2) * (frameSize / 2);
    }
    for (int i = 0; i < frameSize / 2; ++i) {
        roots_[i] = std::polar(1.0, -2 * pi * i / frameSize);
    }
}

std::optional<Estimate> Estimator::push(int16_t sample) {
    frame_[filled_++] = sample / 32768.0;
    ++samples_;
    if (filled_ < frameSize) return {};
    Estimate row = analyze(double(samples_) / sampleRate_);
    pourFeedback_.finishFrame(row.time, row.status == Status::Tracking);
    row.pouring = pourFeedback_.pouring();
    row.previewConfirmed = pourFeedback_.previewConfirmed();
    row.paused = pourFeedback_.paused();
    // We analyze 2,048 samples at a time and move ahead by 512.
    // The overlap gives us a new spectrum about every 11 ms at 48 kHz.
    std::move(frame_.begin() + hopSize, frame_.end(), frame_.begin());
    filled_ -= hopSize;
    return row;
}

Estimator::Spectrum Estimator::fft() const {
    // Center the signal and taper the frame edges before taking the FFT.
    const double mean = std::accumulate(frame_.begin(), frame_.end(), 0.0) / frameSize;
    std::array<std::complex<double>, frameSize> values;
    for (int i = 0; i < frameSize; ++i) {
        values[reversed_[i]] = (frame_[i] - mean) * window_[i];
    }
    for (int size = 2; size <= frameSize; size *= 2) {
        const int half = size / 2;
        for (int start = 0; start < frameSize; start += size) {
            for (int i = 0; i < half; ++i) {
                auto& left = values[start + i];
                auto& right = values[start + i + half];
                const auto product = roots_[i * frameSize / size] * right;
                right = left - product;
                left += product;
            }
        }
    }
    Spectrum magnitude;
    for (int i = 0; i < bins; ++i) magnitude[i] = std::abs(values[i]);
    return magnitude;
}

PitchFrame Estimator::findPeaks(const Spectrum& magnitude, double time) {
    Spectrum db, rawDb;
    double bandPower = 0, logPower = 0, rawPower = 0;
    for (int i = 0; i < bins; ++i) {
        double& value = smoothed_[i];
        value = firstSpectrum_ ? magnitude[i] : smoothing_ * value + (1 - smoothing_) * magnitude[i];
        const double power = value * value;
        // Keep the extra power only when this frequency is at least 3 dB above the background.
        const double excess = power >= background_[i] * backgroundMargin ? power - background_[i] : 0;
        db[i] = 10 * std::log10(std::max(excess, 1e-24));
        rawDb[i] = 20 * std::log10(std::max(value, 1e-12));
        if (i >= lowBin_ && i <= highBin_) {
            bandPower += excess;
            rawPower += std::max(power, 1e-24);
            logPower += std::log(std::max(power, 1e-24));
        }
    }
    firstSpectrum_ = false;
    const int bandSize = highBin_ - lowBin_ + 1;
    excessDb_ = 10 * std::log10(std::max(2 * bandPower / (frameSize * windowEnergy_), 1e-24));
    flatness_ = std::exp(logPower / bandSize) / (rawPower / bandSize);
    const double maximum = *std::max_element(db.begin() + lowBin_, db.begin() + highBin_ + 1);
    const double floor = quantile({db.begin() + lowBin_, db.begin() + highBin_ + 1}, 0.5);
    const double threshold = std::max(floor + 8, maximum - 25);
    PitchFrame frame{time, {}};

    for (int left = lowBin_; left <= std::min(highBin_, bins - 2); ++left) {
        if (db[left] < threshold || db[left] <= db[left - 1]) continue;
        int right = left;
        while (right + 1 < bins && db[right + 1] == db[left]) ++right;
        const int bin = (left + right) / 2;
        if (right + 1 == bins || db[right + 1] > db[left] || bin > highBin_) continue;

        // Measure how far the peak rises above the valleys around it.
        double leftMin = db[bin], rightMin = db[bin];
        for (int i = left - 1; i >= 0 && db[i] <= db[bin]; --i) leftMin = std::min(leftMin, db[i]);
        for (int i = right + 1; i < bins && db[i] <= db[bin]; ++i) rightMin = std::min(rightMin, db[i]);
        const double prominence = db[bin] - std::max(leftMin, rightMin);
        if (prominence < 4) continue;

        const double curvature = rawDb[bin - 1] - 2 * rawDb[bin] + rawDb[bin + 1];
        const double offset = std::abs(curvature) > 1e-12 ?
            0.5 * (rawDb[bin - 1] - rawDb[bin + 1]) / curvature : 0;
        frame.peaks.push_back({
            (bin + std::clamp(offset, -0.5, 0.5)) * sampleRate_ / frameSize,
            std::pow(10.0, (db[bin] - maximum) / 40) * std::min(prominence / 12, 1.0)
        });
    }
    std::stable_sort(frame.peaks.begin(), frame.peaks.end(), [](const Peak& a, const Peak& b) {
        return a.strength > b.strength;
    });
    if (frame.peaks.size() > 8) frame.peaks.resize(8);
    return frame;
}

void Estimator::remember(PitchFrame frame) {
    const double time = frame.time;
    if (time - lastHistory_ >= 0.04) {
        history_.push_back(std::move(frame));
        lastHistory_ = time;
    }
    while (!history_.empty() && time - history_.front().time > 2.5) history_.pop_front();
}

Estimate Estimator::analyze(double time) {
    Estimate row;
    row.time = time;
    if (vCup_) row.bottomRadiusRatio = vTracker_.bottomRatio();
    const Spectrum magnitude = fft();
    // Start with a quiet 0.3 s so we can learn what the room sounds like at each frequency.
    if (!backgroundReady_) {
        if (time <= backgroundSeconds) {
            Spectrum power;
            for (int i = 0; i < bins; ++i) power[i] = magnitude[i] * magnitude[i];
            backgroundFrames_.push_back(power);
            return row;
        }
        Spectrum noise{};
        if (!backgroundFrames_.empty()) {
            std::vector<double> values;
            for (int i = 0; i < bins; ++i) {
                values.clear();
                for (const Spectrum& power : backgroundFrames_) values.push_back(power[i]);
                noise[i] = quantile(values, 0.8);
            }
            backgroundFrames_.clear();
        }
        for (int i = 0; i < bins; ++i) {
            std::array<double, 5> nearby;
            for (int j = -2; j <= 2; ++j) nearby[j + 2] = noise[std::clamp(i + j, 0, bins - 1)];
            std::nth_element(nearby.begin(), nearby.begin() + 2, nearby.end());
            background_[i] = std::max(noise[i], nearby[2]);
        }
        backgroundReady_ = true;
    }

    PitchFrame peaks = findPeaks(magnitude, time - double(frameSize / 2) / sampleRate_);
    const bool active = excessDb_ >= -60 && !peaks.peaks.empty();
    pourFeedback_.observe(peaks, active);
    if (vCup_) return analyzeVCup(time, peaks, active);
    if (active) row.pitch = peaks.peaks.front().hz;
    if (!model_) {
        if (active) lastActive_ = time;
        if (onset_ >= 0 && time - lastActive_ > 0.6) {
            onset_ = activityStart_ = activitySince_ = lastFit_ = lastHistory_ = -1;
            history_.clear();
            tracker_ = PitchTracker{};
        }
        if (onset_ < 0 && !active && activityStart_ < 0) {
            const double gain = 1 - std::exp(-double(hopSize) / sampleRate_ / 2);
            for (int i = 0; i < bins; ++i) {
                background_[i] = (1 - gain) * background_[i] + gain * smoothed_[i] * smoothed_[i];
            }
        }
    }

    if (onset_ < 0) {
        if (active) {
            if (activityStart_ < 0) {
                activityStart_ = std::max(backgroundSeconds, time - double(frameSize) / sampleRate_);
                activitySince_ = time;
            }
            if (time - activitySince_ >= 0.15) onset_ = activityStart_;
            remember(peaks);
        } else {
            activityStart_ = activitySince_ = -1;
            history_.clear();
        }
        if (onset_ < 0) {
            row.status = Status::Waiting;
            return row;
        }
    }

    remember(active ? peaks : PitchFrame{peaks.time, {}});
    const bool fitted = time - onset_ >= 1.5 && time - lastFit_ >= fitInterval;
    if (fitted) {
        lastFit_ = time;
        tracker_.update(history_, onset_, time);
    }
    const Track* track = tracker_.active();
    if (fitted && tracker_.ready() && track) {
        const Model fundamental = fundamentalModel(track->model, history_, onset_);
        if (!model_ || previousTrackId_ != track->id ||
            std::abs(fundamental.intercept / model_->intercept - 1) > 0.25) recentInverse_.clear();
        model_ = fundamental;
        previousTrackId_ = track->id;
    }
    row.status = Status::Calibrating;
    if (model_) {
        const double rate = fillRate(*model_);
        if (rate > 0) row.rate = rate;
        const Match match = active && tracker_.ready() ? support(*model_, peaks, onset_) : Match{};
        if (match.score > 0) {
            row.pitch = match.pitch;
            recentInverse_.push_back(1 / match.pitch);
            if (recentInverse_.size() > 5) recentInverse_.pop_front();
            const double inverse = quantile({recentInverse_.begin(), recentInverse_.end()}, 0.5);
            const double emptyAir = model_->intercept - endCorrectionInverse_;
            const double acoustic = emptyAir > 0 ? 100 * (model_->intercept - inverse) / emptyAir : -1;
            const double percent = rate * (time - onset_);
            if (rate > 0 && percent <= 100 && acoustic >= -5 && acoustic <= 105) {
                row.status = Status::Tracking;
                row.percent = percent;
            } else {
                row.status = Status::Uncertain;
            }
        } else {
            recentInverse_.clear();
            row.status = active && !tracker_.ready() ? Status::Recalibrating : Status::Uncertain;
        }
    }
    updateRate(row, fitted);
    return row;
}

double Estimator::fillRate(const Model& fundamental) const {
    // The cylinder fit is in 1/f units. Taking out the rim correction gives us
    // the part of the intercept that represents the empty air gap.
    const double emptyAir = fundamental.intercept - endCorrectionInverse_;
    return emptyAir > 0 ? -100 * fundamental.slope / emptyAir : 0;
}

void Estimator::updateRate(Estimate& row, bool fitted) {
    while (!rates_.empty() && row.time - rates_.front().time > 8) rates_.pop_front();
    bool added = false;
    if (fitted && flatness_ < 0.6) {
        for (const Track& track : tracker_.tracks()) {
            if (track.validated < 0.5 || row.time - track.lastFit > fitInterval) continue;
            int count = 0, matches = 0;
            double total = 0;
            for (const PitchFrame& frame : history_) {
                if (frame.time < row.time - 0.3) continue;
                const double score = support(track.model, frame, onset_).score;
                ++count;
                matches += score > 0;
                total += score;
            }
            if (count == 0 || 2 * matches < count) continue;
            const double rate = fillRate(fundamentalModel(track.model, history_, onset_));
            if (rate <= 0 || rate * (row.time - onset_) > 100) continue;
            const double quality = track.model.coverage * std::max(0.0, track.model.rSquared) *
                                   std::min(1.0, total / count);
            rates_.push_back({row.time, rate, quality});
            added = true;
        }
    }
    if (added) selectRate(row.time);
    if (rate_ == 0) {
        if (row.percent) {
            row.percent.reset();
            row.status = Status::Calibrating;
        }
        return;
    }

    const bool supported = row.status == Status::Tracking && row.rate &&
                           std::abs(*row.rate / rate_ - 1) <= 0.15;
    row.rate = rate_;
    const double percent = rate_ * (row.time - onset_);
    if (row.time - lastSupport_ > 3 || percent < 0 || percent > 100) {
        row.percent.reset();
        row.status = Status::Uncertain;
    } else {
        row.percent = percent;
        row.status = supported ? Status::Tracking : Status::Predicted;
    }
}

void Estimator::selectRate(double now) {
    std::vector<RateSample> sorted(rates_.begin(), rates_.end());
    std::stable_sort(sorted.begin(), sorted.end(), [](const RateSample& a, const RateSample& b) {
        return a.rate < b.rate;
    });
    std::vector<RateSample> groups;
    // Group nearby rates. Within each group, keep only the strongest sample per
    // fitting interval so several candidates from one fit count as one piece of evidence.
    for (size_t start = 0, end = 0; start < sorted.size(); start = end) {
        end = start + 1;
        while (end < sorted.size()) {
            const double median = (sorted[(start + end - 1) / 2].rate + sorted[(start + end) / 2].rate) / 2;
            if (sorted[end].rate / median > 1.15) break;
            ++end;
        }
        std::map<int, RateSample> buckets;
        for (size_t i = start; i < end; ++i) {
            RateSample sample = sorted[i];
            sample.weight *= std::exp(-(now - sample.time) / 3);
            const int bucket = int((sample.time + 1e-8) / fitInterval);
            auto existing = buckets.find(bucket);
            if (existing == buckets.end() || sample.weight > existing->second.weight) {
                buckets[bucket] = sample;
            }
        }
        if (buckets.size() < 4) continue;
        const double oldest = buckets.begin()->second.time;
        const double newest = buckets.rbegin()->second.time;
        if (newest - oldest < 0.75 || now - newest > 0.4) continue;
        std::vector<RateSample> values;
        double total = 0;
        for (const auto& entry : buckets) {
            values.push_back(entry.second);
            total += entry.second.weight;
        }
        std::stable_sort(values.begin(), values.end(), [](const RateSample& a, const RateSample& b) {
            return a.rate < b.rate;
        });
        double sum = 0;
        for (const RateSample& sample : values) {
            sum += sample.weight;
            if (sum < total / 2) continue;
            groups.push_back({now, sample.rate, total});
            break;
        }
    }
    if (groups.empty()) return;

    const auto best = std::max_element(groups.begin(), groups.end(), [](const RateSample& a, const RateSample& b) {
        return a.weight < b.weight;
    });
    const RateSample* selected = &*best;
    if (selectedRate_ > 0) {
        const auto distance = [&](const RateSample& sample) { return std::abs(sample.rate / selectedRate_ - 1); };
        const auto closest = std::min_element(groups.begin(), groups.end(), [&](const RateSample& a, const RateSample& b) {
            return distance(a) < distance(b);
        });
        const RateSample* current = distance(*closest) <= 0.2 ? &*closest : nullptr;
        selected = current;
        if (!current || (std::abs(best->rate / current->rate - 1) > 0.15 &&
                         best->weight > 1.15 * current->weight)) {
            if (pendingRate_ == 0 || std::abs(best->rate / pendingRate_ - 1) > 0.15) {
                pendingRate_ = best->rate;
                pendingSince_ = now;
            } else if (now - pendingSince_ >= 1) {
                selected = &*best;
                pendingRate_ = 0;
            }
        } else {
            pendingRate_ = 0;
        }
    }
    if (selected) {
        // Ease toward the supported rate so a new fit doesn't make the display jump.
        rate_ = rate_ == 0 ? selected->rate : 0.8 * rate_ + 0.2 * selected->rate;
        selectedRate_ = selected->rate;
        lastSupport_ = now;
    }
}
