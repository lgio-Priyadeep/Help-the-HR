import json
import unittest
from unittest.mock import patch

import httpx

from app.catalog import CALIBRATION, Catalog
from app.deadline import question_budget
from app.graph import build_graph
from app.providers import create_providers


def reply(code, **headers):
    return httpx.Response(code, request=httpx.Request("POST", "https://example.test"),
                          headers=headers, json={"ok": True})


class GeminiRecovery(unittest.TestCase):
    def setUp(self):
        self.client = create_providers({"GEMINI_API_KEY": "synthetic"})
        self.logs = self.enterContext(self.assertLogs("app.providers", level="WARNING"))

    @patch("time.sleep")
    def test_annual_leave_after_service_interruption(self, _):
        def generated(data):
            part = {"text": json.dumps(data)}
            return httpx.Response(200, request=httpx.Request("POST", "https://example.test"),
                                  json={"candidates": [{"content": {"parts": [part]}}]})

        catalog = Catalog()
        key = catalog.ids[0]
        body = catalog.docs[key][-1]
        graph = build_graph(self.client)
        state = {"question": CALIBRATION[0][0], "actor": "E102"}
        results = [reply(503), reply(503), generated({"intent": "policy"}),
                   generated({"chunk_id": key, "quote": body}),
                   httpx.ReadTimeout("sensitive detail"), reply(503), reply(503)]
        with patch("app.policy.retrieve", return_value={key: body}) as search, \
                patch("httpx.post", side_effect=results) as post:
            first = graph.invoke(state)["answer"]
            self.assertIn("20 days", first.text)
            self.assertEqual(first.sources[0]["chunk_id"], key)
            second = graph.invoke(state)["answer"]
            self.assertEqual(second.status, "unavailable")
            self.assertFalse(second.sources)
            self.assertEqual(search.call_count, 1)
            self.assertEqual(post.call_count, 7)
        for secret in ("synthetic", "sensitive detail", state["question"], body):
            self.assertNotIn(secret, str(self.logs.output))

    @patch("time.sleep")
    def test_one_retry_same_request(self, sleep):
        for failure in (httpx.ReadTimeout("probe"), httpx.ConnectError("probe"),
                        reply(503), reply(429, **{"Retry-After": "1"})):
            with self.subTest(failure=failure), patch("httpx.post", side_effect=[failure, reply(200)]) as post:
                self.assertEqual(self.client.post("gemini", "/model:generateContent", data="fixture"), {"ok": True})
                self.assertEqual(post.call_count, 2)
                self.assertEqual(*post.call_args_list)
        sleep.assert_called_with(1)

    @patch("time.sleep")
    def test_stop_on_exhaustion_permanent_or_long_wait(self, _):
        for error, count in [(reply(503), 3), (reply(502), 2), (reply(403), 1), (reply(400), 1),
                             (reply(429), 1), (reply(503, **{"Retry-After": "60"}), 1)]:
            with patch("httpx.post", return_value=error) as post:
                with self.assertRaises(httpx.HTTPStatusError):
                    self.client.post("gemini", "/model:embedContent")
                self.assertEqual(post.call_count, count)

    @patch("time.sleep")
    def test_request_deadline_shortens_retry_window(self, sleep):
        with question_budget(0.5), patch("httpx.post", return_value=reply(503)) as post:
            with self.assertRaises(httpx.TimeoutException):
                self.client.post("gemini", "/model:generateContent")
            self.assertLessEqual(post.call_args.kwargs["timeout"], 0.5)
            post.assert_called_once()
            sleep.assert_not_called()

    @patch("time.sleep")
    def test_no_retry_after_budget(self, sleep):
        with patch("time.monotonic", side_effect=[0, 0, 59.5]), \
                patch("httpx.post", return_value=reply(503)) as post:
            with self.assertRaises(httpx.TimeoutException):
                self.client.post("gemini", "/model:generateContent")
            post.assert_called_once()
            sleep.assert_not_called()
