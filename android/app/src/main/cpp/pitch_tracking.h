#pragma once

#include <deque>
#include <vector>

struct Peak {
    double hz;
    double strength;
};

struct PitchFrame {
    double time;
    std::vector<Peak> peaks;
};

struct Model {
    double intercept = 0;
    double slope = 0;
    double rSquared = 0;
    double coverage = 0;
    double score = 0;

    double rate() const { return -slope / intercept; }
    double inverse(double elapsed) const { return intercept + slope * elapsed; }
};

struct Match {
    double score = 0;
    double pitch = 0;
};

Match support(const Model& model, const PitchFrame& frame, double onset,
              bool limitBand = false);
Model fundamentalModel(Model model, const std::deque<PitchFrame>& frames, double onset);

struct Track {
    int id;
    Model model;
    double lastFit;
    double validated = 0;
    double evidence = 0;

    double score() const { return model.score + evidence; }
};

class PitchTracker {
public:
    void update(const std::deque<PitchFrame>& frames, double onset, double now);
    const Track* active() const;
    const std::vector<Track>& tracks() const { return tracks_; }
    bool ready() const { return ready_; }

private:
    std::vector<Track> tracks_;
    int activeId_ = 0;
    int pendingId_ = 0;
    int nextId_ = 1;
    double pendingSince_ = 0;
    double lastUpdate_ = -1;
    bool ready_ = false;
};
