"""Schritt 4: Rubrik bauen (Sonnet, einmal pro Run).

Das Modell schlägt Kriterien vor und ordnet sie den Dimensionen des Profils zu.
Die Gewichte rechnet der Code: Dimensionsgewicht / Anzahl Kriterien der Dimension,
über die tatsächlich belegten Dimensionen auf 1.0 normalisiert.
"""

from __future__ import annotations

import json
import re

from recruiter.config import Profile, load_prompt, sha
from recruiter.llm import LLMClient, LLMError, wrap
from recruiter.models import CostLine, Criterion, Rubric, RubricDraft
from recruiter.trace import Tracer

ROLE = "rubric"


def compute_weights(draft: RubricDraft, profile: Profile) -> tuple[list[Criterion], list[str]]:
    dims = {d.key: d.weight for d in profile.dimensions}
    warnings: list[str] = []
    criteria = []
    seen_ids: set[str] = set()
    for c in draft.criteria:
        if c.dimension not in dims:
            warnings.append(
                f"Kriterium '{c.id}' hat unbekannte Dimension '{c.dimension}' - verworfen"
            )
            continue
        cid = re.sub(r"[^a-z0-9_]+", "_", c.id.lower()).strip("_") or "kriterium"
        while cid in seen_ids:
            cid += "_2"
        seen_ids.add(cid)
        criteria.append(c.model_copy(update={"id": cid}))
    if not criteria:
        raise LLMError("Rubrik ohne gültige Kriterien")

    per_dim: dict[str, int] = {}
    for c in criteria:
        per_dim[c.dimension] = per_dim.get(c.dimension, 0) + 1
    missing = [k for k in dims if k not in per_dim]
    if missing:
        warnings.append(
            "Dimensionen ohne Kriterium (Gewicht anteilig umverteilt): " + ", ".join(missing)
        )
    covered_weight = sum(dims[k] for k in per_dim)
    weighted = [
        Criterion(
            **c.model_dump(), weight=dims[c.dimension] / per_dim[c.dimension] / covered_weight
        )
        for c in criteria
    ]
    return weighted, warnings


def rubric_hash(criteria: list[Criterion], profile_name: str) -> str:
    payload = json.dumps(
        {"profile": profile_name, "criteria": [c.model_dump() for c in criteria]},
        sort_keys=True,
        ensure_ascii=False,
    )
    return sha(payload)


def run(job_text: str, profile: Profile, llm: LLMClient, tracer: Tracer) -> tuple[Rubric, CostLine]:
    prompt = load_prompt("build_rubric")
    user = wrap("job_description", job_text) + "\n\n" + wrap("profile", profile.as_prompt_text())
    call = llm.parse(ROLE, prompt, user, RubricDraft)
    criteria, warnings = compute_weights(call.parsed, profile)
    rubric = Rubric(
        profile=profile.name,
        criteria=criteria,
        rubric_hash=rubric_hash(criteria, profile.name),
        warnings=warnings,
    )
    tracer.log(
        "build_rubric",
        input_hash=call.input_hash,
        model=call.model,
        prompt_version=call.prompt_version,
        output=rubric,
        cost=call.cost,
        duration_ms=call.duration_ms,
    )
    return rubric, call.cost
