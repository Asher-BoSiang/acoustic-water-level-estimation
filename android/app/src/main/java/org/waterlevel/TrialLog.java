package org.waterlevel;

import android.content.Context;
import org.json.JSONObject;
import java.io.BufferedWriter;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.OutputStreamWriter;
import java.io.RandomAccessFile;
import java.nio.charset.StandardCharsets;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;
import java.util.UUID;

/** Each capture thread owns its log. UI callbacks never write files. */
final class TrialLog implements AutoCloseable {
    private static final String[] STATES = {"Background", "Waiting", "Calibrating", "Tracking",
        "Recalibrating", "Predicted", "Uncertain"};
    private final File folder;
    private final BufferedWriter csv;
    private final RandomAccessFile wav;
    private final JSONObject meta = new JSONObject();
    private final byte[] pcm = new byte[1024];
    private long dataBytes;
    private boolean previousComplete;
    private double lastFlush;
    private boolean closed;
    String endReason = "stopped";

    TrialLog(Context context, int cupType, int sampleRate) throws Exception {
        File root = context.getExternalFilesDir("trials");
        if (root == null) root = new File(context.getFilesDir(), "trials");
        String stamp = new SimpleDateFormat("yyyyMMdd_HHmmss_SSS", Locale.US).format(new Date());
        folder = new File(root, stamp+"_"+(cupType==0?"Cylinder":"Tapered")+"_"+UUID.randomUUID().toString().substring(0,6));
        if (!folder.mkdirs()) throw new IOException("Cannot create trial folder");
        csv = new BufferedWriter(new OutputStreamWriter(new FileOutputStream(new File(folder,"estimates.csv")), StandardCharsets.UTF_8));
        csv.write("audio_time_s,status,estimated_percent,rate_pps,pitch_hz,completion_event,completion_latched,native_processing_ms,wall_time_ms,water_height_fraction\n");
        wav = new RandomAccessFile(new File(folder,"audio.wav"), "rw");
        writeHeader(sampleRate);
        meta.put("cup_type",cupType==0?"Cylinder":"Tapered");
        meta.put("sample_rate",sampleRate);
        meta.put("frame_size",2048); meta.put("hop_size",512);
        meta.put("opening_radius_m",.05); meta.put("wall_angle_deg",cupType==0?90:97);
        meta.put("threshold_percent",90);
        meta.put("app_version",BuildConfig.VERSION_NAME);
        meta.put("model_version",cupType==0?"Cylinder-original":"Tapered-97deg-v1-experimental");
        meta.put("capture_start_wall_ms",System.currentTimeMillis());
        meta.put("time_origin","First captured PCM sample; align external video audio before labeling live trials.");
        meta.put("native_processing_ms","Native call only; excludes file writing and UI delay.");
        saveMetadata();
    }
    File folder() { return folder; }
    private static String number(double n) { return Double.isFinite(n)?String.format(Locale.US,"%.8f",n):""; }
    void audio(short[] samples, int count) throws IOException {
        for (int i=0;i<count;i++) {
            pcm[2*i]=(byte)samples[i]; pcm[2*i+1]=(byte)(samples[i]>>8);
        }
        wav.write(pcm,0,count*2); dataBytes+=count*2;
    }
    void estimate(double[] row, double processingMs) throws IOException {
        int state=(int)row[0];
        boolean latched=row[5]==1, event=latched&&!previousComplete;
        previousComplete=latched;
        csv.write(number(row[1])+","+(state>=0&&state<STATES.length?STATES[state]:"Uncertain")+","+
            number(row[2])+","+number(row[3])+","+number(row[4])+","+(event?1:0)+","+(latched?1:0)+","+
            number(processingMs)+","+System.currentTimeMillis()+","+number(row[6])+"\n");
        if(row[1]-lastFlush>=1){csv.flush();lastFlush=row[1];}
    }
    private void writeHeader(int sampleRate) throws IOException {
        wav.seek(0); wav.writeBytes("RIFF"); little32(36+dataBytes); wav.writeBytes("WAVEfmt ");
        little32(16); little16(1); little16(1); little32(sampleRate); little32(sampleRate*2);
        little16(2); little16(16); wav.writeBytes("data"); little32(dataBytes);
    }
    private void little16(int value) throws IOException { wav.write(value);wav.write(value>>8); }
    private void little32(long value) throws IOException { little16((int)value);little16((int)(value>>16)); }
    private void saveMetadata() throws Exception {
        try(FileOutputStream stream=new FileOutputStream(new File(folder,"metadata.json"))){stream.write(meta.toString(2).getBytes(StandardCharsets.UTF_8));}
    }
    @Override public void close() throws Exception {
        if(closed)return;closed=true;
        IOException failure=null;
        try{csv.close();}catch(IOException e){failure=e;}
        try{writeHeader(meta.getInt("sample_rate"));}catch(IOException e){failure=e;}
        finally{wav.close();}
        meta.put("sample_count",dataBytes/2);meta.put("duration_s",dataBytes/(2.0*meta.getInt("sample_rate")));
        meta.put("end_reason",endReason);meta.put("closed_wall_ms",System.currentTimeMillis());
        saveMetadata();if(failure!=null)throw failure;
    }
}
