#pragma once

#include "pitch_tracking.h"
#include <optional>

// Experimental frustum model. Angle is measured inside the cup from its base.
struct VCupFit {
    double intercept = 0; // bottom radius cubed (m^3)
    double slope = 0;     // radius cubed per second
    double coverage = 0;
    double rSquared = 0;
    double score = 0;
};

class VCupTracker {
public:
    explicit VCupTracker(double openingRadius = 0.05, double wallAngleDegrees = 97);
    void update(const std::deque<PitchFrame>& frames, double onset, double now);
    Match observe(const PitchFrame& frame, double onset) const;
    bool ready() const { return ready_; }
    void reset() { model_.reset(); lastUpdate_ = -1; validated_ = 0; ready_ = false; }
    const std::optional<VCupFit>& model() const { return model_; }
    double rate() const;
    double frequency(const VCupFit& model, double elapsed) const;
    double transformed(double frequency) const;
    double bottomRatio() const;
    double heightFraction(double percent) const;

private:
    Match match(const VCupFit& model, const PitchFrame& frame, double onset) const;
    std::optional<VCupFit> fit(const std::deque<PitchFrame>& frames, double onset) const;
    double radius_, taper_, fullCube_;
    std::optional<VCupFit> model_;
    double lastUpdate_ = -1;
    double validated_ = 0;
    bool ready_ = false;
};
