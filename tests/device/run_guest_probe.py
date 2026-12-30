#!/usr/bin/env python3
"""Build/run synchronous ARM64 probes in a disposable app with an isolated QA signer."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import shutil
import tempfile
import time
import uuid
import zipfile
from android_toolchain import Toolchain, sdk_tool

ROOT = Path(__file__).resolve().parents[2]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--device', required=True)
    p.add_argument('--source', type=Path, required=True)
    p.add_argument('--extra-source', type=Path, action='append', default=[])
    p.add_argument('--include', type=Path, action='append', default=[])
    p.add_argument('--plugin-source', type=Path, action='append', default=[], help='Additional isolated ARM64 plugin libraries')
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--keep-installed', action='store_true', help='Retain the owned process for a bounded external trace; caller cleans up')
    p.add_argument('--extract-libraries', action='store_true', help='Use ordinary extracted .so paths for external debugger interoperability')
    args = p.parse_args()
    tc = Toolchain(ROOT)
    sdk = tc.build_tools()
    adb_path = sdk_tool(tc.sdk / 'platform-tools', 'adb')
    package = 'org.template.guestprobe.run' + uuid.uuid4().hex[:12]
    receipt = {'package': package, 'source': str(args.source.resolve()), 'device': args.device}

    def run(*parts, env=None):
        done = subprocess.run(list(map(str, parts)), capture_output=True, text=True, env=env, timeout=90)
        if done.returncode:
            raise RuntimeError(done.stdout + done.stderr)
        return done.stdout

    def adb(*parts):
        return run(adb_path, '-s', args.device, *parts)

    installed = False
    try:
        with tempfile.TemporaryDirectory(prefix='guest-probe-') as folder:
            work = Path(folder)
            manifest = work / 'AndroidManifest.xml'
            manifest.write_text(f'''<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="{package}">
<uses-sdk android:minSdkVersion="28" android:targetSdkVersion="{tc.sdk_level('targetSdk')}"/>
<application android:extractNativeLibs="{str(args.extract_libraries).lower()}" android:theme="@android:style/Theme.Material.NoActionBar">
<activity android:name="org.template.guestprobe.MainActivity" android:exported="true"/></application></manifest>''')
            java = work / 'MainActivity.java'
            java.write_text('''package org.template.guestprobe;
import android.app.Activity;
import android.os.Bundle;
import android.util.Log;
import android.widget.TextView;
public class MainActivity extends Activity {
  public static String sourceApk;
  public static String filesDir;
  static { System.loadLibrary("guest_probe"); }
  private static native String runProbe();
  public void onCreate(Bundle state) {
    super.onCreate(state);
    sourceApk = getApplicationInfo().sourceDir;
    filesDir = getFilesDir().getAbsolutePath();
    TextView view = new TextView(this); view.setText("Running ARM64 probe"); setContentView(view);
    new Thread(() -> {
      String value = runProbe(); Log.i("GuestProbe", getPackageName() + " " + value);
      runOnUiThread(() -> view.setText(value));
    }, "GuestProbe").start();
  }
}''')
            wrapper = work / 'wrapper.cpp'
            wrapper.write_text('''#include <jni.h>
extern "C" jlong guest_probe(JNIEnv*, jclass);
extern "C" JNIEXPORT jstring JNICALL Java_org_template_guestprobe_MainActivity_runProbe(JNIEnv* env, jclass cls) {
  return env->NewStringUTF(reinterpret_cast<const char*>(guest_probe(env, cls)));
}''')
            lib = work / 'libguest_probe.so'
            command = [tc.compiler('arm64-v8a'), '-std=c++20', '-O2', '-g', '-fPIC', '-shared',
                       '-static-libstdc++', '-fvisibility=hidden', '-ffunction-sections', '-fdata-sections',
                       '-Wl,--gc-sections', '-Wl,--build-id=sha1', '-Wl,-z,max-page-size=16384', '-DTEMPLATE_HOUDINI=1',
                       '-I', ROOT / 'app/src/main/cpp']
            for inc in args.include:
                command.extend(['-I', inc.resolve()])
            run(*command, wrapper, args.source.resolve(), *[x.resolve() for x in args.extra_source],
                '-llog', '-ldl', '-o', lib)
            plugins=[]
            for source in args.plugin_source:
                plugin=work/('lib'+source.stem+'.so')
                run(tc.compiler('arm64-v8a'),'-std=c++20','-O2','-shared','-fPIC','-static-libstdc++',
                    '-Wl,-z,max-page-size=16384',source.resolve(),'-o',plugin)
                plugins.append(plugin)
            run('javac', '--release', '17', '-classpath', tc.platform_jar(), '-d', work, java)
            run(sdk_tool(sdk, 'd8'), '--min-api', '28', '--lib', tc.platform_jar(), '--output', work,
                *work.rglob('*.class'))
            unsigned, apk = work / 'unsigned.apk', work / 'probe.apk'
            run(sdk_tool(sdk, 'aapt2'), 'link', '-I', tc.platform_jar(), '--manifest', manifest, '-o', unsigned)
            with zipfile.ZipFile(unsigned, 'a') as archive:
                archive.write(work / 'classes.dex', 'classes.dex')
                archive.write(lib, 'lib/arm64-v8a/libguest_probe.so')
                for plugin in plugins: archive.write(plugin,'lib/arm64-v8a/'+plugin.name)
            run(sdk_tool(sdk, 'zipalign'), '-P', '16', '4', unsigned, apk)
            # This identity exists only for this disposable application. The module's
            # production signing profile and certificate pin are never read or changed.
            env = {**os.environ, 'GUEST_QA_PASSWORD': uuid.uuid4().hex}
            key = work / 'qa.p12'
            run('keytool', '-genkeypair', '-alias', 'qa', '-keystore', key, '-storetype', 'PKCS12',
                '-storepass:env', 'GUEST_QA_PASSWORD', '-keyalg', 'RSA', '-keysize', '2048',
                '-dname', 'CN=Disposable guest QA', '-validity', '1', env=env)
            run(sdk_tool(sdk, 'apksigner'), 'sign', '--ks', key, '--ks-pass', 'env:GUEST_QA_PASSWORD', apk, env=env)
            receipt['signingVerification'] = run(sdk_tool(sdk, 'apksigner'), 'verify', '--verbose', apk)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(apk, args.output.with_suffix('.apk'))
            shutil.copyfile(lib, args.output.with_suffix('.so'))
            receipt['apkSha256'] = hashlib.sha256(apk.read_bytes()).hexdigest()
            adb('install', '--no-incremental', '-t', apk)
            installed = True
            receipt['launch'] = adb('shell', 'am', 'start', '-W', '-n', package + '/org.template.guestprobe.MainActivity')
            deadline = time.monotonic() + 25
            while time.monotonic() < deadline:
                lines = adb('logcat', '-d', '-v', 'raw', 'GuestProbe:I', '*:S').splitlines()
                match = next((x for x in lines if x.startswith(package + ' ')), None)
                if match:
                    receipt['result'] = json.loads(match.split(' ', 1)[1])
                    if receipt['result'].get('passed') is False or 'error' in receipt['result']:
                        raise RuntimeError('Native probe reported failure: ' + str(receipt['result']))
                    break
                time.sleep(0.25)
            else:
                receipt['crash'] = adb('logcat', '-d', '-b', 'crash', '-t', '160')
                raise RuntimeError('Probe did not produce a result; see crash capture')
    except Exception as error:
        receipt['error'] = str(error)
        raise
    finally:
        if installed and not args.keep_installed:
            receipt['cleanup'] = adb('uninstall', package).strip()
        elif installed:
            receipt['cleanup'] = 'retained for external trace; caller must uninstall'
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps(receipt, indent=2))


if __name__ == '__main__':
    main()
