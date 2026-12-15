from __future__ import annotations

from fakes import FakeLLM

from recruiter.models import (
    AnonymizationReport,
    AnonymizedDocument,
    CandidateProfile,
    Criterion,
    CriterionScoreDraft,
    EvaluationDraft,
    Rubric,
    Skill,
)
from recruiter.steps import evaluate
from recruiter.textnorm import EvidenceIndex
from recruiter.trace import Tracer

TEXT = "Aufbau einer RAG-Plattform mit Python und Docker.\nTeam aus fünf Engineers geführt."


def _criterion(cid: str, must: bool = False, weight: float = 0.5) -> Criterion:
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


RUBRIC = Rubric(
    profile="senior", criteria=[_criterion("python"), _criterion("fuehrung")], rubric_hash="h"
)


def test_unverified_score_counts_zero_and_needs_review():
    draft = EvaluationDraft(
        scores=[
            CriterionScoreDraft(
                criterion_id="python",
                score=3,
                reasoning="",
                evidence=["RAG-Plattform mit Python und Docker"],
            ),
            CriterionScoreDraft(
                criterion_id="fuehrung",
                score=4,
                reasoning="",
                evidence=["leitete ein Team aus zehn Personen"],
            ),
        ]
    )
    scores = {
        s.criterion_id: s for s in evaluate.check_evidence(draft, RUBRIC, EvidenceIndex(TEXT))
    }
    assert scores["python"].verified and scores["python"].effective_score == 3
    assert not scores["fuehrung"].verified
    assert scores["fuehrung"].effective_score == 0 and scores["fuehrung"].raw_score == 4
    assert scores["fuehrung"].needs_review
    assert scores["fuehrung"].rejected_evidence == ["leitete ein Team aus zehn Personen"]


def test_score_zero_needs_no_evidence_and_missing_criterion_is_flagged():
    draft = EvaluationDraft(
        scores=[
            CriterionScoreDraft(criterion_id="python", score=0, reasoning="kein Nachweis"),
        ]
    )
    scores = {
        s.criterion_id: s for s in evaluate.check_evidence(draft, RUBRIC, EvidenceIndex(TEXT))
    }
    assert scores["python"].verified and not scores["python"].needs_review
    assert scores["fuehrung"].needs_review


def test_retry_fixes_bad_quote(tmp_path):
    attempts = []

    def evaluate_handler(user: str) -> EvaluationDraft:
        attempts.append(user)
        quote = "Team aus fünf Engineers geführt" if "<feedback>" in user else "erfundenes Zitat"
        return EvaluationDraft(
            scores=[
                CriterionScoreDraft(
                    criterion_id="python",
                    score=2,
                    reasoning="",
                    evidence=["RAG-Plattform mit Python"],
                ),
                CriterionScoreDraft(
                    criterion_id="fuehrung", score=3, reasoning="", evidence=[quote]
                ),
            ]
        )

    llm = FakeLLM(overrides={"evaluate": evaluate_handler})
    doc = AnonymizedDocument(candidate_id="K-1", text=TEXT, report=AnonymizationReport())
    profile = CandidateProfile(summary="", skills=[Skill(name="Python", source_quote=TEXT[:40])])
    evaluation, cost = evaluate.run(doc, profile, RUBRIC, llm, Tracer(None))
    assert len(attempts) == 2 and evaluation.retried
    assert all(s.verified for s in evaluation.scores)
    assert evaluation.evidence_rate == 1.0
    assert cost.input_tokens == 2000  # beide Aufrufe gezählt
