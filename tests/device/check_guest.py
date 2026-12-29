"""Construct a disposable owned host to exercise a built module without a loader."""
import argparse
import json
import os
import shutil
import sys
from pathlib import Path
import re
import statistics
import subprocess
import tempfile
import time
import uuid
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from android_toolchain import Toolchain, sdk_tool
from shared_signing import signer_digest, signing_environment


def run(*args, env=None):
    p = subprocess.run(args, capture_output=True, text=True, timeout=90, env=env)
    if p.returncode:
        raise RuntimeError(p.stdout + p.stderr)
    return p.stdout


def build(work, apk, package, mode):
    sdk = Toolchain(ROOT)
    tools, jar = sdk.build_tools(), sdk.platform_jar()
    identity = signing_environment()
    signer = sdk_tool(tools, "apksigner")

    def verify(path):
        output = run(signer, "verify", "--verbose", "--print-certs", path)
        if signer_digest(output, path) != identity["TEMPLATE_CERT_SHA256"]:
            raise ValueError("Unexpected fixture signer")

    verify(apk)
    with zipfile.ZipFile(apk) as src:
        namespace = src.read("META-INF/xposed/java_init.list").decode().strip().removesuffix(".ModuleEntry")
        if not re.fullmatch(r"[a-zA-Z]\w*(?:\.[a-zA-Z]\w*)+", namespace):
            raise ValueError("Invalid module namespace")
        java = (HERE / "GuestChecks.java").read_text().replace("com.template.lsposed", namespace)
        (work / "GuestChecks.java").write_text(java)
        (work / "AndroidManifest.xml").write_text(f'''<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="{package}">
    <uses-sdk android:minSdkVersion="28" android:targetSdkVersion="{sdk.sdk_level('targetSdk')}"/>
    <application android:extractNativeLibs="false" android:theme="@android:style/Theme.Material.NoActionBar">
        <activity android:name="org.template.guest.GuestChecks" android:exported="true"/>
    </application>
</manifest>''')
        run("javac", "--release", "17", "-classpath", jar, "-d", work, work / "GuestChecks.java")
        run(sdk_tool(tools, "d8"), "--min-api", "28", "--lib", jar, "--output", work, *work.rglob("*.class"))
        unsigned, aligned = work / "unsigned.apk", work / "host.apk"
        run(sdk_tool(tools, "aapt2"), "link", "-I", jar, "--manifest", work / "AndroidManifest.xml", "-o", unsigned)
        if mode == "late":
            run(sdk.compiler("arm64-v8a"), "-shared", "-fPIC", "-static-libstdc++",
                "-Wl,-z,max-page-size=16384", HERE / "late_library.cpp", "-o", work / "libguest_late.so")
        with zipfile.ZipFile(unsigned, "a") as host:
            if mode == "late":
                host.write(work / "libguest_late.so", "lib/arm64-v8a/libguest_late.so")
            host.write(work / "classes.dex", "classes.dex")
            for file in src.namelist():
                if match := re.fullmatch(r"classes(\d*)\.dex", file):
                    host.writestr(f"classes{int(match[1] or 1) + 1}.dex", src.read(file))
                if mode != "missing" and file.startswith("lib/arm64-v8a/") and file.endswith(".so"):
                    host.writestr(file, src.read(file))
    run(sdk_tool(tools, "zipalign"), "-P", "16", "4", unsigned, aligned)
    run(signer, "sign", "--ks", identity["TEMPLATE_KS_PATH"],
        "--ks-key-alias", identity["TEMPLATE_KEY_ALIAS"], "--ks-pass", "env:TEMPLATE_KS_PASS",
        "--key-pass", "env:TEMPLATE_KEY_PASS", aligned, env=identity)
    verify(aligned)
    return aligned


def measure_host(device, apk, package, runs, mode):
    java_only = mode.startswith("java-")
    expected = -10 if java_only else {"missing": -12}.get(mode, 0)
    executable = sdk_tool(Toolchain(ROOT).sdk / "platform-tools", "adb")

    def adb(*parts):
        return run(executable, "-s", device, *parts)

    def measure(race):
        token = uuid.uuid4().hex
        started = adb("shell", "am", "start", "-S", "-W", "-n", package + "/org.template.guest.GuestChecks",
                      "--ez", "late", str(mode == "late").lower(),
                      "--ez", "observer", str(mode == "observer").lower(),
                      "--es", "token", token, "--ez", "race", str(race).lower(), "--ei", "expected", str(expected))
        end = time.monotonic() + 15
        while True:
            logs = adb("logcat", "-d", "-v", "raw", "GuestChecks:I", "*:S")
            found = next((s for s in logs.splitlines() if s.startswith(token + " ")), None)
            if found:
                if "failed" == found.split(" ", 1)[1]:
                    raise RuntimeError(logs[logs.index(token):][-1800:])
                row = json.loads(found.split(" ", 1)[1])
                break
            if time.monotonic() >= end:
                raise RuntimeError("No readiness result " + started)
            time.sleep(0.1)
        before = "Java-only module" if java_only else "Native helpers have not started"
        if row["code"] != expected or row["before"] != before:
            raise AssertionError(row)
        if mode == "missing" and "UnsatisfiedLinkError" not in row["status"]:
            raise AssertionError(row)
        if java_only and row["status"] != before:
            raise AssertionError(row)
        if expected == 0:
            if row["bits"] != 64 or "arm64-v8a (64-bit JNI)" not in row["status"]:
                raise AssertionError(row)
            if mode == "late" and "late_image: active" not in row["status"]:
                raise AssertionError(row)
            if mode == "observer" and "waiting for guest library" not in row["status"]:
                raise AssertionError(row)
            if ("Startup guest PC:" in row["status"]) != (mode == "debug"):
                raise AssertionError(row)
        memory = adb("shell", "dumpsys", "meminfo", str(row["pid"]))
        row["totalMs"] = int(re.search(r"TotalTime:\s*(\d+)", started)[1])
        row["pssKiB"] = int(re.search(r"TOTAL PSS:\s*(\d+)", memory)[1])
        return row

    if package in adb("shell", "pm", "list", "packages", package):
        raise RuntimeError("Fixture package already installed")
    with tempfile.TemporaryDirectory() as folder:
        host = build(Path(folder), apk, package, mode)
        if "Success" not in adb("install", "-t", host):
            raise RuntimeError("Host installation failed")
        try:
            rows = [measure(False) for _ in range(runs)]
            race = measure(True)
            medians = {k: statistics.median(row[k] for row in rows) for k in ("installUs", "totalMs", "pssKiB")}
            print(mode, medians, flush=True)
            if len({row["pid"] for row in rows + [race]}) != runs + 1:
                raise AssertionError("Expected fresh processes")
            if len({row["status"] for row in rows + [race]}) != 1:
                raise AssertionError("Native status changed across restarts")
            return dict(runs=rows, race=race, medians=medians)
        finally:
            if "Success" not in adb("uninstall", package):
                raise RuntimeError("Failed to remove fixture " + package)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", required=True)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not 1 <= args.runs <= 100:
        parser.error("--runs must be between 1 and 100")
    signing = signing_environment()
    package = "org.template.guest.run" + uuid.uuid4().hex[:12]
    results = {}
    with tempfile.TemporaryDirectory() as directory:
        project = Path(directory) / "module"
        shutil.copytree(ROOT, project, ignore=shutil.ignore_patterns(
            ".git", ".gradle", "build", ".cxx", "artifacts", "__pycache__", "local.properties"))
        if (ROOT / "local.properties").is_file():
            signing.setdefault("ANDROID_HOME", str(Toolchain(ROOT).sdk))
        run(sys.executable, project / "tools/configure-template.py", "--package", package + ".module",
            "--name", "Guest QA", "--target", package, "--native-lib", "guest_qa")
        wrapper = "gradlew.bat" if os.name == "nt" else "gradlew"
        previous_mode = None

        def assemble(*tasks, java_only=False):
            nonlocal previous_mode
            if previous_mode is not None and previous_mode != java_only:
                # AGP can retain a stale native-input directory when a project
                # switches its source sets between native and Java-only builds.
                subprocess.run([project / wrapper, f"-Ptemplate.javaOnly={str(java_only).lower()}",
                                ":app:clean"], cwd=project, check=True, env=signing, timeout=120)
            previous_mode = java_only
            subprocess.run([project / wrapper, f"-Ptemplate.javaOnly={str(java_only).lower()}",
                            "-Ptemplate.houdini=true", *tasks], cwd=project,
                           check=True, env=signing, timeout=600)

        for java_only in (False, True):
            assemble(":app:assembleDebug", ":app:assembleRelease", java_only=java_only)
            for mode in (("java-debug", "java-release") if java_only else ("debug", "release", "missing")):
                variant = "release" if mode.endswith("release") else "debug"
                apk = project / f"app/build/outputs/apk/{variant}/app-{variant}.apk"
                results[mode] = measure_host(args.device, apk, package, args.runs, mode)
                if mode == "debug":
                    status = results[mode]["runs"][0]["status"]
                    pc = re.search(r"Startup guest PC: (0x[0-9a-f]+)", status)[1]
                    symbols, = (project / "app/build/intermediates/cxx/Debug").glob("*/obj/arm64-v8a/libguest_qa.so")
                    llvm = Toolchain(ROOT).compiler("arm64-v8a").parent
                    trace = json.loads(run(sys.executable, ROOT / "tools/guest_pc.py", "--apk", apk,
                                           "--symbols", symbols, "--guest-pc", pc,
                                           "--addr2line", sdk_tool(llvm, "llvm-addr2line")))
                    if not any("arm64_guest.h:" in frame for frame in trace["frames"]):
                        raise AssertionError(trace)
                    trace["frames"] = [Path(frame).name for frame in trace["frames"]]
                    results[mode]["symbolized"] = trace
        features_file = project / "app/src/main/cpp/module_features.cpp"
        original_features = features_file.read_bytes()
        shutil.copyfile(HERE / "guest_late.cpp", features_file)
        assemble(":app:assembleRelease")
        release = project / "app/build/outputs/apk/release/app-release.apk"
        results["late"] = measure_host(args.device, release, package, 1, "late")
        # The observer case tests an absent engine, not the late-library feature
        # worker's independently scheduled status publication.
        features_file.write_bytes(original_features)
        config, = (project / "app/src/main/java").rglob("TemplateConfig.java")
        text, count = re.subn(r"ENABLE_IL2CPP_RUNTIME\s*=\s*(?:true|false);",
                              "ENABLE_IL2CPP_RUNTIME = true;", config.read_text())
        if count != 1:
            raise ValueError("Expected one IL2CPP flag in the test copy")
        config.write_text(text)
        assemble(":app:assembleRelease")
        results["observer"] = measure_host(args.device, release, package, 1, "observer")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(results, indent=2) + "\n")


if __name__ == "__main__":
    main()
