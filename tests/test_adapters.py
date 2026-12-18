"""Network-free adapter contract checks with synthetic data."""
import json
import unittest
from unittest.mock import patch

from app.catalog import vector
from app.providers import MODELS, create_providers


class AdapterTests(unittest.TestCase):
    @patch("httpx.post")
    def test_request_and_parsing(self, post):
        for name in MODELS:
            env = {"MODEL_PROVIDER": name, name.upper() + "_API_KEY": "synthetic",
                   "OLLAMA_BASE_URL": "http://local"}
            if name in ("groq", "anthropic"):
                for invalid in ("", "anthropic", "groq"):
                    with self.assertRaises(ValueError):
                        create_providers({**env, "EMBEDDING_PROVIDER": invalid})
                env["EMBEDDING_PROVIDER"] = "ollama"
            model = create_providers(env)
            post.reset_mock()
            for result in ({"intent": "policy"}, {"chunk_id": "id", "quote": "procedure"}):
                message = {"text": json.dumps(result), "content": json.dumps(result)}
                post.return_value.json.return_value = {
                    "choices": [{"message": message}], "message": message, "content": [message],
                    "candidates": [{"content": {"parts": [message]}}]}
                actual = model.route("fixture") if "intent" in result else model.select("fixture", {"id": "procedure"})
                self.assertEqual(actual, result)
                url, = post.call_args.args
                payload = post.call_args.kwargs["json"]
                self.assertIn(model.model, url if name == "gemini" else payload["model"])
                if name == "groq":
                    self.assertTrue(payload["response_format"]["json_schema"]["strict"])
                if name == "openrouter":
                    self.assertEqual(payload["provider"], {"require_parameters": True, "allow_fallbacks": False})
            for i, text in enumerate(("first", "second"), start=1):
                numbers = [float(i)] * 768
                post.return_value.json.return_value = {"data": [{"embedding": numbers, "index": 0}],
                    "embeddings": [numbers], "embedding": {"values": numbers}}
                self.assertEqual(vector(model.embed(text, document=True)), vector(numbers))
                url, = post.call_args.args
                payload = post.call_args.kwargs["json"]
                self.assertIn(text, str(payload))
                self.assertIn(model.embedding_model, url if name == "gemini" else payload["model"])
                if model.embedding_provider != "ollama":
                    self.assertIn(768, payload.values())
            self.assertEqual(post.call_count, 4)
            post.reset_mock()
            post.side_effect = TimeoutError
            with self.assertRaises(TimeoutError):
                model.route("fixture")
            post.assert_called_once()
            post.side_effect = None
