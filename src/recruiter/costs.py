"""Token-Kosten aus den Preisen in config/models.yaml."""

from __future__ import annotations

from recruiter.config import ModelsConfig
from recruiter.models import CostLine


class UnknownModelPrice(KeyError):
    pass


def cost_for(
    models: ModelsConfig,
    model: str,
    input_tokens: int,
    output_tokens: int,
    cache_read_input_tokens: int = 0,
) -> CostLine:
    price = models.prices.get(model)
    if price is None:
        raise UnknownModelPrice(f"Kein Preis für Modell '{model}' in config/models.yaml")
    usd = (
        input_tokens * price.input
        + output_tokens * price.output
        + cache_read_input_tokens * price.cache_read
    ) / 1_000_000
    return CostLine(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_read_input_tokens=cache_read_input_tokens,
        cost_usd=usd,
    )


def total(lines: list[CostLine]) -> CostLine:
    result = CostLine()
    for line in lines:
        result = result.add(line)
    return result
