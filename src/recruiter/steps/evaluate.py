"""Schritt 5: Bewerten (Sonnet) mit Beleg-Check.

Der Bewerter sieht nur Rubrik + anonymisiertes Profil. Jedes Zitat muss (normalisiert)
wörtlich im anonymisierten Text stehen. Ein Kriterium mit Score > 0 ohne gültigen Beleg
löst einen Retry aus; bleibt es unbelegt, zählt es 0 Punkte und wird zur manuellen
Prüfung markiert.
"""

from __future__ import annotations

from recruiter.config import load_prompt
from recruiter.llm import LLMCall, LLMClient, wrap
from recruiter.models import (
    AnonymizedDocument,
    CandidateProfile,
    CostLine,
    CriterionScore,
    Evaluation,
    EvaluationDraft,
    Rubric,
)
from recruiter.textnorm import EvidenceIndex
from recruiter.trace import Tracer

ROLE = "evaluate"


def rubric_prompt_text(rubric: Rubric) -> str:
    blocks = []
    for c in rubric.criteria:
        must = " (MUST-HAVE)" if c.must_have else ""
        blocks.append(
            f"[{c.id}] {c.name}{must}\n{c.description}\n"
            f"0: {c.anchor_0}\n1: {c.anchor_1}\n2: {c.anchor_2}\n3: {c.anchor_3}\n4: {c.anchor_4}"
        )
    return "\n\n".join(blocks)


def check_evidence(
    draft: EvaluationDraft, rubric: Rubric, index: EvidenceIndex
) -> list[CriterionScore]:
    by_id = {s.criterion_id: s for s in draft.scores}
    checked = []
    for criterion in rubric.criteria:
        s = by_id.get(criterion.id)
        if s is None:
            checked.append(
                CriterionScore(
                    criterion_id=criterion.id,
                    raw_score=0,
                    effective_score=0,
                    reasoning="Vom Modell nicht bewertet.",
                    evidence=[],
                    verified=False,
                    needs_review=True,
                )
            )
            continue
        good = [q for q in s.evidence if index.contains(q)]
        bad = [q for q in s.evidence if not index.contains(q)]
        verified = s.score == 0 or bool(good)
        checked.append(
            CriterionScore(
                criterion_id=criterion.id,
                raw_score=s.score,
                effective_score=s.score if verified else 0,
                reasoning=s.reasoning,
                evidence=good,
                rejected_evidence=bad,
                verified=verified,
                needs_review=not verified,
            )
        )
    return checked


def _log(tracer: Tracer, cid: str, call: LLMCall, attempt: int, unverified: int) -> None:
    tracer.log(
        "evaluate",
        candidate_id=cid,
        input_hash=call.input_hash,
        model=call.model,
        prompt_version=call.prompt_version,
        output=call.parsed,
        cost=call.cost,
        duration_ms=call.duration_ms,
        attempt=attempt,
        unverified_criteria=unverified,
    )


def run(
    doc: AnonymizedDocument,
    profile: CandidateProfile,
    rubric: Rubric,
    llm: LLMClient,
    tracer: Tracer,
) -> tuple[Evaluation, CostLine]:
    prompt = load_prompt("evaluate")
    index = EvidenceIndex(doc.text)
    user = (
        wrap("rubric", rubric_prompt_text(rubric))
        + "\n\n"
        + wrap("candidate_profile", profile.model_dump_json(indent=2))
    )
    call = llm.parse(ROLE, prompt, user, EvaluationDraft)
    cost = call.cost
    scores = check_evidence(call.parsed, rubric, index)
    open_items = [s for s in scores if s.needs_review]
    _log(tracer, doc.candidate_id, call, attempt=1, unverified=len(open_items))
    retried = False

    if open_items:
        retried = True
        lines = []
        for s in open_items:
            rejected = "; ".join(s.rejected_evidence) or "keine Zitate oder Kriterium fehlt"
            lines.append(f"- {s.criterion_id}: {rejected}")
        retry_user = (
            f"{user}\n\n<feedback>\nFür diese Kriterien fehlt ein gültiger Beleg. Zitate müssen "
            "wörtlich aus einem source_quote stammen; ohne Beleg ist der Score 0. Bewerte alle "
            "Kriterien erneut:\n" + "\n".join(lines) + "\n</feedback>"
        )
        call = llm.parse(ROLE, prompt, retry_user, EvaluationDraft)
        cost = cost.add(call.cost)
        scores = check_evidence(call.parsed, rubric, index)
        _log(
            tracer,
            doc.candidate_id,
            call,
            attempt=2,
            unverified=sum(s.needs_review for s in scores),
        )

    rated = [s for s in scores if s.raw_score > 0]
    rate = (sum(s.verified for s in rated) / len(rated)) if rated else 1.0
    return Evaluation(scores=scores, evidence_rate=rate, retried=retried), cost
