"""Check the actual signed archive before publishing a commit-pinned release."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import zipfile


def verify_metadata(archive, metadata, identity, commit):
    names = archive.namelist()
    if len(names) != len(set(names)) or "assets/xposed_init" in names:
        raise ValueError("Ambiguous or legacy module")
    revision = archive.read("META-INF/version-control-info.textproto").decode()
    if not re.fullmatch("[0-9a-f]{40}", commit) or re.findall(
            r'^\s*revision:\s*"([0-9a-f]{40})"\s*$', revision, re.M) != [commit]:
        raise ValueError("APK source revision differs from checkout")
    if "assets/module-build.json" in names:
        source = json.loads(archive.read("assets/module-build.json"))
        if "moduleCommit" in source:
            valid = (source["moduleCommit"] == commit and source.get("worktreeDirty") is False
                     and source.get("versionName") == identity["versionName"])
        else:
            valid = (source.get("commit") == commit and source.get("dirty") is False
                     and source.get("package") == identity["name"]
                     and source.get("version") == identity["versionName"]
                     and str(source.get("versionCode")) == identity["versionCode"])
        if not valid:
            raise ValueError("Embedded build metadata differs from checkout")
    for entry in ("module.prop", "scope.list", "java_init.list"):
        expected_file = metadata / entry
        if not expected_file.exists() and metadata.parents[2].name != "main":
            expected_file = metadata.parents[3] / "main/resources/META-INF/xposed" / entry
        if archive.read("META-INF/xposed/" + entry) != expected_file.read_bytes():
            raise ValueError(f"Packaged {entry} differs from checkout")
    props = archive.read("META-INF/xposed/module.prop").decode().splitlines()
    for key, expected in (("id", identity["name"]), ("versionCode", identity["versionCode"]),
                          ("version", "v" + identity["versionName"]), ("minApiVersion", "102"),
                          ("targetApiVersion", "102")):
        values = [s.partition("=")[2].strip() for s in props if s.partition("=")[0].strip() == key]
        if values != [expected]:
            raise ValueError(f"LSPosed {key} differs from release identity, expected {expected}")


def verify(apk, metadata, sdk, commit, pin):
    def command(tool, *args):
        if os.name == "nt":
            tool += ".bat" if tool == "apksigner" else ".exe"
        return subprocess.check_output([sdk / tool, *args, apk], text=True, errors="replace")

    cert = pin.strip().replace(":", "").lower()
    result = command("apksigner", "verify", "--verbose", "--print-certs")
    signers = set(re.findall(r"^(?:Signer #\d+|V\d+(?:\.\d+)* Signer):? certificate SHA-256 digest: ([0-9a-f]{64})\s*$",
                             result, re.M))
    if signers != {cert} or re.findall(r"^Number of signers: (\d+)\s*$", result, re.M) != ["1"]:
        raise ValueError("Wrong or ambiguous signing certificate")
    command("zipalign", "-c", "-P", "16", "4")
    badging = command("aapt2", "dump", "badging")
    identity = dict(re.findall(r"(\w+)='([^']*)'", badging.splitlines()[0]))
    if "application-debuggable" in badging or identity.get("split"):
        raise ValueError("Expected a standalone release module")
    with zipfile.ZipFile(apk) as archive:
        verify_metadata(archive, metadata, identity, commit)
    return dict(commit=commit, artifact=apk.name, package=identity["name"], buildType="release",
                version=identity["versionName"], versionCode=int(identity["versionCode"]),
                sha256=hashlib.sha256(apk.read_bytes()).hexdigest(), certificateSha256=cert)


if __name__ == "__main__":
    receipt = verify(Path(os.environ["MODULE_APK"]), Path(os.environ["MODULE_METADATA"]),
                     Path(os.environ["ANDROID_HOME"]) / "build-tools" / os.environ["BUILD_TOOLS"],
                     os.environ["GITHUB_SHA"], os.environ["MODULE_CERT"])
    if os.environ.get("OUTPUT_RECEIPT"):
        Path(os.environ["OUTPUT_RECEIPT"]).write_text(json.dumps(receipt, indent=2) + "\n")
    print("Verified", receipt["artifact"], receipt["version"], receipt["commit"], receipt["sha256"])
