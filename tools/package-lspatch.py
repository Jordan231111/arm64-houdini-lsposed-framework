#!/usr/bin/env python3
"""Verify a modern module and produce a signed, aligned SAI split bundle atomically."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import struct
import zlib
import sys
import hashlib
import json
import os
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from module_contract import read_module
from shared_signing import signer_digest, signing_environment
import re
import shutil
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def run(*arguments, env=None):
    if os.name == "nt" and arguments[0] == "apksigner":
        arguments = ("apksigner.bat", *arguments[1:])
    if os.name == "nt" and arguments[0] == "bash":
        arguments = (windows_bash(env), *arguments[1:])
    result = subprocess.run([str(arg) for arg in arguments], env=env, capture_output=True, text=True)
    if result.returncode:
        message = (result.stderr or result.stdout)[-2000:]
        for key in ("TEMPLATE_KS_PASS", "TEMPLATE_KEY_PASS"):
            secret = (env or os.environ).get(key)
            if secret:
                message = message.replace(secret, "<redacted>")
        raise RuntimeError(f"{Path(arguments[0]).name} failed ({result.returncode}): {message}")
    return result.stdout


def windows_bash(environment=None):
    """Honor PATH first, then find Git Bash beside the installed Git executable."""
    environment = os.environ if environment is None else environment
    configured = shutil.which("bash", path=environment.get("PATH", ""))
    if configured:
        return configured
    candidates = []
    git = shutil.which("git", path=environment.get("PATH", ""))
    if git:
        for parent in list(Path(git).parents)[:3]:
            candidates.extend((parent / "bin/bash.exe", parent / "usr/bin/bash.exe"))
    for variable in ("ProgramFiles", "ProgramFiles(x86)"):
        if environment.get(variable):
            candidates.append(Path(environment[variable]) / "Git/bin/bash.exe")
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    raise RuntimeError("Git Bash is unavailable; install Git for Windows or add bash.exe to PATH")


def signer(path, *, use_manifest_sdk=False):
    minimum = [] if use_manifest_sdk else ["--min-sdk-version", "28"]
    output = run("apksigner", "verify", *minimum, "--verbose", "--print-certs", path)
    return signer_digest(output, path)


def apk_identity(path):
    output = run("aapt2", "dump", "badging", path)
    package = next(line for line in output.splitlines() if line.startswith("package:"))
    fields = dict(re.findall(r"([A-Za-z]+)='([^']*)'", package))
    return fields["name"], fields["versionCode"], fields.get("split", "")


def validate_identities(identities):
    if not identities or len({(name, version) for name, version, _ in identities}) != 1:
        raise ValueError("Every original APK must have the same package and versionCode")
    splits = [split for _, _, split in identities]
    if splits.count("") != 1 or len(set(splits)) != len(splits):
        raise ValueError("Require exactly one base and unique split IDs")
    if any(split and not re.fullmatch(r"[A-Za-z0-9_.-]+", split) for split in splits):
        raise ValueError("Invalid split identity")


def service_policy(option, identities):
    if option is None:
        return None
    package, code, owner, process = option
    if ((package, code) != identities[0][:2] or (package, code, "config.arm64_v8a") not in identities
            or any(split in {"config.armeabi_v7a", "config.x86", "config.x86_64"} for _, _, split in identities)
            or not re.fullmatch(r"[A-Za-z]\w*(?:\.[A-Za-z]\w*)+", owner, re.ASCII)
            or not re.fullmatch(r":[a-z][a-z0-9_]*", process)):
        raise ValueError("Service compatibility requires the selected ARM64 build, service and private process")
    return {"package": package, "versionCode": code, "service": owner, "process": process,
            "isolatedProcess": False, "exported": False}


def check_destination(path, protected):
    if path.is_dir():
        raise ValueError(f"Expected an output file: {path}")
    for source in protected:
        if (path == source or path in source.parents or source in path.parents
                or (path.exists() and source.exists() and path.samefile(source))):
            raise ValueError(f"Output path conflicts with an input or another output: {path}")


def publish_bundle(bundle, output, receipt_path, receipt):
    if receipt_path is None:
        bundle.replace(output)
        return
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".receipt-", dir=receipt_path.parent) as folder:
        staged = Path(folder) / "receipt.json"
        staged.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        bundle.replace(output)
        staged.replace(receipt_path)


def stored_original_digest(path, entry):
    """Hash the bounded stored original, which LSPatch intentionally aliases for file links.

    Python rejects overlapping ZIP entries before reading them. Read only this named,
    uncompressed payload directly and validate its local header, length and CRC instead.
    The caller additionally requires its SHA-256 to match the verified publisher input.
    """
    if (entry.filename != "assets/lspatch/origin.apk" or entry.compress_type != zipfile.ZIP_STORED
            or entry.compress_size != entry.file_size or entry.file_size < 1 or entry.flag_bits & 1):
        raise ValueError("Invalid embedded original format")
    with Path(path).open("rb") as stream:
        stream.seek(entry.header_offset)
        header = stream.read(30)
        if len(header) != 30:
            raise ValueError("Truncated embedded original header")
        magic, version, flags, method, time, date, crc, compressed, size, name_size, extra_size = struct.unpack("<4s5H3I2H", header)
        name = stream.read(name_size).decode("utf-8" if flags & 0x800 else "cp437")
        if magic != b"PK\x03\x04" or method != zipfile.ZIP_STORED or flags != entry.flag_bits or name != entry.filename:
            raise ValueError("Embedded original local header differs")
        if not flags & 8 and (crc != entry.CRC or compressed != entry.compress_size or size != entry.file_size):
            raise ValueError("Embedded original local size/CRC differs")
        stream.seek(extra_size, 1)
        if stream.tell() + entry.file_size > Path(path).stat().st_size:
            raise ValueError("Embedded original exceeds the APK")
        digest = hashlib.sha256()
        actual_crc = 0
        remaining = entry.file_size
        while remaining:
            block = stream.read(min(1024 * 1024, remaining))
            if not block:
                raise ValueError("Truncated embedded original")
            digest.update(block)
            actual_crc = zlib.crc32(block, actual_crc)
            remaining -= len(block)
        if actual_crc != entry.CRC:
            raise ValueError("Embedded original CRC differs")
        return digest.hexdigest()


def verify_embedded(base, module_hash, original_hash, module_package=None, signature_level=2):
    with zipfile.ZipFile(base) as archive:
        names = archive.namelist()
        config_name = "assets/lspatch/config.json"
        original = "assets/lspatch/origin.apk"
        modules = [n for n in names if re.fullmatch(r"assets/lspatch/modules/[^/]+\.apk", n)]
        if len(names) != len(set(names)) or (module_package and modules != [f"assets/lspatch/modules/{module_package}.apk"]):
            raise ValueError("Duplicate APK entries or incorrect embedded module name")
        if names.count(config_name) != 1 or names.count(original) != 1 or len(modules) != 1:
            raise ValueError("Require exactly one loader configuration, original APK and embedded module")
        config = json.loads(archive.read(config_name))
        loader = config.get("lspConfig") if isinstance(config, dict) else None
        if (not isinstance(loader, dict) or loader.get("VERSION_CODE") != 487 or loader.get("API_CODE") != 102
                or config.get("useManager") is not False or config.get("sigBypassLevel") != signature_level
                or config.get("debuggable") is not False):
            raise ValueError("Unexpected LSPatch build or embedded configuration")
        for name, expected in ((original, original_hash), (modules[0], module_hash)):
            if name == original:
                # Only the uncompressed origin may contain LSPatch file links.
                info = archive.getinfo(name)
                if info.compress_type == zipfile.ZIP_STORED:
                    actual = stored_original_digest(base, info)
                else:
                    with archive.open(info) as stream:
                        actual = hashlib.file_digest(stream, "sha256").hexdigest()
            else:
                with archive.open(name) as stream:
                    actual = hashlib.file_digest(stream, "sha256").hexdigest()
            if actual != expected:
                raise ValueError(f"Embedded payload differs from its input: {name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--module", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--receipt", type=Path)
    profile = parser.add_mutually_exclusive_group()
    profile.add_argument("--google-companion", type=Path, help="Signed MicroG companion for this host's Google sign-in")
    profile.add_argument("--service-process-compat", nargs=4, metavar=("PACKAGE", "CODE", "SERVICE", "PROCESS"),
                         help="Run one reviewed isolated service privately under the app UID")
    parser.add_argument("apks", nargs="+", type=Path, help="Original unpatched base and every required split")
    args = parser.parse_args()
    module, output = args.module.resolve(), args.output.resolve()
    receipt_path = args.receipt.resolve() if args.receipt else None
    companion = args.google_companion.resolve() if args.google_companion else None
    inputs = [path.resolve() for path in args.apks]
    env = signing_environment()
    key = Path(env["TEMPLATE_KS_PATH"])
    if not key.is_absolute():
        raise ValueError("TEMPLATE_KS_PATH must be absolute")
    protected = (module, key, *inputs, *((companion,) if companion else ()))
    for path in protected:
        if not path.is_file():
            raise ValueError(f"Required input missing: {path}")
    check_destination(output, protected)
    if receipt_path:
        check_destination(receipt_path, (*protected, output))
    cert = subprocess.run(["keytool", "-exportcert", "-keystore", str(key), "-storepass:env",
                           "TEMPLATE_KS_PASS", "-alias", env["TEMPLATE_KEY_ALIAS"]],
                          env=env, capture_output=True)
    if cert.returncode:
        raise ValueError("Could not read the configured signing certificate")
    certificate = hashlib.sha256(cert.stdout).hexdigest()
    expected = env.get("TEMPLATE_CERT_SHA256", certificate).strip().replace(":", "").lower()
    if not re.fullmatch(r"[0-9a-f]{64}", expected) or certificate != expected:
        raise ValueError("Signing key does not match TEMPLATE_CERT_SHA256")
    if signer(module) != expected:
        raise ValueError("Module does not use the configured signing identity")
    run("zipalign", "-c", "-P", "16", "4", module)
    with ThreadPoolExecutor(max_workers=4) as pool:
        identities = list(pool.map(apk_identity, inputs))
        validate_identities(identities)
        service = service_policy(args.service_process_compat, identities)
        publishers = set(pool.map(signer, inputs))
    if len(publishers) != 1:
        raise ValueError("Original base and splits must share one verified signing identity")
    target_package = identities[0][0]
    module_package = apk_identity(module)[0]
    doc, requirements_digest = read_module(module, module_package, target_package)
    if bool(doc["requires"]) != bool(companion):
        raise ValueError("Supply --google-companion exactly when the descriptor requires MicroG")
    if companion and (signer(companion) != expected or apk_identity(companion)[0] != "app.morphe.android.gms"):
        raise ValueError("Unexpected companion signer or package")
    # The credential provider profile leaves platform package signatures untouched.
    signature_level = 0 if doc["requires"] == ["microg-credentials-v2"] else 2
    originals = {split: path for path, (_, _, split) in zip(inputs, identities)}
    library = doc["native"]["host"]
    found = library is None
    for path in inputs:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            if len(names) != len(set(names)) or "assets/lspatch/config.json" in names:
                raise ValueError("Expected original APKs with unique entries")
            found |= f"lib/arm64-v8a/{library}" in names
    if not found:
        raise ValueError("Missing required host library " + library)
    module_hash, original_hash = digest(module), digest(originals[""])
    downloader = ROOT / "tools/download-lspatch.sh"
    jar = Path(run("bash", downloader.as_posix()).strip()) if os.name == "nt" else Path(run(downloader).strip())
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="lspatch-", dir=output.parent) as folder:
        stage = Path(folder)
        patched, prepared = stage / "patched", stage / "signed"
        patched.mkdir()
        prepared.mkdir()

        def sign(source, destination):
            aligned = stage / (destination.name + ".aligned")
            run("zipalign", "-P", "16", "-f", "4", source, aligned)
            # Splits can omit uses-sdk. Let apksigner select signing schemes from
            # each manifest so an independent verifier can validate every member.
            run("apksigner", "sign", "--ks", key, "--ks-pass", "env:TEMPLATE_KS_PASS", "--ks-key-alias",
                env["TEMPLATE_KEY_ALIAS"], "--key-pass", "env:TEMPLATE_KEY_PASS",
                "--alignment-preserved", "true", "--v4-signing-enabled", "false", "--out", destination, aligned, env=env)

        def prepare(identity):
            split = identity[2]
            original = originals[split]
            final = prepared / ("split_" + split + ".apk" if split else "base.apk")
            auth = None
            if split:
                sign(original, final)
            else:
                run("java", "-cp", jar, ROOT / "tools/RunLspatch.java", jar, key, "-m", module, "-o",
                    patched, "-l", str(signature_level), original, env=env)
                candidate, = patched.glob("*-lspatched.apk")
                if companion:
                    directory = stage / "host"
                    run("java", "-cp", jar, ROOT / "tools/PrepareGoogleAuth.java", original, candidate,
                        directory, module_package, companion, doc["requires"][0], target_package)
                    manifest = directory / "AndroidManifest.xml"
                    run("java", "-cp", jar, ROOT / "tools/RepackLspatch.java", candidate, original, final,
                        key, "AndroidManifest.xml", manifest, env=env)
                    auth = json.loads((directory / "identity.json").read_bytes())
                    if (auth["companion_certificate_sha256"] != expected or auth["publisher_certificate_sha256"] not in publishers
                            or auth["profile"] != doc["requires"][0] or auth["provider"] != "app.morphe.android.gms"):
                        raise ValueError("Host authentication identity changed")
                    with zipfile.ZipFile(final) as archive:
                        if archive.read("AndroidManifest.xml") != manifest.read_bytes():
                            raise ValueError("Final host authentication manifest differs")
                    auth.update(companion_sha256=digest(companion), manifest_sha256=digest(manifest))
                elif service:
                    manifest = stage / "AndroidManifest.xml"
                    run("java", "-cp", jar, ROOT / "tools/PrepareServiceProcess.java", candidate, manifest,
                        target_package, service["service"], service["process"])
                    run("java", "-cp", jar, ROOT / "tools/RepackLspatch.java", candidate, original, final,
                        key, "AndroidManifest.xml", manifest, env=env)
                    with zipfile.ZipFile(final) as archive:
                        if archive.read("AndroidManifest.xml") != manifest.read_bytes():
                            raise ValueError("Final service manifest differs")
                    service["manifest_sha256"] = digest(manifest)
                elif subprocess.run(["zipalign", "-c", "-P", "16", "4", str(candidate)], capture_output=True).returncode:
                    sign(candidate, final)
                else:
                    candidate.replace(final)
                verify_embedded(final, module_hash, original_hash, module_package, signature_level)
            run("zipalign", "-c", "-P", "16", "4", final)
            if signer(final, use_manifest_sdk=bool(split)) != expected or apk_identity(final) != identity:
                raise ValueError("Patched APK signer, package, version or split changed")
            return final, auth

        ordered = sorted(identities, key=lambda identity: identity[2])
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(prepare, ordered))
        bundle = stage / "candidate.apks"
        with zipfile.ZipFile(bundle, "w", zipfile.ZIP_STORED) as archive:
            for path, _ in results:
                archive.write(path, path.name)
        with zipfile.ZipFile(bundle) as archive:
            if archive.namelist() != [p.name for p, _ in results] or archive.testzip():
                raise ValueError("Bundle members or CRC validation failed")
        receipt = {"module_sha256": module_hash, "original_base_sha256": original_hash, "bundle_sha256": digest(bundle),
                   "certificate_sha256": expected, "packaging_schema": doc["schema"], "requirements_sha256": requirements_digest,
                   "identities": ordered, "patcher": "LSPatch 1.2 build 487", "signature_level": signature_level, "zip_alignment": 16384}
        if results[0][1]:
            receipt["google_auth"] = results[0][1]
        if service:
            receipt["service_process"] = service
        publish_bundle(bundle, output, receipt_path, receipt)
    print(json.dumps({"bundle": str(output), **receipt}, indent=2))


if __name__ == "__main__":
    main()
