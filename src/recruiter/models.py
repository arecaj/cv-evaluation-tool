"""Pydantic models for every pipeline step.

Models whose name ends in `Draft` (plus `CandidateProfile` and `QuestionSet`) are the
structured outputs the LLM must fill. Everything else is computed in code.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

# ---------------------------------------------------------------- 1. Einlesen


class RawDocument(BaseModel):
    candidate_id: str
    source_hash: str
    source_name: str = Field(description="Dateiname; nur für mapping.json, nie im Trace")
    source_type: Literal["pdf"]
    text: str


# ----------------------------------------------------------- 2. Anonymisieren


class AnonymizationReport(BaseModel):
    counts: dict[str, int] = Field(default_factory=dict)
    injection_flags: list[str] = Field(default_factory=list)
    leak_check_passed: bool = True
    leaked_categories: list[str] = Field(default_factory=list)


class AnonymizedDocument(BaseModel):
    candidate_id: str
    text: str
    report: AnonymizationReport


# ----------------------------------------------------- 3. Profil extrahieren


class Skill(BaseModel):
    name: str
    source_quote: str


class Position(BaseModel):
    role: str
    duration_years: float | None = None
    responsibilities: list[str] = Field(default_factory=list)
    source_quote: str


class Education(BaseModel):
    degree: str
    field: str
    source_quote: str


class Project(BaseModel):
    name: str
    description: str
    source_quote: str


class CandidateProfile(BaseModel):
    summary: str = Field(description="2-3 Sätze, rein fachlich, ohne persönliche Merkmale")
    total_years_experience: float | None = None
    skills: list[Skill] = Field(default_factory=list)
    positions: list[Position] = Field(default_factory=list)
    education: list[Education] = Field(default_factory=list)
    projects: list[Project] = Field(default_factory=list)

    def quotes(self) -> list[str]:
        items = [*self.skills, *self.positions, *self.education, *self.projects]
        return [i.source_quote for i in items]


# ------------------------------------------------------------ 4. Rubrik bauen


class CriterionDraft(BaseModel):
    id: str
    name: str
    description: str
    dimension: str
    must_have: bool
    anchor_0: str
    anchor_1: str
    anchor_2: str
    anchor_3: str
    anchor_4: str


class RubricDraft(BaseModel):
    criteria: list[CriterionDraft]


class Criterion(CriterionDraft):
    weight: float


class Rubric(BaseModel):
    profile: str
    criteria: list[Criterion]
    rubric_hash: str
    warnings: list[str] = Field(default_factory=list)

    def by_id(self) -> dict[str, Criterion]:
        return {c.id: c for c in self.criteria}


# ---------------------------------------------------------------- 5. Bewerten


class CriterionScoreDraft(BaseModel):
    criterion_id: str
    score: int = Field(ge=0, le=4)
    reasoning: str
    evidence: list[str] = Field(default_factory=list)


class EvaluationDraft(BaseModel):
    scores: list[CriterionScoreDraft]


class CriterionScore(BaseModel):
    criterion_id: str
    raw_score: int
    effective_score: int
    reasoning: str
    evidence: list[str]
    rejected_evidence: list[str] = Field(default_factory=list)
    verified: bool
    needs_review: bool


class Evaluation(BaseModel):
    scores: list[CriterionScore]
    evidence_rate: float = Field(description="Anteil belegter Kriterien (0-1)")
    retried: bool = False


# ----------------------------------------------------------------- 6. Ranking


class RankedCandidate(BaseModel):
    candidate_id: str
    rank: int
    total: float
    knockout: bool
    knockout_criteria: list[str] = Field(default_factory=list)
    from_run: str | None = None


# ------------------------------------------------------------------ 7. Fragen


class Question(BaseModel):
    question: str
    criterion_id: str
    rationale: str


class QuestionSet(BaseModel):
    questions: list[Question] = Field(min_length=3, max_length=5)


# ------------------------------------------------------------- Querschnitt


class CostLine(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0
    cost_usd: float = 0.0

    def add(self, other: CostLine) -> CostLine:
        return CostLine(
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
            cache_read_input_tokens=self.cache_read_input_tokens + other.cache_read_input_tokens,
            cost_usd=self.cost_usd + other.cost_usd,
        )


class CandidateResult(BaseModel):
    candidate_id: str
    source_hash: str
    status: str = "ok"  # "ok" oder "failed:<grund>"
    error: str | None = None
    anonymization: AnonymizationReport | None = None
    profile: CandidateProfile | None = None
    dropped_profile_items: int = 0
    evaluation: Evaluation | None = None
    questions: list[Question] = Field(default_factory=list)
    cost: CostLine = Field(default_factory=CostLine)

    @property
    def ok(self) -> bool:
        return self.status == "ok"


class RunResult(BaseModel):
    run_id: str
    created_at: str
    profile: str
    job_hash: str
    config_hash: str
    baseline_run: str | None = None
    rubric: Rubric
    candidates: list[CandidateResult]
    ranking: list[RankedCandidate]
    shared_cost: CostLine = Field(default_factory=CostLine)
    total_cost: CostLine = Field(default_factory=CostLine)
    baseline_candidates: list[CandidateResult] = Field(default_factory=list)
