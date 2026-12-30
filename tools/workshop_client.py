"""Bootstrap the pinned template tooling. The only inputs here are checkout pins."""
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import runpy
import tempfile
import time
from types import SimpleNamespace
import urllib.request

LOCK = json.loads(Path(__file__).with_name("workshop.lock.json").read_bytes())


def download(name, revision):
    # Both endpoints serve the same public commit. Neither needs a token.
    repo = "Jordan231111/lsposed-universal-template"
    sources = (
        urllib.request.Request(f"https://raw.githubusercontent.com/{repo}/{revision}/tools/{name}"),
        urllib.request.Request(f"https://api.github.com/repos/{repo}/contents/tools/{name}?ref={revision}",
                               headers={"Accept": "application/vnd.github.raw+json"}),
    )
    for attempt, delay in enumerate((0, 1, 2, 4)):
        if delay:
            time.sleep(delay)
        try:
            with urllib.request.urlopen(sources[attempt % len(sources)], timeout=20) as response:
                return response.read(1024 * 1024)
        except OSError as error:
            status = getattr(error, "code", None)
            if attempt == 3 or (status is not None and status < 500 and status not in (403, 404, 408, 429)):
                raise RuntimeError(f"Unable to retrieve pinned {name} at {revision[:12]}") from error


def checked_bytes(name):
    expected = LOCK["files"][name]
    revision = LOCK["commit"]
    cache = Path.home() / ".cache/lsposed-workshop" / revision
    cached = cache / name
    if os.environ.get("WORKSHOP_TOOLS_DIR"):
        data = (Path(os.environ["WORKSHOP_TOOLS_DIR"]) / name).read_bytes()
    elif cached.is_file():
        data = cached.read_bytes()
    else:
        data = download(name, revision)
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"Template checksum mismatch for {name}")
    if not cached.exists() and not os.environ.get("WORKSHOP_TOOLS_DIR"):
        cache.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=cache, delete=False) as file:
            file.write(data)
        Path(file.name).replace(cached)
    return data


@lru_cache(maxsize=None)
def load(name):
    if name not in ("module_contract", "prepare_workshop"):
        raise ValueError("Unknown template helper")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / (name + ".py")
        path.write_bytes(checked_bytes(path.name))
        return SimpleNamespace(**runpy.run_path(str(path)))
