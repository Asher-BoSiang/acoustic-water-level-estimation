package org.waterlevel;

import android.Manifest;
import android.app.Activity;
import android.content.pm.PackageManager;
import android.media.AudioFormat;
import android.media.AudioRecord;
import android.media.MediaRecorder;
import android.os.Bundle;
import android.os.SystemClock;
import android.view.Gravity;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.util.Locale;

public final class MainActivity extends Activity {
    private static final int MIC_PERMISSION = 1;
    private static final int SAMPLE_RATE = 48000;
    private static final int BLOCK_SIZE = 512;
    private static final String[] STATUSES = {
        "Learning background…", "Waiting for sound", "Calibrating", "Tracking",
        "Recalibrating", "Predicting", "Uncertain"
    };

    static {
        System.loadLibrary("water_level");
    }

    private static native long createEstimator(int sampleRate);
    private static native void deleteEstimator(long handle);
    private static native void processAudio(long handle, short[] audio, int length, double[] result);

    private Button start;
    private Button stop;
    private TextView status;
    private TextView readings;
    private Capture capture;
    private boolean listening;

    @Override
    public void onCreate(Bundle state) {
        super.onCreate(state);
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setGravity(Gravity.CENTER);
        int padding = (int) (24 * getResources().getDisplayMetrics().density);
        page.setPadding(padding, padding, padding, padding);
        setContentView(page);

        LinearLayout buttons = new LinearLayout(this);
        buttons.setGravity(Gravity.CENTER);
        page.addView(buttons);
        start = new Button(this);
        start.setText("Start");
        start.setOnClickListener(view -> requestStart());
        buttons.addView(start);
        stop = new Button(this);
        stop.setText("Stop");
        stop.setOnClickListener(view -> stopCapture());
        buttons.addView(stop);
        Button reset = new Button(this);
        reset.setText("Reset");
        reset.setOnClickListener(view -> resetCapture());
        buttons.addView(reset);

        status = new TextView(this);
        status.setTextSize(20);
        page.addView(status);
        readings = new TextView(this);
        readings.setTextSize(20);
        page.addView(readings);
        showEmpty("Ready");
        updateButtons();
    }

    private void requestStart() {
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
            startCapture();
        } else {
            requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, MIC_PERMISSION);
        }
    }

    @Override
    public void onRequestPermissionsResult(int request, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(request, permissions, results);
        if (request != MIC_PERMISSION || isFinishing() || isDestroyed()) return;
        if (results.length > 0 && results[0] == PackageManager.PERMISSION_GRANTED) {
            startCapture();
        } else {
            status.setText("Microphone permission denied");
        }
    }

    private void startCapture() {
        listening = true;
        showEmpty("Starting microphone…");
        updateButtons();
        launchCapture();
    }

    private void launchCapture() {
        // Wait for the previous recording to release the mic.
        if (!listening || capture != null) return;
        capture = new Capture();
        capture.start();
    }

    private void stopCapture() {
        listening = false;
        if (capture != null) capture.cancelled = true;
        status.setText("Stopped");
        updateButtons();
    }

    private void resetCapture() {
        if (capture != null) capture.cancelled = true;
        showEmpty(listening ? "Starting microphone…" : "Ready");
        launchCapture();
    }

    private void updateButtons() {
        start.setEnabled(!listening);
        stop.setEnabled(listening);
    }

    private void showEmpty(String message) {
        status.setText(message);
        showReadings(Double.NaN, Double.NaN, Double.NaN, Double.NaN);
    }

    private void showReadings(double time, double percent, double rate, double frequency) {
        readings.setText("Approx. fill: " + value(percent, "%.1f%%") +
            "\nApprox. rate: " + value(rate, "%.1f%%/s") +
            "\nFrequency: " + value(frequency, "%.0f Hz") +
            "\nElapsed: " + value(time, "%.1f s"));
    }

    private static String value(double value, String format) {
        return Double.isNaN(value) ? "—" : String.format(Locale.US, format, value);
    }

    @Override
    protected void onStop() {
        if (listening) stopCapture();
        super.onStop();
    }

    private final class Capture extends Thread {
        private volatile boolean cancelled;

        @Override
        public void run() {
            AudioRecord mic = null;
            long handle = 0;
            String error = null;
            try {
                if (cancelled) return;
                int channel = AudioFormat.CHANNEL_IN_MONO;
                int encoding = AudioFormat.ENCODING_PCM_16BIT;
                int minimum = AudioRecord.getMinBufferSize(SAMPLE_RATE, channel, encoding);
                if (minimum <= 0) throw new IllegalStateException();
                mic = new AudioRecord(MediaRecorder.AudioSource.MIC, SAMPLE_RATE, channel,
                    encoding, Math.max(minimum, SAMPLE_RATE / 2));
                if (mic.getState() != AudioRecord.STATE_INITIALIZED) throw new IllegalStateException();
                handle = createEstimator(mic.getSampleRate());
                mic.startRecording();
                if (mic.getRecordingState() != AudioRecord.RECORDSTATE_RECORDING) {
                    throw new IllegalStateException();
                }

                short[] samples = new short[BLOCK_SIZE];
                double[] result = new double[5];
                long nextDisplay = 0;
                while (!cancelled) {
                    int count = mic.read(samples, 0, samples.length, AudioRecord.READ_BLOCKING);
                    if (cancelled) break;
                    if (count < 0) throw new IllegalStateException();
                    long now = SystemClock.elapsedRealtime();
                    boolean display = now >= nextDisplay;
                    result[1] = -1;
                    processAudio(handle, samples, count, display ? result : null);
                    // Limit screen updates without skipping audio.
                    if (display && result[1] >= 0) {
                        nextDisplay = now + 100;
                        double[] row = result.clone();
                        runOnUiThread(() -> {
                            if (cancelled || capture != this) return;
                            status.setText("Listening · " + STATUSES[(int) row[0]]);
                            showReadings(row[1], row[2], row[3], row[4]);
                        });
                    }
                }
            } catch (SecurityException e) {
                error = "Microphone permission denied";
            } catch (IllegalArgumentException | IllegalStateException e) {
                error = "Microphone unavailable";
            } finally {
                // The capture thread owns both the mic and the estimator.
                if (mic != null) mic.release();
                if (handle != 0) deleteEstimator(handle);
                String message = error;
                runOnUiThread(() -> {
                    capture = null;
                    if (isFinishing() || isDestroyed()) return;
                    if (!cancelled) {
                        listening = false;
                        showEmpty(message == null ? "Stopped" : message);
                        updateButtons();
                    }
                    launchCapture();
                });
            }
        }
    }
}
