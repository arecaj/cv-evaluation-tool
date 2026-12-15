"""AnthropicLLM mit Stub-Client: Request-Parameter, Fehlerfälle, Kosten. Keine Netzwerkaufrufe."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from recruiter.config import load_models, load_prompt
from recruiter.llm import AnthropicLLM, LLMError
from recruiter.models import QuestionSet


class StubMessages:
    def __init__(self, response):
        self.response = response
        self.kwargs = None

    def parse(self, **kwargs):
        self.kwargs = kwargs
        return self.response


def _response(stop_reason="end_turn", parsed=True, model="claude-sonnet-5-5"):
    parsed_output = (
        QuestionSet.model_validate(
            {"questions": [{"question": "q", "criterion_id": "c", "rationale": "r"}] * 3}
        )
        if parsed
        else None
    )
    usage = SimpleNamespace(input_tokens=1000, output_tokens=500, cache_read_input_tokens=None)
    return SimpleNamespace(
        stop_reason=stop_reason, parsed_output=parsed_output, usage=usage, model=model
    )


def _llm(response):
    messages = StubMessages(response)
    return AnthropicLLM(load_models(), client=SimpleNamespace(messages=messages)), messages


def test_request_uses_role_config_and_no_temperature():
    llm, messages = _llm(_response())
    call = llm.parse("questions", load_prompt("questions"), "<x>daten</x>", QuestionSet)
    cfg = load_models().role("questions")
    kw = messages.kwargs
    assert kw["model"] == cfg.model and kw["max_tokens"] == cfg.max_tokens
    assert kw["output_config"] == {"effort": cfg.effort}
    assert kw["output_format"] is QuestionSet
    assert "temperature" not in kw
    assert kw["system"] == load_prompt("questions").text  # CV-Daten nie im System-Prompt
    assert call.prompt_version == "questions.v1"
    price = load_models().prices["claude-sonnet-5-5"]
    assert call.cost.cost_usd == pytest.approx((1000 * price.input + 500 * price.output) / 1e6)


@pytest.mark.parametrize(
    ("stop_reason", "parsed"), [("refusal", True), ("max_tokens", True), ("end_turn", False)]
)
def test_unusable_responses_raise(stop_reason, parsed):
    llm, _ = _llm(_response(stop_reason=stop_reason, parsed=parsed))
    with pytest.raises(LLMError):
        llm.parse("questions", load_prompt("questions"), "x", QuestionSet)


def test_cost_uses_model_that_actually_answered():
    llm, _ = _llm(_response(model="claude-sonnet-5"))
    call = llm.parse("questions", load_prompt("questions"), "x", QuestionSet)
    assert call.model == "claude-sonnet-5"
