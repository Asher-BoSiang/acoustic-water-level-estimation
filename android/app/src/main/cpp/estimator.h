#pragma once

#include "pitch_tracking.h"
#include "pour_feedback.h"
#include "v_cup_model.h"

#include <array>
#include <complex>
#include <cstdint>
#include <optional>

enum class Status { Background, Waiting, Calibrating, Tracking, Recalibrating, Predicted, Uncertain };

struct Estimate {
    double time = 0;
    Status status = Status::Background;
    std::optional<double> percent;
    std::optional<double> pitch;
    std::optional<double> rate;
    std::optional<double> waterHeightFraction;
    double bottomRadiusRatio = 1;
    bool pouring = false;
    bool previewConfirmed = false;
    bool paused = false;

    // A fill of 90% counts only while we can still hear a pour.
    bool reachesCompletion() const {
        return pouring && !paused && percent && *percent >= 90;
    }
};

class Estimator {
public:
    explicit Estimator(int sampleRate, double openingRadiusMeters = 0.05, bool vCup = false);
    std::optional<Estimate> push(int16_t sample);

private:
    static constexpr int frameSize = 2048;
    static constexpr int hopSize = 512;
    static constexpr int bins = frameSize / 2 + 1;
    using Spectrum = std::array<double, bins>;

    struct RateSample {
        double time;
        double rate;
        double weight;
    };

    Spectrum fft() const;
    PitchFrame findPeaks(const Spectrum& magnitude, double time);
    Estimate analyze(double time);
    Estimate analyzeVCup(double time, const PitchFrame& peaks, bool active);
    void remember(PitchFrame frame);
    double fillRate(const Model& fundamental) const;
    void updateRate(Estimate& row, bool fitted);
    void selectRate(double now);

    int sampleRate_;
    bool vCup_;
    VCupTracker vTracker_;
    PourFeedback pourFeedback_;
    int lowBin_;
    int highBin_;
    double smoothing_;
    double endCorrectionInverse_;
    double windowEnergy_ = 0;
    std::array<double, frameSize> window_{};
    std::array<std::complex<double>, frameSize / 2> roots_{};
    std::array<int, frameSize> reversed_{};
    std::array<double, frameSize> frame_{};
    int filled_ = 0;
    int64_t samples_ = 0;
    std::vector<Spectrum> backgroundFrames_;
    Spectrum background_{};
    Spectrum smoothed_{};
    bool backgroundReady_ = false;
    bool firstSpectrum_ = true;
    double excessDb_ = -240;
    double flatness_ = 1;
    double onset_ = -1;
    double activityStart_ = -1;
    double activitySince_ = -1;
    double lastActive_ = -1;
    double lastFit_ = -1;
    double lastHistory_ = -1;
    std::deque<PitchFrame> history_;
    std::deque<double> recentInverse_;
    int previousTrackId_ = 0;
    PitchTracker tracker_;
    std::optional<Model> model_;
    std::deque<RateSample> rates_;
    double rate_ = 0;
    double selectedRate_ = 0;
    double lastSupport_ = -1;
    double pendingRate_ = 0;
    double pendingSince_ = -1;
};
