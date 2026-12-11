#include "estimator.h"

#include <cmath>
#include <cstdlib>
#include <iostream>
#include <vector>

namespace {
constexpr int sampleRate = 48000;
constexpr double cupHeight = 0.12;
constexpr double testRate = 0.10;
const double pi = std::acos(-1.0);

void check(bool condition, const char* message) {
    if (condition) return;
    std::cerr << message << '\n';
    std::exit(1);
}

std::vector<int16_t> signal(bool pouring, bool harmonic = true) {
    std::vector<int16_t> audio;
    double phase = 0;
    for (int i = 0; i < 9 * sampleRate; ++i) {
        const double time = double(i) / sampleRate;
        double value = 0.04 * std::sin(2 * pi * 350 * time);
        if (pouring && time >= 1 && time < 5) {
            const double air = cupHeight * (1 - testRate * (time - 1));
            const double pitch = 343.0 / (4 * (air + 0.031));
            phase += 2 * pi * pitch / sampleRate;
            value += 0.08 * std::sin(phase);
            if (harmonic) value += 0.15 * std::sin(3 * phase);
        }
        audio.push_back(int16_t(std::round(value * 32768)));
    }
    return audio;
}

std::vector<Estimate> run(const std::vector<int16_t>& audio, size_t count,
                          double radius = 0.05) {
    Estimator estimator(sampleRate, radius);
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
        check(!row.previewConfirmed && !row.paused && !row.reachesCompletion(),
              "Silence must neither start the preview nor end an unstarted pour");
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
    check(rows.back().paused, "An interrupted pour should become paused");

    PourFeedback feedback;
    const auto observe = [&](double time, double hz, bool active) {
        feedback.observe(PitchFrame{time, {{hz, 1.0}}}, active);
        feedback.finishFrame(time, false);
    };
    for (int i = 0; i <= 50; ++i) observe(i * .01, 500, true);
    check(!feedback.previewConfirmed(), "A steady tone is not an upward ridge");
    for (int i = 0; i <= 24; ++i) observe(1 + i * .01, 600 + i, true);
    check(!feedback.previewConfirmed(), "Preview requires roughly a quarter second of coherent rise");
    observe(1.26, 626, true);
    check(feedback.previewConfirmed() && feedback.pouring(), "A rising ridge should start the preview");
    Estimate threshold;
    threshold.percent = 90;
    threshold.pouring = feedback.pouring();
    check(threshold.reachesCompletion(), "An active pour should complete immediately at 90 percent");
    observe(1.30, 626, false);
    threshold.pouring = feedback.pouring();
    check(!feedback.paused() && !threshold.reachesCompletion(),
          "Even before pause, a silent prediction cannot complete");
    observe(2.27, 626, false);
    check(feedback.paused(), "One second without pouring should pause");
    feedback.observe(PitchFrame{2.4, {{650, 1.0}}}, true);
    feedback.finishFrame(2.4, true);
    check(feedback.paused() && !feedback.pouring(), "Paused trials require a restart");

    const auto tone = signal(true, false);
    const size_t testEnd = 4 * sampleRate;
    const Estimate corrected = run(tone, testEnd).back();
    const Estimate uncorrected = run(tone, testEnd, 0).back();
    check(corrected.rate && std::abs(*corrected.rate - 10) < 0.6,
          "The fundamental alone should give the corrected rate");
    check(uncorrected.rate && std::abs(*uncorrected.rate - 10 * cupHeight / (cupHeight + 0.031)) < 0.6,
          "Zero radius should give the uncorrected rate");
    check(corrected.percent && uncorrected.percent && *corrected.percent > *uncorrected.percent,
          "The correction should increase the estimated fill");
    const Estimate invalidCup = run(tone, testEnd, 1).back();
    check(invalidCup.status == Status::Uncertain && !invalidCup.percent && !invalidCup.rate,
          "A nonpositive empty air column should not produce a fill or rate");

    std::deque<PitchFrame> oddHarmonics(12, PitchFrame{1, {{1800, 1}}});
    for (size_t i = 0; i < 4; ++i) oddHarmonics[i].peaks.push_back({3000, 0.7});
    const Model fundamental = fundamentalModel({1.0 / 1800, -0.00001}, oddHarmonics, 1);
    check(std::abs(1 / fundamental.intercept - 600) < 1e-8,
          "The third and fifth harmonics should resolve the fundamental");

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
