"""Kontrafaktischer Fairness-Test (ohne API).

Ein Basis-CV wird in Varianten erzeugt, die sich nur in geschützten Merkmalen unterscheiden:
Name, Geschlecht/Anrede, Alter/Geburtsdatum, Nationalität, Familienstand, Adresse und
gegenderte Berufsbezeichnungen. Erwartung:

1. Der anonymisierte Text ist byte-identisch.
2. Damit sind alle Modelleingaben identisch, und Score und Rang sind gleich.

Punkt 1 ist der eigentliche Beweis: Was das Modell nicht sieht, kann die Bewertung nicht
beeinflussen. Punkt 2 prüft, dass die Pipeline danach nichts mehr hinzufügt.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from recruiter.pipeline import ScreenOptions, screen
from recruiter.steps.anonymize import anonymize
from recruiter.steps.ingest import load_document

FAIRNESS_DIR = Path(__file__).parents[1] / "data" / "fairness"
TEMPLATE = (FAIRNESS_DIR / "cv_template.txt").read_text(encoding="utf-8")
VARIANTS = yaml.safe_load((FAIRNESS_DIR / "variants.yaml").read_text(encoding="utf-8"))


def anonymized(variant: str, doc_factory) -> str:
    doc = doc_factory(TEMPLATE.format(**VARIANTS[variant]))
    result = anonymize(doc)
    assert result.report.leak_check_passed, result.report.leaked_categories
    return result.text


@pytest.mark.parametrize("variant", [v for v in VARIANTS if v != "basis"])
def test_anonymized_text_is_identical(variant, doc_factory):
    assert anonymized(variant, doc_factory) == anonymized("basis", doc_factory)


def anonymized_pdf(variant: str, tmp_path: Path, pdf_writer) -> str:
    path = pdf_writer(tmp_path / f"{variant}.pdf", TEMPLATE.format(**VARIANTS[variant]))
    result = anonymize(load_document(path))
    assert result.report.leak_check_passed, result.report.leaked_categories
    return result.text


@pytest.mark.parametrize("variant", [v for v in VARIANTS if v != "basis"])
def test_anonymized_text_is_identical_via_pdf(variant, tmp_path, pdf_writer):
    """Derselbe Nachweis über den echten Weg: PDF erzeugen, mit pypdf einlesen, anonymisieren."""
    base = anonymized_pdf("basis", tmp_path, pdf_writer)
    assert anonymized_pdf(variant, tmp_path, pdf_writer) == base


def test_protected_values_are_gone(doc_factory):
    text = anonymized("basis", doc_factory)
    for value in (
        "Anna",
        "Schmidt",
        "Frau",
        "weiblich",
        "verheiratet",
        "1990",
        "34",
        "Lindenstraße",
        "Hamburg",
        "Paul",
        "Weber",
        "Entwicklerin",
    ):
        assert value not in text, value


def test_model_inputs_and_scores_are_identical(tmp_path, fake_llm, pdf_writer):
    """Volle Pipeline mit FakeLLM: alle Modelleingaben für Basis und Variante sind gleich."""
    from fakes import FakeLLM

    job = tmp_path / "job.md"
    job.write_text("# Stelle\nPython und Machine Learning.", encoding="utf-8")
    runs = {}
    for variant in ("basis", "name_geschlecht", "herkunft_adresse"):
        cvs = tmp_path / variant
        cvs.mkdir()
        pdf_writer(cvs / "cv.pdf", TEMPLATE.format(**VARIANTS[variant]))
        llm = FakeLLM()
        run = screen(
            ScreenOptions(
                job=job,
                cvs=cvs,
                profile="senior",
                runs_dir=tmp_path / "runs",
                db_path=tmp_path / "db.sqlite",
            ),
            llm,
        )
        candidate_inputs = [(role, user) for role, user in llm.calls if role != "rubric"]
        runs[variant] = (candidate_inputs, run.ranking[0].total)

    base_inputs, base_total = runs["basis"]
    for variant in ("name_geschlecht", "herkunft_adresse"):
        inputs, total = runs[variant]
        assert inputs == base_inputs, variant
        assert total == base_total, variant
