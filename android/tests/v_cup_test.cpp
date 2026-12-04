#include "estimator.h"
#include "v_cup_model.h"
#include <cmath>
#include <cstdlib>
#include <iostream>

namespace {
const double pi = std::acos(-1.0), k = std::tan(7 * pi / 180);
constexpr double radius = .05, height = .15;
const double bottom = radius - k * height;
const double a = bottom * bottom * bottom, full = radius * radius * radius;
double hz(double fraction) {
    const double waterRadius = std::cbrt(a + (full - a) * fraction);
    const double air = (radius - waterRadius) / k;
    return 343 / (4 * (air + .62 * radius));
}
void check(bool ok, const char* message) {
    if (!ok) { std::cerr << message << '\n'; std::exit(1); }
}
PitchFrame frame(double t) { return {t, {{hz(.1 * t), 1}, {3 * hz(.1 * t), .8}}}; }
}

int main() {
    VCupTracker tracker;
    for (double p : {.0, .2, .4, .8}) {
        const double z = tracker.transformed(hz(p));
        check(std::abs(z - (a + (full - a) * p)) < 1e-12, "Radius-cubed transform must match geometry");
    }
    std::deque<PitchFrame> history;
    for (int step = 1; step <= 160; ++step) {
        double t = step * .05;
        history.push_back(frame(t));
        while (t - history.front().time > 2.5) history.pop_front();
        if (step % 5 == 0 && t >= 1.5) tracker.update(history, 0, t);
    }
    check(tracker.ready(), "V-cup tracker must confirm an ideal frustum signal");
    check(std::abs(tracker.rate() - 10) < .15, "V-cup fit must recover constant volume rate");
    check(std::abs(tracker.model()->intercept - a) < 1e-7, "Fit must recover bottom radius cubed");
    check(tracker.observe(frame(8), 0).score > 0, "V-cup predicted pitch must match observations");
    check(tracker.heightFraction(50) > .5, "Half volume in a widening cup is above half height");
    check(std::abs(tracker.heightFraction(100) - 1) < 1e-9, "Full volume must reach the rim");
    check(std::abs(tracker.heightFraction(0)) < 1e-9, "Zero volume must be at the bottom");

    VCupTracker stale;
    std::deque<PitchFrame> old;
    for (int i = 1; i <= 30; ++i) old.push_back(frame(i * .05));
    for (double now : {1.5, 1.75, 2.0, 2.25}) stale.update(old, 0, now);
    check(!stale.ready(), "Reusing old frames must not validate a V-cup model");
    tracker.reset(); check(!tracker.ready() && !tracker.model(), "Reset must remove the V-cup fit");

    constexpr int sr = 48000;
    Estimator estimator(sr, radius, true);
    double phase = 0;
    int tracked = 0;
    bool nearFull = false;
    for (int i = 0; i < int(10.7 * sr); ++i) {
        double t = double(i) / sr;
        double signal = .025 * std::sin(2 * pi * 350 * t);
        if (t >= 1) {
            phase += 2 * pi * hz(.1 * (t - 1)) / sr;
            signal += .12 * std::sin(phase) + .07 * std::sin(3 * phase);
        }
        auto row = estimator.push(int16_t(std::round(signal * 32768)));
        if (!row) continue;
        if (row->time < 2.5) check(!row->percent, "Do not display a V-cup fill before calibration");
        if (row->status == Status::Tracking) {
            ++tracked;
            check(row->rate && std::abs(*row->rate - 10) < 1.2, "V-cup pipeline rate must match synthetic volume flow");
            check(row->percent && std::abs(*row->percent - 10 * (row->time - 1)) < 5,
                  "V-cup pipeline must estimate capacity, not height fraction");
            if (*row->percent >= 90) nearFull = true;
        }
    }
    check(tracked > 50 && nearFull, "V-cup pipeline must track through the 90 percent threshold");
    Estimator quiet(sr, radius, true);
    for (int i = 0; i < sr; ++i) if (auto row = quiet.push(0)) check(!row->percent, "Silence must not report fill");
    std::cout << "V-cup geometry, fitting, fresh evidence, reset, and audio pipeline passed\n";
}
