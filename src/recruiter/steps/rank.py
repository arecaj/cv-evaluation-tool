"""Schritt 6: Ranking. Reiner Code, kein LLM.

total = 100 * Summe(weight * effective_score / 4). Ein Must-have mit Score < 2 ist ein
Knockout; Knockouts stehen hinter allen anderen. Gleichstand: kleinere candidate_id zuerst.
"""

from __future__ import annotations

from recruiter.models import CandidateResult, RankedCandidate, Rubric

KNOCKOUT_BELOW = 2
MAX_SCORE = 4


def score(result: CandidateResult, rubric: Rubric) -> tuple[float, list[str]]:
    assert result.evaluation is not None
    criteria = rubric.by_id()
    total = 0.0
    knockouts = []
    for s in result.evaluation.scores:
        c = criteria.get(s.criterion_id)
        if c is None:
            continue
        total += c.weight * s.effective_score / MAX_SCORE
        if c.must_have and s.effective_score < KNOCKOUT_BELOW:
            knockouts.append(c.id)
    return round(100 * total, 1), knockouts


def rank(
    results: list[CandidateResult],
    rubric: Rubric,
    from_run: dict[str, str] | None = None,
) -> list[RankedCandidate]:
    from_run = from_run or {}
    rows = []
    for r in results:
        if not r.ok or r.evaluation is None:
            continue
        total, knockouts = score(r, rubric)
        rows.append((bool(knockouts), -total, r.candidate_id, total, knockouts))
    rows.sort()
    return [
        RankedCandidate(
            candidate_id=cid,
            rank=i + 1,
            total=total,
            knockout=ko,
            knockout_criteria=knockouts,
            from_run=from_run.get(cid),
        )
        for i, (ko, _, cid, total, knockouts) in enumerate(rows)
    ]
