"""SQLite-Persistenz: Runs (mit Rubrik-Snapshot und Config-Hash) und Kandidatenergebnisse."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from recruiter.models import CandidateResult, CostLine, RankedCandidate, Rubric, RunResult

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id           TEXT PRIMARY KEY,
    created_at   TEXT NOT NULL,
    profile      TEXT NOT NULL,
    job_hash     TEXT NOT NULL,
    config_hash  TEXT NOT NULL,
    rubric_json  TEXT NOT NULL,
    rubric_hash  TEXT NOT NULL,
    totals_json  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS candidate_results (
    run_id       TEXT NOT NULL REFERENCES runs(id),
    candidate_id TEXT NOT NULL,
    source_hash  TEXT NOT NULL,
    status       TEXT NOT NULL,
    result_json  TEXT NOT NULL,
    PRIMARY KEY (run_id, candidate_id)
);
"""


class RunNotFound(KeyError):
    pass


class Storage:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with self._connect() as con:
            con.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.path)
        con.row_factory = sqlite3.Row
        return con

    def save_run(self, run: RunResult) -> None:
        totals = {
            "ranking": [r.model_dump(mode="json") for r in run.ranking],
            "shared_cost": run.shared_cost.model_dump(),
            "total_cost": run.total_cost.model_dump(),
            "baseline_run": run.baseline_run,
        }
        with self._connect() as con:
            con.execute(
                "INSERT OR REPLACE INTO runs VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    run.run_id,
                    run.created_at,
                    run.profile,
                    run.job_hash,
                    run.config_hash,
                    run.rubric.model_dump_json(),
                    run.rubric.rubric_hash,
                    json.dumps(totals),
                ),
            )
            con.executemany(
                "INSERT OR REPLACE INTO candidate_results VALUES (?, ?, ?, ?, ?)",
                [
                    (run.run_id, c.candidate_id, c.source_hash, c.status, c.model_dump_json())
                    for c in run.candidates
                ],
            )

    def list_runs(self) -> list[dict]:
        with self._connect() as con:
            rows = con.execute(
                "SELECT r.id, r.created_at, r.profile, r.rubric_hash, r.config_hash, r.totals_json,"
                " (SELECT COUNT(*) FROM candidate_results c WHERE c.run_id = r.id) AS n"
                " FROM runs r ORDER BY r.created_at DESC"
            ).fetchall()
        out = []
        for row in rows:
            totals = json.loads(row["totals_json"])
            out.append(
                {
                    "id": row["id"],
                    "created_at": row["created_at"],
                    "profile": row["profile"],
                    "rubric_hash": row["rubric_hash"],
                    "candidates": row["n"],
                    "baseline_run": totals.get("baseline_run"),
                    "cost_usd": totals["total_cost"]["cost_usd"],
                }
            )
        return out

    def load_run(self, run_id: str) -> RunResult:
        with self._connect() as con:
            row = con.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
            if row is None:
                raise RunNotFound(run_id)
            cand_rows = con.execute(
                "SELECT result_json FROM candidate_results WHERE run_id = ? ORDER BY candidate_id",
                (run_id,),
            ).fetchall()
        totals = json.loads(row["totals_json"])
        candidates = [CandidateResult.model_validate_json(r["result_json"]) for r in cand_rows]
        ranking = [RankedCandidate.model_validate(r) for r in totals["ranking"]]
        baseline_run = totals.get("baseline_run")
        baseline_candidates: list[CandidateResult] = []
        if baseline_run:
            needed = {r.candidate_id for r in ranking if r.from_run}
            base = self.load_run(baseline_run)
            pool = {c.candidate_id: c for c in [*base.baseline_candidates, *base.candidates]}
            baseline_candidates = [pool[cid] for cid in sorted(needed) if cid in pool]
        return RunResult(
            run_id=row["id"],
            created_at=row["created_at"],
            profile=row["profile"],
            job_hash=row["job_hash"],
            config_hash=row["config_hash"],
            baseline_run=baseline_run,
            rubric=Rubric.model_validate_json(row["rubric_json"]),
            candidates=candidates,
            ranking=ranking,
            shared_cost=CostLine.model_validate(totals["shared_cost"]),
            total_cost=CostLine.model_validate(totals["total_cost"]),
            baseline_candidates=baseline_candidates,
        )

    def comparable_results(
        self, run_id: str
    ) -> tuple[Rubric, list[CandidateResult], dict[str, str]]:
        """Rubrik und alle bewerteten Kandidaten eines Runs (inkl. dessen Baseline)."""
        run = self.load_run(run_id)
        origin: dict[str, str] = {}
        pool: dict[str, CandidateResult] = {}
        for c in run.baseline_candidates:
            prev = next((r.from_run for r in run.ranking if r.candidate_id == c.candidate_id), None)
            origin[c.candidate_id] = prev or run.baseline_run or run_id
            pool[c.candidate_id] = c
        for c in run.candidates:
            if c.ok:
                origin[c.candidate_id] = run_id
                pool[c.candidate_id] = c
        return run.rubric, list(pool.values()), origin
