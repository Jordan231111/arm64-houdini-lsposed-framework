#!/usr/bin/env python3
"""Build an owned two-APK host and a uniquely configured module; package without touching apps."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid
import zipfile
from android_toolchain import Toolchain, sdk_tool

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from shared_signing import signing_environment


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path, help="New directory for this isolated QA build")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--direct-arm", action="store_true", help="Exercise the upstream direct ARM adapter")
    mode.add_argument("--java-only", action="store_true", help="Build the Java-only module and host")
    parser.add_argument("--google-companion", type=Path, help="Exercise MicroG preparation on the owned host")
    parser.add_argument("--profile", default="microg-sign-in-v2")
    args = parser.parse_args()
    build(args.output.resolve(), signing_environment(), args.java_only, args.google_companion, args.profile, args.direct_arm)


def build(work, signing, java_only=False, companion=None, profile="microg-sign-in-v2", direct_arm=False):
    work.mkdir(parents=True, exist_ok=False)
    run_id = uuid.uuid4().hex[:12]
    package = "org.template.audit.run" + run_id
    host, module = package + ".host", package + ".module"
    toolchain = Toolchain(ROOT)
    android_jar = toolchain.platform_jar()
    tools = toolchain.build_tools()
    minimum = str(toolchain.sdk_level("minSdk"))
    target = toolchain.sdk_level("targetSdk")
    signing = {**signing, "PATH": str(tools) + os.pathsep + signing["PATH"],
               "LSPATCH_CACHE_DIR": Path(signing.get("LSPATCH_CACHE_DIR") or ROOT / "artifacts/lspatch").as_posix()}
    log = work / "build.log"

    def run(*parts, cwd=None):
        with log.open("a") as stream:
            subprocess.run(list(map(str, parts)), cwd=cwd, stdout=stream, stderr=subprocess.STDOUT, check=True, env=signing)

    fixture = work / "host"
    fixture.mkdir()
    source = fixture / "MainActivity.java"
    compute = ("private static int computeValue(int input) { return input * 2; }" if java_only else
               'static { System.loadLibrary("fixture_host"); }\n  private static native int computeValue(int input);')
    source.write_text('''package org.template.audit.host;
import android.app.Activity;
import android.os.Bundle;
import android.widget.*;
import android.content.pm.ActivityInfo;
public final class MainActivity extends Activity {
  ''' + compute + '''
  @Override public void onCreate(Bundle state) {
    super.onCreate(state);
    if (getActionBar() != null) getActionBar().hide();
    LinearLayout layout = new LinearLayout(this); layout.setOrientation(1);
    layout.setOnApplyWindowInsetsListener((view, insets) -> {
      view.setPadding(24 + insets.getSystemWindowInsetLeft(), 24 + insets.getSystemWindowInsetTop(),
          24 + insets.getSystemWindowInsetRight(), 24 + insets.getSystemWindowInsetBottom());
      return insets;
    });
    TextView title = new TextView(this); title.setText("Owned template QA host"); layout.addView(title);
    Button nativeCheck = new Button(this); nativeCheck.setText("Check native feature");
    nativeCheck.setOnClickListener(v -> title.setText("Native fixture value " + computeValue(10)));
    layout.addView(nativeCheck);
    Button recreate = new Button(this); recreate.setText("Recreate Activity");
    recreate.setOnClickListener(v -> recreate()); layout.addView(recreate);
    Button landscape = new Button(this); landscape.setText("Landscape");
    landscape.setOnClickListener(v -> setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE)); layout.addView(landscape);
    Button portrait = new Button(this); portrait.setText("Portrait");
    portrait.setOnClickListener(v -> setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_PORTRAIT)); layout.addView(portrait);
    Button replace = new Button(this); replace.setText("Remove fixture bubble");
    replace.setOnClickListener(v -> {
      java.util.ArrayList<android.view.View> bubbles = new java.util.ArrayList<>();
      getWindow().getDecorView().findViewsWithText(bubbles, "Toggle feature menu",
          android.view.View.FIND_VIEWS_WITH_CONTENT_DESCRIPTION);
      if (bubbles.size() == 1 && bubbles.get(0).getParent() instanceof android.view.ViewGroup parent) {
        parent.removeView(bubbles.get(0));
        title.setText("Fixture removed the bubble");
      }
    });
    layout.addView(replace);
    setContentView(layout);
    layout.requestApplyInsets();
  }
}
''')
    classes, dex = fixture / "classes", fixture / "dex"
    classes.mkdir(); dex.mkdir()
    run("javac", "--release", "17", "-classpath", android_jar, "-d", classes, source)
    run(sdk_tool(tools, "d8"), "--min-api", minimum, "--lib", android_jar, "--output", dex, *classes.rglob("*.class"))
    native_host = fixture / "libfixture_host.so"
    if not java_only:
        run(toolchain.compiler("arm64-v8a"), "-shared", "-fPIC", "-static-libstdc++", "-O0",
            "-Wl,-z,max-page-size=16384", ROOT / "tests/device/feature_host.cpp", "-o", native_host)
    apks = []
    for split in ("", "config.qa"):
        name = "split_config.qa" if split else "base"
        manifest = fixture / (name + ".xml")
        # Real configuration splits often inherit the SDK floor from the base.
        sdk = "" if split else f'<uses-sdk android:minSdkVersion="{minimum}" android:targetSdkVersion="{target}"/>'
        queries = "" if split else (
            '<queries><package android:name="org.template.audit.first"/></queries>'
            '<queries><package android:name="org.template.audit.second"/></queries>')
        manifest.write_text(f'''<manifest xmlns:android="http://schemas.android.com/apk/res/android"
 package="{host}" android:versionCode="1" android:versionName="1.0" {('split="' + split + '"') if split else ''}>
 {sdk}
 {queries}
 <application android:label="Template QA Host" android:debuggable="true" android:hasCode="{'false' if split else 'true'}">
 {'' if split else '<activity android:name="org.template.audit.host.MainActivity" android:exported="true"><intent-filter><action android:name="android.intent.action.MAIN"/><category android:name="android.intent.category.LAUNCHER"/></intent-filter></activity>'}
 </application></manifest>''')
        unsigned, aligned, signed = [fixture / (name + suffix) for suffix in (".unsigned.apk", ".aligned.apk", ".apk")]
        run(sdk_tool(tools, "aapt2"), "link", "--manifest", manifest, "-I", android_jar, "-o", unsigned)
        if not split:
            with zipfile.ZipFile(unsigned, "a") as archive:
                archive.write(dex / "classes.dex", "classes.dex")
                if not java_only:
                    archive.write(native_host, "lib/arm64-v8a/libfixture_host.so")
        run(sdk_tool(tools, "zipalign"), "-P", "16", "4", unsigned, aligned)
        run(sdk_tool(tools, "apksigner"), "sign", "--ks", signing["TEMPLATE_KS_PATH"], "--ks-pass", "env:TEMPLATE_KS_PASS",
            "--ks-key-alias", signing["TEMPLATE_KEY_ALIAS"], "--key-pass", "env:TEMPLATE_KEY_PASS", "--out", signed, aligned)
        apks.append(signed)
    copy = work / "module"
    ignore_generated = shutil.ignore_patterns(".git", ".gradle", "build", ".cxx", "artifacts", "__pycache__")
    def ignore(directory, names):
        skipped = ignore_generated(directory, names)
        if Path(directory).resolve() == work.parent:
            skipped.add(work.name)
        return skipped
    shutil.copytree(ROOT, copy, ignore=ignore)
    run(sys.executable, copy / "tools/configure-template.py", "--package", module, "--name", "Template QA",
        "--target", host, "--author", "Fixture", "--native-lib", "qa_runtime",
        "--host-library", "none" if java_only else "libfixture_host.so",
        "--microg", profile if companion else "none")
    extension = copy / "app/src/main/java" / module.replace(".", "/") / "ModuleFeatures.java"
    extension.write_text(extension.read_text().replace("public static void register() {", '''public static void register() {
        FeatureRegistry.register(FeatureRegistry.Feature.integer("qa_integer", "QA integer", 3, 1, 100));
        FeatureRegistry.register(FeatureRegistry.Feature.number("qa_fraction", "QA fraction", 1.125f, 0f, 1.125f, 0.5f));
        FeatureRegistry.register(FeatureRegistry.Feature.bool("qa_prerequisite", "QA prerequisite", true));
        FeatureRegistry.addListener(key -> {
            if (FeatureRegistry.KEY_ENABLED.equals(key) && !FeatureRegistry.getBool(key))
                FeatureRegistry.register(FeatureRegistry.Feature.bool("qa_late", "Late QA toggle", true));
        });'''))
    if not java_only:
        adapter = "feature_adapter.cpp" if direct_arm else "guest_adapter.cpp"
        shutil.copyfile(ROOT / "tests/device" / adapter, copy / "app/src/main/cpp/module_features.cpp")
    wrapper = "gradlew.bat" if os.name == "nt" else "gradlew"
    run(copy / wrapper, f"-Ptemplate.javaOnly={str(java_only).lower()}", f"-Ptemplate.houdini={str(not direct_arm).lower()}",
        ":app:assembleRelease", cwd=copy)
    release = copy / "app/build/outputs/apk/release/app-release.apk"
    run(sys.executable, copy / "tools/package-lspatch.py", "--module", release,
        "--output", work / "fixture.apks", "--receipt", work / "bundle.json",
        *(["--google-companion", companion.resolve()] if companion else []), *apks)
    verified = json.loads((work / "bundle.json").read_bytes())
    if verified["packaging_schema"] != 1 or len(verified["identities"]) != 2:
        raise ValueError("Incomplete integration fixture")
    if verified.get("google_auth", {}).get("profile") != (profile if companion else None):
        raise ValueError("Fixture host profile differs")
    expected_level = 0 if companion and profile == "microg-credentials-v2" else 2
    if verified["signature_level"] != expected_level:
        raise ValueError("Fixture signature mode differs")
    receipt = {"host_package": host, "module_package": module, "activity": "org.template.audit.host.MainActivity",
               "java_only": java_only, "guest": not java_only and not direct_arm, "bundle": str(work / "fixture.apks"), "module": str(release),
               "originals": list(map(str, apks))}
    (work / "fixture.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(json.dumps(receipt, indent=2))


if __name__ == "__main__":
    main()
