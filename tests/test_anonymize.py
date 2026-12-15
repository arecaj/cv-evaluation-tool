from __future__ import annotations

from recruiter.pipeline import ScreenOptions, screen
from recruiter.steps import anonymize as anon_mod
from recruiter.steps.anonymize import anonymize

BODY = """
Berufserfahrung
2020 - heute: Software Engineer, Beispiel GmbH (fiktiv)
- Entwicklung von Python-Services mit Docker
"""


def run(text: str, doc_factory):
    result = anonymize(doc_factory(text))
    return result.text, result.report


# --------------------------------------------------------------- Kategorien


def test_removes_each_protected_category(doc_factory):
    text, report = run(
        "Max Mustermann\n"
        "Musterstraße 12, 12345 Musterstadt\n"
        "Telefon: +49 171 1234567\n"
        "E-Mail: max.mustermann@example.org\n"
        "Geburtsdatum: 01.01.1990\n"
        "Alter: 34\n"
        "Geschlecht: männlich\n"
        "Staatsangehörigkeit: österreichisch\n"
        "Familienstand: ledig\n"
        "Foto: siehe Anhang\n" + BODY,
        doc_factory,
    )
    for value in (
        "Max",
        "Mustermann",
        "Musterstraße",
        "12345",
        "171",
        "example.org",
        "1990",
        "34",
        "männlich",
        "österreichisch",
        "ledig",
        "Anhang",
    ):
        assert value not in text, value
    assert report.leak_check_passed
    assert "Python-Services" in text  # fachlicher Inhalt bleibt
    for category in (
        "name",
        "adresse",
        "kontakt",
        "geburtsdatum",
        "alter",
        "geschlecht",
        "nationalitaet",
        "familienstand",
        "foto",
    ):
        assert report.counts.get(category, 0) >= 1, category


def test_inline_markers(doc_factory):
    text, _ = run(
        "Frau Erika Beispiel, geboren am 3. Mai 1988 in Graz, 36 Jahre alt, verheiratet, "
        "zwei Kinder, deutsche Staatsangehörigkeit\n" + BODY,
        doc_factory,
    )
    for value in (
        "Frau",
        "Erika",
        "1988",
        "Graz",
        "36 Jahre alt",
        "verheiratet",
        "Kinder",
        "Staatsangehörigkeit",
    ):
        assert value not in text, value


def test_report_contains_no_values(doc_factory):
    _, report = run("Max Mustermann\nE-Mail: max@example.org\n" + BODY, doc_factory)
    dumped = report.model_dump_json()
    assert "Mustermann" not in dumped and "example.org" not in dumped


# --------------------------------------------------------------- Randfälle


def test_already_anonymized_header_no_crash(doc_factory):
    text, report = run("[NAME]\n[ADRESSE]\nKandidat 4711\n" + BODY, doc_factory)
    assert text.startswith("[NAME]")
    assert report.leak_check_passed
    assert "Python-Services" in text


def test_single_name(doc_factory):
    text, report = run(
        "Madonna\nE-Mail: kontakt@example.org\n"
        + BODY
        + "\nProjekt: Madonna hat das Team geleitet.",
        doc_factory,
    )
    assert "Madonna" not in text
    assert report.leak_check_passed


def test_very_long_multipart_name(doc_factory):
    name = "Maria del Carmen Esperanza García-Fernández de la Vega y Montoya"
    text, report = run(
        f"{name}\n" + BODY + "\nAuszeichnung: García-Fernández erhielt den Teampreis. "
        "Montoya-Projekt geleitet.",
        doc_factory,
    )
    for part in ("Maria", "Carmen", "Esperanza", "García", "Fernández", "Vega", "Montoya"):
        assert part not in text, part
    assert report.leak_check_passed


def test_names_in_running_text_references_and_email(doc_factory):
    text, report = run(
        "Lebenslauf\nJohanna Lindqvist\n"
        + BODY
        + "\nIm Projekt wurde Lindqvist als Ansprechpartnerin genannt.\n"
        "Kontakt für Rückfragen: johanna.lindqvist@example.se\n"
        "\nReferenzen\nDr. Peter Brandt, Beispiel GmbH, peter.brandt@example.org\n"
        "Sabine Kühne, Muster AG\n"
        "\nKenntnisse\nPython, Docker\n",
        doc_factory,
    )
    for value in ("Johanna", "Lindqvist", "lindqvist@", "Peter", "Brandt", "Sabine", "Kühne"):
        assert value not in text, value
    assert "Kenntnisse" in text and "Python, Docker" in text  # Abschnitt nach Referenzen bleibt
    assert report.counts.get("referenzen") == 1
    assert report.leak_check_passed


def test_name_only_in_email(doc_factory):
    """Kopf ohne erkennbaren Namen: Namensteile kommen aus der E-Mail-Adresse."""
    text, report = run(
        "Bewerbung als Data Engineer\nkontakt: ole.svensson@example.org\n"
        + BODY
        + "\nSvensson hat die Migration geleitet.",
        doc_factory,
    )
    assert "Svensson" not in text
    assert report.leak_check_passed


def test_lowercase_name_is_replaced(doc_factory):
    text, report = run("Katharina Wolff\n" + BODY + "\nAlias im Code-Review: wolff", doc_factory)
    assert "wolff" not in text.lower()
    assert report.leak_check_passed


def test_tech_heading_is_not_a_name(doc_factory):
    text, _ = run("Senior Data Engineer\n" + BODY + "\nData Pipelines in Python.", doc_factory)
    assert "Data Pipelines in Python" in text


def test_large_numbers_are_not_addresses(doc_factory):
    text, _ = run(
        "Erika Beispiel\n" + BODY + "\n- Plattform für 50000 Nutzer skaliert", doc_factory
    )
    assert "50000 Nutzer" in text


def test_language_matching_nationality_does_not_fail_closed(doc_factory):
    _, report = run(
        "Erika Beispiel\nStaatsangehörigkeit: deutsch\n" + BODY + "\nSprachen\nDeutsch (C2)",
        doc_factory,
    )
    assert report.leak_check_passed


def test_gendered_titles_are_neutralized(doc_factory):
    fem, _ = run(
        "Erika Beispiel\nInformatikerin, Teamleiterin, Werkstudentin, Psychologin,"
        " Kauffrau, Entwickler:innen\n" + BODY,
        doc_factory,
    )
    masc, _ = run(
        "Erika Beispiel\nInformatiker, Teamleiter, Werkstudent, Psychologe,"
        " Kaufmann, Entwickler\n" + BODY,
        doc_factory,
    )
    assert fem == masc


def test_common_words_ending_in_in_are_kept(doc_factory):
    text, _ = run(
        "Erika Beispiel\n" + BODY + "\nTermin in Berlin, Medizin-Software, Protein", doc_factory
    )
    assert "Termin in Berlin, Medizin-Software, Protein" in text


# ------------------------------------------------------------ fail-closed


def test_leak_check_detects_remaining_name():
    found = anon_mod._Found()
    anon_mod._register_name(found, "Erika Beispiel")
    assert anon_mod._leak_check("Projekt von Erika", found) == ["name"]
    assert anon_mod._leak_check("Projekt von [NAME]", found) == []


def test_failed_leak_check_never_reaches_llm(tmp_path, fake_llm, monkeypatch, pdf_writer):
    cvs = tmp_path / "cvs"
    cvs.mkdir()
    pdf_writer(cvs / "a.pdf", "Erika Beispiel\n" + BODY)
    pdf_writer(cvs / "b.pdf", "Max Muster\n" + BODY + "\n- Zweiter Kandidat")
    job = tmp_path / "job.md"
    job.write_text("Python", encoding="utf-8")

    real = anon_mod._leak_check

    def leaky(text, found):
        return (
            ["name"]
            if "Erika" in found.names or "Erika Beispiel" in found.names
            else real(text, found)
        )

    monkeypatch.setattr(anon_mod, "_leak_check", leaky)
    run_result = screen(
        ScreenOptions(
            job=job,
            cvs=cvs,
            profile="senior",
            runs_dir=tmp_path / "runs",
            db_path=tmp_path / "db.sqlite",
        ),
        fake_llm,
    )
    statuses = {c.status for c in run_result.candidates}
    assert statuses == {"ok", "failed:anonymization"}
    # Nur Kandidat b wurde ans Modell geschickt
    extract_inputs = [user for role, user in fake_llm.calls if role == "extract"]
    assert len(extract_inputs) == 1 and "Zweiter Kandidat" in extract_inputs[0]
    assert len(run_result.ranking) == 1
