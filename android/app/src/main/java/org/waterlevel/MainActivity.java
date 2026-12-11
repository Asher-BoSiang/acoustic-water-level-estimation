package org.waterlevel;

import android.Manifest;
import android.app.Activity;
import android.content.pm.PackageManager;
import android.content.res.Configuration;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.content.res.ColorStateList;
import android.graphics.drawable.RippleDrawable;
import android.media.AudioAttributes;
import android.media.AudioFormat;
import android.media.AudioManager;
import android.media.AudioRecord;
import android.media.MediaRecorder;
import android.media.SoundPool;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.os.VibrationEffect;
import android.os.VibrationAttributes;
import android.os.Vibrator;
import android.os.VibratorManager;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.ImageButton;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.Switch;
import android.widget.TextView;
import java.util.concurrent.atomic.AtomicBoolean;

public final class MainActivity extends Activity {
    private enum Screen { HOME, MEASURING, SUCCESS }
    private static final int MIC_PERMISSION=1, SAMPLE_RATE=48000, BLOCK_SIZE=512;
    private static final int TRACKING=3;
    private static final int COMPLETION=5, POURING=8, PREVIEW_CONFIRMED=9, PAUSED=10, RESULT_SIZE=11;
    private static final double PREVIEW_FRACTION_PER_SECOND=.085;
    private static final double PREVIEW_MAX_FRACTION=.35;
    private static final double PREVIEW_TIMEOUT_SECONDS=5;
    private static final String COMPLETION_SOUND="completion_sound";
    static final long SUCCESS_HOLD_MS=1000;
    private static final String[] STATUSES={"Learning background", "Waiting for sound", "Calibrating",
        "Tracking", "Recalibrating", "Predicted", "Uncertain"};
    static { System.loadLibrary("water_level"); }
    private static native long createEstimator(int sampleRate,int cupType);
    private static native void deleteEstimator(long handle);
    private static native void processAudio(long handle,short[] audio,int length,double[] result);

    private final Handler main=new Handler(Looper.getMainLooper());
    private Screen screen=Screen.HOME;
    private LinearLayout page, body, controls, cupCards;
    private Button action;
    private ImageButton startAction;
    private FrameLayout cupPanel;
    private TextView status;
    private CupView cup;
    private FeedbackView feedbackMark;
    private Capture capture;
    private boolean recordingDesired, permissionPending;
    private int selectedCup=-1;
    private long generation, permissionGeneration;
    private Runnable returnHome;
    private boolean hasEstimate, paused;
    private double previewStartedAt=Double.NaN;
    private SoundPool sounds;
    private int completionTone;
    private boolean completionToneReady;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().setStatusBarColor(Theme.BACKGROUND);
        getWindow().setNavigationBarColor(Theme.BACKGROUND);
        getWindow().getDecorView().setSystemUiVisibility(0);
        setVolumeControlStream(AudioManager.STREAM_MUSIC);
        sounds=new SoundPool.Builder().setMaxStreams(1).setAudioAttributes(
            new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA)
                .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build()).build();
        sounds.setOnLoadCompleteListener((pool,sample,result)->{
            if(pool==sounds&&sample==completionTone)completionToneReady=result==0;
        });
        completionTone=sounds.load(this,R.raw.fill_complete,1);
        showHome();
    }
    @Override public void onConfigurationChanged(Configuration configuration) {
        super.onConfigurationChanged(configuration);
        if(screen==Screen.MEASURING){
            if(paused)layoutPauseMark();
            else layoutMeasurement();
        }
        if(screen==Screen.HOME)layoutCupCards();
    }
    private int dp(float n){return (int)(n*getResources().getDisplayMetrics().density+.5f);}
    private TextView text(String value,int size,boolean bold){
        TextView v=new TextView(this);v.setText(value);v.setTextColor(Theme.TEXT);v.setTextSize(size);
        v.setGravity(Gravity.CENTER);
        if(bold)v.setTypeface(Typeface.create("sans-serif-medium",Typeface.BOLD));
        return v;
    }
    private Button pill(String label){
        Button b=new Button(this);b.setText(label);b.setAllCaps(false);b.setTextSize(21);b.setTextColor(Theme.TEXT);
        b.setTypeface(Typeface.create("sans-serif-medium",Typeface.BOLD));
        b.setBackground(touchBackground(Theme.BUTTON,100));b.setElevation(0);
        b.setStateListAnimator(null);b.setPadding(dp(24),0,dp(24),0);
        return b;
    }
    private RippleDrawable touchBackground(int color,int radius) {
        GradientDrawable fill=new GradientDrawable();
        fill.setColor(color);
        fill.setCornerRadius(dp(radius));
        return new RippleDrawable(ColorStateList.valueOf(0x33ffffff),fill,null);
    }
    private void newPage(String title,boolean homeIcon){
        page=new LinearLayout(this);page.setOrientation(LinearLayout.VERTICAL);page.setGravity(Gravity.CENTER_HORIZONTAL);
        page.setPadding(dp(24),dp(16),dp(24),dp(8));page.setBackgroundColor(Theme.BACKGROUND);
        setContentView(page);
        page.addView(text("Water Fill",23,true),new LinearLayout.LayoutParams(-1,dp(40)));
        body=new LinearLayout(this);body.setOrientation(LinearLayout.VERTICAL);body.setGravity(Gravity.CENTER);
        page.addView(body,new LinearLayout.LayoutParams(-1,0,1));
        if(!title.isEmpty())body.addView(text(title,26,true),new LinearLayout.LayoutParams(-1,dp(48)));
        if(homeIcon){
            HomeView home=new HomeView(this);
            home.setOnClickListener(v->showHome());
            page.addView(home,new LinearLayout.LayoutParams(dp(56),dp(56)));
        }
    }
    private void clearFeedback(){
        if(returnHome!=null){main.removeCallbacks(returnHome);returnHome=null;}
        if(feedbackMark!=null){feedbackMark.cancel();feedbackMark=null;}
        if(body!=null)body.animate().cancel();
    }
    private void stopCapture(String reason){
        recordingDesired=false;
        if(cup!=null)cup.pauseEffects();
        if(capture!=null&&!capture.cancelled){capture.endReason=reason;capture.cancelled=true;}
        getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
    }
    private void showHome(){
        ++generation;
        clearFeedback();stopCapture("home");permissionPending=false;
        screen=Screen.HOME;selectedCup=-1;action=null;startAction=null;cupPanel=null;cup=null;controls=null;
        newPage("Choose your cup",false);
        cupCards=new LinearLayout(this);cupCards.setGravity(Gravity.CENTER);
        for(int type=0;type<2;++type){
            final int choice=type;
            LinearLayout card=new LinearLayout(this);card.setOrientation(LinearLayout.VERTICAL);card.setGravity(Gravity.CENTER);
            card.setPadding(dp(8),dp(8),dp(8),dp(12));card.setClickable(true);card.setFocusable(true);
            card.setBackground(touchBackground(Theme.SURFACE,18));
            card.setContentDescription(type==0?"Select Cylinder":"Select Tapered");
            card.addView(new CupView(this,type==1,true),new LinearLayout.LayoutParams(-1,0,1));
            card.addView(text(type==0?"Cylinder":"Tapered",19,true),new LinearLayout.LayoutParams(-1,-2));
            card.setOnClickListener(v->{
                selectedCup=choice;
                showMeasurement();
            });
            LinearLayout.LayoutParams size=new LinearLayout.LayoutParams(0,-1,1);
            size.setMargins(dp(5),dp(6),dp(5),dp(6));
            cupCards.addView(card,size);
        }
        body.addView(cupCards);
        layoutCupCards();
        Switch sound=new Switch(this);
        sound.setText("Completion sound");
        sound.setTextColor(Theme.TEXT);
        sound.setPadding(dp(12),0,dp(12),0);
        sound.setSwitchPadding(dp(12));
        sound.setThumbTintList(ColorStateList.valueOf(Theme.TEXT));
        sound.setTrackTintList(new ColorStateList(
            new int[][]{{android.R.attr.state_checked},{}},
            new int[]{Theme.BUTTON,Theme.MUTED}));
        sound.setChecked(completionSoundEnabled());
        sound.setOnCheckedChangeListener((button,enabled)->
            getPreferences(MODE_PRIVATE).edit().putBoolean(COMPLETION_SOUND,enabled).apply());
        body.addView(sound,new LinearLayout.LayoutParams(-2,dp(48)));
    }
    private void layoutCupCards(){
        int available=getResources().getConfiguration().screenWidthDp-48;
        cupCards.setLayoutParams(new LinearLayout.LayoutParams(dp(Math.max(1,Math.min(available,620))),0,1));
    }
    private void showMeasurement(){
        screen=Screen.MEASURING;
        paused=false;hasEstimate=false;previewStartedAt=Double.NaN;
        newPage("",true);
        cup=new CupView(this,selectedCup==1,false);
        cup.reset();
        cupPanel=new FrameLayout(this);
        cupPanel.addView(cup,new FrameLayout.LayoutParams(-1,-1));
        startAction=new ImageButton(this);
        startAction.setBackground(null);
        startAction.setScaleType(ImageView.ScaleType.CENTER_INSIDE);
        startAction.setImageResource(R.drawable.ic_play_rounded);
        startAction.setImageTintList(new ColorStateList(
            new int[][]{{-android.R.attr.state_enabled},{android.R.attr.state_pressed},
                {android.R.attr.state_focused},{}},
            new int[]{Theme.MUTED,0xff3e78b7,0xff3e78b7,Theme.BUTTON}));
        startAction.setContentDescription("Start");
        cupPanel.addView(startAction,new FrameLayout.LayoutParams(dp(96),dp(96),Gravity.CENTER));
        startAction.setOnClickListener(v->requestStart());
        controls=new LinearLayout(this);
        controls.setOrientation(LinearLayout.VERTICAL);controls.setGravity(Gravity.CENTER);
        controls.addView(text(selectedCup==1?"Tapered":"Cylinder",24,true));
        TextView target=text("90% target",14,false);target.setTextColor(Theme.MUTED);
        controls.addView(target);
        status=text("Tap Start before pouring.",16,false);
        status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        status.setTextColor(Theme.MUTED);
        status.setMinHeight(dp(42));
        controls.addView(status,new LinearLayout.LayoutParams(-1,-2));
        action=pill("Restart");
        action.setVisibility(View.INVISIBLE);
        LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(dp(164),dp(50));
        p.setMargins(0,dp(6),0,dp(8));
        controls.addView(action,p);
        body.addView(cupPanel);body.addView(controls);
        layoutMeasurement();
        action.setOnClickListener(v->resetTrial());
    }
    private void resetTrial(){
        ++generation;
        permissionPending=false;
        clearFeedback();
        stopCapture("restart");
        showMeasurement();
    }
    private void layoutMeasurement(){
        boolean landscape=getResources().getConfiguration().orientation==Configuration.ORIENTATION_LANDSCAPE;
        body.setOrientation(landscape?LinearLayout.HORIZONTAL:LinearLayout.VERTICAL);
        cupPanel.setLayoutParams(landscape?new LinearLayout.LayoutParams(0,-1,1.25f):
            new LinearLayout.LayoutParams(-1,0,1));
        controls.setLayoutParams(landscape?new LinearLayout.LayoutParams(0,-2,1):
            new LinearLayout.LayoutParams(-1,-2));
    }
    private void requestStart(){
        if(screen!=Screen.MEASURING||paused||recordingDesired||selectedCup<0||permissionPending)return;
        if(checkSelfPermission(Manifest.permission.RECORD_AUDIO)==PackageManager.PERMISSION_GRANTED)startTrial();
        else{
            permissionPending=true;permissionGeneration=generation;startAction.setEnabled(false);
            requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO},MIC_PERMISSION);
        }
    }
    @Override public void onRequestPermissionsResult(int request,String[] permissions,int[] results){
        super.onRequestPermissionsResult(request,permissions,results);
        if(request!=MIC_PERMISSION||screen!=Screen.MEASURING||permissionGeneration!=generation)return;
        permissionPending=false;startAction.setEnabled(true);
        if(results.length>0&&results[0]==PackageManager.PERMISSION_GRANTED)startTrial();
        else status.setText("Microphone access is needed to start.");
    }
    private void startTrial(){
        ++generation;
        cup.reset();cup.showPending();status.setText("Wait while we learn the background.");
        startAction.setVisibility(View.GONE);
        action.setVisibility(View.VISIBLE);
        recordingDesired=true;
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        launchCapture();
    }
    private void launchCapture(){
        if(!recordingDesired||capture!=null||screen!=Screen.MEASURING)return;
        capture=new Capture(selectedCup,generation);capture.start();
    }
    private void showResult(double[] row){
        if(screen!=Screen.MEASURING||paused)return;
        if(row[COMPLETION]==1){showSuccess();return;}
        if(row[PAUSED]==1){showPaused();return;}
        int state=(int)row[0];
        boolean pouring=row[POURING]==1;
        if(pouring && Double.isFinite(row[2]) && Double.isFinite(row[6])){
            hasEstimate=true;
            cup.setEstimate(row[2],row[6],state==TRACKING);
        }else if(hasEstimate){
            // If the signal drops out briefly, keep the last number on screen.
            cup.holdEstimate();
            setStatus("Listening again… · Last estimate");
            return;
        }else if(pouring&&row[PREVIEW_CONFIRMED]==1){
            // The moving water is a preview while we wait for the first estimate.
            if(!Double.isFinite(previewStartedAt))previewStartedAt=row[1];
            double elapsed=Math.max(0,row[1]-previewStartedAt);
            if(elapsed<PREVIEW_TIMEOUT_SECONDS){
                cup.showProvisionalLevel(Math.min(PREVIEW_MAX_FRACTION,elapsed*PREVIEW_FRACTION_PER_SECOND));
                setStatus("Calibrating · Preview");
            }else{
                cup.showPending();
                setStatus("Unable to estimate · Listening");
            }
            return;
        }else if(Double.isFinite(previewStartedAt)){
            cup.holdEstimate();
            setStatus("Listening again…");
            return;
        }else{
            cup.showPending();
        }
        setStatus(state==0?"Learning background…":!pouring&&!hasEstimate?"Ready. You can start pouring.":
            state>=0&&state<STATUSES.length?STATUSES[state]:"Uncertain");
    }
    private void showPaused(){
        paused=true;
        stopCapture("pour_paused");
        String lastEstimate=cup.lastEstimateLabel();
        newPage("",true);
        if(lastEstimate!=null){
            TextView estimate=text(lastEstimate,44,true);
            estimate.setContentDescription("Last estimate: "+lastEstimate);
            body.addView(estimate,new LinearLayout.LayoutParams(-1,-2));
        }
        feedbackMark=new FeedbackView(this,FeedbackView.Mark.PAUSE);
        body.addView(feedbackMark);
        layoutPauseMark();
        TextView heading=text("Paused",28,true);
        heading.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        body.addView(heading,new LinearLayout.LayoutParams(-1,-2));
        action=pill("↻");
        action.setTextSize(26);
        action.setContentDescription("Restart");
        LinearLayout.LayoutParams buttonSize=new LinearLayout.LayoutParams(dp(94),dp(50));
        buttonSize.topMargin=dp(12);
        body.addView(action,buttonSize);
        action.setOnClickListener(v->resetTrial());
        feedbackMark.play(null);
        vibrate(false);
    }
    private void layoutPauseMark(){
        int heightDp=getResources().getConfiguration().screenHeightDp;
        int size=dp(Math.max(70,Math.min(176,heightDp-(hasEstimate?270:245))));
        feedbackMark.setLayoutParams(new LinearLayout.LayoutParams(size,size));
    }
    private void setStatus(String message){
        if(!message.contentEquals(status.getText()))status.setText(message);
    }
    private boolean completionSoundEnabled(){
        return getPreferences(MODE_PRIVATE).getBoolean(COMPLETION_SOUND,true);
    }
    private void playCompletionSound(){
        if(sounds!=null&&completionToneReady&&completionSoundEnabled())
            sounds.play(completionTone,1,1,1,0,1);
    }
    private void vibrate(boolean completed){
        Vibrator vibrator;
        if(Build.VERSION.SDK_INT>=31){
            VibratorManager manager=getSystemService(VibratorManager.class);
            vibrator=manager==null?null:manager.getDefaultVibrator();
        }else vibrator=getSystemService(Vibrator.class);
        if(vibrator==null||!vibrator.hasVibrator())return;
        if(Build.VERSION.SDK_INT>=33){
            VibrationEffect effect=VibrationEffect.createPredefined(
                completed?VibrationEffect.EFFECT_DOUBLE_CLICK:VibrationEffect.EFFECT_CLICK);
            vibrator.vibrate(effect,VibrationAttributes.createForUsage(VibrationAttributes.USAGE_MEDIA));
        }else if(Build.VERSION.SDK_INT>=26){
            VibrationEffect effect=VibrationEffect.createOneShot(
                completed?210:110,VibrationEffect.DEFAULT_AMPLITUDE);
            AudioAttributes usage=new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).build();
            vibrator.vibrate(effect,usage);
        }else vibrator.vibrate(completed?210:110);
    }
    private void showSuccess(){
        if(screen!=Screen.MEASURING)return;
        stopCapture("threshold_90");screen=Screen.SUCCESS;
        vibrate(true);
        action.setVisibility(View.INVISIBLE);long token=generation;
        body.animate().alpha(0).setDuration(160).withEndAction(()->{
            if(screen!=Screen.SUCCESS||generation!=token)return;
            newPage("",true);feedbackMark=new FeedbackView(this,FeedbackView.Mark.COMPLETE);
            body.addView(feedbackMark,new LinearLayout.LayoutParams(-1,-1));
            feedbackMark.play(()->{
                if(screen!=Screen.SUCCESS||generation!=token)return;
                // Give the finished check a full second on screen before going back home.
                returnHome=()->{if(screen==Screen.SUCCESS&&generation==token)showHome();};
                main.postDelayed(returnHome,SUCCESS_HOLD_MS);
            });
        }).start();
    }
    @Override protected void onStop(){
        if(screen!=Screen.HOME)showHome();
        super.onStop();
    }
    @Override protected void onDestroy(){
        if(sounds!=null){sounds.release();sounds=null;}
        super.onDestroy();
    }
    @Override public void onBackPressed(){
        if(screen!=Screen.HOME)showHome();else super.onBackPressed();
    }
    private final class Capture extends Thread{
        private volatile boolean cancelled;
        private volatile String endReason="stopped";
        private final int cupType;
        private final long token;
        Capture(int type,long token){cupType=type;this.token=token;}
        @Override public void run(){
            AudioRecord mic=null;long handle=0;TrialLog log=null;String error=null;
            try{
                // Read the mic and run the native estimator off the UI thread.
                if(cancelled)return;
                int channel=AudioFormat.CHANNEL_IN_MONO,encoding=AudioFormat.ENCODING_PCM_16BIT;
                int minimum=AudioRecord.getMinBufferSize(SAMPLE_RATE,channel,encoding);
                if(minimum<=0)throw new IllegalStateException();
                mic=new AudioRecord(MediaRecorder.AudioSource.MIC,SAMPLE_RATE,channel,encoding,Math.max(minimum,SAMPLE_RATE/2));
                if(mic.getState()!=AudioRecord.STATE_INITIALIZED)throw new IllegalStateException();
                handle=createEstimator(mic.getSampleRate(),cupType);mic.startRecording();
                if(mic.getRecordingState()!=AudioRecord.RECORDSTATE_RECORDING)throw new IllegalStateException();
                log=new TrialLog(MainActivity.this,cupType,mic.getSampleRate());
                short[] audio=new short[BLOCK_SIZE];double[] row=new double[RESULT_SIZE];long nextDisplay=0;
                AtomicBoolean displayPending=new AtomicBoolean();
                boolean terminalUpdateQueued=false;
                while(!cancelled){
                    int count=mic.read(audio,0,audio.length,AudioRecord.READ_BLOCKING);
                    if(cancelled)break;
                    if(count<0)throw new IllegalStateException();
                    if(count==0)continue;
                    log.audio(audio,count);row[1]=-1;
                    long before=SystemClock.elapsedRealtimeNanos();
                    processAudio(handle,audio,count,row);
                    double processingMs=(SystemClock.elapsedRealtimeNanos()-before)/1e6;
                    if(row[1]<0)continue;
                    log.estimate(row,processingMs);
                    long now=SystemClock.elapsedRealtime();
                    // Space out ordinary redraws. Completion and pause can go through right away.
                    boolean terminal=row[COMPLETION]==1||row[PAUSED]==1;
                    if(terminalUpdateQueued||(!terminal&&(now<nextDisplay||!displayPending.compareAndSet(false,true))))continue;
                    terminalUpdateQueued=terminal;
                    nextDisplay=now+100;
                    double[] snapshot=row.clone();
                    runOnUiThread(()->{
                        if(!terminal)displayPending.set(false);
                        if(!cancelled&&capture==this&&generation==token&&screen==Screen.MEASURING)showResult(snapshot);
                    });
                }
            }catch(SecurityException e){error="Microphone permission denied";}
            catch(IllegalArgumentException|IllegalStateException e){error="Microphone unavailable";}
            catch(Exception e){error="Could not save trial recording";}
            finally{
                if(mic!=null){
                    // Release the mic first so our own completion sound stays out of this recording.
                    mic.release();
                    runOnUiThread(()->{
                        if(capture==this&&generation==token&&screen==Screen.SUCCESS)playCompletionSound();
                    });
                }
                if(handle!=0)deleteEstimator(handle);
                if(log!=null)try{log.endReason=error==null?endReason:error;log.close();}catch(Exception e){error="Could not finish trial log";}
                String failure=error;
                runOnUiThread(()->{
                    if(capture!=this)return;capture=null;
                    if(isFinishing()||isDestroyed())return;
                    if(!cancelled&&generation==token&&screen==Screen.MEASURING){
                        resetTrial();
                        setStatus(failure==null?"Stopped":failure);
                    }
                    launchCapture();
                });
            }
        }
    }
}
