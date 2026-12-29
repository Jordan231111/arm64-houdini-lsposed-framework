#!/usr/bin/env python3
"""Run the isolated-window UI regression in a unique, temporary Android test app."""
import argparse
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import uuid
import zipfile

from android_toolchain import Toolchain, sdk_tool

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from shared_signing import signer_digest, signing_environment


def run(*args, env=None):
    return subprocess.run(args, check=True, capture_output=True, text=True, env=env, timeout=90).stdout


def build(work, package):
    sdk = Toolchain(ROOT)
    tools, jar = sdk.build_tools(), sdk.platform_jar()
    namespace = re.search(r'namespace\s*=\s*"([^"]+)"', sdk.gradle)[1]
    src = ROOT / "app/src/main/java" / namespace.replace(".", "/")
    config = (src / "TemplateConfig.java").read_text()
    config, count = re.subn(r'ISOLATE_OVERLAY_INPUT\s*=\s*(?:true|false);',
                            'ISOLATE_OVERLAY_INPUT = true;', config)
    if count != 1:
        raise ValueError("Expected a single overlay mode flag")
    (work / "TemplateConfig.java").write_text(config)
    test = Path(__file__).with_name("OverlayInputChecks.java").read_text()
    (work / "OverlayInputChecks.java").write_text(
        test.replace("com.template.lsposed", namespace).replace("org.example.menucheck", package))
    # Only the Android menu and registry are under test. No loader is installed.
    for name, body in {
        "BuildConfig": f'public static final String APPLICATION_ID="{package}"; '
                       'public static final boolean VERBOSE_LOGS=false, HAS_NATIVE_RUNTIME=false;',
        "NativeBridge": 'public static String getNativeRecords() { return "Java-only module"; }',
        "ModuleFeatures": '''static void register() {
            FeatureRegistry.register(FeatureRegistry.Feature.choice(
                    "scale", "Text scale", 1f, "x", 0.75f, 1f, 1.25f, 1.5f));
        }''',
    }.items():
        (work / f"{name}.java").write_text(f"package {namespace};\npublic final class {name} {{ {body} }}\n")
    (work / "AndroidManifest.xml").write_text(f'''<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="{package}">
    <uses-sdk android:minSdkVersion="29" android:targetSdkVersion="{sdk.sdk_level('targetSdk')}"/>
    <application android:theme="@android:style/Theme.Material.NoActionBar.Fullscreen">
        <activity android:name=".OverlayInputChecks$Host" android:screenOrientation="landscape" android:exported="false"/>
    </application>
    <instrumentation android:name=".OverlayInputChecks" android:targetPackage="{package}"/>
</manifest>''')
    classes = work / "classes"
    classes.mkdir()
    files = ["FeatureRegistry", "FeatureState", "ui/OverlayController", "ui/OverlayDrag",
             "ui/OverlayFeatures", "ui/OverlayWindow"]
    run("javac", "--release", "17", "-classpath", jar, "-sourcepath", work, "-d", classes,
        *(src / (name + ".java") for name in files), *work.glob("*.java"))
    run("jar", "cf", work / "fixture.jar", "-C", classes, ".")
    run(sdk_tool(tools, "d8"), "--min-api", "29", "--lib", jar, "--output", work, work / "fixture.jar")
    apk = work / "test.apk"
    run(sdk_tool(tools, "aapt2"), "link", "-I", jar, "--manifest", work / "AndroidManifest.xml", "-o", apk)
    with zipfile.ZipFile(apk, "a") as z:
        z.write(work / "classes.dex", "classes.dex")
    identity = signing_environment()
    run(sdk_tool(tools, "apksigner"), "sign", "--ks", identity["TEMPLATE_KS_PATH"],
        "--ks-key-alias", identity["TEMPLATE_KEY_ALIAS"], "--ks-pass", "env:TEMPLATE_KS_PASS",
        "--key-pass", "env:TEMPLATE_KEY_PASS", apk, env=identity)
    verified = run(sdk_tool(tools, "apksigner"), "verify", "--verbose", "--print-certs", apk)
    if signer_digest(verified, apk) != identity["TEMPLATE_CERT_SHA256"]:
        raise ValueError("Unexpected test app signer")
    return apk


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", required=True)
    args = parser.parse_args()

    executable = sdk_tool(Toolchain(ROOT).sdk / "platform-tools", "adb")

    def adb(*parts):
        return run(executable, "-s", args.device, *parts)

    if int(adb("shell", "getprop", "ro.build.version.sdk")) < 29:
        parser.error("Window inspection requires API 29 or later")
    package = "org.example.menucheck.run" + uuid.uuid4().hex[:12]
    with tempfile.TemporaryDirectory() as folder:
        apk = build(Path(folder), package)
        if "Success" not in adb("install", "-t", apk):
            raise RuntimeError("Could not install test host")
        try:
            result = adb("shell", "am", "instrument", "-w", package + "/.OverlayInputChecks")
            check = re.search(r"^INSTRUMENTATION_RESULT: check=(.*)$", result, re.M)
            if not check or check[1].strip() != "passed":
                raise AssertionError(check[1] if check else "No result from the test host")
            print("Isolated input, presets, hide, drag and activity replacement passed")
        finally:
            if "Success" not in adb("uninstall", package):
                raise RuntimeError("Temporary fixture cleanup failed for " + package)


if __name__ == "__main__":
    main()
