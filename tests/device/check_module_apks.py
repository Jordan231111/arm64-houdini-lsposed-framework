"""Check the signatures, module metadata and ABI payloads of the last Gradle build."""
import argparse
from pathlib import Path
import re
import subprocess
import sys
import zipfile

from android_toolchain import Toolchain, sdk_tool

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from shared_signing import signer_digest
from module_contract import read_module
from guest_pc import build_id, guest_image


def check_payload(entries, abis, library):
    native = {name for name in entries if name.startswith("lib/") and name.endswith(".so")}
    actual = {name.split("/")[1] for name in native}
    if actual != abis:
        raise ValueError(f"Expected ABIs {sorted(abis)}, found {sorted(actual)}")
    if abis == {"arm64-v8a"} and native != {f"lib/arm64-v8a/lib{library}.so"}:
        raise ValueError("Guest APK must contain only the configured ARM64 library")
    for abi in abis:
        if f"lib/{abi}/lib{library}.so" not in native:
            raise ValueError(f"Missing {library} for {abi}")


def check_apk(apk, build_tools, pin, abis, library):
    result = subprocess.run([sdk_tool(build_tools, "apksigner"), "verify", "--verbose", "--print-certs", apk],
                            check=True, capture_output=True, text=True)
    if signer_digest(result.stdout, apk) != pin:
        raise ValueError(f"Expected exactly the pinned certificate on {apk.name}")
    subprocess.run([sdk_tool(build_tools, "zipalign"), "-c", "-P", "16", "4", apk], check=True)
    if abis == {"arm64-v8a"}:
        image = guest_image(apk)
        build_id(image)
        for segment in image.segments:
            if segment.alignment < 16384 or (segment.va - segment.offset) % 16384:
                raise ValueError("Guest ELF is incompatible with 16 KiB pages")
        if b"libshadowhook.so" in image.data:
            raise ValueError("Unexpected direct ARM dependency in the guest library")
    with zipfile.ZipFile(apk) as archive:
        check_payload(archive.namelist(), abis, library)
        for file in ("module.prop", "java_init.list", "scope.list"):
            path = "META-INF/xposed/" + file
            if archive.read(path) != (ROOT / "app/src/main/resources" / path).read_bytes():
                raise ValueError(f"Packaged {file} differs from the configured metadata")
    print(f"{apk.name} verified with the configured certificate and {sorted(abis) or 'no native libraries'}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--direct-arm", action="store_true", help="Check -Ptemplate.houdini=false")
    parser.add_argument("--java-only", choices=("true", "false"), required=True)
    args = parser.parse_args()
    tools = Toolchain(ROOT).build_tools()
    pin = (ROOT / "gradle/signing-certificate.sha256").read_text().strip()
    gradle = (ROOT / "app/build.gradle.kts").read_text()
    namespace = re.search(r'namespace\s*=\s*"([^"]+)"', gradle)[1]
    config = ROOT / "app/src/main/java" / namespace.replace(".", "/") / "TemplateConfig.java"
    library = re.search(r'NATIVE_LIBRARY_NAME\s*=\s*"([^"]+)"', config.read_text())[1]
    abis = set() if args.java_only == "true" else {"arm64-v8a"}
    if args.direct_arm:
        if not abis:
            parser.error("--direct-arm requires --java-only false")
        abis.add("armeabi-v7a")
    for variant in ("debug", "release"):
        apk = ROOT / "app/build/outputs/apk" / variant / f"app-{variant}.apk"
        check_apk(apk, tools, pin, abis, library)
        doc, _ = read_module(apk, namespace)
        kind = "native" if abis else "javaOnly"
        with zipfile.ZipFile(apk) as archive:
            if archive.read("assets/packaging.json") != (ROOT / f"app/src/{kind}/assets/packaging.json").read_bytes():
                raise ValueError("Packaged requirements differ from the selected build")
        if doc["native"]["module"] != (f"lib{library}.so" if abis else None):
            raise ValueError("Module library and descriptor disagree")


if __name__ == "__main__":
    main()
