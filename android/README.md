# Acoustic Water Level

Open this folder in Android Studio. Use a Gradle JDK of 17 or 21. The project uses Android SDK 34, NDK 26.1.10909125, and CMake 3.22.1.

Enable USB debugging on the Lenovo Tab P12, connect it, and accept the debugging prompt. Select the tablet in Android Studio and run the app.

1. Tap **Cylinder** or **Tapered** on the home screen. It has no Start button. The tap opens an empty measuring screen without requesting microphone access or starting recording. Press **Start** on that screen when ready, and allow microphone access.
2. Wait for **Ready. You can start pouring.** The first 0.3 seconds must contain background only. Start with an empty cup and steady flow.
3. The navy UI uses a white cup and blue water with subtle waves and bubbles while tracking. In landscape, the cup and controls sit side by side. Rotating the device keeps the current trial. Tapered cups keep a 97-degree base-to-wall angle.
4. During capture the button says **Restart**. It closes/saves the old trial and starts a new empty-start trial. There is no Stop button. The icon at the bottom center is **Home**; it ends/saves the current trial and returns to cup selection.
5. The first estimate at or above 90% with current pouring evidence immediately triggers a green ring/check animation and a vibration on devices with a vibrator. Stop pouring when the success animation starts. The app plays a short tone after releasing the microphone. Turn off **Completion sound** on the cup selection page to mute it. The check stays for **one additional second** after the animation finishes, then the app returns home.

Once a coherent spectral ridge rises for about 0.25 seconds, **Calibrating · Preview** shows a pale water level rising at 8.5 percentage points per second, capped at 35%. The cup shows a dash before the first acoustic estimate. If five seconds of calibration pass without an estimate, the preview clears while the app keeps listening. The first estimate shows the percentage and moves the water to the model's height over about 0.4 seconds. The preview affects the display only. When pouring evidence drops out, the display holds its latest value. After a second without pouring evidence, the app ends capture and displays the last available percentage above an animated pause symbol, with **Paused** and **↻** below it. Press **↻** to begin a new trial with an empty cup. Pause and completion use animation haptics where the device and its settings support them.

The app uses mono PCM at 48 kHz. The C++ code runs the FFT, spectral background subtraction, pitch tracking, and rate smoothing on samples received so far. Each trial now saves audio and results locally for accuracy testing; the app has no network permission and does not upload them.

For an initially empty cylindrical cup, the app assumes a 5 cm opening radius.
It subtracts the 3.1 cm open-end correction from the fitted empty air column
before computing the fill rate. This follows Eq. (2) in
[The Sound of Water](https://arxiv.org/abs/2411.11222v2).
The calculation uses the tracked fundamental frequency and assumes a steady pour.

## Experimental V-cup model

Straight-cup calculations remain on the original estimator path. Selecting V cup takes a separate path in `v_cup_model.cpp` and `v_cup_estimator.cpp`; it does not fit the old inverse-frequency line to a V cup.

The V model assumes a straight-sided frustum, an empty start, constant volume flow, opening radius `R = 0.05 m`, and a 97-degree interior base-to-wall angle. This means `k = tan(7 degrees)`. The radius is a prior estimate, not a measured property of the selected physical cup. No size input or calibration pour is required, but radius/angle errors can bias the answer.

For fundamental frequency `f`, the proposed transform is:

```
L = 343 / (4*f) - 0.62*R
z = (R - k*L)^3
z(t) = A + B*(t - onset)
rate_pp_per_s = 100*B / (R^3 - A)
percent = adopted_rate * (t - onset)
```

Weighted line fits are made in transformed `z` space, using candidate peaks and odd harmonics. Fits need new-audio confirmation and must pass coverage, fit-error, and physical-geometry checks. Supported V-cup rates then use the existing rate-pool selection and smoothing. Weak support gives Predicted, then Uncertain after the support hold expires. The cup drawing converts volume fraction back to water height using the fitted frustum; it does not equate volume fraction with height fraction.

The acoustic air-column relation is an approximation for tapered cups. Synthetic tests verify the implementation under that approximation; they do not establish real-cup accuracy. Compare measured 20/40/60/80% video markers against estimates before making an accuracy claim. V-cup mode is labeled experimental in the app. Both modes currently use a 5 cm opening-radius prior.

The acoustic estimators still use the existing background suppression and fill models. The preview and alert separately check current pouring evidence.

## Accuracy testing on the tablet

Each Start/Restart creates a new folder under:

```
/sdcard/Android/data/org.waterlevel/files/trials/
```

It contains `audio.wav` (mono 16-bit PCM), `estimates.csv` (every emitted analysis result, including missing estimates), and `metadata.json` (cup type, sample rate, radius/angle assumptions, start time, sample count, duration, and end reason). WAV headers and CSV buffers are finalized when a trial ends. The `completion_event` column marks the first valid native threshold crossing. `native_processing_ms` measures the native call only, not total microphone/UI delay.

Connect the tablet with USB debugging enabled and accept its computer prompt. From the Android folder, download the trials:

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\pull_trials.ps1 -Destination C:\Users\Bruger\Documents\Codex\tablet-trials
```

If an emulator and tablet are both connected, use `adb devices` and add `-Serial YOUR_TABLET_SERIAL` to the helper. The helper copies recordings; it does not remove them from the tablet.

Film the water surface and the app together. Your 20/40/60/80% marks were measured by capacity, so they can be used for Cylinder and Tapered ground truth. Record the times when the water surface reaches each mark. For a live external video, align its audio with the saved trial WAV first: pressing Start is not the same as the video's time zero. The wall-clock metadata alone is not frame-accurate synchronization. Do not use the app's estimate to determine the true label.

Create a UTF-8 CSV with measured values (replace example names/times, do not score this illustration):

```csv
trial,time_s,true_percent
YOUR_TRIAL_FOLDER_NAME,3.25,20
YOUR_TRIAL_FOLDER_NAME,5.10,40
```

Score labels against matching result timestamps:

```powershell
python .\tools\evaluate_accuracy.py --trials C:\Users\Bruger\Documents\Codex\tablet-trials --truth ground_truth.csv --output accuracy-scores
```

The scorer writes `checkpoint_errors.csv` and `summary.json`: MAE, signed bias, maximum error, missing estimates, and checkpoints within 10 **percentage points**. For example, true 80% versus estimated 70% is a 10-point error. Missing estimates count as unavailable, not zero error. No measured times means no accuracy score. A warning-time true fill is reported only when measured at that instant or bracketed by labels; any interpolation is explicitly marked as assuming constant flow. It never extrapolates beyond known labels. Scoring targets are not a guarantee for untested cups.

## Replay the provided videos

The optional native `replay_audio` target runs the same C++ estimators on canonical 48 kHz PCM. `tools/replay_videos.py` uses FFmpeg to extract each video's audio, runs that tool, and generates per-video WAV/CSV/metadata, `replay_summary.csv`, and a blank `ground_truth_template.csv`. It selects Tapered for names containing `V杯`; names beginning with `安靜` are quiet and the rest noisy. For other naming schemes, adjust that mapping before using it.

Example (paths depend on your build):

```powershell
python .\tools\replay_videos.py "C:\Users\Bruger\Downloads\安靜_小_V杯01.mov" --replay .\build\native-tests\Release\replay_audio.exe --output video-replay
```

The video replay continues through the full recording for diagnostics, whereas the app ends capture at the success threshold. Neither the end-of-file percentage nor output availability is an accuracy measure. Keep real-volume labels independent and verify video/audio alignment before scoring.

## Build and test

From this directory, build the debug APK with `./gradlew assembleDebug` (`.\gradlew.bat assembleDebug` in PowerShell). It includes ARM64 for Lenovo Tab P12 and x86_64 for an emulator. The output is `app/build/outputs/apk/debug/app-debug.apk`. If Gradle reports `Unsupported class file major version 69`, select Java 17 or 21 as the Gradle JDK instead of Java 25.

Run the standalone C++ tests with CMake 3.22 or newer:

```sh
cmake -S app/src/main/cpp -B build/native-tests -DCMAKE_BUILD_TYPE=Release
cmake --build build/native-tests
ctest --test-dir build/native-tests --output-on-failure
```
