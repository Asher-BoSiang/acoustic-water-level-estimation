#include "estimator.h"

#include <cmath>
#include <cstdlib>
#include <iostream>
#include <vector>

namespace {
constexpr int sampleRate = 48000;
const double pi = std::acos(-1.0);

void check(bool condition, const char* message) {
    if (condition) return;
    std::cerr << message << '\n';
    std::exit(1);
}

std::vector<int16_t> signal(bool pouring) {
    std::vector<int16_t> audio;
    double phase = 0;
    for (int i = 0; i < 9 * sampleRate; ++i) {
        const double time = double(i) / sampleRate;
        double value = 0.04 * std::sin(2 * pi * 350 * time);
        if (pouring && time >= 1 && time < 5) {
            phase += 2 * pi * 700 / (1 - 0.1 * (time - 1)) / sampleRate;
            value += 0.08 * std::sin(phase) + 0.15 * std::sin(3 * phase);
        }
        audio.push_back(int16_t(std::round(value * 32768)));
    }
    return audio;
}

std::vector<Estimate> run(const std::vector<int16_t>& audio, size_t count) {
    Estimator estimator(sampleRate);
    std::vector<Estimate> rows;
    for (size_t i = 0; i < count; ++i) {
        if (auto estimate = estimator.push(audio[i])) rows.push_back(*estimate);
    }
    return rows;
}
}  // namespace

int main() {
    const auto background = signal(false);
    check(run(background, 2047).empty(), "An incomplete frame should not emit a result");
    const auto quiet = run(background, background.size());
    check(quiet.front().time == 2048.0 / sampleRate, "Frame timestamp must use received samples");
    for (const Estimate& row : quiet) {
        check(row.status == (row.time <= 0.3 ? Status::Background : Status::Waiting),
              "The background tone should be removed");
        check(!row.percent && !row.pitch, "Background must not produce a fill or frequency");
    }

    auto audio = signal(true);
    const auto rows = run(audio, audio.size());
    bool tracked = false, predicted = false, expired = false;
    for (const Estimate& row : rows) {
        if (row.time < 3) check(!row.percent, "Fill must wait for rate calibration");
        if (row.status == Status::Tracking && row.time < 5) {
            tracked = true;
            check(row.pitch.has_value(), "Tracking should report a pitch");
            check(row.rate && std::abs(*row.rate - 10) < 0.6, "Rate should follow the synthetic pour");
            check(row.percent && std::abs(*row.percent - 10 * (row.time - 1)) < 2,
                  "Fill should follow the synthetic pour");
        }
        if (row.time > 5.4 && row.status == Status::Predicted) predicted = true;
        if (row.time > 8.5) {
            expired = true;
            check(row.status == Status::Uncertain && !row.percent, "Prediction should expire");
        }
    }
    check(tracked && predicted && expired, "Expected tracking, a short prediction, and expiry");

    const size_t cut = 4 * sampleRate + 181;
    const auto prefix = run(audio, cut);
    check(prefix.back().percent.has_value(), "Prefix should include a live estimate");
    for (size_t i = cut; i < audio.size(); ++i) audio[i] = 0;
    const auto differentFuture = run(audio, audio.size());
    for (size_t i = 0; i < prefix.size(); ++i) {
        const Estimate& a = rows[i];
        for (const Estimate* b : {&prefix[i], &differentFuture[i]}) {
            check(a.time == b->time && a.status == b->status && a.pitch == b->pitch &&
                      a.rate == b->rate && a.percent == b->percent,
                  "Future audio must not change earlier estimates");
        }
    }
}
