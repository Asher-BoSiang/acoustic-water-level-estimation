#include "pitch_tracking.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <optional>
#include <tuple>

namespace {
constexpr std::array<double, 3> harmonics{1, 3, 5};
constexpr std::array<double, 3> weights{1, 0.8, 0.65};
constexpr std::array<double, 7> harmonicScales{1, 3.0/5, 5.0/3, 1.0/3, 3, 1.0/5, 5};
constexpr double tolerance = 0.06;

bool inBand(double hz) {
    return hz >= 300 && hz <= 8000;
}

bool validRate(const Model& model) {
    return model.intercept > 0 && model.rate() > 0.005 && model.rate() < 0.6;
}

std::optional<Model> align(Model candidate, const Model& reference, double elapsed) {
    const double candidateInverse = candidate.inverse(elapsed);
    const double referenceInverse = reference.inverse(elapsed);
    if (candidateInverse <= 0 || referenceInverse <= 0) return {};
    const double ratio = referenceInverse / candidateInverse;
    const double scale = *std::min_element(harmonicScales.begin(), harmonicScales.end(),
        [ratio](double a, double b) { return std::abs(std::log(ratio / a)) < std::abs(std::log(ratio / b)); });
    if (std::abs(ratio / scale - 1) > 0.1 ||
        std::abs(candidate.rate() / reference.rate() - 1) > 0.25) return {};
    candidate.intercept *= scale;
    candidate.slope *= scale;
    return candidate;
}

std::vector<int> sampleIndices(const std::vector<int>& indices) {
    std::vector<int> result;
    const int count = std::min<int>(indices.size(), 3);
    for (int i = 0; i < count; ++i) {
        result.push_back(indices[i * (indices.size() - 1) / std::max(1, count - 1)]);
    }
    return result;
}

std::vector<double> inversePitches(const PitchFrame& frame) {
    std::vector<double> result;
    // The strongest peak can be a harmonic. Try the fundamental each peak could come from.
    for (const Peak& peak : frame.peaks) {
        for (double harmonic : harmonics) {
            const double pitch = peak.hz / harmonic;
            if (inBand(pitch)) result.push_back(1 / pitch);
        }
    }
    return result;
}

struct Point {
    double time;
    double inverse;
    double weight;
};

std::vector<Point> matchingPoints(const Model& model, const std::deque<PitchFrame>& frames,
                                  double onset) {
    std::vector<Point> points;
    for (const auto& frame : frames) {
        const Match match = support(model, frame, onset);
        if (match.score > 0) points.push_back({frame.time - onset, 1 / match.pitch, match.score});
    }
    return points;
}

std::optional<Model> refine(Model model, const std::deque<PitchFrame>& frames, double onset) {
    // Refit the inverse pitch using the best match in each frame.
    for (int pass = 0; pass < 3; ++pass) {
        const auto points = matchingPoints(model, frames, onset);
        if (points.size() < 15) return {};
        double weight = 0, x = 0, y = 0, xx = 0, xy = 0;
        for (const Point& p : points) {
            weight += p.weight;
            x += p.weight * p.time;
            y += p.weight * p.inverse;
            xx += p.weight * p.time * p.time;
            xy += p.weight * p.time * p.inverse;
        }
        model.slope = (xy - x * y / weight) / (xx - x * x / weight);
        model.intercept = (y - model.slope * x) / weight;
    }

    const auto points = matchingPoints(model, frames, onset);
    if (points.size() < 15 || !validRate(model)) return {};
    const double span = points.back().time - points.front().time;
    model.coverage = double(points.size()) / frames.size();
    if (span < 1.2 || -model.slope * span / model.intercept < 0.05 ||
        model.coverage < 0.65) return {};

    const double recentStart = frames.back().time - onset - 0.5;
    const auto recent = std::count_if(frames.begin(), frames.end(), [=](const PitchFrame& f) {
        return f.time - onset >= recentStart;
    });
    double mean = 0;
    for (const Point& p : points) mean += p.inverse / points.size();
    double variance = 0, error = 0, relative = 0, total = 0, previousLogError = 0;
    int recentMatches = 0, continuous = 0;
    for (size_t i = 0; i < points.size(); ++i) {
        const Point& p = points[i];
        const double prediction = model.inverse(p.time);
        if (prediction <= 0) return {};
        const double delta = p.inverse - prediction;
        const double logError = std::log(p.inverse / prediction);
        variance += (p.inverse - mean) * (p.inverse - mean);
        error += delta * delta;
        relative += (delta / p.inverse) * (delta / p.inverse);
        total += p.weight;
        recentMatches += p.time >= recentStart;
        continuous += i > 0 && std::abs(logError - previousLogError) <= tolerance;
        previousLogError = logError;
    }
    const double continuity = double(continuous) / (points.size() - 1);
    model.rSquared = 1 - error / std::max(variance, 1e-24);
    if (2 * recentMatches < recent || continuity < 0.8 || model.rSquared < 0.65 ||
        std::sqrt(relative / points.size()) > 0.045) return {};
    model.score = total / frames.size() * std::sqrt(model.coverage) *
                  (0.5 + 0.5 * model.rSquared) * continuity;
    return model;
}

std::vector<Model> fit(const std::deque<PitchFrame>& frames, double onset,
                       const std::vector<Track>& tracks) {
    if (frames.size() < 20) return {};
    const double firstTime = frames.front().time - onset;
    const double lastTime = frames.back().time - onset;
    const double span = lastTime - firstTime;
    if (span < 1.2) return {};

    std::vector<int> early, late;
    for (size_t i = 0; i < frames.size(); ++i) {
        const double time = frames[i].time - onset;
        if (time <= firstTime + 0.25 * span) early.push_back(i);
        if (time >= lastTime - 0.25 * span) late.push_back(i);
    }
    std::vector<Model> seeds;
    for (const Track& track : tracks) seeds.push_back(track.model);
    for (int i : sampleIndices(early)) {
        const auto first = inversePitches(frames[i]);
        const double start = frames[i].time - onset;
        for (int j : sampleIndices(late)) {
            const auto last = inversePitches(frames[j]);
            const double duration = (frames[j].time - onset) - start;
            for (double a : first) {
                for (double b : last) {
                    const double slope = (b - a) / duration;
                    const Model seed{a - slope * start, slope};
                    if (validRate(seed)) seeds.push_back(seed);
                }
            }
        }
    }

    // Rank seeds before running the more expensive regression.
    for (Model& model : seeds) {
        model.score = 0;
        for (const auto& frame : frames) model.score += support(model, frame, onset, true).score;
    }
    std::sort(seeds.begin(), seeds.end(), [](const Model& a, const Model& b) {
        return std::tie(a.score, a.intercept, a.slope) > std::tie(b.score, b.intercept, b.slope);
    });

    const double elapsed = lastTime;
    std::vector<Model> diverse, fitted, selected;
    for (const Model& seed : seeds) {
        const bool duplicate = std::any_of(diverse.begin(), diverse.end(), [&](const Model& other) {
            return std::abs(other.inverse(elapsed) / seed.inverse(elapsed) - 1) < 0.025 &&
                   std::abs(seed.rate() / other.rate() - 1) < 0.08;
        });
        if (duplicate) continue;
        diverse.push_back(seed);
        if (auto model = refine(seed, frames, onset)) fitted.push_back(*model);
        if (diverse.size() == 36) break;
    }
    std::stable_sort(fitted.begin(), fitted.end(), [](const Model& a, const Model& b) {
        return a.score > b.score;
    });
    for (const Model& model : fitted) {
        const bool duplicate = std::any_of(selected.begin(), selected.end(), [&](const Model& other) {
            return std::abs(model.rate() / other.rate() - 1) < 0.06 &&
                   align(model, other, elapsed).has_value();
        });
        if (!duplicate) selected.push_back(model);
        if (selected.size() == 4) break;
    }
    return selected;
}
}  // namespace

Match support(const Model& model, const PitchFrame& frame, double onset, bool limitBand) {
    const double inverse = model.inverse(frame.time - onset);
    if (inverse <= 0) return {};
    Match match;
    std::array<double, 3> scores{};
    for (const Peak& peak : frame.peaks) {
        for (size_t h = 0; h < harmonics.size(); ++h) {
            const double pitch = peak.hz / harmonics[h];
            const double error = std::abs(pitch * inverse - 1) / tolerance;
            if (error >= 1 || (limitBand && !inBand(pitch))) continue;
            const double value = peak.strength * weights[h] * (1 - error * error);
            scores[h] = std::max(scores[h], value);
            if (value > match.score) match = {value, pitch};
        }
    }
    match.score += 0.15 * (scores[0] + scores[1] + scores[2] - match.score);
    return match;
}

Model fundamentalModel(Model model, const std::deque<PitchFrame>& frames, double onset) {
    double bestScale = 1;
    size_t bestPairs = 0, bestDirect = 0;
    for (double scale : harmonicScales) {
        size_t pairs = 0, direct = 0;
        for (const PitchFrame& frame : frames) {
            const double inverse = model.inverse(frame.time - onset) * scale;
            if (inverse <= 0) continue;
            std::array<bool, harmonics.size()> seen{};
            for (const Peak& peak : frame.peaks) {
                for (size_t h = 0; h < harmonics.size(); ++h) {
                    if (std::abs(peak.hz * inverse / harmonics[h] - 1) <= tolerance) seen[h] = true;
                }
            }
            pairs += std::count(seen.begin(), seen.end(), true) >= 2;
            direct += seen[0];
        }
        // Harmonics can fade, so look for a pair across several frames.
        if (pairs < 4 || 4 * pairs < frames.size()) pairs = 0;
        if (2 * direct < frames.size()) direct = 0;
        if (std::tie(pairs, direct) > std::tie(bestPairs, bestDirect)) {
            bestScale = scale;
            bestPairs = pairs;
            bestDirect = direct;
        }
    }
    model.intercept *= bestScale;
    model.slope *= bestScale;
    return model;
}

const Track* PitchTracker::active() const {
    for (const Track& track : tracks_) {
        if (track.id == activeId_) return &track;
    }
    return nullptr;
}

void PitchTracker::update(const std::deque<PitchFrame>& frames, double onset, double now) {
    // Test old tracks against newly arrived frames before fitting again.
    for (Track& track : tracks_) {
        int count = 0, matches = 0;
        double total = 0;
        for (const auto& frame : frames) {
            if (frame.time <= lastUpdate_) continue;
            const double score = support(track.model, frame, onset).score;
            ++count;
            matches += score > 0;
            total += score;
        }
        if (count == 0) continue;
        track.validated = 2 * matches >= count ?
            track.validated + std::min(now - lastUpdate_, 0.5) : 0;
        track.evidence = 0.6 * track.evidence + 0.4 * total / count;
    }
    lastUpdate_ = now;

    std::vector<int> used;
    for (const Model& candidate : fit(frames, onset, tracks_)) {
        Track* closest = nullptr;
        Model aligned;
        double bestDistance = 1;
        for (Track& track : tracks_) {
            if (std::find(used.begin(), used.end(), track.id) != used.end()) continue;
            auto match = align(candidate, track.model, now - onset);
            if (!match) continue;
            const double distance = std::abs(match->rate() / track.model.rate() - 1);
            if (distance < bestDistance ||
                (distance == bestDistance && closest && track.id < closest->id)) {
                closest = &track;
                aligned = *match;
                bestDistance = distance;
            }
        }
        if (closest) {
            aligned.intercept = 0.65 * closest->model.intercept + 0.35 * aligned.intercept;
            aligned.slope = 0.65 * closest->model.slope + 0.35 * aligned.slope;
            closest->model = aligned;
            closest->lastFit = now;
            used.push_back(closest->id);
        } else {
            used.push_back(nextId_);
            tracks_.push_back({nextId_++, candidate, now});
        }
    }
    tracks_.erase(std::remove_if(tracks_.begin(), tracks_.end(), [=](const Track& track) {
        return now - track.lastFit > 0.75;
    }), tracks_.end());
    std::stable_sort(tracks_.begin(), tracks_.end(), [](const Track& a, const Track& b) {
        return a.score() > b.score();
    });
    if (tracks_.size() > 4) tracks_.resize(4);

    const auto best = std::find_if(tracks_.begin(), tracks_.end(), [](const Track& track) {
        return track.validated >= 0.5;
    });
    ready_ = false;
    if (best == tracks_.end()) {
        pendingId_ = 0;
        return;
    }
    const int oldId = activeId_;
    const Track* current = active();
    if (!current || current->validated < 0.5) {
        activeId_ = best->id;
        pendingId_ = 0;
    } else if (best->id != current->id && best->score() > 1.15 * current->score()) {
        if (pendingId_ != best->id) {
            pendingId_ = best->id;
            pendingSince_ = now;
        } else if (now - pendingSince_ >= 0.5) {
            activeId_ = best->id;
            pendingId_ = 0;
        }
    } else {
        pendingId_ = 0;
    }
    ready_ = oldId == 0 || oldId == activeId_;
}
