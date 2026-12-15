"""Schritt 7: Interviewfragen (Sonnet), 3-5 pro Kandidat, jede mit Kriterium und Begründung."""

from __future__ import annotations

from recruiter.config import load_prompt
from recruiter.llm import LLMClient, wrap
from recruiter.models import CandidateProfile, CostLine, Evaluation, Question, QuestionSet, Rubric
from recruiter.steps.evaluate import rubric_prompt_text
from recruiter.trace import Tracer

ROLE = "questions"


def run(
    candidate_id: str,
    profile: CandidateProfile,
    evaluation: Evaluation,
    rubric: Rubric,
    llm: LLMClient,
    tracer: Tracer,
) -> tuple[list[Question], CostLine]:
    prompt = load_prompt("questions")
    eval_text = "\n".join(
        f"[{s.criterion_id}] Score {s.effective_score}/4"
        + (" (unbelegt, manuell prüfen)" if s.needs_review else "")
        + f": {s.reasoning}"
        for s in evaluation.scores
    )
    user = "\n\n".join(
        [
            wrap("rubric", rubric_prompt_text(rubric)),
            wrap("candidate_profile", profile.model_dump_json(indent=2)),
            wrap("evaluation", eval_text),
        ]
    )
    call = llm.parse(ROLE, prompt, user, QuestionSet)
    tracer.log(
        "questions",
        candidate_id=candidate_id,
        input_hash=call.input_hash,
        model=call.model,
        prompt_version=call.prompt_version,
        output=call.parsed,
        cost=call.cost,
        duration_ms=call.duration_ms,
    )
    return call.parsed.questions, call.cost
