"""Complete only after Workshop confirms the selected release is downloadable."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import re
import time
import urllib.error
import urllib.request

ORIGIN = "https://verify-ae-modmenu.vercel.app"
TIMEOUT = 30 * 60


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request(path, payload, timeout):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(ORIGIN + path, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.build_opener(NoRedirect).open(req, timeout=timeout) as response:
        return json.load(response)


def notify(variant, commit=None, *, recipe=None, timeout=TIMEOUT, send=request,
           clock=time.monotonic, sleep=time.sleep):
    if not re.fullmatch("[a-z0-9-]{1,100}", variant) or (
            commit is not None and not re.fullmatch("[a-f0-9]{40}", commit)):
        raise ValueError("Expected a registered edition and full release commit")
    payload = {"variant": variant}
    if commit:
        payload["module"] = commit
    if recipe:
        payload["recipe"] = recipe
    path = "/api/catalog/prepare"
    deadline = clock() + timeout
    failures = 0
    while clock() < deadline:
        try:
            result = send(path, payload, max(1, min(55, deadline - clock())))
        except OSError as error:
            code = getattr(error, "code", None)
            # Publication and deployment may take time to become visible.
            retry = (code is None or code >= 500 or code == 429 or
                     (payload is not None and code in (404, 409)))
            failures += 1
            if not retry or failures > 5:
                raise RuntimeError(f"{variant}: preparation request failed ({code or 'network'})") from error
            sleep(min(5 * failures, max(0, deadline - clock())))
            continue
        failures = 0
        if not isinstance(result, dict) or result.get("variant") != variant:
            raise RuntimeError(f"{variant}: mismatched Workshop response")
        status = result.get("status")
        if status == "ready":
            digest = result.get("sha256")
            version = result.get("version")
            if (not isinstance(digest, str) or not re.fullmatch("[a-f0-9]{64}", digest)
                    or not isinstance(version, str) or not re.fullmatch(r"[\w.-]+", version, re.ASCII)
                    or type(result.get("sizeBytes")) is not int or result["sizeBytes"] < 1
                    or result.get("downloadUrl") != "https://github.com/Jordan231111/ae-patch-verifier/"
                    f"releases/download/catalog-{variant}-{digest[:20]}/{variant}-{version}.apks"):
                raise RuntimeError(f"{variant}: missing permanent verified asset")
            print(variant, "ready", version, digest[:12], flush=True)
            return result
        if status != "preparing":
            raise RuntimeError(f"{variant}: Workshop ended with {status}")
        query = result.get("statusUrl", "")
        if not isinstance(query, str) or not re.fullmatch(
                r"/api/catalog/status\?variant=" + re.escape(variant) + r"&key=[a-f0-9]{64}", query):
            raise RuntimeError(f"{variant}: invalid status path")
        if payload is None and path != query:
            raise RuntimeError(f"{variant}: changed request identity")
        if payload is not None:
            print(variant, "waiting for verified publication", flush=True)
        path, payload = query, None
        sleep(min(10, max(0, deadline - clock())))
    raise TimeoutError(f"{variant}: no verified publication within {timeout}s")


def main():
    variants = list(dict.fromkeys(os.environ["WORKSHOP_VARIANTS"].split()))
    tag = os.environ.get("RELEASE_TAG", "")
    if tag and not re.fullmatch("module-[a-f0-9]{40}", tag):
        raise SystemExit("Expected module-<full commit>")
    commit = tag[7:] if tag else os.environ.get("GITHUB_SHA")
    if not variants or (not commit and os.environ.get("GITHUB_EVENT_NAME") != "workflow_dispatch"):
        raise SystemExit("Expected one or more editions and a release commit")
    if not tag and os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch":
        commit = None
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(lambda edition: notify(edition, commit), variants))


if __name__ == "__main__":
    main()
