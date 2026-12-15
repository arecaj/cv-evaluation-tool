"""Schritt 3: Profil extrahieren (Haiku). Jedes Profil-Element braucht ein wörtliches Zitat.

Zitate, die nicht im anonymisierten Text stehen, lösen einen Retry aus; was danach noch
nicht belegt ist, wird aus dem Profil entfernt (und gezählt).
"""

from __future__ import annotations

from dataclasses import dataclass

from recruiter.config import load_prompt
from recruiter.llm import LLMCall, LLMClient, wrap
from recruiter.models import AnonymizedDocument, CandidateProfile, CostLine
from recruiter.textnorm import EvidenceIndex
from recruiter.trace import Tracer

ROLE = "extract"


@dataclass
class ExtractResult:
    profile: CandidateProfile
    dropped_items: int
    cost: CostLine


def _unverified(profile: CandidateProfile, index: EvidenceIndex) -> list[str]:
    return [q for q in profile.quotes() if not index.contains(q)]


def _drop_unverified(
    profile: CandidateProfile, index: EvidenceIndex
) -> tuple[CandidateProfile, int]:
    def keep(items: list) -> list:
        return [i for i in items if index.contains(i.source_quote)]

    cleaned = profile.model_copy(
        update={
            "skills": keep(profile.skills),
            "positions": keep(profile.positions),
            "education": keep(profile.education),
            "projects": keep(profile.projects),
        }
    )
    dropped = len(profile.quotes()) - len(cleaned.quotes())
    return cleaned, dropped


def _log(
    tracer: Tracer, doc: AnonymizedDocument, call: LLMCall, attempt: int, rejected: int
) -> None:
    tracer.log(
        "extract_profile",
        candidate_id=doc.candidate_id,
        input_hash=call.input_hash,
        model=call.model,
        prompt_version=call.prompt_version,
        output=call.parsed,
        cost=call.cost,
        duration_ms=call.duration_ms,
        attempt=attempt,
        rejected_quotes=rejected,
    )


def run(doc: AnonymizedDocument, llm: LLMClient, tracer: Tracer) -> ExtractResult:
    prompt = load_prompt("extract_profile")
    index = EvidenceIndex(doc.text)
    user = wrap("cv_document", doc.text)

    call = llm.parse(ROLE, prompt, user, CandidateProfile)
    cost = call.cost
    bad = _unverified(call.parsed, index)
    _log(tracer, doc, call, attempt=1, rejected=len(bad))
    profile = call.parsed

    if bad:
        feedback = "\n".join(f"- {q}" for q in bad)
        retry_user = (
            f"{user}\n\n<feedback>\nDiese source_quote-Werte stehen nicht wörtlich im Dokument. "
            f"Kopiere Zitate exakt aus dem Dokument:\n{feedback}\n</feedback>"
        )
        call = llm.parse(ROLE, prompt, retry_user, CandidateProfile)
        cost = cost.add(call.cost)
        bad = _unverified(call.parsed, index)
        _log(tracer, doc, call, attempt=2, rejected=len(bad))
        profile = call.parsed

    profile, dropped = _drop_unverified(profile, index)
    return ExtractResult(profile=profile, dropped_items=dropped, cost=cost)
