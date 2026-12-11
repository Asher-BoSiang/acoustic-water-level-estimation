package org.waterlevel;

import android.Manifest;
import android.app.Activity;
import android.app.Instrumentation;
import android.content.ComponentName;
import android.content.Intent;
import android.content.pm.ActivityInfo;
import android.content.res.Configuration;
import android.graphics.Bitmap;
import android.os.Bundle;
import android.os.SystemClock;
import android.view.View;
import android.view.ViewGroup;
import android.view.Gravity;
import android.widget.TextView;
import android.widget.CompoundButton;
import android.widget.LinearLayout;
import android.widget.FrameLayout;
import android.widget.ImageButton;
import org.json.JSONObject;
import java.io.File;
import java.io.FileOutputStream;
import java.io.RandomAccessFile;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.nio.file.Files;
import java.util.List;

/** UI fixtures are simulated. Live capture is exercised separately from fixtures. */
public final class CupUiInstrumentation extends Instrumentation {
    private Activity activity;
    @Override public void onCreate(Bundle args){super.onCreate(args);start();}
    private View find(View v,String label){
        if(v.getVisibility()!=View.VISIBLE)return null;
        if(label.contentEquals(v.getContentDescription()==null?"":v.getContentDescription())||
            v instanceof TextView&&label.contentEquals(((TextView)v).getText()))return v;
        if(v instanceof ViewGroup)for(int i=0;i<((ViewGroup)v).getChildCount();i++){
            View found=find(((ViewGroup)v).getChildAt(i),label);if(found!=null)return found;
        }
        return null;
    }
    private View find(String label){return find(activity.getWindow().getDecorView(),label);}
    private void tap(String label){
        boolean[] tapped={false};
        runOnMainSync(()->{
            View v=find(label);
            if(v!=null&&v.isClickable()&&v.isEnabled()){
                v.performClick();
                tapped[0]=true;
            }
        });
        if(!tapped[0])throw new AssertionError("Missing action: "+label);
        waitForIdleSync();
    }
    private Object field(String name)throws Exception{
        Field f=MainActivity.class.getDeclaredField(name);f.setAccessible(true);return f.get(activity);
    }
    private Object cupField(String name)throws Exception{
        Field f=CupView.class.getDeclaredField(name);f.setAccessible(true);return f.get(field("cup"));
    }
    private void checkReady()throws Exception{
        View start=find("Start");
        CupView cup=(CupView)field("cup");
        if(!(start instanceof ImageButton)||((ImageButton)start).getDrawable()==null||start.getParent()!=cup.getParent()||
           ((FrameLayout.LayoutParams)start.getLayoutParams()).gravity!=Gravity.CENTER||
           find("Restart")!=null||(Boolean)field("recordingDesired")||(Boolean)cupField("loading")||
           (Float)cupField("targetLevel")!=0)
            throw new AssertionError("Ready must show a centered play button on an idle, empty cup");
    }
    private void call(String name,Class<?>[] types,Object... args)throws Exception{
        Method m=MainActivity.class.getDeclaredMethod(name,types);m.setAccessible(true);
        runOnMainSync(()->{try{m.invoke(activity,args);}catch(Exception e){throw new RuntimeException(e);}});waitForIdleSync();
    }
    private void fixture(double percent,boolean event,double height,double bottom)throws Exception{
        fixture(3,8.5,percent,event,height,bottom);
    }
    private void fixture(int status,double seconds,double percent,boolean event,double height,double bottom)throws Exception{
        fixture(status,seconds,percent,event,height,bottom,status>=2&&status<=5,status>=2,false);
    }
    private void fixture(int status,double seconds,double percent,boolean event,double height,double bottom,
                         boolean pouring,boolean confirmed,boolean paused)throws Exception{
        call("showResult",new Class<?>[]{double[].class},(Object)new double[]{
            status,seconds,percent,8.4,1100,event?1:0,height,bottom,pouring?1:0,confirmed?1:0,paused?1:0});
    }
    private void rotate(int requested,int expected){
        runOnMainSync(()->activity.setRequestedOrientation(requested));
        long deadline=SystemClock.uptimeMillis()+4000;
        do{
            waitForIdleSync();
            if(activity.getResources().getConfiguration().orientation==expected)return;
            SystemClock.sleep(50);
        }while(SystemClock.uptimeMillis()<deadline);
        throw new AssertionError("Orientation did not change");
    }
    private void screenshot(String name)throws Exception{
        waitForIdleSync();SystemClock.sleep(180);
        Bitmap image=getUiAutomation().takeScreenshot();if(image==null)throw new AssertionError("No screenshot");
        File folder=new File(getTargetContext().getExternalFilesDir(null),"ui-test");folder.mkdirs();
        try(FileOutputStream f=new FileOutputStream(new File(folder,name+".png"))){image.compress(Bitmap.CompressFormat.PNG,100,f);}
        image.recycle();
    }
    private void checkLog()throws Exception{
        File folder;
        try(TrialLog log=new TrialLog(getTargetContext(),1,48000)){
            folder=log.folder();log.audio(new short[512],512);
            log.estimate(new double[]{3,.5,72,8,1000,0,.8,.63},.2);
            log.estimate(new double[]{3,.6,90,8,1200,1,.94,.63},.3);
            log.estimate(new double[]{5,.7,91,8,1200,1,.95,.63},.2);
            log.endReason="instrumented_fixture";
        }
        try(RandomAccessFile wav=new RandomAccessFile(new File(folder,"audio.wav"),"r")){
            if(wav.length()!=44+1024)throw new AssertionError("WAV size is wrong");
            wav.seek(40);int bytes=wav.readUnsignedByte()|(wav.readUnsignedByte()<<8)|(wav.readUnsignedByte()<<16)|(wav.readUnsignedByte()<<24);
            if(bytes!=1024)throw new AssertionError("WAV header not finalized");
        }
        List<String> lines=Files.readAllLines(new File(folder,"estimates.csv").toPath());
        if(lines.size()!=4||!lines.get(2).split(",")[5].equals("1")||!lines.get(3).split(",")[5].equals("0"))
            throw new AssertionError("CSV must log one completion event");
        JSONObject meta=new JSONObject(new String(Files.readAllBytes(new File(folder,"metadata.json").toPath()),java.nio.charset.StandardCharsets.UTF_8));
        if(meta.getInt("sample_count")!=512)throw new AssertionError("Metadata sample count");
    }
    @Override public void onStart(){
        Bundle result=new Bundle();
        try{
            getUiAutomation().grantRuntimePermission(getTargetContext().getPackageName(),Manifest.permission.RECORD_AUDIO);
            activity=startActivitySync(new Intent(Intent.ACTION_MAIN).setComponent(new ComponentName(getTargetContext(),MainActivity.class)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            waitForIdleSync();
            if(find("Start")!=null)throw new AssertionError("Home must not have a Start button");
            CompoundButton sound=(CompoundButton)find("Completion sound");
            boolean originalSound=sound.isChecked();
            if(originalSound)tap("Completion sound");
            if(activity.getPreferences(Activity.MODE_PRIVATE).getBoolean("completion_sound",true))
                throw new AssertionError("Mute preference not saved");
            screenshot("01-selection");
            tap("Select Tapered");
            checkReady();
            if(!field("screen").toString().equals("MEASURING")||find("Start")==null)
                throw new AssertionError("Cup tap must open the Start screen");
            SystemClock.sleep(300);
            if((Boolean)field("recordingDesired")||field("capture")!=null||find("Restart")!=null)
                throw new AssertionError("Selecting a cup started recording");
            screenshot("00-tapered-ready");
            tap("Start");
            if(find("Restart")==null||find("Start")!=null)
                throw new AssertionError("Only Restart should be visible during recording");
            Object activeCapture=field("capture");
            rotate(ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE,Configuration.ORIENTATION_LANDSCAPE);
            if(activeCapture==null||field("capture")!=activeCapture||find("Restart")==null||
               ((LinearLayout)field("body")).getOrientation()!=LinearLayout.HORIZONTAL)
                throw new AssertionError("Landscape must preserve the active trial and use a side-by-side layout");
            tap("Restart");
            checkReady();
            tap("Start");
            // Stop live fixture updates without leaving the measurement screen.
            call("stopCapture",new Class<?>[]{String.class},"instrumented_fixture");
            fixture(1,.6,Double.NaN,false,Double.NaN,.63);
            if((Float)cupField("targetLevel")!=0 || !(Boolean)cupField("loading") || cupField("fillLabel")!=null)
                throw new AssertionError("Waiting for pouring should show loading in an empty cup");
            fixture(2,.9,Double.NaN,false,Double.NaN,.63,false,false,false);
            if((Float)cupField("targetLevel")!=0||find("Calibrating · Preview")!=null)
                throw new AssertionError("Unconfirmed sound must not start preview");
            fixture(2,1,Double.NaN,false,Double.NaN,.63);
            if(!(Boolean)cupField("loading"))throw new AssertionError("Loading should stay until the water starts rising");
            fixture(2,3,Double.NaN,false,Double.NaN,.63);
            float previewHeight=(Float)cupField("targetLevel");
            if(previewHeight<=.17f || (Boolean)cupField("loading") ||
               find("Calibrating · Preview")==null || !"—".equals(cupField("fillLabel")))
                throw new AssertionError("Tapered calibration should preview a rising level without a percentage");
            screenshot("06-calibrating-preview");
            fixture(3,3.1,20,false,.27,.63);
            if(!"20%".equals(cupField("fillLabel")) || Math.abs((Float)cupField("targetLevel")-.27f)>.001f)
                throw new AssertionError("First estimate must retarget the visible water");
            if((Boolean)cupField("motionAllowed") && (Long)cupField("handoffEnd")<=(Long)cupField("tweenStart"))
                throw new AssertionError("The first estimate needs a smooth handoff");
            fixture(72,false,.8,.63);SystemClock.sleep(200);
            if(!((CupView)field("cup")).getContentDescription().toString().contains("72"))throw new AssertionError("Percentage missing");
            screenshot("02-tapered-landscape");
            fixture(5,9,74,false,.82,.63);
            if(find("Predicted")==null||!"74%".equals(cupField("fillLabel")))
                throw new AssertionError("A model prediction should keep displaying a percentage");
            fixture(6,10.3,Double.NaN,false,Double.NaN,.63);
            if(find("Listening again… · Last estimate")==null||!"74%".equals(cupField("fillLabel")))
                throw new AssertionError("Signal loss should preserve the last percentage");
            screenshot("05-listening-landscape");
            fixture(78,false,.85,.63);
            if(find("Tracking")==null||find("Estimated fill 78 percent")==null)
                throw new AssertionError("Water level didn't resume after signal returned");
            rotate(ActivityInfo.SCREEN_ORIENTATION_PORTRAIT,Configuration.ORIENTATION_PORTRAIT);
            fixture(5,10,95,false,.98,.63,false,true,false);
            if(!"78%".equals(cupField("fillLabel"))||!field("screen").toString().equals("MEASURING"))
                throw new AssertionError("A silent prediction must freeze the last value without completing");
            fixture(5,11,96,false,.98,.63,false,true,true);
            TextView pausedTitle=(TextView)find("Paused"), pausedPercent=(TextView)find("78%");
            View restart=find("↻");
            View pauseMark=(View)field("feedbackMark");
            if(pausedTitle==null||restart==null||pauseMark==null||pausedPercent==null||
               pausedPercent.getTextSize()<=pausedTitle.getTextSize()||pausedPercent.getBottom()>pauseMark.getTop()||
               pauseMark.getBottom()>pausedTitle.getTop()||pausedTitle.getBottom()>restart.getTop())
                throw new AssertionError("A larger percentage must appear above the pause mark, title, and refresh");
            tap("Restart");
            checkReady();
            tap("Start");
            if(!(Boolean)cupField("loading") || cupField("fillLabel")!=null ||
               (Float)cupField("targetLevel")!=0 || (Boolean)field("paused"))
                throw new AssertionError("Restart kept old result");
            call("stopCapture",new Class<?>[]{String.class},"instrumented_fixture");
            // The native gate latches completion on the first supported 90% row.
            long thresholdTime=SystemClock.uptimeMillis();
            fixture(90,true,.94,.63);
            if(!field("screen").toString().equals("SUCCESS"))throw new AssertionError("Missing success state");
            long homeDeadline=thresholdTime+4500;
            while(!field("screen").toString().equals("HOME")&&SystemClock.uptimeMillis()<homeDeadline){
                SystemClock.sleep(50);waitForIdleSync();
            }
            if(!field("screen").toString().equals("HOME"))throw new AssertionError("Did not return home");
            if(SystemClock.uptimeMillis()-thresholdTime<MainActivity.SUCCESS_HOLD_MS)
                throw new AssertionError("Success returned home too quickly");
            if(((CompoundButton)find("Completion sound")).isChecked())
                throw new AssertionError("Mute was lost after returning home");
            if(originalSound)tap("Completion sound");
            tap("Select Cylinder");
            if((Boolean)field("recordingDesired")||find("Start")==null)
                throw new AssertionError("Cylinder must also wait for Start");
            tap("Start");
            call("stopCapture",new Class<?>[]{String.class},"instrumented_fixture");
            fixture(2,1,Double.NaN,false,Double.NaN,1);
            fixture(2,3,Double.NaN,false,Double.NaN,1);
            if(Math.abs((Float)cupField("targetLevel")-.17f)>.001f)
                throw new AssertionError("Cylinder preview should rise at 8.5 percentage points per second");
            fixture(72,false,.72,1);SystemClock.sleep(200);screenshot("04-cylinder-72");
            fixture(Double.NaN,false,Double.NaN,1);
            if(!"72%".equals(cupField("fillLabel")))throw new AssertionError("Signal loss removed the cylinder percentage");
            tap("Home");
            if(!field("screen").toString().equals("HOME"))throw new AssertionError("Home navigation failed");
            tap("Select Tapered");tap("Start");
            call("stopCapture",new Class<?>[]{String.class},"instrumented_fixture");fixture(90,true,.94,.63);
            SystemClock.sleep(250);tap("Home");tap("Select Cylinder");tap("Start");
            SystemClock.sleep(2200);
            if(!field("screen").toString().equals("MEASURING"))throw new AssertionError("Old success callback interrupted new trial");
            tap("Home");
            checkLog();
            result.putString("stream","PASS: gated preview, smooth first estimate, silent prediction suppression, pause and refresh, rotation, mute preference, active 90% completion, home return, and trial logs.");
            finish(Activity.RESULT_OK,result);
        }catch(Throwable e){result.putString("stream","FAIL: "+e.toString());finish(Activity.RESULT_CANCELED,result);}
    }
}
