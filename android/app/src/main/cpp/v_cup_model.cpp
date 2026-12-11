#include "v_cup_model.h"
#include <algorithm>
#include <array>
#include <cmath>
#include <limits>

namespace {
constexpr double c = 343.0, beta = 0.62, tolerance = 0.06;
constexpr std::array<double, 3> harmonics{1, 3, 5};
constexpr std::array<double, 3> harmonicWeights{1, 0.8, 0.65};
constexpr double epsilon = 1e-9;
}

// A 97-degree inside angle gives a wall tilt of 7 degrees, so k = tan(7 degrees).
VCupTracker::VCupTracker(double radius, double angle)
    : radius_(radius), taper_(std::tan((angle - 90) * std::acos(-1.0) / 180)),
      fullCube_(radius * radius * radius) {}

double VCupTracker::transformed(double hz) const {
    if (!(hz > 0) || !(taper_ > 0) || !(radius_ > 0)) return -1;
    // Pitch gives the air gap L. Going down by L from the rim reduces the radius by k * L.
    const double waterRadius = radius_ - taper_ * (c / (4 * hz) - beta * radius_);
    // Volume is proportional to r^3 - r_b^3, so r^3 should rise in a line during a steady pour.
    return waterRadius > 0 ? waterRadius * waterRadius * waterRadius : -1;
}

double VCupTracker::frequency(const VCupFit& m, double elapsed) const {
    // A + B * elapsed predicts r^3. Work backward to the pitch we expect to hear.
    const double cube = m.intercept + m.slope * elapsed;
    if (cube <= 0) return 0;
    const double effectiveAir = (radius_ - std::cbrt(cube)) / taper_ + beta * radius_;
    return effectiveAir > 0 ? c / (4 * effectiveAir) : 0;
}

Match VCupTracker::match(const VCupFit& m, const PitchFrame& frame, double onset) const {
    const double expected = frequency(m, frame.time - onset);
    if (expected <= 0) return {};
    Match best;
    for (const Peak& peak : frame.peaks) {
        for (size_t h = 0; h < harmonics.size(); ++h) {
            const double hz = peak.hz / harmonics[h];
            const double error = std::abs(hz / expected - 1);
            if (hz < 300 || hz > 8000 || error > tolerance) continue;
            const double weight = peak.strength * harmonicWeights[h] *
                                  (1 - std::pow(error / tolerance, 2));
            if (weight > best.score) best = {weight, hz};
        }
    }
    return best;
}

std::optional<VCupFit> VCupTracker::fit(const std::deque<PitchFrame>& frames, double onset) const {
    if (frames.size() < 20 || frames.back().time - frames.front().time < 1.2) return {};
    // A estimates the bottom radius cubed. Use it to check the cup height and fill rate.
    const auto plausible = [&](const VCupFit& m) {
        const double bottom = std::cbrt(m.intercept);
        const double height = (radius_ - bottom) / taper_;
        const double rate = 100 * m.slope / (fullCube_ - m.intercept);
        return std::isfinite(rate) && m.intercept > 0 && m.intercept < fullCube_ &&
               height >= 0.03 && height <= 0.60 && rate > 0.5 && rate < 60 &&
               m.intercept + m.slope * (frames.back().time - onset) < fullCube_ * 1.05;
    };
    const auto values = [&](const PitchFrame& f) {
        std::vector<double> cubes;
        for (const Peak& p : f.peaks) for (double harmonic : harmonics) {
            const double hz = p.hz / harmonic;
            const double z = transformed(hz);
            if (hz >= 300 && hz <= 8000 && z > 0 && z < fullCube_) cubes.push_back(z);
        }
        return cubes;
    };
    std::vector<VCupFit> seeds;
    if (model_) seeds.push_back(*model_);
    const size_t n = frames.size();
    for (size_t early : {size_t(0), n / 8, n / 4}) {
        for (size_t late : {3 * n / 4, 7 * n / 8, n - 1}) {
            const double dt = frames[late].time - frames[early].time;
            if (dt <= 0) continue;
            for (double z0 : values(frames[early])) for (double z1 : values(frames[late])) {
                VCupFit m;
                m.slope = (z1 - z0) / dt;
                m.intercept = z0 - m.slope * (frames[early].time - onset);
                if (plausible(m)) seeds.push_back(m);
            }
        }
    }
    const auto score = [&](const VCupFit& m) {
        double total = 0;
        for (const PitchFrame& f : frames) total += match(m, f, onset).score;
        return total / frames.size();
    };
    std::vector<std::pair<double, VCupFit>> ranked;
    for (const VCupFit& m : seeds) ranked.push_back({score(m), m});
    std::stable_sort(ranked.begin(), ranked.end(), [](const auto& a, const auto& b) { return a.first > b.first; });
    if (ranked.size() > 24) ranked.resize(24);
    std::optional<VCupFit> best;
    for (const auto& seed : ranked) {
        VCupFit m = seed.second;
        bool valid = true;
        for (int pass = 0; pass < 3; ++pass) {
            double w = 0, x = 0, y = 0, xx = 0, xy = 0;
            int count = 0;
            for (const PitchFrame& f : frames) {
                const Match p = match(m, f, onset);
                if (p.score <= 0) continue;
                const double t = f.time - onset, z = transformed(p.pitch);
                if (z <= 0) continue;
                w += p.score; x += p.score * t; y += p.score * z;
                xx += p.score * t * t; xy += p.score * t * z;
                ++count;
            }
            const double denom = w * xx - x * x;
            if (count < 15 || denom <= 1e-15) { valid = false; break; }
            m.slope = (w * xy - x * y) / denom;
            m.intercept = (y - m.slope * x) / w;
            if (!plausible(m)) { valid = false; break; }
        }
        if (!valid) continue;
        double sum = 0, variance = 0, error = 0, relative = 0;
        int count = 0, recent = 0, recentMatches = 0;
        for (const PitchFrame& f : frames) {
            if (f.time >= frames.back().time - .5) ++recent;
            const Match p = match(m, f, onset);
            if (p.score > 0) { ++count; sum += transformed(p.pitch); }
        }
        if (count < 15) continue;
        const double mean = sum / count;
        for (const PitchFrame& f : frames) {
            const Match p = match(m, f, onset);
            if (p.score <= 0) continue;
            const double z = transformed(p.pitch), t = f.time - onset;
            variance += (z - mean) * (z - mean);
            error += std::pow(z - m.intercept - m.slope * t, 2);
            relative += std::pow(p.pitch / frequency(m, t) - 1, 2);
            if (f.time >= frames.back().time - .5) ++recentMatches;
        }
        m.coverage = double(count) / frames.size();
        m.rSquared = 1 - error / std::max(variance, 1e-30);
        const double progressSpan = m.slope * (frames.back().time - frames.front().time) /
                                    (fullCube_ - m.intercept);
        if (m.coverage < .65 || m.rSquared < .65 || std::sqrt(relative / count) > .045 ||
            recent == 0 || 2 * recentMatches < recent || progressSpan < .05) continue;
        m.score = score(m) * std::sqrt(m.coverage) * (.5 + .5 * m.rSquared);
        if (!best || m.score > best->score) best = m;
    }
    return best;
}

void VCupTracker::update(const std::deque<PitchFrame>& frames, double onset, double now) {
    // Check the old fit against audio that arrived since the last update before fitting again.
    if (model_) {
        int received = 0, supported = 0;
        for (const PitchFrame& f : frames) if (f.time > lastUpdate_ + epsilon) {
            ++received;
            supported += match(*model_, f, onset).score > 0;
        }
        if (received > 0) {
            if (2 * supported >= received) validated_ += std::min(.5, now - lastUpdate_);
            else { validated_ = 0; ready_ = false; }
        }
    }
    auto candidate = fit(frames, onset);
    if (candidate) {
        if (model_) {
            const double oldRate = rate();
            const double newRate = 100 * candidate->slope / (fullCube_ - candidate->intercept);
            const double oldHz = frequency(*model_, now - onset), newHz = frequency(*candidate, now - onset);
            if (oldRate <= 0 || std::abs(newRate / oldRate - 1) > .25 || oldHz <= 0 ||
                std::abs(newHz / oldHz - 1) > .10) { validated_ = 0; ready_ = false; }
        }
        model_ = candidate;
    } else {
        ready_ = false;
        validated_ = 0;
    }
    ready_ = candidate.has_value() && validated_ >= .5;
    lastUpdate_ = now;
}

Match VCupTracker::observe(const PitchFrame& f, double onset) const {
    return ready_ && model_ ? match(*model_, f, onset) : Match{};
}

double VCupTracker::rate() const {
    // B is the slope of r^3. R^3 - A is the full change in r^3 from bottom to rim.
    // Dividing the two gives the fraction of capacity gained per second.
    return model_ && fullCube_ > model_->intercept ?
        100 * model_->slope / (fullCube_ - model_->intercept) : 0;
}

double VCupTracker::bottomRatio() const {
    return model_ ? std::clamp(std::cbrt(model_->intercept) / radius_, .05, .99) : .63;
}

double VCupTracker::heightFraction(double percent) const {
    if (!model_) return std::clamp(percent / 100, 0.0, 1.0);
    // Turn volume percent back into height for the drawing. Equal amounts of
    // water cover more height near the narrow bottom.
    const double bottom = std::cbrt(model_->intercept);
    const double water = std::cbrt(model_->intercept +
        (fullCube_ - model_->intercept) * std::clamp(percent / 100, 0.0, 1.0));
    return std::clamp((water - bottom) / (radius_ - bottom), 0.0, 1.0);
}
