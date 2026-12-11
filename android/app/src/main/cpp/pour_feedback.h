#pragma once

#include "pitch_tracking.h"

#include <algorithm>
#include <array>
#include <cmath>

// We track whether water is still pouring separately from the fill estimate.
class PourFeedback {
public:
    void observe(const PitchFrame& frame, bool active) {
        active_ = active;
        recentRise_ = false;
        if (!active) return;

        // Follow the same peak across frames. The preview needs about a quarter
        // second of rising pitch before the water starts to move.
        std::array<bool, 8> used{};
        const std::size_t count = std::min(used.size(), frame.peaks.size());
        for (auto& ridge : ridges_) {
            if (!ridge.points.empty() && frame.time - ridge.points.back().time > .045) ridge = {};
            if (ridge.points.empty()) continue;
            const double previous = ridge.points.back().hz;
            double distance = std::max(9.0, previous * .035);
            std::size_t best = count;
            for (std::size_t i = 0; i < count; ++i) {
                const double change = std::abs(frame.peaks[i].hz - previous);
                if (!used[i] && change < distance) {
                    best = i;
                    distance = change;
                }
            }
            if (best == count) continue;
            used[best] = true;
            ridge.points.push_back({frame.time, frame.peaks[best].hz});
            while (ridge.points.size() > 1 && frame.time - ridge.points[1].time >= .25)
                ridge.points.pop_front();
            if (rising(ridge.points)) {
                ridge.lastRise = frame.time;
                previewConfirmed_ = true;
            }
            if (frame.time - ridge.lastRise <= .20) recentRise_ = true;
        }
        for (auto& ridge : ridges_) {
            if (!ridge.points.empty()) continue;
            for (std::size_t i = 0; i < count; ++i) {
                if (used[i]) continue;
                used[i] = true;
                ridge.points.push_back({frame.time, frame.peaks[i].hz});
                break;
            }
        }
    }

    void finishFrame(double time, bool tracking) {
        pouring_ = !paused_ && active_ && (tracking || recentRise_);
        if (pouring_) lastPour_ = time;
        // After a pour begins, wait one second without enough pouring evidence before pausing.
        else if (lastPour_ >= 0 && time - lastPour_ >= 1.0) paused_ = true;
    }

    bool pouring() const { return pouring_; }
    bool previewConfirmed() const { return previewConfirmed_; }
    bool paused() const { return paused_; }

private:
    struct Point { double time, hz; };
    struct Ridge {
        std::deque<Point> points;
        double lastRise = -10;
    };

    static bool rising(const std::deque<Point>& points) {
        if (points.size() < 6 || points.back().time - points.front().time < .25) return false;
        const std::size_t n = points.size(), span = std::max<std::size_t>(1, n / 5);
        double start = 0, middle = 0, end = 0;
        for (std::size_t i = 0; i < span; ++i) {
            start += points[i].hz;
            middle += points[(n - span) / 2 + i].hz;
            end += points[n - span + i].hz;
        }
        start /= span;
        middle /= span;
        end /= span;
        const double change = end - start;
        return change >= std::max(2.5, start * .006) &&
               middle - start >= .18 * change && end - middle >= .18 * change;
    }

    std::array<Ridge, 3> ridges_;
    double lastPour_ = -1;
    bool active_ = false;
    bool recentRise_ = false;
    bool pouring_ = false;
    bool previewConfirmed_ = false;
    bool paused_ = false;
};
