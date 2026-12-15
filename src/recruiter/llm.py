"""Thin wrapper around the Anthropic SDK: structured output, usage and cost per call.

The pipeline only talks to the `LLMClient` protocol, so tests can plug in a fake without
any network access.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from recruiter.config import ModelsConfig, Prompt, sha
from recruiter.costs import cost_for
from recruiter.models import CostLine
from recruiter.trace import Timer

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    """A call did not produce a usable structured result (refusal, truncation, parse error)."""


@dataclass
class LLMCall[T: BaseModel]:
    parsed: T
    model: str
    prompt_version: str
    input_hash: str
    cost: CostLine
    duration_ms: float


class LLMClient(Protocol):
    def parse(self, role: str, prompt: Prompt, user: str, output_model: type[T]) -> LLMCall[T]: ...


def wrap(tag: str, content: str) -> str:
    """Put untrusted content between clear delimiters; strip any copy of the tag inside it."""
    for variant in (f"<{tag}>", f"</{tag}>"):
        content = content.replace(variant, "[tag entfernt]")
    return f"<{tag}>\n{content}\n</{tag}>"


class AnthropicLLM:
    def __init__(self, models: ModelsConfig, client: object | None = None) -> None:
        if client is None:
            import anthropic

            client = anthropic.Anthropic()  # API-Key aus ANTHROPIC_API_KEY
        self.client = client
        self.models = models

    def parse(self, role: str, prompt: Prompt, user: str, output_model: type[T]) -> LLMCall[T]:
        cfg = self.models.role(role)
        input_hash = sha(prompt.text + "\n\n" + user)
        with Timer() as timer:
            try:
                response = self.client.messages.parse(
                    model=cfg.model,
                    max_tokens=cfg.max_tokens,
                    system=prompt.text,
                    messages=[{"role": "user", "content": user}],
                    output_format=output_model,
                    output_config={"effort": cfg.effort},
                )
            except ValidationError as exc:
                # Schema-Grenzen (z. B. 3-5 Fragen) prüft das SDK lokal per Pydantic
                raise LLMError(
                    f"Ausgabe verletzt Schema ({role}): {exc.error_count()} Fehler"
                ) from exc
        if response.stop_reason == "refusal":
            raise LLMError(f"Modell hat abgelehnt ({role})")
        if response.stop_reason == "max_tokens":
            raise LLMError(f"Antwort abgeschnitten, max_tokens zu klein ({role})")
        parsed = response.parsed_output
        if parsed is None:
            raise LLMError(f"Keine strukturierte Ausgabe ({role})")
        usage = response.usage
        cost = cost_for(
            self.models,
            response.model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_read_input_tokens=usage.cache_read_input_tokens or 0,
        )
        return LLMCall(
            parsed=parsed,
            model=response.model,
            prompt_version=prompt.version,
            input_hash=input_hash,
            cost=cost,
            duration_ms=timer.ms,
        )
