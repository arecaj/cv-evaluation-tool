from recruiter.textnorm import canonical, normalize, quote_in_text

PDF_TEXT = (
    "Aufbau einer Evaluations-\npipeline für LLM-Anwen-\ndungen mit ﬁnalen Qualitäts-\n"
    "Metriken. Rolle: „Lead Engineer“ – verantwortlich für ‚Monitoring‘ und Betrieb."
)


def test_dehyphenation_ligatures_quotes():
    text = normalize(PDF_TEXT)
    assert "Evaluationspipeline" in text
    assert "LLM-Anwendungen" in text
    assert "finalen" in text  # Ligatur fi
    assert "Qualitäts-Metriken" in text  # echter Bindestrich vor Großbuchstabe bleibt
    assert '"Lead Engineer" - verantwortlich' in text
    assert "'Monitoring'" in text


def test_quote_matching_survives_pdf_artifacts():
    quotes = [
        "Aufbau einer Evaluationspipeline für LLM-Anwendungen",
        "mit finalen Qualitäts-Metriken",
        'Rolle: "Lead Engineer" - verantwortlich',
        "Rolle: „Lead Engineer“ – verantwortlich",
        "ROLLE: „LEAD ENGINEER“",
    ]
    for q in quotes:
        assert quote_in_text(q, PDF_TEXT), q


def test_quote_matching_rejects_paraphrase_and_ellipsis():
    assert not quote_in_text("Aufbau einer Pipeline für Evaluationen", PDF_TEXT)
    assert not quote_in_text("Aufbau einer ... Evaluationspipeline", PDF_TEXT)
    assert not quote_in_text("", PDF_TEXT)


def test_soft_hyphen_and_whitespace():
    assert canonical("Daten­bank   mit\n\nTabellen") == "datenbank mit tabellen"
