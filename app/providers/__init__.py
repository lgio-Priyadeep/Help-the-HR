"""Phase 02 resolves settings once. No external calls until policy retrieval."""
import os
from collections.abc import Mapping
from dataclasses import dataclass

MODELS = {
    "gemini": "gemini-3.5-flash-lite",
    "openai": "gpt-5-mini",
    "anthropic": "claude-haiku-5-5",
    "openrouter": "openai/gpt-5-mini",
    "groq": "openai/gpt-oss-20b",
    "ollama": "qwen3:4b",
}
EMBEDDERS = {
    "gemini": "gemini-embedding-2",
    "openai": "text-embedding-3-small",
    "openrouter": "openai/text-embedding-3-small",
    "ollama": "nomic-embed-text",
}


@dataclass(frozen=True)
class Providers:
    provider: str
    model: str
    embedding_provider: str
    embedding_model: str

    def route(self, text: str) -> dict:
        raise NotImplementedError("Routing is not connected")

    def embed(self, text: str) -> list[float]:
        raise NotImplementedError("Embedding is not connected")


def create_providers(env: Mapping[str, str] = os.environ) -> Providers:
    def setting(name):
        return env.get(name, "").strip()

    provider = setting("MODEL_PROVIDER") or "gemini"
    if provider not in MODELS:
        raise ValueError(f"MODEL_PROVIDER must be one of {', '.join(MODELS)}")
    embedder = setting("EMBEDDING_PROVIDER") or provider
    if embedder not in EMBEDDERS:
        raise ValueError(f"Set EMBEDDING_PROVIDER to one of {', '.join(EMBEDDERS)}")
    for name in (provider, embedder):
        key = "OLLAMA_BASE_URL" if name == "ollama" else f"{name.upper()}_API_KEY"
        if not setting(key):
            raise ValueError(f"Set {key} for {name}")
    return Providers(provider, setting("MODEL_NAME") or MODELS[provider],
                     embedder, setting("EMBEDDING_MODEL") or EMBEDDERS[embedder])
