"""FakeLLM: deterministische Antworten aus dem Prompt-Inhalt, keine Netzwerkaufrufe.

Die Antworten hängen nur vom Nutzer-Turn ab. Identische Modelleingaben ergeben damit
identische Ausgaben, und der Test zeigt, ob die Eingaben identisch sind.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field

from recruiter.config import ModelsConfig, Prompt, load_models, sha
from recruiter.costs import cost_for
from recruiter.llm import LLMCall, LLMError
from recruiter.models import (
    CandidateProfile,
    CriterionDraft,
    CriterionScoreDraft,
    EvaluationDraft,
    Position,
    Question,
    QuestionSet,
    RubricDraft,
    Skill,
)


def _between(tag: str, text: str) -> str:
    m = re.search(rf"<{tag}>\n(.*?)\n</{tag}>", text, re.S)
    return m.group(1) if m else ""


def fake_profile(user: str) -> CandidateProfile:
    cv = _between("cv_document", user)
    lines = [
        line.strip("-# ").strip()
        for line in cv.split("\n")
        if len(line.strip("-# ").strip()) > 25 and "[" not in line
    ]
    skills = [Skill(name=f"Skill {i}", source_quote=q[:60]) for i, q in enumerate(lines[:2])]
    positions = [Position(role="Rolle", source_quote=q[:60]) for q in lines[2:4]]
    return CandidateProfile(summary="Fachliches Profil.", skills=skills, positions=positions)


def fake_rubric(user: str) -> RubricDraft:
    profile = _between("profile", user)
    dims = re.findall(r"^- (\w+):", profile, re.M)
    criteria = [
        CriterionDraft(
            id=f"krit_{d}",
            name=f"Kriterium {d}",
            description="Beschreibung",
            dimension=d,
            must_have=(i == 0),
            anchor_0="kein Nachweis",
            anchor_1="schwach",
            anchor_2="solide",
            anchor_3="stark",
            anchor_4="herausragend",
        )
        for i, d in enumerate(dims)
    ]
    return RubricDraft(criteria=criteria)


def fake_evaluation(user: str) -> EvaluationDraft:
    ids = re.findall(r"^\[(\w+)\]", _between("rubric", user), re.M)
    profile = json.loads(_between("candidate_profile", user))
    quotes = [s["source_quote"] for s in profile["skills"] + profile["positions"]]
    # Score hängt nur vom Profilinhalt ab
    base = 1 + (int(sha(json.dumps(quotes), 4), 16) % 3)
    return EvaluationDraft(
        scores=[
            CriterionScoreDraft(
                criterion_id=cid,
                score=base if quotes else 0,
                reasoning="Begründung.",
                evidence=quotes[:1],
            )
            for cid in ids
        ]
    )


def fake_questions(user: str) -> QuestionSet:
    ids = re.findall(r"^\[(\w+)\]", _between("rubric", user), re.M) or ["x"]
    return QuestionSet(
        questions=[
            Question(question=f"Frage {i}?", criterion_id=ids[i % len(ids)], rationale="Warum.")
            for i in range(3)
        ]
    )


HANDLERS: dict[str, Callable[[str], object]] = {
    "extract": fake_profile,
    "rubric": fake_rubric,
    "evaluate": fake_evaluation,
    "questions": fake_questions,
}


@dataclass
class FakeLLM:
    models: ModelsConfig = field(default_factory=load_models)
    overrides: dict[str, Callable[[str], object]] = field(default_factory=dict)
    fail_if: Callable[[str, str], bool] | None = None
    calls: list[tuple[str, str]] = field(default_factory=list)

    def parse(self, role, prompt: Prompt, user, output_model):
        self.calls.append((role, user))
        if self.fail_if and self.fail_if(role, user):
            raise LLMError(f"simulierter Fehler ({role})")
        handler = self.overrides.get(role) or HANDLERS[role]
        parsed = handler(user)
        assert isinstance(parsed, output_model)
        model = self.models.role(role).model
        return LLMCall(
            parsed=parsed,
            model=model,
            prompt_version=prompt.version,
            input_hash=sha(prompt.text + user),
            cost=cost_for(self.models, model, input_tokens=1000, output_tokens=200),
            duration_ms=1.0,
        )
