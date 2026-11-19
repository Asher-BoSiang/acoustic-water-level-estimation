# Acoustic Water Level

Open this folder in Android Studio. Use a Gradle JDK of 17 or 21. The project uses Android SDK 34, NDK 26.1.10909125, and CMake 3.22.1.

Enable USB debugging on the Lenovo Tab P12, connect it, and accept the debugging prompt. Select the tablet in Android Studio and run the app.

1. Tap **Start** and allow microphone access. Wait for **Waiting for sound** before pouring so the app can learn the background.
2. Pour near the tablet microphone. The frequency appears when the app detects a peak. Approximate fill and rate appear as the model calibrates. The rate is in percentage points per second.
3. Tap **Stop** to release the microphone and keep the last readings on screen. **Start** begins a new session. **Reset** clears the readings and relearns the background if the microphone is running.

Use an empty container at the start. The fill and rate are acoustic estimates. When signal support drops, the app can predict for up to three seconds before hiding the fill estimate.

The app uses mono PCM at 48 kHz. Android handles capture and the text display. The C++ code runs the FFT, spectral background subtraction, pitch tracking, and rate smoothing on samples received so far. The app does not save or transmit the audio.

For an initially empty cylindrical cup, the app assumes a 5 cm opening radius.
It subtracts the 3.1 cm open-end correction from the fitted empty air column
before computing the fill rate. This follows Eq. (2) in
[The Sound of Water](https://arxiv.org/abs/2411.11222v2).
The calculation uses the tracked fundamental frequency and assumes a steady pour.

## Build and test

From this directory, build the ARM64 debug APK with `./gradlew assembleDebug`. The output is `app/build/outputs/apk/debug/app-debug.apk`.

Run the standalone C++ tests with CMake 3.22 or newer:

```sh
cmake -S app/src/main/cpp -B build/native-tests -DCMAKE_BUILD_TYPE=Release
cmake --build build/native-tests
ctest --test-dir build/native-tests --output-on-failure
```
