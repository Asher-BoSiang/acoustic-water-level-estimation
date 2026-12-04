package org.waterlevel;

import android.Manifest;
import android.app.Activity;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.media.AudioFormat;
import android.media.AudioRecord;
import android.media.MediaRecorder;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import java.util.Locale;

public final class MainActivity extends Activity {
    private enum Screen { HOME, MEASURING, SUCCESS }
    private static final int MIC_PERMISSION=1, SAMPLE_RATE=48000, BLOCK_SIZE=512;
    static final long SUCCESS_HOLD_MS=1000;
    private static final String[] STATUSES={"Learning background", "Waiting for sound", "Calibrating",
        "Tracking", "Recalibrating", "Predicted", "Uncertain"};
    static { System.loadLibrary("water_level"); }
    private static native long createEstimator(int sampleRate,int cupType);
    private static native void deleteEstimator(long handle);
    private static native void processAudio(long handle,short[] audio,int length,double[] result);

    private final Handler main=new Handler(Looper.getMainLooper());
    private Screen screen=Screen.HOME;
    private LinearLayout page, body;
    private Button action;
    private TextView status;
    private CupView cup;
    private SuccessView success;
    private Capture capture;
    private boolean recordingDesired, permissionPending;
    private int selectedCup=-1, homeChoice=-1;
    private long generation, permissionGeneration;
    private Runnable returnHome;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().setStatusBarColor(Theme.BACKGROUND);
        getWindow().setNavigationBarColor(Theme.BACKGROUND);
        getWindow().getDecorView().setSystemUiVisibility(0);
        showHome();
    }
    private int dp(float n){return (int)(n*getResources().getDisplayMetrics().density+.5f);}
    private TextView text(String value,int size,boolean bold){
        TextView v=new TextView(this);v.setText(value);v.setTextColor(Color.WHITE);v.setTextSize(size);
        v.setGravity(Gravity.CENTER);
        if(bold)v.setTypeface(Typeface.create("sans-serif-medium",Typeface.BOLD));
        return v;
    }
    private Button pill(String label){
        Button b=new Button(this);b.setText(label);b.setAllCaps(false);b.setTextSize(21);b.setTextColor(Color.WHITE);
        b.setTypeface(Typeface.create("sans-serif-medium",Typeface.BOLD));
        GradientDrawable bg=new GradientDrawable();bg.setColor(Theme.WATER);bg.setCornerRadius(dp(100));
        b.setBackground(bg);b.setElevation(0);b.setStateListAnimator(null);b.setPadding(dp(24),0,dp(24),0);
        return b;
    }
    private void newPage(String title,boolean homeIcon){
        page=new LinearLayout(this);page.setOrientation(LinearLayout.VERTICAL);page.setGravity(Gravity.CENTER_HORIZONTAL);
        page.setPadding(dp(24),dp(16),dp(24),dp(8));page.setBackgroundColor(Theme.BACKGROUND);
        setContentView(page);
        page.addView(text("Water Fill",25,true),new LinearLayout.LayoutParams(-1,dp(46)));
        body=new LinearLayout(this);body.setOrientation(LinearLayout.VERTICAL);body.setGravity(Gravity.CENTER);
        page.addView(body,new LinearLayout.LayoutParams(-1,0,1));
        if(!title.isEmpty())body.addView(text(title,28,true),new LinearLayout.LayoutParams(-1,dp(60)));
        if(homeIcon){
            HomeView home=new HomeView(this);
            home.setOnClickListener(v->showHome());
            page.addView(home,new LinearLayout.LayoutParams(dp(56),dp(56)));
        }else page.addView(new View(this),new LinearLayout.LayoutParams(1,dp(24)));
    }
    private void clearSuccess(){
        if(returnHome!=null){main.removeCallbacks(returnHome);returnHome=null;}
        if(success!=null){success.cancel();success=null;}
        if(body!=null)body.animate().cancel();
    }
    private void stopCapture(String reason){
        recordingDesired=false;
        if(capture!=null){capture.endReason=reason;capture.cancelled=true;}
        getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
    }
    private void showHome(){
        ++generation;
        clearSuccess();stopCapture("home");permissionPending=false;
        screen=Screen.HOME;selectedCup=-1;homeChoice=-1;
        newPage("Choose your cup",false);
        LinearLayout cards=new LinearLayout(this);cards.setGravity(Gravity.CENTER);
        TextView[] names=new TextView[2];
        for(int type=0;type<2;++type){
            final int choice=type;
            LinearLayout card=new LinearLayout(this);card.setOrientation(LinearLayout.VERTICAL);card.setGravity(Gravity.CENTER);
            card.setPadding(dp(8),dp(8),dp(8),dp(12));card.setClickable(true);card.setFocusable(true);
            card.setContentDescription(type==0?"Select Cylinder":"Select Tapered");
            card.addView(new CupView(this,type==1,true),new LinearLayout.LayoutParams(-1,dp(210)));
            names[type]=text(type==0?"Cylinder":"Tapered",21,true);card.addView(names[type]);
            card.setOnClickListener(v->{
                homeChoice=choice;
                for(int i=0;i<names.length;i++)names[i].setAlpha(i==choice?1:.55f);
                action.setEnabled(true);action.setAlpha(1);
                v.announceForAccessibility(choice==0?"Cylinder selected":"Tapered selected");
            });
            cards.addView(card,new LinearLayout.LayoutParams(0,-2,1));
        }
        body.addView(cards,new LinearLayout.LayoutParams(-1,-2));
        action=pill("Start");action.setEnabled(false);action.setAlpha(.55f);
        LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,dp(54));p.setMargins(dp(12),dp(28),dp(12),0);
        body.addView(action,p);
        action.setOnClickListener(v->{if(homeChoice>=0){selectedCup=homeChoice;showMeasurement();requestStart();}});
    }
    private void showMeasurement(){
        screen=Screen.MEASURING;
        newPage("Filling",true);
        cup=new CupView(this,selectedCup==1,false);
        body.addView(cup,new LinearLayout.LayoutParams(-1,0,1));
        status=text("Ready",15,false);body.addView(status,new LinearLayout.LayoutParams(-1,dp(36)));
        action=pill("Start");
        LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,dp(54));p.setMargins(dp(12),dp(12),dp(12),dp(10));
        body.addView(action,p);
        action.setOnClickListener(v->requestStart());
    }
    private void requestStart(){
        if(screen!=Screen.MEASURING||selectedCup<0||permissionPending)return;
        if(checkSelfPermission(Manifest.permission.RECORD_AUDIO)==PackageManager.PERMISSION_GRANTED)startTrial();
        else{
            permissionPending=true;permissionGeneration=generation;action.setEnabled(false);
            requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO},MIC_PERMISSION);
        }
    }
    @Override public void onRequestPermissionsResult(int request,String[] permissions,int[] results){
        super.onRequestPermissionsResult(request,permissions,results);
        if(request!=MIC_PERMISSION||screen!=Screen.MEASURING||permissionGeneration!=generation)return;
        permissionPending=false;action.setEnabled(true);
        if(results.length>0&&results[0]==PackageManager.PERMISSION_GRANTED)startTrial();
        else status.setText("Microphone access is needed to start.");
    }
    private void startTrial(){
        stopCapture("restart");++generation;clearSuccess();
        cup.reset();status.setText("Wait while we learn the background.");
        action.setText("Restart");recordingDesired=true;
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        launchCapture();
    }
    private void launchCapture(){
        if(!recordingDesired||capture!=null||screen!=Screen.MEASURING)return;
        capture=new Capture(selectedCup,generation);capture.start();
    }
    private void showResult(double[] row){
        if(screen!=Screen.MEASURING)return;
        if(row[5]==1){showSuccess();return;}
        cup.setEstimate(row[2],row[6],selectedCup==1?row[7]:1);
        int state=(int)row[0];
        status.setText(state==0?"Wait while we learn the background.":state==1?"Ready. You can start pouring.":
            state>=0&&state<STATUSES.length?STATUSES[state]:"Uncertain");
    }
    private void showSuccess(){
        if(screen!=Screen.MEASURING)return;
        stopCapture("threshold_90");screen=Screen.SUCCESS;
        action.setVisibility(View.INVISIBLE);long token=generation;
        body.animate().alpha(0).setDuration(160).withEndAction(()->{
            if(screen!=Screen.SUCCESS||generation!=token)return;
            newPage("",true);success=new SuccessView(this);
            body.addView(success,new LinearLayout.LayoutParams(-1,-1));
            success.play(()->{
                if(screen!=Screen.SUCCESS||generation!=token)return;
                // The one-second hold starts AFTER the ring/check animation ends.
                returnHome=()->{if(screen==Screen.SUCCESS&&generation==token)showHome();};
                main.postDelayed(returnHome,SUCCESS_HOLD_MS);
            });
        }).start();
    }
    @Override protected void onStop(){
        if(screen!=Screen.HOME)showHome();
        super.onStop();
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
                if(cancelled)return;
                int channel=AudioFormat.CHANNEL_IN_MONO,encoding=AudioFormat.ENCODING_PCM_16BIT;
                int minimum=AudioRecord.getMinBufferSize(SAMPLE_RATE,channel,encoding);
                if(minimum<=0)throw new IllegalStateException();
                mic=new AudioRecord(MediaRecorder.AudioSource.MIC,SAMPLE_RATE,channel,encoding,Math.max(minimum,SAMPLE_RATE/2));
                if(mic.getState()!=AudioRecord.STATE_INITIALIZED)throw new IllegalStateException();
                handle=createEstimator(mic.getSampleRate(),cupType);mic.startRecording();
                if(mic.getRecordingState()!=AudioRecord.RECORDSTATE_RECORDING)throw new IllegalStateException();
                log=new TrialLog(MainActivity.this,cupType,mic.getSampleRate());
                short[] audio=new short[BLOCK_SIZE];double[] row=new double[8];long nextDisplay=0;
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
                    if(now>=nextDisplay||row[5]==1){
                        nextDisplay=now+100;double[] snapshot=row.clone();
                        runOnUiThread(()->{
                            if(!cancelled&&capture==this&&generation==token&&screen==Screen.MEASURING)showResult(snapshot);
                        });
                    }
                }
            }catch(SecurityException e){error="Microphone permission denied";}
            catch(IllegalArgumentException|IllegalStateException e){error="Microphone unavailable";}
            catch(Exception e){error="Could not save trial recording";}
            finally{
                if(mic!=null)mic.release();
                if(handle!=0)deleteEstimator(handle);
                if(log!=null)try{log.endReason=error==null?endReason:error;log.close();}catch(Exception e){error="Could not finish trial log";}
                String failure=error;
                runOnUiThread(()->{
                    if(capture!=this)return;capture=null;
                    if(isFinishing()||isDestroyed())return;
                    if(!cancelled&&generation==token&&screen==Screen.MEASURING){
                        recordingDesired=false;action.setText("Start");status.setText(failure==null?"Stopped":failure);
                        getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                    }
                    launchCapture();
                });
            }
        }
    }
}
