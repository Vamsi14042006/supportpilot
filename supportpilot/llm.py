"""Provider-agnostic LLM layer.

* OpenAICompatibleLLM - OpenAI, Groq, Gemini, Ollama ... (native tool calling, JSON mode,
  retries with exponential backoff, per-request token + cost tracking).
* structured()        - get a Pydantic object out of an LLM: JSON mode -> validate ->
  on failure send the validation error back and ask the model to repair (1 retry).
* MockLLM             - deterministic offline stand-in so the whole system, tests and
  CI run without API keys or GPUs.
"""
from __future__ import annotations

import json
import os
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from .config import Settings, settings as default_settings
from .observability import current_tracer

T = TypeVar("T", bound=BaseModel)

VISION_CANDIDATES = {
    "groq": ["qwen/qwen3.8-27b", "meta-llama/llama-4-scout-17b-16e-instruct", "meta-models/muse-spark-open"],
    "openai": ["gpt-4o-mini"], "gemini": ["gemini-2.0-flash"], "ollama": ["llava"],
}
# Providers retire chat models with little notice (Groq dropped llama-3.3-70b-versatile on 16 Aug 2026 and every AI
# call failed with model_not_found). If the configured model is gone, switch to the next one that works.
CHAT_FALLBACKS = {
    "groq": ["openai/gpt-oss-120b", "qwen/qwen3.8-27b", "openai/gpt-oss-20b"],
    "openai": ["gpt-4o-mini"], "gemini": ["gemini-2.0-flash"],
}


def _model_gone(err: Exception) -> bool:
    """True when the provider says the model doesn't exist (or isn't available to this account)."""
    text = str(err).lower()
    return getattr(err, "status_code", None) == 404 or "model_not_found" in text or "does not exist" in text \
        or "decommissioned" in text


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class LLMResponse:
    content: str | None
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: dict[str, int] = field(default_factory=dict)


class BaseLLM:
    model = "base"
    offline = False  # True for the rule-based demo mode (no real model behind it)

    def _chat(self, messages, tools, temperature, json_mode) -> LLMResponse:
        raise NotImplementedError

    def chat(self, messages: list[dict], tools: list[dict] | None = None, temperature: float = 0.1,
             json_mode: bool = False, label: str = "llm") -> LLMResponse:
        tracer = current_tracer()
        with tracer.span("llm", label, model=self.model) as sp:
            resp = self._chat(messages, tools, temperature, json_mode)
            tracer.add_usage(self.model, resp.usage.get("prompt_tokens", 0),
                             resp.usage.get("completion_tokens", 0))
            sp.detail["tool_calls"] = [t.name for t in resp.tool_calls]
        return resp

    supports_media = False  # voice transcription + image understanding

    def transcribe(self, audio: bytes, filename: str = "audio.wav") -> str:
        raise NotImplementedError("Voice needs a real AI provider (set LLM_API_KEY).")

    def describe_image(self, image: bytes, mime: str, prompt: str) -> str:
        raise NotImplementedError("Photo checks need a real AI provider (set LLM_API_KEY).")

    def structured(self, model_cls: type[T], system: str, user: str, label: str = "structured") -> T:
        """JSON-mode call validated by Pydantic, with one self-repair retry."""
        schema = json.dumps(model_cls.model_json_schema())
        messages = [{"role": "system", "content": f"{system}\n\nReturn ONLY a JSON object matching this "
                                                  f"JSON schema:\n{schema}"},
                    {"role": "user", "content": user}]
        last_err: Exception | None = None
        for attempt in range(2):
            resp = self.chat(messages, json_mode=True, label=f"{label}{'_repair' if attempt else ''}")
            raw = resp.content or ""
            try:
                match = re.search(r"\{.*\}", raw, flags=re.S)
                return model_cls.model_validate_json(match.group(0) if match else raw)
            except (ValidationError, ValueError) as err:
                last_err = err
                messages += [{"role": "assistant", "content": raw},
                             {"role": "user", "content": f"That JSON was invalid: {str(err)[:500]}. "
                                                         "Return corrected JSON only."}]
        raise ValueError(f"LLM returned invalid {model_cls.__name__}: {last_err}")


class OpenAICompatibleLLM(BaseLLM):
    def __init__(self, cfg: Settings | None = None, max_retries: int = 3, timeout: float = 60):
        from openai import OpenAI

        cfg = cfg or default_settings
        base_url, self.model = cfg.resolved_llm()
        self.client = OpenAI(base_url=base_url, api_key=cfg.llm_api_key or "not-needed", timeout=timeout)
        self.fallback_models = [m for m in CHAT_FALLBACKS.get(cfg.llm_provider, []) if m != self.model]
        self.max_retries = max_retries
        self.provider = cfg.llm_provider
        self.stt_model = os.getenv("STT_MODEL", "whisper-large-v3")
        # Vision model names change often; try the configured one, then known candidates.
        self.vision_models = [m for m in [os.getenv("VISION_MODEL", "")] + VISION_CANDIDATES.get(self.provider, [])
                              if m]
        self.supports_media = True

    def transcribe(self, audio: bytes, filename: str = "audio.wav") -> str:
        tracer = current_tracer()
        with tracer.span("llm", "speech_to_text", model=self.stt_model):
            resp = self.client.audio.transcriptions.create(model=self.stt_model, file=(filename, audio))
        return (getattr(resp, "text", "") or "").strip()

    def describe_image(self, image: bytes, mime: str, prompt: str) -> str:
        import base64

        url = f"data:{mime};base64,{base64.b64encode(image).decode()}"
        last_err: Exception | None = None
        for model in list(self.vision_models):
            try:
                with current_tracer().span("llm", "vision", model=model):
                    resp = self.client.chat.completions.create(
                        model=model, temperature=0,
                        messages=[{"role": "user", "content": [{"type": "text", "text": prompt},
                                                               {"type": "image_url", "image_url": {"url": url}}]}])
                self.vision_models = [model] + [m for m in self.vision_models if m != model]  # remember what works
                return resp.choices[0].message.content or ""
            except Exception as err:  # model retired / not multimodal -> try the next one
                last_err = err
        raise RuntimeError(f"No vision model available: {last_err}")

    def _chat(self, messages, tools, temperature, json_mode) -> LLMResponse:
        kwargs: dict[str, Any] = {"model": self.model, "messages": messages, "temperature": temperature}
        if tools:
            kwargs["tools"], kwargs["tool_choice"] = tools, "auto"
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        last_err: Exception | None = None
        attempt = 0
        while attempt < self.max_retries:
            try:
                resp = self.client.chat.completions.create(**kwargs)
                break
            except Exception as err:
                last_err = err
                if _model_gone(err) and self.fallback_models:  # retired model: switch now, don't count or wait
                    self.model = kwargs["model"] = self.fallback_models.pop(0)
                    continue
                attempt += 1  # 429 rate limit, timeouts, 5xx
                if attempt < self.max_retries:
                    time.sleep(2 ** (attempt - 1))
        else:
            raise RuntimeError(f"LLM call failed after {self.max_retries} attempts: {last_err}")
        msg = resp.choices[0].message
        calls = []
        for tc in msg.tool_calls or []:
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}
            calls.append(ToolCall(tc.id, tc.function.name, args))
        usage = {"prompt_tokens": resp.usage.prompt_tokens or 0,
                 "completion_tokens": resp.usage.completion_tokens or 0} if resp.usage else {}
        return LLMResponse(msg.content, calls, usage)


class MockLLM(BaseLLM):
    """Imitates each agent role (selected by a 'ROLE: x' marker in the system prompt)."""

    model = "mock-llm"
    offline = True

    def _chat(self, messages, tools, temperature, json_mode) -> LLMResponse:
        from .heuristics import heuristic_triage
        from .templates import render_reply

        system = next((m["content"] for m in messages if m["role"] == "system"), "")
        role_m = re.search(r"ROLE:\s*(\w+)", system)
        role = role_m.group(1).lower() if role_m else "assistant"
        users = [m for m in messages if m["role"] == "user"]
        text = users[-1]["content"] if users else ""
        usage = {"prompt_tokens": sum(len(str(m.get("content") or "")) for m in messages) // 4,
                 "completion_tokens": 60}

        if role == "triage":
            msg = text.split("Customer message:")[-1].strip()
            return LLMResponse(heuristic_triage(msg).model_dump_json(), usage=usage)
        if role == "composer":
            facts = json.loads(text.split("FACTS:", 1)[1].strip())
            return LLMResponse(render_reply(facts), usage=usage)
        if role == "summarizer":
            return LLMResponse("Customer issue: " + " ".join(text.split())[-200:], usage=usage)
        if role == "judge":
            return LLMResponse(json.dumps({"reasoning": "mock", "score": 4}), usage=usage)

        # tool-using policy agent
        last_user = max((i for i, m in enumerate(messages) if m["role"] == "user"), default=0)
        tool_msgs = [m for m in messages[last_user:] if m["role"] == "tool"]
        if tools and not tool_msgs:
            return LLMResponse(None, [ToolCall(f"call_{uuid.uuid4().hex[:8]}", "search_policy",
                                               {"query": text[:300]})], usage)
        return LLMResponse(_extractive_answer(tool_msgs[-1]["content"] if tool_msgs else "", text), usage=usage)


def _extractive_answer(evidence: str, question: str) -> str:
    """Pick the evidence sentences that overlap most with the question, keep citations."""
    blocks = re.findall(r"\[(\d+)\][^\n]*\n(.*?)(?=\n\[\d+\]|\Z)", evidence, flags=re.S)
    q = set(re.findall(r"[a-z0-9]{3,}", question.lower())) - {"what", "how", "the", "your", "you", "does"}
    scored = []
    for ref, body in blocks[:3]:
        body = re.sub(r"<[^>]+>|^#+ .{0,80}$", " ", body, flags=re.M)
        for pos, sent in enumerate(re.split(r"(?<=[.!?])\s+", " ".join(body.split()))):
            if len(sent) >= 25 and sent[0].isupper():
                overlap = len(q & set(re.findall(r"[a-z0-9]{3,}", sent.lower())))
                scored.append((overlap, -int(ref), -pos, sent, ref))
    best = [s for s in sorted(scored, reverse=True)[:2] if s[0] > 0]
    if not best:
        return ("I couldn't find that in our policies. I can help with orders, returns, refunds, "
                "cancellations and store policies - or connect you to a human agent.")
    return " ".join(f"{sent} [{ref}]" for *_, sent, ref in best)


def get_llm(cfg: Settings | None = None) -> BaseLLM:
    cfg = cfg or default_settings
    return MockLLM() if cfg.llm_provider == "mock" else OpenAICompatibleLLM(cfg)
