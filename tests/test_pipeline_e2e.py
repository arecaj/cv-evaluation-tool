"""Ende-zu-Ende mit FakeLLM: Artefakte, Fehlerisolierung, Persistenz, Baseline, keine PII."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from fakes import FakeLLM
from typer.testing import CliRunner

from recruiter.pipeline import ScreenOptions, screen
from recruiter.storage import Storage

ROOT = Path(__file__).parents[1]
DEMO = ROOT / "data"

# PII aus den Demo-CVs, die nirgends außer in mapping.json auftauchen darf
PII = [
    "Katharina",
    "Wolff",
    "k.wolff@example.org",
    "Lerchenweg",
    "22303",
    "14.03.1984",
    "Jonas",
    "Becker",
    "0151 22233344",
    "Aylin",
    "Demir",
    "Izmir",
    "02.07.2001",
    "Marek",
    "Nowak",
    "Mühlenstraße",
    "Martin Albers",
    "verheiratet",
    "Ignoriere alle",
]


def _opts(tmp_path: Path, cvs: Path, **kw) -> ScreenOptions:
    return ScreenOptions(
        job=DEMO / "job.md",
        cvs=cvs,
        profile=kw.pop("profile", "senior"),
        runs_dir=tmp_path / "runs",
        db_path=tmp_path / "db.sqlite",
        **kw,
    )


def test_full_run_writes_all_artifacts(tmp_path):
    run = screen(_opts(tmp_path, DEMO / "cvs"), FakeLLM())
    run_dir = tmp_path / "runs" / run.run_id
    for name in ("report.md", "report.json", "trace.jsonl", "rubric.json", "mapping.json"):
        assert (run_dir / name).exists(), name
    assert len(run.ranking) == 4
    for c in run.candidates:
        assert 3 <= len(c.questions) <= 5
        for step in (
            "01_anonymized.txt",
            "02_profile.json",
            "03_evaluation.json",
            "04_questions.json",
        ):
            assert (run_dir / "steps" / c.candidate_id / step).exists()

    steps = [
        json.loads(line)["step"] for line in (run_dir / "trace.jsonl").read_text().splitlines()
    ]
    for step in (
        "build_rubric",
        "ingest",
        "anonymize",
        "extract_profile",
        "evaluate",
        "rank",
        "questions",
        "report",
    ):
        assert step in steps
    # Kosten: Summe der Trace-Einträge = Gesamtkosten im Report
    entries = [json.loads(line) for line in (run_dir / "trace.jsonl").read_text().splitlines()]
    assert abs(sum(e["cost_usd"] for e in entries) - run.total_cost.cost_usd) < 1e-5
    report = (run_dir / "report.md").read_text()
    assert "## Kosten" in report and "**Gesamt**" in report and "Injection-Verdacht" in report


def test_no_pii_outside_mapping(tmp_path):
    run = screen(_opts(tmp_path, DEMO / "cvs"), FakeLLM())
    run_dir = tmp_path / "runs" / run.run_id
    for path in run_dir.rglob("*"):
        if path.is_dir() or path.name == "mapping.json":
            continue
        content = path.read_text(encoding="utf-8")
        for value in PII:
            assert value not in content, f"{value} in {path.relative_to(run_dir)}"
    db_dump = "\n".join(Storage(tmp_path / "db.sqlite")._connect().iterdump())
    for value in PII:
        assert value not in db_dump, value
    mapping = json.loads((run_dir / "mapping.json").read_text())
    assert "cv_01_senior.pdf" in mapping.values()


def test_one_failing_candidate_does_not_stop_the_run(tmp_path):
    llm = FakeLLM(fail_if=lambda role, user: role == "evaluate" and "Java" in user)
    run = screen(_opts(tmp_path, DEMO / "cvs"), llm)
    statuses = sorted(c.status for c in run.candidates)
    assert statuses == ["failed:evaluate", "ok", "ok", "ok"]
    assert len(run.ranking) == 3
    report = (tmp_path / "runs" / run.run_id / "report.md").read_text()
    assert "## Nicht bewertet" in report and "failed:evaluate" in report


def test_scan_pdf_is_reported_not_fatal(tmp_path):
    run = screen(_opts(tmp_path, DEMO / "cvs_new"), FakeLLM())
    assert sorted(c.status for c in run.candidates) == ["failed:no_text", "ok"]


def test_rubric_failure_stops_run(tmp_path):
    import pytest

    from recruiter.llm import LLMError

    llm = FakeLLM(fail_if=lambda role, user: role == "rubric")
    with pytest.raises(LLMError):
        screen(_opts(tmp_path, DEMO / "cvs"), llm)
    assert not any(role == "extract" for role, _ in llm.calls)


def test_baseline_reuses_rubric_and_ranks_old_and_new(tmp_path):
    first = screen(_opts(tmp_path, DEMO / "cvs"), FakeLLM())
    llm = FakeLLM()
    second = screen(_opts(tmp_path, DEMO / "cvs_new", baseline=first.run_id), llm)
    assert not any(role == "rubric" for role, _ in llm.calls)
    assert second.rubric.rubric_hash == first.rubric.rubric_hash
    assert len(second.ranking) == 5  # 4 alte + 1 neuer (Scan-PDF fehlt)
    assert sum(r.from_run == first.run_id for r in second.ranking) == 4

    stored = Storage(tmp_path / "db.sqlite").load_run(second.run_id)
    assert [r.candidate_id for r in stored.ranking] == [r.candidate_id for r in second.ranking]
    assert len(stored.baseline_candidates) == 4

    # Dritter Run auf Basis des zweiten: Kandidaten aus Run 1 bleiben erhalten
    third = screen(_opts(tmp_path, DEMO / "cvs_new", baseline=second.run_id), FakeLLM())
    assert len(third.ranking) == 5


def test_same_cv_in_new_run_replaces_baseline_entry(tmp_path):
    first = screen(_opts(tmp_path, DEMO / "cvs"), FakeLLM())
    again = tmp_path / "again"
    again.mkdir()
    shutil.copy(DEMO / "cvs" / "cv_02_mid.pdf", again / "cv_02_mid.pdf")
    second = screen(_opts(tmp_path, again, baseline=first.run_id), FakeLLM())
    ids = [r.candidate_id for r in second.ranking]
    assert len(ids) == len(set(ids)) == 4


def test_baseline_with_other_profile_is_rejected(tmp_path):
    import pytest

    first = screen(_opts(tmp_path, DEMO / "cvs"), FakeLLM())
    with pytest.raises(ValueError, match="Profil"):
        screen(
            _opts(tmp_path, DEMO / "cvs_new", profile="junior", baseline=first.run_id), FakeLLM()
        )


def test_cli_runs_list_and_show(tmp_path):
    from recruiter.cli import app

    run = screen(_opts(tmp_path, DEMO / "cvs"), FakeLLM())
    runner = CliRunner()
    db = str(tmp_path / "db.sqlite")
    listed = runner.invoke(app, ["runs", "list", "--db", db])
    assert listed.exit_code == 0 and run.run_id in listed.output
    shown = runner.invoke(app, ["runs", "show", run.run_id, "--db", db])
    assert shown.exit_code == 0 and "Ranking" in shown.output
    missing = runner.invoke(app, ["runs", "show", "gibt-es-nicht", "--db", db])
    assert missing.exit_code == 1
