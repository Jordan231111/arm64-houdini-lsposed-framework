"""Resolve the SDK, compiler and Prefab archive used by the Android fixtures."""
import os
from pathlib import Path
import platform
import re
import tomllib


def sdk_root(project):
    for name in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        if os.environ.get(name):
            return Path(os.environ[name]).expanduser()
    properties = project / "local.properties"
    if properties.is_file():
        location = re.search(r"^\s*sdk\.dir\s*=\s*(.+)$", properties.read_text(), re.M)
        if location:
            return Path(re.sub(r"\\([\\: =])", r"\1", location[1].strip())).expanduser()
    if platform.system() == "Windows":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "Android/Sdk"
    return Path.home() / ("Library/Android/sdk" if platform.system() == "Darwin" else "Android/Sdk")


def sdk_tool(directory, name):
    if platform.system() == "Windows":
        name += ".bat" if name in {"apksigner", "d8"} else ".exe"
    return directory / name


class Toolchain:
    def __init__(self, project):
        self.project = project
        self.sdk = sdk_root(project)
        self.gradle = (project / "app/build.gradle.kts").read_text()

    def sdk_level(self, key):
        value = re.search(rf"^\s*{key}\s*=\s*(\d+)\b", self.gradle, re.M)
        if not value:
            raise ValueError(f"Cannot read {key} from app/build.gradle.kts")
        return int(value[1])

    def platform_jar(self):
        api = self.sdk_level("compileSdk")
        for name in (f"android-{api}", f"android-{api}.0"):
            path = self.sdk / "platforms" / name / "android.jar"
            if path.is_file():
                return path
        raise FileNotFoundError(f"Install Android SDK Platform {api} in {self.sdk}")

    def build_tools(self):
        root = self.sdk / "build-tools"
        pin = re.search(r'^\s*buildToolsVersion\s*=\s*"([^"]+)"', self.gradle, re.M)
        releases = [path for path in root.glob("*") if path.is_dir() and re.fullmatch(r"\d+\.\d+\.\d+", path.name)]
        if pin and (root / pin[1]).is_dir():
            return root / pin[1]
        if not pin and releases:
            return max(releases, key=lambda path: tuple(map(int, path.name.split("."))))
        raise FileNotFoundError(f"Install Android SDK Build Tools {pin[1] if pin else '(stable)'} in {root}")

    def compiler(self, abi):
        ndk = re.search(r'^\s*ndkVersion\s*=\s*"([^"]+)"', self.gradle, re.M)
        if not ndk:
            raise ValueError("Cannot read ndkVersion from app/build.gradle.kts")
        triple = {"arm64-v8a": "aarch64-linux-android", "armeabi-v7a": "armv7a-linux-androideabi"}[abi]
        name = f"{triple}{self.sdk_level('minSdk')}-clang++"
        root = self.sdk / "ndk" / ndk[1] / "toolchains/llvm/prebuilt"
        suffix = ".cmd" if platform.system() == "Windows" else ""
        for path in sorted(root.glob(f"{platform.system().lower()}-*/bin/{name}{suffix}")):
            if path.is_file():
                return path
        raise FileNotFoundError(f"Install NDK {ndk[1]} with compiler {name} in {self.sdk}")

    def shadowhook_aar(self):
        catalog = tomllib.loads((self.project / "gradle/libs.versions.toml").read_text())
        library = catalog["libraries"]["shadowhook"]
        version = catalog["versions"][library["version"]["ref"]]
        home = Path(os.environ.get("GRADLE_USER_HOME") or Path.home() / ".gradle")
        folder = home / "caches/modules-2/files-2.1" / library["group"] / library["name"] / version
        for path in sorted(folder.glob(f"*/{library['name']}-{version}.aar")):
            if path.is_file():
                return path
        raise FileNotFoundError(f"Build the native module to cache {library['name']} {version} in {home}")
