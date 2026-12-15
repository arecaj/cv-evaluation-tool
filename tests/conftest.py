from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))

from fakes import FakeLLM  # noqa: E402
from make_demo_pdf import render_pdf  # noqa: E402

from recruiter.models import RawDocument  # noqa: E402
from recruiter.textnorm import normalize  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def fake_llm() -> FakeLLM:
    return FakeLLM()


def make_doc(text: str, cid: str = "K-test01") -> RawDocument:
    return RawDocument(
        candidate_id=cid,
        source_hash="0" * 16,
        source_name="cv.pdf",
        source_type="pdf",
        text=normalize(text),
    )


@pytest.fixture
def doc_factory():
    return make_doc


def write_pdf(path: Path, text: str) -> Path:
    """CVs gibt es nur als PDF: Tests erzeugen sie mit demselben Generator wie die Demo-Daten."""
    return render_pdf(text, path)


@pytest.fixture
def pdf_writer():
    return write_pdf
