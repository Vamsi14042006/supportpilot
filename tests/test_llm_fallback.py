"""Groq retired llama-3.3-70b-versatile (16 Aug 2026); every AI call then failed with model_not_found."""
from types import SimpleNamespace

import pytest

from supportpilot.config import PROVIDERS, Settings
from supportpilot.llm import OpenAICompatibleLLM, _model_gone


class NotFound(Exception):
    status_code = 404


def ok(text="hi"):
    msg = SimpleNamespace(content=text, tool_calls=None)
    return SimpleNamespace(choices=[SimpleNamespace(message=msg)], usage=None)


def llm_with(fake_create, model="llama-3.3-70b-versatile"):
    llm = OpenAICompatibleLLM(Settings(llm_provider="groq", llm_api_key="x", llm_model=model))
    llm.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=fake_create)))
    return llm


def test_groq_default_is_a_current_model():
    assert PROVIDERS["groq"][1] == "openai/gpt-oss-120b"


def test_retired_model_switches_to_a_working_one_and_remembers():
    asked = []

    def create(**kw):
        asked.append(kw["model"])
        if kw["model"] == "llama-3.3-70b-versatile":
            raise NotFound("Error code: 404 - {'error': {'code': 'model_not_found'}}")
        return ok("filled")

    llm = llm_with(create)
    assert llm._chat([{"role": "user", "content": "x"}], None, 0, False).content == "filled"
    assert asked == ["llama-3.3-70b-versatile", "openai/gpt-oss-120b"] and llm.model == "openai/gpt-oss-120b"
    llm._chat([{"role": "user", "content": "x"}], None, 0, False)
    assert asked[-1] == "openai/gpt-oss-120b"  # no second try of the retired model


def test_other_errors_still_retry_then_fail(monkeypatch):
    monkeypatch.setattr("supportpilot.llm.time.sleep", lambda s: None)
    calls = []

    def create(**kw):
        calls.append(kw["model"])
        raise RuntimeError("429 rate limited")

    llm = llm_with(create, model="openai/gpt-oss-120b")
    with pytest.raises(RuntimeError):
        llm._chat([{"role": "user", "content": "x"}], None, 0, False)
    assert calls == ["openai/gpt-oss-120b"] * 3  # same model, 3 attempts


def test_model_gone_detection():
    assert _model_gone(NotFound("x")) and _model_gone(Exception("model_not_found"))
    assert not _model_gone(Exception("rate limit"))
