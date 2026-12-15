from __future__ import annotations

import pytest

from recruiter.config import load_models, load_profile
from recruiter.costs import UnknownModelPrice, cost_for
from recruiter.models import (
    CandidateResult,
    Criterion,
    CriterionDraft,
    CriterionScore,
    Evaluation,
    Rubric,
    RubricDraft,
)
from recruiter.steps.build_rubric import compute_weights
from recruiter.steps.rank import rank


def _crit(cid, weight, must=False):
    return Criterion(
        id=cid,
        name=cid,
        description="",
        dimension="d",
        must_have=must,
        anchor_0="",
        anchor_1="",
        anchor_2="",
        anchor_3="",
        anchor_4="",
        weight=weight,
    )


def _result(cid, scores: dict[str, int], status="ok"):
    return CandidateResult(
        candidate_id=cid,
        source_hash="x",
        status=status,
        evaluation=Evaluation(
            evidence_rate=1.0,
            scores=[
                CriterionScore(
                    criterion_id=k,
                    raw_score=v,
                    effective_score=v,
                    reasoning="",
                    evidence=[],
                    verified=True,
                    needs_review=False,
                )
                for k, v in scores.items()
            ],
        ),
    )


RUBRIC = Rubric(
    profile="senior",
    rubric_hash="h",
    criteria=[_crit("python", 0.6, must=True), _crit("team", 0.4)],
)


def test_weighted_sum_knockout_and_tiebreak():
    results = [
        _result("K-c", {"python": 4, "team": 0}),  # 60
        _result("K-a", {"python": 2, "team": 4}),  # 70
        _result("K-b", {"python": 1, "team": 4}),  # 55, Must-have < 2 -> Knockout
        _result("K-d", {"python": 2, "team": 4}),  # 70, Gleichstand mit K-a
        _result("K-e", {"python": 4, "team": 4}, status="failed:extract"),
    ]
    ranking = rank(results, RUBRIC)
    assert [(r.candidate_id, r.total) for r in ranking] == [
        ("K-a", 70.0),
        ("K-d", 70.0),
        ("K-c", 60.0),
        ("K-b", 55.0),
    ]
    assert ranking[-1].knockout and ranking[-1].knockout_criteria == ["python"]
    assert [r.rank for r in ranking] == [1, 2, 3, 4]


def _draft(dims):
    return RubricDraft(
        criteria=[
            CriterionDraft(
                id=f"C {i}!",
                name="n",
                description="",
                dimension=d,
                must_have=False,
                anchor_0="",
                anchor_1="",
                anchor_2="",
                anchor_3="",
                anchor_4="",
            )
            for i, d in enumerate(dims)
        ]
    )


def test_weights_come_from_profile_and_sum_to_one():
    profile = load_profile("senior")
    dims = [d.key for d in profile.dimensions]
    criteria, warnings = compute_weights(_draft([*dims, dims[0], "erfunden"]), profile)
    assert abs(sum(c.weight for c in criteria) - 1.0) < 1e-9
    first = [c for c in criteria if c.dimension == dims[0]]
    assert len(first) == 2 and first[0].weight == pytest.approx(profile.dimensions[0].weight / 2)
    assert any("erfunden" in w for w in warnings)
    assert all(c.id.replace("_", "").isalnum() for c in criteria)


def test_missing_dimension_weight_is_redistributed():
    profile = load_profile("junior")
    dims = [d.key for d in profile.dimensions]
    criteria, warnings = compute_weights(_draft(dims[:2]), profile)
    assert abs(sum(c.weight for c in criteria) - 1.0) < 1e-9
    assert any("ohne Kriterium" in w for w in warnings)


def test_junior_and_senior_profiles_differ():
    junior, senior = load_profile("junior"), load_profile("senior")
    assert {d.key for d in junior.dimensions} != {d.key for d in senior.dimensions}


def test_costs_from_config():
    models = load_models()
    line = cost_for(models, "claude-sonnet-5-5", input_tokens=1_000_000, output_tokens=100_000)
    price = models.prices["claude-sonnet-5-5"]
    assert line.cost_usd == pytest.approx(price.input + price.output / 10)
    with pytest.raises(UnknownModelPrice):
        cost_for(models, "unbekannt", 1, 1)


def test_model_ids_only_in_config():
    """Modell-IDs stehen nur in config/models.yaml, nie im Code."""
    from pathlib import Path

    src = Path(__file__).parents[1] / "src"
    for path in src.rglob("*.py"):
        assert "claude-" not in path.read_text(encoding="utf-8"), path
