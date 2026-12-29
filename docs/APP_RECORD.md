# App APK, splits and optional dump

[Documentation map](README.md) · [Unreal Engine](ENGINE_UNREAL.md) · [Verification](VALIDATION.md)

Start with **the app APK you're modding**. If the installation also has split APKs, record the base and the splits together. An optional dump can come later. Keep one directory per app version under the ignored `artifacts/` directory or outside the checkout.

## Record an input set

The [record tool](../tools/app-record.py) hashes local files with Python 3.11+. It writes SHA-256 values grouped by role without storing paths, filenames or file contents. It works without Android tools, a device or signing credentials.

```sh
python3 tools/app-record.py --apk artifacts/input/app.apk \
  --output artifacts/input/record.json

python3 tools/app-record.py --apk artifacts/input/app.apk \
  --check artifacts/input/record.json
```

For multiple files, repeat `--split` and `--dump` as needed. Here is a separate example with a base, two splits and an optional archive.

```sh
python3 tools/app-record.py --apk artifacts/input/base.apk \
  --split artifacts/input/config.arm64_v8a.apk \
  --split artifacts/input/config.en.apk \
  --dump artifacts/input/snapshot.zip \
  --output artifacts/input/with-splits.json
```

Use the same inputs with `--check` instead of `--output` to compare later. File order within a role does not matter. The tool prints JSON to standard output if neither option is present. It creates new records exclusively and leaves existing files intact.

| Exit code | Meaning |
| --- | --- |
| 0 | Record written or comparison matched |
| 1 | The APK, split set or dump set changed |
| 2 | Input, path or record error |

A matching record establishes that the supplied files have the same bytes. It cannot establish that the split set is complete, that the dump originally came from that installation, or that an app feature works.

## Keep these notes with the record

| Field | What to record |
| --- | --- |
| App | Package, displayed version, version code and installation source |
| Files | Base only, base plus splits, or split coverage unknown |
| Environment | Android version, device, process and ABI where observed |
| Engine | Evidence, conflicting markers, corroborated version or unknown |
| Optional dump | Capture date, format, source version and ABI, and how the match was established |
| Feature | Visible result with the setting off, on, restored and after restart |
| Open questions | Missing input, unverified behavior and the next test that would resolve it |

For example, a subtitle-size setting might update the preview but leave dialogue unchanged. Record those as separate outcomes. Repeat after reopening the screen and after a scene transition. If a value returns to its original state after synchronization, record that observation and leave ownership undetermined until you have supporting evidence.
