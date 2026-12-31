# Audio-Based Water Fill Estimation

**University of Illinois Urbana-Champaign · ECE 420 Mobile Application DSP Lab · Fall 2026**<br>
Final project by Miya Yeh and Asher Wang

Can a tablet tell how full a cup is just by listening to the pour? We built an Android app that uses the built-in microphone to estimate fill in real time and alert the user at an estimated **90% of capacity**. We developed the signal processing algorithm in Python, implemented it in C++17, and ran it on a Lenovo Tab P12.

The main challenge was converting a noisy, rising pitch into a volume estimate for two different cup shapes. A second challenge was deciding when the sound was reliable enough to show a number or trigger an alert.

| Cup geometry selection | Live estimate | Completion feedback |
| :---: | :---: | :---: |
| <img src="report/figures/home.jpeg" width="210" alt="Cylinder and Tapered cup selection"> | <img src="report/figures/tracking.jpeg" width="210" alt="Cylinder tracking an estimated 59% fill"> | <img src="report/figures/completion.jpeg" width="210" alt="Green completion check"> |

**Physical cup results.** At measured fill marks, our team reported average errors of about **3 percentage points for the cylindrical cup** and **5 percentage points for the tapered cup**. These results cover two cups. The actual water level at the 90% alert remains unverified.

## System architecture

The Android app processes audio locally. A dedicated capture thread runs the estimator and writes trial logs. The UI receives periodic snapshots and handles pause and completion events immediately.

```text
Android microphone → AudioRecord → JNI ─┐
                                        ├→ C++17 estimator → Fill, rate, pitch, pour state
Recorded video → FFmpeg → Desktop PCM ──┘                         │
                                                                  ├→ Android UI (live only)
                                                                  └→ Trial logs → Python scoring
```

| Component | Tools | Engineering role |
| --- | --- | --- |
| [DSP prototype](prototype/src/) | Python 3.12, NumPy, SciPy, SoundFile, Matplotlib | Stream recorded audio in blocks, experiment with pitch tracking, and plot candidate and adopted fill rates. |
| [Native estimator](android/app/src/main/cpp/) | C++17, Android NDK, CMake | Share the signal processing code between live Android capture, desktop replay, and synthetic tests. |
| [Mobile application](android/app/src/main/java/org/waterlevel/) | Java, Android Studio, Gradle, AudioRecord, JNI | Capture 48 kHz mono PCM, render the cup, deliver visual, haptic, and audio feedback, and save timestamped trials. |
| [Evaluation tools](android/tools/) | FFmpeg, Python, pytest, CTest | Replay videos, compare estimates with independent volume labels, and track missing estimates separately from error. |

## Engineering decisions

### Track a resonance through noise

As water rises, the air column above it shortens and its resonant frequency increases. A louder harmonic can obscure the fundamental, so following the largest FFT peak can produce the wrong fill rate.

We used a **2,048-sample Hann window** with a **512-sample hop** at 48 kHz. This gives 42.7 ms of audio per frame and a new analysis every 10.7 ms. The [front end](android/app/src/main/cpp/estimator.cpp) learns background power from the first 0.3 seconds. The [pitch tracker](android/app/src/main/cpp/pitch_tracking.cpp) tests whether peaks represent the fundamental, third harmonic, or fifth harmonic and checks candidate tracks against newly arriving audio.

### Convert pitch to volume for two cup shapes

We used the quarter-wave approximation from [Bagad et al., *The Sound of Water*, Eq. 2](https://arxiv.org/abs/2411.11222v2). For pitch `f` in Hz and rim radius `R` in meters, the estimated air gap is `L ≈ 343/(4f) − 0.62R`. Both models assume an empty, upright cup, a 5 cm rim radius, and roughly steady volume flow.

| Geometry | What changes linearly during a steady pour? | Implementation |
| --- | --- | --- |
| Cylinder | Equal volumes raise the surface by equal heights. Inverse pitch `1/f` decreases linearly over time. | [Fit inverse pitch](android/app/src/main/cpp/estimator.cpp) and account for the open-end correction when estimating the fill rate. |
| Tapered | The cup widens toward the rim, so each centimeter holds more water. For a conical frustum, volume increases linearly with the cube of the surface radius. | [Fit the cubed radius](android/app/src/main/cpp/v_cup_model.cpp) using `r = R − L tan(7°)`. Convert volume back to height for the animation. |

Both paths group compatible rate estimates over the last eight seconds and smooth the selected rate. Approximate fill equals the adopted rate in percentage points per second multiplied by time since detected pour onset. Each output uses only audio received by its timestamp. Calibration never rewrites earlier estimates.

### Separate prediction from the decision to alert

A short gap in the sound can occur while water is still flowing. The estimator can predict through a gap for up to three seconds, but a prediction alone cannot trigger completion. [Pour detection](android/app/src/main/cpp/pour_feedback.h) checks for current acoustic evidence. The app holds the displayed value when that evidence disappears and pauses after one second.

[The capture thread](android/app/src/main/java/org/waterlevel/MainActivity.java) limits routine display updates to about 10 per second while the estimator analyzes roughly 94 frames per second. Pause and completion bypass the display update limit.

## Validation and results

### Automated tests

**55 Python prototype tests, 5 scoring tests, and 2 native C++ test executables passed.** The Android v0.3.9 debug APK also built successfully for ARM64 and x86_64.

The synthetic audio tests use a known fill rate of 10 percentage points per second. The bounds below are regression test thresholds. Physical cup measurements are reported separately. One percentage point (pp) is the difference between 59% and 60% fill.

| Test | Pass criterion | Result |
| --- | --- | --- |
| [Cylinder with harmonic interference](android/tests/estimator_test.cpp) | During tracking before 5 s, absolute rate error < 0.6 pp/s and fill error < 2 pp. | Passed |
| [Tapered geometry](android/tests/v_cup_test.cpp) | Recover the rate from ideal pitch observations with error < 0.15 pp/s. Reused observations alone cannot validate a fit. | Passed |
| [Tapered audio pipeline](android/tests/v_cup_test.cpp) | Rate error < 1.2 pp/s and fill error < 5 pp during tracking. Track more than 50 frames and reach at least 90%. | Passed |
| [Causality](android/tests/estimator_test.cpp) | Changing the end of a recording leaves all earlier timestamps, states, pitches, rates, and percentages identical. | Passed |
| [Feedback logic](android/tests/estimator_test.cpp) | A stationary tone cannot start the preview. An active pour at 90% triggers completion. A silent prediction cannot. | Passed |
| [Scoring](android/tools/test_accuracy.py) | Count missing estimates as unavailable and never extrapolate warning-time fill beyond measured labels. | Passed |

### Physical trials and video replay

We compared displayed estimates with independently marked water levels. The presentation describes 10 pours per shape at 60% and 80%. The final report also lists a 40% checkpoint. The original readings and averaging method are unavailable, so the reported 3 pp and 5 pp averages cannot be independently recomputed.

We also ran the native estimator on [three recorded clips](video/). This separate experiment tested how often the estimator produced a value and whether the alert logic fired. The replay tool selected Cylinder for all three based on filenames. The actual cup geometries were unverified.

| Clip | First estimate | Frames with an estimate | Completion event |
| --- | ---: | ---: | :---: |
| 6.01.52 PM | 4.98 s | 11.9% | No |
| 6.02.07 PM | 5.40 s | 58.7% | No |
| 6.02.16 PM | 4.69 s | 53.9% | No |

All three full-file replays eventually exceeded 90%, yet none met the completion conditions. Replay continues after a pause would have ended live capture. The availability calculation includes background and calibration time. This exposed a practical limitation for short pours, which can finish before a stable estimate appears.

**Next experiment.** Record synchronized audio and video with a measured 90% mark. Vary flow rate, cup dimensions, and background noise. Report the actual fill at each alert, missed alerts, and time to first estimate alongside checkpoint error.
