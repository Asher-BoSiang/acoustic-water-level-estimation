# Audio-Based Water Fill Estimation

**ECE 420 · University of Illinois Urbana-Champaign**<br>
Miya Yeh and Asher Wang · Android v0.3.9 · Lenovo Tab P12

Water Fill estimates how full a cup is from the sound of pouring water. As the water rises, the air column above it shortens and its resonance rises in pitch. The Android app tracks that change on the device and signals when the estimated fill reaches **90% while the pour is still audible**.

| Choose a cup | Track approximate fill | Stop at the check |
| :---: | :---: | :---: |
| <img src="report/figures/home.jpeg" width="210" alt="Cylinder and Tapered cup selection"> | <img src="report/figures/tracking.jpeg" width="210" alt="Cylinder tracking an estimated 59% fill"> | <img src="report/figures/completion.jpeg" width="210" alt="Green completion check"> |

Start with an **empty, upright cup** and pour at a roughly constant volume flow. The percentage approximates the fraction of capacity up to the brim. The app assumes a 5 cm inner rim radius for both cup shapes. A different opening, changing flow, or another rising sound can shift the estimate. Keep watching the cup, since the true fill at the alert has not been measured.

## Run the Android app

Open [android/](android/) in Android Studio. Use JDK 17 or 21, Android SDK 34, NDK 26.1.10909125, and CMake 3.22.1. The app targets Android 7.0 or later (API 24+) on ARM64 and x86_64. Select a device with a microphone and press **Run**.

To build the debug APK from the repository root with the included Gradle wrapper, run the following command. All shell examples below also start at the repository root.

```sh
(cd android && ./gradlew assembleDebug)
```

The APK is written to `android/app/build/outputs/apk/debug/app-debug.apk`.

1. Choose **Cylinder** for straight walls or **Tapered** for a cup that widens toward the rim. Use **Completion sound** to toggle the tone.
2. Tap the play triangle and grant microphone access. Leave the first 0.3 seconds free of pouring sounds. Wait for **Ready. You can start pouring.**
3. Pour steadily. A rising pitch lasting about 0.25 seconds can start the water animation. A dash means the animation is a preview. The first number appears once the estimator has enough evidence for a rate.
4. Stop pouring when the green check appears. The app ends capture, vibrates on supported devices, plays the optional tone after releasing the microphone, and returns home.

If the sound drops out, the display holds the last estimate. After about one second without evidence of an ongoing pour, **Paused** ends the recording. Tap **↻** to set up a fresh trial. **Restart** also saves the current trial and returns to the empty cup. Empty the physical cup before starting again.

## Try a recording with Python

The [Python prototype](prototype/src/) runs the cylindrical model on WAV files. It works without Android hardware. Set up Python 3.12 once, then run the bundled example.

```sh
python3.12 -m venv prototype/.venv
prototype/.venv/bin/python -m pip install -r prototype/requirements.txt
prototype/.venv/bin/python prototype/src/run_prototype.py
```

The default input is [watersound2.wav](prototype/audio/watersound2.wav). The runner prints audio time, state, and approximate fill every half second. It saves `prototype/output/watersound2_estimates.png` with fill above and rate below. Gaps indicate missing estimates. The orange line summarizes candidate rates entering the pool and the blue line shows the adopted rate.

To try another WAV, place it in [prototype/audio/](prototype/audio/) and set `AUDIO_FILENAME` in [run_prototype.py](prototype/src/run_prototype.py). Set `REALTIME = False` to process blocks without waiting for playback time. Both settings use only samples received by each frame's timestamp. Later calibration never revises earlier results, and recording duration never determines the fill scale.

## How the estimator works

[MainActivity.java](android/app/src/main/java/org/waterlevel/MainActivity.java) captures mono 16-bit PCM at 48 kHz. [JNI](android/app/src/main/cpp/microphone_jni.cpp) passes the samples to a C++17 estimator that retains its state across blocks.

1. **Find peaks.** [The front end](android/app/src/main/cpp/estimator.cpp) applies a Hann window to 2,048 samples (42.7 ms) every 512 samples (10.7 ms). It estimates background power by frequency, suppresses steady noise, and finds peaks in the remaining spectrum.
2. **Track pitch.** [The tracker](android/app/src/main/cpp/pitch_tracking.cpp) considers the fundamental and its third and fifth harmonics. It checks candidate trajectories against newly received audio so a strong overtone or a brief noise spike has less influence.
3. **Fit a rate.** The estimator starts fitting after 1.5 seconds of detected pouring and retries about every 0.25 seconds. The cup geometry determines which quantity should change linearly under steady flow.
4. **Estimate fill.** The estimator groups similar rates from the last eight seconds, favors recent, well-supported fits, and smooths the selected rate. Approximate fill equals the adopted rate in percentage points per second times the seconds since detected onset.

### Why cup shape matters

The quarter-wave approximation in [Bagad et al., *The Sound of Water*, Eq. 2](https://arxiv.org/abs/2411.11222v2) relates pitch `f` in Hz to the air gap `L` in meters. With sound speed `c = 343 m/s`, rim radius `R = 0.05 m`, and end correction `βR = 0.62R`, the gap is `L ≈ c/(4f) − βR`. Let `τ` be elapsed time since the pour began.

| Model | Linear fit | Candidate rate (percentage points/s) |
| --- | --- | --- |
| [Cylinder](android/app/src/main/cpp/estimator.cpp) | `1/f ≈ a + bτ` | `−100b / (a − 4βR/c)` |
| [Tapered](android/app/src/main/cpp/v_cup_model.cpp) | `r³ ≈ A + Bτ` | `100B / (R³ − A)` |

In a cylinder, equal volumes raise the surface by equal heights. In a tapered cup, each centimeter near the rim holds more water. The experimental tapered model assumes straight walls inclined 7° from vertical (97° at the base). It estimates the water surface radius as `r = R − L tan(7°)`. Frustum volume is proportional to the difference between the cubed surface and bottom radii. The fitted intercept `A` estimates the cubed bottom radius. The app converts the estimated volume fraction back to height for drawing.

### When a number can trigger an alert

`Tracking` indicates current acoustic support. `Predicted` carries the adopted rate forward briefly. After three seconds without rate support, or when the calculated fill falls outside 0–100%, the estimator withholds the number as `Uncertain`.

[Pour detection](android/app/src/main/cpp/pour_feedback.h) runs separately. The [completion check](android/app/src/main/cpp/estimator.h) requires a current pour, an unpaused trial, and a finite estimate of at least 90%. This distinction matters when inspecting full-length replays.

## Results and limits

The team reported average errors of approximately **3 percentage points for Cylinder** and **5 percentage points for Tapered** on the tested cups. For example, a reading of 57% at a measured 60% mark differs by 3 percentage points.

The final presentation describes 10 pours per shape checked on video at 60% and 80%. The final report describes live readings at 40%, 60%, and 80%. Individual readings and the averaging procedure are unavailable, so the two descriptions cannot be combined into a reproducible error statistic. Neither establishes the true fill at the 90% alert or accuracy on other cups.

Replaying the three [bundled clips](video/) produced the first estimate 4.69–5.40 seconds into each recording. Across clips, 11.9–58.7% of analysis rows contained a number, including background time in the denominator. All three replays exceeded 90% without a completion event. Replay continues through the entire clip, including after a pause would have ended live capture. These figures describe output availability and timing only.

## Test and reproduce

Run the Python tests in the environment above. The native tests and replay executable require CMake 3.22+ and a C++17 compiler. They build independently of the Android SDK.

```sh
prototype/.venv/bin/python -m pytest prototype/tests
prototype/.venv/bin/python -m pytest android/tools/test_accuracy.py
cmake -S android/app/src/main/cpp -B android/build/native-tests -DCMAKE_BUILD_TYPE=Release
cmake --build android/build/native-tests
ctest --test-dir android/build/native-tests --output-on-failure
```

The [native tests](android/tests/) check synthetic pours, harmonic interference, tapered geometry, preview and pause behavior, and completion. Causality tests compare the same opening audio with different endings and require identical earlier outputs.

### Replay videos

With FFmpeg on your path, run the native estimator on the audio from each video.

```sh
prototype/.venv/bin/python android/tools/replay_videos.py video/*.mp4 \
  --replay android/build/native-tests/replay_audio \
  --output android/build/video-replay
```

Inspect `replay_summary.csv` and the per-clip WAV, CSV, and metadata files. [The script](android/tools/replay_videos.py) chooses Tapered for filenames containing `V杯` and labels names starting with `安靜` as quiet. All three bundled clips default to Cylinder and noisy. Verify those assumptions before comparing conditions.

### Score a recorded trial

[TrialLog](android/app/src/main/java/org/waterlevel/TrialLog.java) saves microphone audio (`audio.wav`), timestamped estimates and completion events (`estimates.csv`), and session settings and end reason (`metadata.json`) locally. The app requests no network permission. Treat recordings as private because they can include nearby conversations.

With USB debugging enabled and the device authorized, copy completed trials using ADB.

```sh
mkdir -p android/build
adb pull /sdcard/Android/data/org.waterlevel/files/trials android/build/trials
```

Measure fill marks by volume. Align an external video's audio with the saved WAV and record each crossing time relative to the first WAV sample. Create `android/build/ground_truth.csv` with the header `trial,time_s,true_percent`. Use the exact trial folder name, elapsed seconds, and independently measured percentage for each row.

```sh
prototype/.venv/bin/python android/tools/evaluate_accuracy.py \
  --trials android/build/trials --truth android/build/ground_truth.csv \
  --output android/build/accuracy-scores
```

[The scorer](android/tools/evaluate_accuracy.py) matches the nearest analysis row within 0.05 seconds by default. Review `checkpoint_errors.csv` and `summary.json` for individual matches, mean absolute error, signed bias, maximum absolute error, and missing estimates. Missing estimates remain unavailable. Warning-time interpolation assumes constant flow between measured checkpoints and never extends beyond them.
