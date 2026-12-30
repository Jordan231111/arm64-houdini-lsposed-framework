package com.template.lsposed;

import android.app.Activity;
import android.app.Application;
import android.content.Context;
import android.content.Intent;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;
import java.io.File;
import java.io.FileOutputStream;
import java.lang.ref.WeakReference;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.HashSet;
import io.github.libxposed.api.XposedModule;

/** Disposable generic Unity lifecycle driver. Not part of the shipped module. */
public final class ModuleFeatures {
    private static final String MARKER="__LIFECYCLE_MARKER__";
    private static XposedModule framework;
    private static Context app;
    private static WeakReference<Activity> activity=new WeakReference<>(null);
    private static String lastCommand="";
    private static boolean started,activityHooked;
    private static boolean resumed;
    private static long requestGeneration;
    private static long resumeWitness;
    private ModuleFeatures() {}
    public static void register() {}
    public static synchronized void onPackageLoaded(XposedModule module,XposedModule.PackageLoadedParam param) {
        framework=module;
        if(activityHooked) return;
        try {
            Method method=Activity.class.getDeclaredMethod("onResume");
            method.setAccessible(true);
            framework.hook(method).intercept(chain->{
                Object result=chain.proceed();
                Activity owner=(Activity)chain.getThisObject();
                try { player(owner); } catch(Exception notPlayer) { return result; }
                activity=new WeakReference<>(owner);
                resumed=true;
                event("activity-resumed");
                new Handler(Looper.getMainLooper()).post(ModuleFeatures::queueResumeWitness);
                return result;
            });
            Method pause=Activity.class.getDeclaredMethod("onPause");
            pause.setAccessible(true);
            framework.hook(pause).intercept(chain->{
                Object result=chain.proceed();
                if(chain.getThisObject()==activity.get()) { resumed=false; event("activity-paused"); }
                return result;
            });
            activityHooked=true;
        } catch(ReflectiveOperationException error) { throw new IllegalStateException(error); }
    }
    private static synchronized void event(String value) {
        Log.i("GuestLifecycleJava",value);
        if(app==null) return;
        try(FileOutputStream output=new FileOutputStream(new File(app.getFilesDir(),MARKER+".events"),true)) {
            output.write((value+"\n").getBytes(StandardCharsets.UTF_8));
        } catch(Exception error) { Log.e("GuestLifecycleJava","Event recording failed",error); }
    }
    private static Object player(Activity owner) throws Exception {
        for(Class<?> type=owner.getClass();type!=null;type=type.getSuperclass()) {
            for(Field field:type.getDeclaredFields()) {
                if(!field.getType().getName().startsWith("com.unity3d.player.UnityPlayer")) continue;
                field.setAccessible(true);
                Object value=field.get(owner);
                if(value!=null) return value;
            }
        }
        throw new IllegalStateException("No UnityPlayer in the current Activity");
    }
    private static void queueResumeWitness() {
        if(!resumed||resumeWitness==0||resumeWitness!=requestGeneration) return;
        Activity owner=activity.get();
        if(owner==null) return;
        final long generation=resumeWitness;
        resumeWitness=0;
        try {
            Object value=player(owner);
            Runnable witness=()->event("engine-queue-resumed:"+generation);
            try { value.getClass().getMethod("invokeOnMainThread",Runnable.class).invoke(value,witness); }
            catch(NoSuchMethodException missing) { event("engine-queue-witness-unavailable"); }
        } catch(Exception error) { event("java-error:"+error); }
    }
    public static synchronized void onApplicationReady(Context context) {
        if(started) return;
        started=true; app=context.getApplicationContext()!=null?context.getApplicationContext():context;
        event("adapter-start:"+app.getClass().getName());
        try {
            File owner=new File(app.getFilesDir(),MARKER+".owner");
            String pid=Integer.toString(android.os.Process.myPid());
            if(owner.exists()&&!new String(Files.readAllBytes(owner.toPath()),StandardCharsets.UTF_8).trim().equals(pid)) {
                event("process-restarted:"+pid);
                Files.write(new File(app.getFilesDir(),MARKER+".result.json").toPath(),
                    "{\"passed\":false,\"error\":\"Target process restarted during lifecycle test\"}".getBytes(StandardCharsets.UTF_8));
                return;
            }
            Files.write(owner.toPath(),pid.getBytes(StandardCharsets.UTF_8));
        } catch(Exception failure) { event("java-error:"+failure); return; }
        HashSet<Method> methods=new HashSet<>();
        for(String name:new String[]{"com.unity3d.player.UnityPlayerActivity","com.unity3d.player.UnityPlayerGameActivity"}) {
            try {
                Class<?> type=Class.forName(name,false,app.getClassLoader());
                for(String callback:new String[]{"onUnityPlayerUnloaded","onUnityPlayerQuitted"}) {
                    Method method=type.getMethod(callback);
                    if(!methods.add(method)) continue;
                    framework.hook(method).intercept(chain->{
                        Object result=chain.proceed();
                        if(callback.equals("onUnityPlayerUnloaded")) {
                            Activity owner=(Activity)chain.getThisObject();
                            final long generation=requestGeneration;
                            // Some Unity activities already move their task back.
                            // A second asynchronous request can arrive after resume
                            // and immediately pause the new epoch. Only supply a
                            // fallback if the original callback did not pause it.
                            new Handler(Looper.getMainLooper()).postDelayed(()->{
                                if(requestGeneration==generation&&activity.get()==owner&&resumed) {
                                    event("background-fallback");
                                    owner.moveTaskToBack(true);
                                }
                            },150);
                            event("unloaded");
                        } else event("quitted");
                        return result;
                    });
                }
            } catch(ReflectiveOperationException missing) { event("callback-class-unavailable:"+name); }
        }
        Handler handler=new Handler(Looper.getMainLooper());
        handler.post(new Runnable() {
            public void run() {
                try {
                    File file=new File(app.getFilesDir(),MARKER+".command");
                    String command=file.exists()?new String(Files.readAllBytes(file.toPath()),StandardCharsets.UTF_8).trim():"";
                    if(!command.isEmpty()&&!command.equals(lastCommand)) {
                        lastCommand=command;
                        ++requestGeneration;
                        if(command.startsWith("unload:")) {
                            Activity owner=activity.get();
                            if(owner==null) throw new IllegalStateException("No current Activity");
                            Object value=player(owner);
                            event("unload-request:"+value.getClass().getName());
                            value.getClass().getMethod("unload").invoke(value);
                        } else if(command.startsWith("resume:")) {
                            resumeWitness=requestGeneration;
                            event("resume-request");
                            Files.write(new File(app.getFilesDir(),MARKER+".foreground").toPath(),
                                command.getBytes(StandardCharsets.UTF_8));
                            // The device driver models the external host/user
                            // bringing this task forward. Repeated background
                            // startActivity calls are not a reliable lifecycle
                            // handoff on recent Android versions.
                            // The Activity's actual onStart/onResume sequence owns
                            // the player transition. Never race it with a manual
                            // resume on the old/background Activity.
                        } else if(command.startsWith("quit:")) {
                            Activity owner=activity.get();
                            if(owner==null) throw new IllegalStateException("No current Unity Activity");
                            event("quit-request:"+owner.getClass().getName());
                            owner.finishAndRemoveTask();
                        }
                    }
                } catch(Exception error) { event("java-error:"+error); }
                handler.postDelayed(this,100);
            }
        });
    }
}
