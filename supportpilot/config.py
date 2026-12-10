"""Central configuration (environment variables / .env)."""
from __future__ import annotations

import os
from dataclasses import dataclass

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

# provider -> (base_url, default chat model, default embedding model)
PROVIDERS: dict[str, tuple[str, str, str]] = {
    "openai": ("https://api.openai.com/v1", "gpt-4o-mini", "text-embedding-3-small"),
    "groq": ("https://api.groq.com/openai/v1", "openai/gpt-oss-120b", ""),  # llama-3.3-70b retired 16 Aug 2026
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai/", "gemini-2.0-flash",
               "text-embedding-004"),
    "ollama": ("http://localhost:11434/v1", "llama3.2:3b", "nomic-embed-text"),
    "mock": ("", "mock-llm", ""),
}

# Rough USD prices per 1M tokens (input, output) for cost tracking. Update for your provider.
PRICES_PER_M = {"gpt-4o-mini": (0.15, 0.60), "openai/gpt-oss-120b": (0.33, 0.71),
                "openai/gpt-oss-20b": (0.17, 0.36), "qwen/qwen3.8-27b": (0.80, 4.00),
                "gemini-2.0-flash": (0.10, 0.40)}


def _env(name: str, default: str) -> str:
    return os.getenv(name) or default


@dataclass
class Settings:
    llm_provider: str = _env("LLM_PROVIDER", "mock").lower()
    llm_model: str = os.getenv("LLM_MODEL", "")
    llm_api_key: str = os.getenv("LLM_API_KEY", "")
    llm_base_url: str = os.getenv("LLM_BASE_URL", "")

    embedding_provider: str = _env("EMBEDDING_PROVIDER", "local").lower()  # local | st | api
    embedding_model: str = os.getenv("EMBEDDING_MODEL", "")

    data_dir: str = _env("DATA_DIR", "storage")
    policies_dir: str = _env("POLICIES_DIR", "data/policies")
    qdrant_url: str = os.getenv("QDRANT_URL", "")  # empty = embedded local mode
    collection: str = _env("QDRANT_COLLECTION", "policies")

    # Business rules
    auto_refund_limit_inr: int = int(_env("AUTO_REFUND_LIMIT_INR", "1000"))
    semantic_cache_threshold: float = float(_env("SEMANTIC_CACHE_THRESHOLD", "0.92"))
    max_agent_steps: int = int(_env("MAX_AGENT_STEPS", "5"))

    admin_api_key: str = _env("ADMIN_API_KEY", "admin-demo-key")

    def resolved_llm(self) -> tuple[str, str]:
        base, model, _ = PROVIDERS.get(self.llm_provider, PROVIDERS["openai"])
        return self.llm_base_url or base, self.llm_model or model

    def resolved_embedding_model(self) -> str:
        if self.embedding_model:
            return self.embedding_model
        if self.embedding_provider == "st":
            return "sentence-transformers/all-MiniLM-L6-v2"
        return PROVIDERS.get(self.llm_provider, PROVIDERS["openai"])[2]


settings = Settings()
