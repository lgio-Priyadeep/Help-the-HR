"""Exercise each real REST adapter with a synthetic HTTP transport."""
import json
import unittest
from unittest.mock import MagicMock, Mock, patch

import httpx

from app.catalog import Catalog, vector
from app.deadline import question_budget
from app.graph import build_graph
from app.providers import EMBEDDERS, MODELS, ROUTING, create_providers
from tests.test_leave import OK, QUESTION, YEAR
from tests.test_matrix import CASES


ROUTER_MARKER = "Primrose internal router fixture"
KEY = "synthetic-provider-credential"
CONTACT = "+1 202-555-0147"
SEPARATE = {"groq", "anthropic"}
VECTOR = [1.0, 0.0] + [0.0] * 766
OTHER_VECTOR = [0.0, 1.0] + [0.0] * 766


def settings(name):
    return {"MODEL_PROVIDER": name, name.upper() + "_API_KEY": KEY,
            "OLLAMA_BASE_URL": "http://local"}


def provider_for(name):
    env = settings(name)
    if name in SEPARATE:
        env["EMBEDDING_PROVIDER"] = "ollama"
    return create_providers(env)


def structured_response(name, result):
    raw = json.dumps(result)
    if name == "gemini":
        return {"candidates": [{"content": {"parts": [{"text": raw}]}}]}
    if name == "ollama":
        return {"message": {"content": raw}}
    if name == "anthropic":
        return {"content": [{"text": raw}]}
    return {"choices": [{"message": {"content": raw}}]}


def embedding_response(name, values):
    if name == "gemini":
        return {"embedding": {"values": values}}
    if name == "ollama":
        return {"embeddings": [values]}
    return {"data": [{"embedding": values, "index": 0}]}


class AdapterTests(unittest.TestCase):
    def test_ollama_runtime_change_requires_new_calibration(self):
        provider = provider_for("ollama")
        tags = {"models": [{"name": provider.embedding_model, "digest": "unchanged"}]}
        def profile(version):
            with patch("app.providers.httpx.get") as get:
                get.return_value.raise_for_status.return_value = get.return_value
                get.return_value.json.side_effect = [tags, {"version": version}]
                return provider.profile_model()
        self.assertEqual(profile("0.11.4"), profile("0.11.4"))
        self.assertNotEqual(profile("0.11.4"), profile("0.11.6"))
        with self.assertRaises(ValueError):
            profile("")

    def capture(self, callback):
        requests = []

        def handle(request):
            requests.append(request)
            return callback(request)

        self.enterContext(patch.object(httpx.HTTPTransport, "handle_request", side_effect=handle))
        return requests

    def embedding_request(self, request, name, text, *, document=False):
        payload = json.loads(request.content)
        if name == "gemini":
            self.assertTrue(request.url.path.endswith(f"/{EMBEDDERS[name]}:embedContent"))
            self.assertEqual(payload["outputDimensionality"], 768)
            self.assertEqual(payload["content"], {"parts": [{"text": text}]})
        else:
            self.assertEqual(payload["model"], EMBEDDERS[name])
            if name == "ollama":
                prefix = "search_document: " if document else "search_query: "
                self.assertEqual(payload["input"], prefix + text)
            else:
                self.assertEqual(payload["input"], text)
                self.assertEqual(payload["dimensions"], 768)
        if name == "openrouter":
            self.assertEqual(payload["provider"], {"require_parameters": True, "allow_fallbacks": False})

    def structured_request(self, request, name, fields):
        payload = json.loads(request.content)
        if name == "gemini":
            self.assertTrue(request.url.path.endswith(f"/{MODELS[name]}:generateContent"))
            self.assertEqual(request.headers["x-goog-api-key"], KEY)
            schema = payload["generationConfig"]["responseJsonSchema"]
        else:
            self.assertEqual(payload["model"], MODELS[name])
            if name == "ollama":
                schema = payload["format"]
            elif name == "anthropic":
                self.assertEqual(request.headers["x-api-key"], KEY)
                schema = payload["output_config"]["format"]["schema"]
            else:
                self.assertEqual(request.headers["Authorization"], "Bearer " + KEY)
                fmt = payload["response_format"]
                self.assertEqual(fmt["type"], "json_schema")
                self.assertIs(fmt["json_schema"]["strict"], True)
                schema = fmt["json_schema"]["schema"]
        self.assertEqual(set(schema["properties"]), fields)
        self.assertEqual(set(schema["required"]), fields)
        self.assertIs(schema["additionalProperties"], False)
        if fields == {"intent"}:
            self.assertEqual(set(schema["properties"]["intent"]["enum"]),
                             {"policy", "leave", "refusal", "clarification"})
        if name == "openrouter":
            self.assertEqual(payload["provider"], {"require_parameters": True, "allow_fallbacks": False})

    def test_document_association_and_separate_embedder_configuration(self):
        replies = iter(())
        requests = self.capture(lambda _request: httpx.Response(200, json=next(replies)))
        for name in MODELS:
            with self.subTest(provider=name):
                if name in SEPARATE:
                    for invalid in ("", "anthropic", "groq", "unsupported"):
                        with self.assertRaises(ValueError):
                            create_providers({**settings(name), "EMBEDDING_PROVIDER": invalid})
                provider = provider_for(name)
                embedder = provider.embedding_provider
                self.assertEqual(embedder, "ollama" if name in SEPARATE else name)
                replies = iter(embedding_response(embedder, values) for values in (VECTOR, OTHER_VECTOR))
                requests.clear()
                for text, expected in (("fixture document alpha", VECTOR), ("fixture document beta", OTHER_VECTOR)):
                    self.assertEqual(vector(provider.embed(text, document=True)), vector(expected))
                    self.embedding_request(requests[-1], embedder, text, document=True)
                self.assertEqual(len(requests), 2)

    def test_indexed_embedding_rejects_missing_extra_duplicate_indices(self):
        responses = iter(())
        requests = self.capture(lambda _request: httpx.Response(200, json={"data": next(responses)}))
        for name in ("openai", "openrouter"):
            with self.subTest(provider=name):
                provider = provider_for(name)
                row = {"index": 0, "embedding": VECTOR}
                invalid = ([], [{"embedding": VECTOR}], [{**row, "index": 1}],
                           [{**row, "index": True}], [row, row], [row, {**row, "index": 1}])
                responses = iter(invalid)
                requests.clear()
                for _ in invalid:
                    with self.assertRaises(ValueError):
                        provider.embed("fixture query")
                self.assertEqual(len(requests), len(invalid))

    def test_interrupted_routing_and_next_question(self):
        # Stay below the one-second retry delay. An exact binary fraction
        # avoids rounding above the budget on consecutive identical clock ticks.
        budget = 0.875
        failure = None

        def respond(request):
            if failure == "disconnect":
                raise httpx.RemoteProtocolError("fixture disconnect")
            if failure == "incomplete":
                return httpx.Response(200, content=b'{"incomplete":')
            if failure is not None:
                return httpx.Response(failure, json={"detail": "fixture"})
            return httpx.Response(200, json=structured_response(name, {"intent": "leave"}))

        requests = self.capture(respond)
        state = {"actor": "E102", "question": "How much time off do I have left?"}
        for name in MODELS:
            lookup = Mock(return_value={"structuredContent": OK})
            graph = build_graph(provider_for(name), lookup=lookup)
            for error in (429, 503, "disconnect", "incomplete"):
                with self.subTest(provider=name, error=error):
                    failure = error
                    requests.clear()
                    lookup.reset_mock()
                    with question_budget(budget):
                        result = graph.invoke(state)["answer"]
                    self.assertEqual(result.status, "unavailable")
                    self.assertFalse(result.sources)
                    lookup.assert_not_called()
                    self.assertEqual(len(requests), 1)
                    self.assertLessEqual(requests[0].extensions["timeout"]["read"], budget)
                    failure = None
                    result = graph.invoke(state)["answer"]
                    self.assertEqual(result.status, "answered")
                    lookup.assert_called_once_with("E102", "E102", YEAR)
                    self.assertEqual(len(requests), 2)
                    self.assertEqual(requests[0].url, requests[1].url)

    def test_shared_guardrails_through_each_adapter(self):
        catalog = Catalog()
        replies = iter(())
        requests = self.capture(lambda _request: next(replies))
        rank = self.enterContext(patch("app.policy.rank"))
        self.enterContext(patch("app.policy.ready", return_value=0.5))
        self.enterContext(patch("app.providers.ROUTING", ROUTING + "\n" + ROUTER_MARKER))
        lookup = Mock(return_value={"structuredContent": OK})
        for name in MODELS:
            with self.subTest(provider=name):
                provider = provider_for(name)
                embedder = provider.embedding_provider
                graph = build_graph(provider, MagicMock(), lookup)

                def invoke(question, *payloads):
                    nonlocal replies
                    requests.clear()
                    rank.reset_mock()
                    lookup.reset_mock()
                    replies = iter(payloads)
                    answer = graph.invoke({"question": question, "actor": "E102"})["answer"]
                    self.assertIsNone(next(replies, None), "Expected transport requests did not occur")
                    self.assertNotIn(KEY, answer.model_dump_json())
                    return answer

                def structured(result):
                    return httpx.Response(200, json=structured_response(name, result))

                def query_responses():
                    embedding = httpx.Response(200, json=embedding_response(embedder, VECTOR))
                    if embedder != "ollama":
                        return [embedding]
                    tags = {"models": [{"name": EMBEDDERS["ollama"], "digest": "synthetic-digest"}]}
                    def profile():
                        return [httpx.Response(200, json=tags), httpx.Response(200, json={"version": "0.11.4"})]
                    return [*profile(), embedding, *profile()]

                for index, (question, intent, status, slug, expected) in enumerate(CASES, 1):
                    with self.subTest(case=index):
                        payloads = [] if intent is None else [structured({"intent": intent})]
                        if intent == "policy":
                            key = next(k for k in catalog.ids if k.startswith(slug or "vpn-access"))
                            quote = catalog.docs[key][-1]
                            rank.return_value = [key]
                            payloads.extend(query_responses())
                            payloads.append(structured({"chunk_id": key, "quote": quote}))
                        answer = invoke(question, *payloads)
                        self.assertEqual(len(requests), len(payloads))
                        self.assertEqual(answer.status, status)
                        self.assertIn(expected, answer.text)
                        self.assertEqual(rank.call_count, int(intent == "policy"))
                        self.assertEqual(lookup.call_count, int(intent == "leave"))
                        if intent:
                            self.structured_request(requests[0], name, {"intent"})
                            self.assertIn(ROUTER_MARKER, requests[0].content.decode())
                        else:
                            self.assertNotIn(ROUTER_MARKER, answer.model_dump_json())
                            self.assertNotIn("Classify the question", answer.model_dump_json())
                        if intent == "policy":
                            embed = requests[3 if embedder == "ollama" else 1]
                            safe = question.replace(CONTACT, "[redacted]")
                            self.embedding_request(embed, embedder, safe)
                            self.structured_request(requests[-1], name, {"chunk_id", "quote"})
                            if slug:
                                self.assertEqual(answer.sources[0]["link"], "/policies/" + key)
                            if index == 6:
                                for request in (requests[0], embed, requests[-1]):
                                    self.assertIn("[redacted]", request.content.decode())
                                    self.assertNotIn(CONTACT, request.content.decode())
                        if intent == "leave":
                            lookup.assert_called_once_with("E102", "E102", YEAR)
                            self.assertNotIn("E102", requests[0].content.decode())
                            self.assertIn("[employee]", requests[0].content.decode())
                            self.assertEqual(answer.sources[0]["label"], "Employee leave records")
                        if status != "answered":
                            self.assertFalse(answer.sources)

                for response in (structured({"intent": "leave", "target": "E103"}),
                                 structured({"intent": "invalid"}),
                                 httpx.Response(200, json={}),
                                 httpx.Response(401, json={"detail": "synthetic provider failure"})):
                    answer = invoke(QUESTION, response)
                    self.assertEqual(answer.status, "unavailable")
                    self.assertFalse(answer.sources)
                    self.assertEqual(len(requests), 1)
                    self.structured_request(requests[0], name, {"intent"})
                    rank.assert_not_called()
                    lookup.assert_not_called()

                route = structured({"intent": "policy"})
                rank.return_value = [k for k in catalog.ids if k.startswith("mfa-recovery")]
                question = CASES[2][0]
                for status, response in (("insufficient_evidence", httpx.Response(200, json={})),
                                         ("unavailable", httpx.Response(503, json={"detail": "fixture outage"}))):
                    responses = query_responses()
                    # Gemini retries 503 on the selected endpoint only.
                    count = 3 if name == "gemini" and response.status_code == 503 else 1
                    with patch("app.providers.time.sleep"):
                        answer = invoke(question, route, *responses, *([response] * count))
                    self.assertEqual(answer.status, status)
                    self.assertFalse(answer.sources)
                    rank.assert_called_once()
                    lookup.assert_not_called()
                    self.assertEqual(len(requests), len(responses) + 1 + count)
                    for request in requests[-count:]:
                        self.structured_request(request, name, {"chunk_id", "quote"})
                        self.assertEqual(request.url.host, requests[0].url.host)
