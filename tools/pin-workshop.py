#!/usr/bin/env python3
"""Generate a consumer's small bootstrap and lock from a committed template revision."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
HOST = ("package-lspatch.py", "download-lspatch.sh", "RunLspatch.java", "shared_signing.py",
        "PrepareGoogleAuth.java", "PrepareServiceProcess.java", "RepackLspatch.java")


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="Consumer tools/ or scripts/catalog/ directory")
    parser.add_argument("--host", action="store_true", help="Include CLI signing and packaging tools")
    parser.add_argument("--notify", action="store_true", help="Include the Workshop publication monitor")
    args = parser.parse_args()
    folder = args.directory.resolve(strict=True)
    if folder == ROOT / "tools" or folder.name not in ("tools", "catalog"):
        parser.error("Expected a consumer tools or catalog directory")
    revision = git("rev-parse", "HEAD").decode().strip()
    names = ["module_contract.py"]
    if args.host:
        names.extend(HOST)
    if args.notify:
        names.append("prepare_workshop.py")
    files = {n: hashlib.sha256(git("show", revision + ":tools/" + n)).hexdigest() for n in names}
    (folder / "workshop_client.py").write_bytes(git("show", revision + ":tools/workshop_client.py"))
    (folder / "workshop.lock.json").write_text(json.dumps({"commit": revision, "files": files}, indent=2) + "\n")


if __name__ == "__main__":
    main()
