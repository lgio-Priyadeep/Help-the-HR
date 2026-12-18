import json
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch

import httpx

from tests.ollama_probe import probe


class ProbeChecks(unittest.TestCase):
    def run_probe(self, elapsed, body):
        def serve(request):
            if request.url.path == "/api/tags":
                return httpx.Response(200, json={"models": [
                    {"name": name, "digest": "fixture"}
                    for name in ("qwen3:4b", "nomic-embed-text:latest")]})
            self.assertEqual(request.url.path, "/api/chat")
            self.assertEqual(json.loads(request.content)["options"]["num_predict"], 16)
            self.assertEqual(request.extensions["timeout"]["read"], 150)
            return httpx.Response(200, json={"done": True, "eval_count": 9,
                "load_duration": 100, "message": {"content": body}})

        with httpx.Client(base_url="http://fixture", transport=httpx.MockTransport(serve)) as client:
            with patch("tests.ollama_probe.time") as clock, redirect_stdout(StringIO()):
                clock.monotonic.side_effect = [0, elapsed]
                probe(client)

    def test_bounded_reply(self):
        self.run_probe(10, '{"ok":true}')

    def test_reject_late_or_invalid(self):
        for elapsed, body in [(151, '{"ok":true}'), (10, '{"ok":1}')]:
            with self.subTest(elapsed=elapsed), self.assertRaises(ValueError):
                self.run_probe(elapsed, body)
