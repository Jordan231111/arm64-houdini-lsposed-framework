#!/usr/bin/env python3
"""Record or compare the bytes of the app APK, its splits and optional dump files."""
import argparse
import hashlib
import json
from pathlib import Path


def fingerprint(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apk", required=True, type=Path, help="App APK or base APK")
    parser.add_argument("--split", action="append", default=[], type=Path, help="Repeat for each split APK")
    parser.add_argument("--dump", action="append", default=[], type=Path, help="Optional file, repeat as needed")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--output", type=Path, help="Write a new JSON record without overwriting an existing file")
    action.add_argument("--check", type=Path, help="Compare all inputs to a previously saved record")
    args = parser.parse_args()
    try:
        files = [args.apk, *args.split, *args.dump]
        if len({f.resolve() for f in files}) != len(files):
            parser.error("Each input file should appear once")
        record = {
            "schema": 1,
            "apk_sha256": fingerprint(args.apk),
            "splits_sha256": sorted(map(fingerprint, args.split)),
            "dumps_sha256": sorted(map(fingerprint, args.dump)),
        }
        if args.check:
            previous = json.loads(args.check.read_text(encoding="utf-8"))
            if not isinstance(previous, dict) or previous.get("schema") != 1 or previous.keys() != record.keys():
                parser.error("Unsupported app record")
            changed = [k for k in record if record[k] != previous[k]]
            if changed:
                parser.exit(1, "Changed inputs: " + ", ".join(changed) + "\n")
            print("All input hashes match")
        else:
            data = json.dumps(record, indent=2)
            if args.output:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                with args.output.open("x", encoding="utf-8") as stream:
                    stream.write(data + "\n")
            else:
                print(data)
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
