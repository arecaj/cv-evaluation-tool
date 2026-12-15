"""Orchestrierung der Pipeline. Keine Fachlogik, nur Reihenfolge, Fehlerisolierung, Artefakte.

Ein Fehler bei einem Kandidaten trifft nur diesen Kandidaten. Nur ein Fehler beim Bauen der
Rubrik stoppt den Run. Die Rubrik wird vor den Kandidaten-Schritten gebaut, weil sie von
keinem Kandidaten abhängt: so scheitert ein Run ohne API-Zugang sofort und nicht erst
nach allen Extraktionen.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from recruiter.config import ModelsConfig, config_hash, load_models, load_profile, sha
from recruiter.costs import total
from recruiter.llm import LLMClient
from recruiter.models import AnonymizedDocument, CandidateResult, CostLine, RunResult
from recruiter.steps import (
    anonymize,
    build_rubric,
    evaluate,
    extract_profile,
    ingest,
    questions,
    report,
)
from recruiter.steps import rank as rank_step
from recruiter.storage import Storage
from recruiter.textnorm import normalize
from recruiter.trace import Tracer

Progress = Callable[[str], None]

INGEST_ERRORS = {
    "unsupported_format": "Kein PDF - es werden nur PDF-Lebensläufe verarbeitet",
    "no_text": "Kein verwertbarer Text (Scan-PDF ohne Textebene?)",
    "unreadable": "PDF ist defekt oder nicht lesbar",
}


@dataclass
class ScreenOptions:
    job: Path
    cvs: Path
    profile: str
    runs_dir: Path = Path("runs")
    db_path: Path = Path("var/recruiter.db")
    baseline: str | None = None


def _error(exc: Exception) -> str:
    return f"{type(exc).__name__}: {exc}"[:200]


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def new_run_id() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]


def screen(
    opts: ScreenOptions,
    llm: LLMClient,
    models: ModelsConfig | None = None,
    progress: Progress = lambda _msg: None,
) -> RunResult:
    models = models or load_models()
    profile = load_profile(opts.profile)
    storage = Storage(opts.db_path)
    run_id = new_run_id()
    run_dir = opts.runs_dir / run_id
    steps_dir = run_dir / "steps"
    tracer = Tracer(run_dir / "trace.jsonl")
    job_text = normalize(opts.job.read_text(encoding="utf-8"))

    baseline_rubric = None
    baseline_pool: list[CandidateResult] = []
    origin: dict[str, str] = {}
    if opts.baseline:
        baseline_rubric, baseline_pool, origin = storage.comparable_results(opts.baseline)
        if baseline_rubric.profile != profile.name:
            raise ValueError(
                f"Baseline-Run nutzt Profil '{baseline_rubric.profile}', nicht '{profile.name}'"
            )

    # 4. Rubrik (einmal pro Run; Fehler stoppt den Run)
    shared_cost = CostLine()
    if baseline_rubric is not None:
        rubric = baseline_rubric
        tracer.log(
            "build_rubric", output={"reused_from": opts.baseline, "rubric_hash": rubric.rubric_hash}
        )
        progress(f"Rubrik aus Run {opts.baseline} übernommen ({len(rubric.criteria)} Kriterien)")
    else:
        progress("Rubrik wird gebaut ...")
        rubric, shared_cost = build_rubric.run(job_text, profile, llm, tracer)
        progress(f"Rubrik: {len(rubric.criteria)} Kriterien")
    _write(run_dir / "rubric.json", rubric.model_dump_json(indent=2))

    # 1. Einlesen
    docs, failures = ingest.load_dir(opts.cvs)
    results: dict[str, CandidateResult] = {}
    mapping: dict[str, str] = {}
    for f in failures:
        mapping[f.candidate_id] = f.source_name
        results[f.candidate_id] = CandidateResult(
            candidate_id=f.candidate_id,
            source_hash=f.source_hash,
            status=f"failed:{f.reason}",
            error=INGEST_ERRORS.get(f.reason.split(":")[0], f.reason),
        )
        tracer.log(
            "ingest",
            candidate_id=f.candidate_id,
            input_hash=f.source_hash,
            status=f"failed:{f.reason}",
        )
    for d in docs:
        mapping[d.candidate_id] = d.source_name
        results[d.candidate_id] = CandidateResult(
            candidate_id=d.candidate_id, source_hash=d.source_hash
        )
        tracer.log(
            "ingest",
            candidate_id=d.candidate_id,
            input_hash=d.source_hash,
            output={"type": d.source_type, "chars": len(d.text)},
        )
    _write(run_dir / "mapping.json", json.dumps(mapping, indent=2, ensure_ascii=False))
    progress(f"Eingelesen: {len(docs)} PDFs, {len(failures)} nicht verarbeitbar")

    # 2. Anonymisieren
    anon: dict[str, AnonymizedDocument] = {}
    for d in docs:
        a = anonymize.anonymize(d)
        r = results[d.candidate_id]
        r.anonymization = a.report
        if not a.report.leak_check_passed:
            r.status = "failed:anonymization"
            r.error = "Leak-Check fehlgeschlagen: " + ", ".join(a.report.leaked_categories)
            tracer.log(
                "anonymize",
                candidate_id=d.candidate_id,
                input_hash=sha(d.text),
                output=a.report,
                status=r.status,
            )
            continue
        anon[d.candidate_id] = a
        _write(steps_dir / d.candidate_id / "01_anonymized.txt", a.text)
        tracer.log(
            "anonymize", candidate_id=d.candidate_id, input_hash=sha(d.text), output=a.report
        )
    progress(f"Anonymisiert: {len(anon)} von {len(docs)}")

    # 3. Profil extrahieren, 5. Bewerten
    for cid, a in anon.items():
        r = results[cid]
        try:
            ex = extract_profile.run(a, llm, tracer)
            r.profile, r.dropped_profile_items, r.cost = ex.profile, ex.dropped_items, ex.cost
            _write(steps_dir / cid / "02_profile.json", ex.profile.model_dump_json(indent=2))
        except Exception as exc:
            r.status, r.error = "failed:extract", _error(exc)
            tracer.log("extract_profile", candidate_id=cid, status=r.status, error=r.error)
            continue
        try:
            evaluation, cost = evaluate.run(a, r.profile, rubric, llm, tracer)
            r.evaluation, r.cost = evaluation, r.cost.add(cost)
            _write(steps_dir / cid / "03_evaluation.json", evaluation.model_dump_json(indent=2))
        except Exception as exc:
            r.status, r.error = "failed:evaluate", _error(exc)
            tracer.log("evaluate", candidate_id=cid, status=r.status, error=r.error)
            continue
        progress(f"Bewertet: {cid}")

    # 6. Ranking (aktuelle + Baseline-Kandidaten, aktuelle gewinnen bei gleicher ID)
    current_ids = set(results)
    carried = [c for c in baseline_pool if c.candidate_id not in current_ids]
    ranking = rank_step.rank(
        [*results.values(), *carried],
        rubric,
        from_run={c.candidate_id: origin[c.candidate_id] for c in carried},
    )
    tracer.log("rank", output=[r.model_dump(mode="json") for r in ranking])

    # 7. Fragen (nur aktuelle Kandidaten; Baseline-Kandidaten haben ihre schon)
    for ranked in ranking:
        r = results.get(ranked.candidate_id)
        if r is None or not r.ok or r.profile is None or r.evaluation is None:
            continue
        try:
            qs, cost = questions.run(r.candidate_id, r.profile, r.evaluation, rubric, llm, tracer)
            r.questions, r.cost = qs, r.cost.add(cost)
            _write(
                steps_dir / r.candidate_id / "04_questions.json",
                json.dumps([q.model_dump() for q in qs], indent=2, ensure_ascii=False),
            )
        except Exception as exc:
            r.error = "Fragen fehlgeschlagen: " + _error(exc)
            tracer.log("questions", candidate_id=r.candidate_id, status="failed", error=r.error)
    progress("Fragen erzeugt")

    # 8. Report + Persistenz
    candidates = list(results.values())
    run = RunResult(
        run_id=run_id,
        created_at=datetime.now().isoformat(timespec="seconds"),
        profile=profile.name,
        job_hash=sha(job_text),
        config_hash=config_hash(models, profile),
        baseline_run=opts.baseline,
        rubric=rubric,
        candidates=candidates,
        ranking=ranking,
        shared_cost=shared_cost,
        total_cost=total([shared_cost, *(c.cost for c in candidates)]),
        baseline_candidates=carried,
    )
    _write(run_dir / "report.md", report.render_markdown(run))
    _write(run_dir / "report.json", report.render_json(run))
    storage.save_run(run)
    # Gesamtkosten nur als Info, nicht im cost-Feld (sonst doppelt beim Summieren des Traces)
    tracer.log(
        "report",
        output={
            "ranked": len(ranking),
            "files": ["report.md", "report.json"],
            "total_cost_usd": round(run.total_cost.cost_usd, 6),
        },
    )
    return run
