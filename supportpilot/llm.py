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
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from .config import Settings, settings as default_settings
from .observability import current_tracer

T = TypeVar("T", bound=BaseModel)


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
        self.max_retries = max_retries

    def _chat(self, messages, tools, temperature, json_mode) -> LLMResponse:
        kwargs: dict[str, Any] = {"model": self.model, "messages": messages, "temperature": temperature}
        if tools:
            kwargs["tools"], kwargs["tool_choice"] = tools, "auto"
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        last_err: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                resp = self.client.chat.completions.create(**kwargs)
                break
            except Exception as err:  # 429 rate limit, timeouts, 5xx
                last_err = err
                time.sleep(2 ** attempt)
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
