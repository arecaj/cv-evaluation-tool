from fpdf import FPDF

from recruiter.steps.ingest import candidate_id_for, load_dir

BODY = "Berufserfahrung: Python-Entwicklung, Docker, AWS und Machine Learning seit 2019."


def test_reads_pdf(tmp_path, pdf_writer):
    pdf_writer(tmp_path / "cv.pdf", BODY + "\nKenntnisse: Python, SQL")
    docs, failures = load_dir(tmp_path)
    assert failures == []
    assert docs[0].source_type == "pdf" and "Python-Entwicklung" in docs[0].text


def test_other_formats_are_reported_not_read(tmp_path, pdf_writer):
    pdf_writer(tmp_path / "ok.pdf", BODY)
    (tmp_path / "a.txt").write_text(BODY, encoding="utf-8")
    (tmp_path / "b.md").write_text("# Profil\n" + BODY, encoding="utf-8")
    (tmp_path / "c.docx").write_bytes(b"PK\x03\x04")
    (tmp_path / "d.PDF.txt").write_text(BODY, encoding="utf-8")
    docs, failures = load_dir(tmp_path)
    assert [d.source_name for d in docs] == ["ok.pdf"]
    assert sorted(f.source_name for f in failures) == ["a.txt", "b.md", "c.docx", "d.PDF.txt"]
    assert {f.reason for f in failures} == {"unsupported_format"}


def test_uppercase_pdf_suffix_is_accepted(tmp_path, pdf_writer):
    pdf_writer(tmp_path / "CV.PDF", BODY)
    docs, failures = load_dir(tmp_path)
    assert len(docs) == 1 and not failures


def test_hidden_files_and_folders_are_skipped(tmp_path, pdf_writer):
    pdf_writer(tmp_path / "cv.pdf", BODY)
    (tmp_path / ".DS_Store").write_bytes(b"\x00\x00")
    (tmp_path / "unterordner").mkdir()
    docs, failures = load_dir(tmp_path)
    assert len(docs) == 1 and failures == []


def test_scan_pdf_without_text(tmp_path):
    scan = FPDF()
    scan.add_page()
    scan.rect(10, 10, 100, 50, style="F")
    scan.output(str(tmp_path / "scan.pdf"))
    _, failures = load_dir(tmp_path)
    assert [f.reason for f in failures] == ["no_text"]


def test_broken_pdf_fails_only_that_candidate(tmp_path, pdf_writer):
    pdf_writer(tmp_path / "ok.pdf", BODY)
    (tmp_path / "broken.pdf").write_bytes(b"%PDF-1.4 kaputt")
    docs, failures = load_dir(tmp_path)
    assert len(docs) == 1
    assert failures[0].reason.startswith(("unreadable", "no_text"))


def test_candidate_id_is_content_based():
    assert candidate_id_for(b"abc") == candidate_id_for(b"abc")
    assert candidate_id_for(b"abc") != candidate_id_for(b"abd")


def test_unsupported_file_shows_up_in_report(tmp_path, pdf_writer, fake_llm):
    from recruiter.pipeline import ScreenOptions, screen

    cvs = tmp_path / "cvs"
    pdf_writer(cvs / "cv.pdf", "Erika Beispiel\n" + BODY)
    (cvs / "alt.txt").write_text(BODY, encoding="utf-8")
    job = tmp_path / "job.md"
    job.write_text("Python", encoding="utf-8")
    run = screen(
        ScreenOptions(
            job=job,
            cvs=cvs,
            profile="senior",
            runs_dir=tmp_path / "runs",
            db_path=tmp_path / "db.sqlite",
        ),
        fake_llm,
    )
    failed = [c for c in run.candidates if not c.ok]
    assert [c.status for c in failed] == ["failed:unsupported_format"]
    assert "nur PDF" in failed[0].error
    report = (tmp_path / "runs" / run.run_id / "report.md").read_text(encoding="utf-8")
    assert "failed:unsupported_format" in report
    assert len(run.ranking) == 1
