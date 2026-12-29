import sys
import unittest
from pathlib import Path
from unittest.mock import Mock
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from prepare_workshop import notify


class PublicationTests(unittest.TestCase):
    pending = dict(variant="demo", status="preparing",
                   statusUrl="/api/catalog/status?variant=demo&key=" + "b" * 64)
    ready = dict(variant="demo", status="ready", version="4.5.1", sizeBytes=42, sha256="c" * 64,
                 downloadUrl="https://github.com/Jordan231111/ae-patch-verifier/releases/download/"
                             "catalog-demo-" + "c" * 20 + "/demo-4.5.1.apks")

    def call(self, *responses, timeout=900):
        now = [0]
        self.send = Mock(side_effect=responses)
        return notify("demo", "a" * 40, send=self.send, clock=lambda: now[0],
                      sleep=lambda seconds: now.__setitem__(0, now[0] + seconds), timeout=timeout)

    def test_waits_for_permanent_asset_and_never_redispatches_during_poll(self):
        self.assertEqual(self.ready, self.call(self.pending, OSError("offline"), self.pending, self.ready))
        requests = self.send.call_args_list
        self.assertEqual(requests[0].args[1], {"variant": "demo", "module": "a" * 40})
        for call in requests[1:]:
            self.assertEqual(call.args[:2], (self.pending["statusUrl"], None))

    def test_failed_superseded_and_misrouted_jobs_fail_the_release(self):
        for reply in (dict(variant="demo", status="failed"), dict(self.ready, variant="other"),
                      dict(self.pending, statusUrl="https://example.invalid"), dict(self.ready, sizeBytes=0),
                      dict(self.pending, statusUrl=self.pending["statusUrl"].replace("b" * 64, "d" * 64)),
                      dict(self.ready, downloadUrl="/temporary"), HTTPError("status", 409, "changed", {}, None)):
            with self.subTest(reply=reply), self.assertRaises(RuntimeError):
                self.call(self.pending, reply)

    def test_timeout_and_cached_completion(self):
        self.assertEqual(self.ready, self.call(self.ready))
        self.assertEqual(self.send.call_count, 1)
        with self.assertRaises(TimeoutError):
            self.call(self.pending, self.pending, timeout=15)
