#!/usr/bin/env python3
"""Exercise only the uniquely named owned fixture produced by build_embedded_fixture.py."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import time
import uuid
import xml.etree.ElementTree as ET


def main():
    if not __debug__:
        raise SystemExit("Device checks require Python assertions. Run without -O or PYTHONOPTIMIZE.")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--fixture", required=True, type=Path)
    p.add_argument("--device", required=True)
    p.add_argument("--ui32", action="store_true", help="Use the 32-bit UI Automator process on MuMu")
    args = p.parse_args()
    fixture = json.loads(args.fixture.read_text())
    host, module = fixture["host_package"], fixture["module_package"]
    guest = fixture.get("guest", False)
    java_only = fixture.get("java_only", False)
    if (not re.fullmatch(r"org\.template\.audit\.run[0-9a-f]{12}\.host", host)
            or module != host.removesuffix(".host") + ".module"
            or fixture.get("activity") != "org.template.audit.host.MainActivity"):
        p.error("Expected the matching host and module of an owned generated fixture")
    remote = "/data/local/tmp/template-ui-" + uuid.uuid4().hex + ".xml"
    checks = []

    def adb(*parts):
        result = subprocess.run(["adb", "-s", args.device, *map(str, parts)], check=True,
                                capture_output=True, text=True, timeout=30)
        return result.stdout

    # MuMu 15's 64-bit UI Automator crashed in its shutdown thread. Run the same
    # system JAR on the 32-bit VM and still require successful, fresh snapshots.
    tool = ("uiautomator",)
    if args.ui32:
        tool = ("CLASSPATH=/system/framework/android.test.runner.jar:/system/framework/uiautomator.jar",
                "app_process32", "/system/bin", "com.android.commands.uiautomator.Launcher")

    def tree():
        status = adb("shell", *tool, "dump", remote)
        if "dumped to" not in status.lower():
            raise RuntimeError("No fresh accessibility snapshot: " + status.strip())
        return ET.fromstring(adb("shell", "cat", remote))

    def host_nodes(root):
        return [n for n in root.iter("node") if n.get("package") == host]

    def find(root, text, *, optional=False):
        nodes = host_nodes(root)
        matches = [n for n in nodes if n.get("text") == text]
        if not matches:
            matches = [n for n in nodes if n.get("content-desc") == text]
        if not matches:
            matches = [n for n in nodes if n.get("class") == "android.widget.Button"
                       and n.get("text", "").casefold() == text.casefold()]
        if optional and not matches:
            return None
        assert len(matches) == 1, (text, [n.get("text") for n in nodes if n.get("text")])
        return matches[0]

    def tap(node):
        if node.get("package") != host:
            raise AssertionError("Unexpected window during fixture interaction")
        x1, y1, x2, y2 = map(int, re.findall(r"\d+", node.get("bounds")))
        adb("shell", "input", "tap", (x1 + x2) // 2, (y1 + y2) // 2)

    def locate(text):
        root = tree()
        for direction in (-1, 1):
            for _ in range(7):
                match = find(root, text, optional=True)
                if match is not None:
                    return root, match
                view = next((n for n in root.iter("node") if n.get("class") == "android.widget.ListView"
                             and n.get("package") == host), None)
                if view is None: break
                x1, y1, x2, y2 = map(int, re.findall(r"\d+", view.get("bounds")))
                # The menu reserves the end gutter for scrolling. Swiping over a SeekBar can
                # change the value that this check is trying to read.
                x = x2 - 2
                low, high = y1 + (y2 - y1) // 4, y2 - (y2 - y1) // 4
                start, end = (low, high) if direction == -1 else (high, low)
                old = ET.tostring(view)
                adb("shell", "input", "swipe", x, start, x, end, "300")
                root = tree()
                current = next((n for n in root.iter("node") if n.get("class") == "android.widget.ListView"
                                and n.get("package") == host), None)
                if current is None or ET.tostring(current) == old: break
        return root, find(root, text)

    def click(text):
        _, node = locate(text)
        tap(node)

    def open_panel():
        root = tree()
        if not any(n.get("text") == "Template QA" for n in host_nodes(root)):
            tap(find(root, "Toggle feature menu"))

    def switch(label):
        root, node = locate(label)
        parent = next(p for p in root.iter("node") if node in list(p))
        return next(n for n in parent if n.get("class") == "android.widget.Button")

    def enter(value):
        edit, = (n for n in host_nodes(tree()) if n.get("class") == "android.widget.EditText")
        tap(edit)
        if not any(n.get("class") == "android.widget.EditText" and n.get("focused") == "true"
                   for n in host_nodes(tree())):
            raise AssertionError("The owned fixture editor did not receive focus")
        adb("shell", "input", "keyevent", "123")
        adb("shell", "input", "keyevent", *(["67"] * 24))
        adb("shell", "input", "text", value)
        find(tree(), value)
        click("APPLY")

    def start():
        adb("shell", "am", "start", "-W", "-n", host + "/" + fixture["activity"])

    def native_value(expected):
        if guest:
            click("Check native feature")
            find(tree(), "Native fixture value 20")
            open_panel()
            expected_state = ("guest_check: disabled (requested=false)" if expected == 20 else
                              f"guest_check: active (requested=true) scaled={expected}")
            deadline = time.monotonic() + 12
            while time.monotonic() < deadline:
                click("Status")
                statuses = [n.get("text", "") for n in host_nodes(tree())]
                if any(expected_state in text.splitlines() and "settings pending" not in text
                       for text in statuses):
                    click("X")
                    return
            raise AssertionError("Guest worker failed to publish " + expected_state)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            click("Check native feature")
            if find(tree(), "Native fixture value " + str(expected), optional=True) is not None:
                return
        open_panel()
        click("Status")
        diagnostics = [node.get("text") for node in tree().iter("node")
                       if node.get("package") == host and node.get("text")]
        raise AssertionError(("Native adapter did not produce " + str(expected), diagnostics))

    def wait_for_orientation(landscape):
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            root = tree()
            decor = next((node for node in root.iter("node") if node.get("package") == host), None)
            if decor is None: continue
            left, top, right, bottom = map(int, re.findall(r"\d+", decor.get("bounds")))
            if ((right - left > bottom - top) == landscape
                    and find(root, "Toggle feature menu", optional=True) is not None):
                return
        raise AssertionError("Fixture did not settle in the requested orientation")

    try:
        adb("shell", "am", "force-stop", host)
        start()
        click("Remove fixture bubble")
        find(tree(), "Fixture removed the bubble")
        bubble = find(tree(), "Toggle feature menu")
        checks.append("host removal repairs the bubble on a decor layout")
        tap(bubble)
        click("hide")
        hidden = tree()
        assert find(hidden, "Show menu").get("bounds") == bubble.get("bounds")
        assert not any(n.get("text") == "Template QA" for n in host_nodes(hidden))
        tap(bubble)
        find(tree(), "Template QA")
        checks.append("hide and reopen at the last bubble position")
        click("Reset"); click("Status")
        expected_status = "Java-only module" if java_only else "Native helpers: available"
        assert any(expected_status in n.get("text", "") for n in host_nodes(tree()))
        checks.append("API102 embedded bootstrap and " + expected_status)
        click("Example multiplier: 1.0")
        enter("5.4")
        # Android's soft keyboard can remain visible after dismissing the dialog.
        adb("shell", "input", "keyevent", "111")
        locate("Example multiplier: 5.4")
        click("QA integer: 3.0")
        enter("7.6")
        adb("shell", "input", "keyevent", "111")
        locate("QA integer: 8.0")
        click("Decrease QA fraction")
        locate("QA fraction: 1.0")
        click("Increase QA fraction")
        locate("QA fraction: 1.125")
        checks.append("step buttons visit the slider tick adjacent to a partial final interval")
        enabled_value = 20 if java_only else 108
        click("X"); native_value(enabled_value); open_panel()
        tap(switch("QA prerequisite")); click("X"); native_value(20); open_panel()
        tap(switch("QA prerequisite")); click("X"); native_value(enabled_value); open_panel()
        checks.append("Guest JNI settings and prerequisite gating leave the host unchanged" if guest else
                      "Java-only host function works throughout settings changes" if java_only else
                      "live JNI settings drive an owned native hook and prerequisite removal restores its original")
        tap(switch("Module enabled"))
        assert switch("Module enabled").get("text") == "OFF"
        assert switch("Late QA toggle").get("text") == "ON"
        checks.append("late feature registration updates the open menu")
        checks.append("independent numeric controls, exact input, integer normalization and bool persistence")
        click("X")
        native_value(20)
        adb("shell", "am", "force-stop", host); start(); open_panel()
        locate("Example multiplier: 5.4"); locate("QA integer: 8.0")
        assert switch("Module enabled").get("text") == "OFF"
        tap(switch("Module enabled")); click("X")
        native_value(enabled_value)
        checks.append("cold restart restores all feature values")
        for action in ("RECREATE ACTIVITY", "PORTRAIT", "LANDSCAPE"):
            click(action)
            if action != "RECREATE ACTIVITY": wait_for_orientation(action == "LANDSCAPE")
            open_panel()
            locate("Example multiplier: 5.4"); locate("QA integer: 8.0")
            click("X")
        checks.append("Activity recreation and both orientations")
        adb("shell", "input", "keyevent", "3"); start(); open_panel()
        locate("Example multiplier: 5.4"); locate("QA integer: 8.0")
        click("Reset"); locate("Example multiplier: 1.0"); locate("QA integer: 3.0")
        assert switch("Module enabled").get("text") == "ON"
        checks.append("background/resume and reset refresh every control")
        click("X")
        receipt = {"passed": True, "checks": checks, "device_abis": adb("shell", "getprop", "ro.product.cpu.abilist").strip()}
        args.fixture.with_name("device.json").write_text(json.dumps(receipt, indent=2) + "\n")
        print(json.dumps(receipt, indent=2))
    finally:
        adb("shell", "rm", "-f", remote)


if __name__ == "__main__":
    main()
