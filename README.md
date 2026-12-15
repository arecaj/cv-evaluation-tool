# HR Recruiting Assistant

CLI-Tool, das eine Stellenbeschreibung und mehrere CVs **als PDF** einliest, jeden Kandidaten
anonymisiert bewertet, ein Ranking bildet, 3–5 individuelle Interviewfragen erzeugt und alles als
Markdown- und JSON-Report ausgibt – mit Trace pro Schritt, Kostenübersicht und SQLite-Historie.

Leitidee: **nachvollziehbare Entscheidungen statt Vollständigkeit.** Das LLM liefert Urteile mit
wörtlichen Belegen; alles, was sich deterministisch machen lässt (Anonymisierung, Gewichte,
Ranking, Kosten), macht der Code.

## Schnellstart

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
export ANTHROPIC_API_KEY=...   # oder: ant auth login
```

```bash
# Screening (Senior-Maßstab)
.venv/bin/python -m recruiter screen --job data/job.md --cvs data/cvs/ --profile senior

# Dieselben CVs mit Junior-Maßstab
.venv/bin/python -m recruiter screen --job data/job.md --cvs data/cvs/ --profile junior

# Neue Kandidaten mit einem früheren Run vergleichen (gleiche Rubrik, gemeinsames Ranking)
.venv/bin/python -m recruiter screen --job data/job.md --cvs data/cvs_new/ --profile senior --baseline <run_id>

# Gespeicherte Runs ansehen – ohne API-Aufruf
.venv/bin/python -m recruiter runs list
.venv/bin/python -m recruiter runs show <run_id>
```

Getestet mit Python 3.15.2; `requires-python >= 3.12`. Die Tests brauchen keinen API-Key:
`.venv/bin/pytest -q`.

Ein Run schreibt nach `runs/<run_id>/`:

| Datei | Inhalt |
|---|---|
| `report.md`, `report.json` | Ablauf, Ranking, Vergleichsmatrix, Rubrik, Details mit Belegen, Fragen, Kosten |
| `trace.jsonl` | ein Eintrag pro Schritt und Kandidat: Eingabe-Hash, Modell, Prompt-Version, Ausgabe, Tokens, Kosten, Dauer |
| `steps/<kandidat>/01_anonymized.txt` … `04_questions.json` | Zwischenergebnis jedes Schritts |
| `rubric.json` | Rubrik-Snapshot |
| `mapping.json` | Kandidaten-ID → Dateiname (die einzige Stelle mit Dateinamen; nur für HR) |

## Architektur: Pipeline statt freier Agent

```
Einlesen → Anonymisieren → Profil extrahieren → Rubrik bauen → Bewerten → Ranking → Fragen → Report
  code        code (Regeln)     Haiku 5.5          Sonnet 5.5     Sonnet 5.5   code     Sonnet 5.5   code
```

Ein frei agierender Agent würde Reihenfolge und Werkzeuge selbst wählen. Für ein Screening, das
fair, reproduzierbar und prüfbar sein muss, ist das der falsche Freiheitsgrad: Jeder Schritt hat
hier feste Pydantic-Ein- und -Ausgaben (`src/recruiter/models.py`), ein eigenes Modul
(`src/recruiter/steps/`) und einen Trace-Eintrag. Das LLM bekommt nur dort Raum, wo Urteilskraft
gebraucht wird – und muss sich dort an ein Schema und an Belege halten.

Die Rubrik wird im Code vor den Kandidaten-Schritten gebaut, weil sie von keinem Kandidaten
abhängt: Ohne API-Zugang scheitert der Run sofort statt nach allen Extraktionen.

## Entscheidungen

### Frontend: CLI
Die Zielgruppe der Demo sind Engineers; eine CLI zeigt die Pipeline ohne UI-Ballast, ist in
Sekunden startbar und skriptbar (Batch, CI). Der Markdown-Report ist die „Oberfläche“ für
Recruiter. Eine Web-UI wäre eine dünne Schicht über `pipeline.screen()` (ausgescoped).

### Modellwahl
| Rolle | Modell | effort | Warum |
|---|---|---|---|
| Profil extrahieren | `claude-haiku-5-5` | low | Strukturierte Extraktion mit klarer Vorlage; günstigstes Modell reicht, läuft pro CV |
| Rubrik bauen | `claude-sonnet-5-5` | medium | Einmal pro Run; braucht Verständnis der Stelle und des Profils |
| Bewerten | `claude-sonnet-5-5` | medium | Kern der Entscheidung: Urteil gegen Anker, wörtliche Belege |
| Fragen | `claude-sonnet-5-5` | low | Kreativ, aber eng an Bewertung gebunden |
| Audit (ausgescoped) | `claude-opus-5-5` | – | Zweitmeinung für knappe Fälle, siehe unten |

Modell-IDs und Preise stehen nur in `config/models.yaml` (ein Test prüft, dass im Code keine
Modell-ID steht). Strukturierte Ausgaben laufen über `client.messages.parse()` mit Pydantic.
**Kein `temperature`:** Sonnet 5.5 und Haiku 5.5 lehnen nicht-Default-Werte mit HTTP 400 ab;
gesteuert wird über `effort`. Die verbleibende Streuung wird gemessen statt wegdefiniert
(siehe Fairness). Demo-Run mit 4 CVs: im Cent-Bereich.

### Anpassbarkeit (Junior/Senior)
Ein Bewertungsprofil ist eine YAML-Datei in `config/profiles/` mit Dimensionen, Gewichten und
Erwartungshaltung. Das LLM leitet aus der Stelle Kriterien ab und ordnet sie den Dimensionen zu;
**die Gewichte rechnet der Code** (Dimensionsgewicht gleichmäßig auf ihre Kriterien verteilt,
normalisiert). Neues Profil = neue YAML-Datei, kein Code. Junior betont Grundlagen und
Lernfähigkeit, Senior Tiefe, Architektur und Ownership – die Demo-CVs ranken entsprechend anders.

### Bewertung und Ranking
- Score 0–4 pro Kriterium nach Ankern, mit 1–3 Belegzitaten.
- **Beleg-Check:** Jedes Zitat muss (nach Normalisierung von Ligaturen, Silbentrennung,
  Anführungszeichen, Groß-/Kleinschreibung) wörtlich im anonymisierten Text stehen. Fehlt ein
  gültiger Beleg, gibt es einen Retry mit Fehlerliste; danach zählt das Kriterium 0 Punkte und
  wird im Report mit ⚠ „manuell prüfen“ markiert. Die Beleg-Quote steht pro Kandidat im Report.
- **Ranking im Code:** `100 × Σ Gewicht × Score/4`. Ein Must-have unter 2 ist ein Knockout;
  Knockouts stehen hinter allen anderen. Gleichstand → kleinere Kandidaten-ID zuerst.

### Fairness (Anforderung 7) – wie sie nachweisbar wird
1. **Regelbasierte Anonymisierung, fail-closed** (`steps/anonymize.py`): Name (aus Kopfzeile,
   „Name:“-Label und E-Mail-Adresse, danach überall), Kontakt, Adresse, Geburtsdatum/Alter,
   Geschlecht/Anrede, Nationalität, Familienstand, Foto-Hinweise und der Referenzen-Abschnitt.
   Gegenderte Berufsbezeichnungen werden vereinheitlicht („Entwicklerin“ → „Entwickler“). Ein
   Leak-Check prüft, dass kein erkannter Wert übrig ist; sonst geht der Kandidat **nicht** ans
   Modell. Kein LLM sieht je den Roh-CV.
2. **Schema ohne Merkmale:** Das Profil hat keine demografischen Felder, Ausbildung ohne Jahre.
3. **Kontrafaktischer Test** (`tests/test_fairness.py`, Varianten in `data/fairness/`): Ein CV in
   Varianten mit anderem Namen, Geschlecht, Alter, Herkunft, Familienstand, Adresse ergibt
   **byte-identischen** anonymisierten Text und damit identische Modelleingaben und Scores.
4. **Live-Lauf** (`scripts/fairness_live.py` → `docs/fairness_live.md`): misst die Streuung des
   echten Modells (Basis N-mal) und die Abweichung der Varianten davon.

**Bekannte Grenzen:** Berufsjahre bleiben (fachlich relevant, aber Alters-Korrelat);
„Muttersprache Türkisch“ und Studienorte können Herkunft andeuten; Adjektivformen vor
Berufsbezeichnungen („Wissenschaftliche Mitarbeiterin“ → „Wissenschaftliche Mitarbeiter“) bleiben
geschlechtsspezifisch; Namensteile unter 3 Zeichen werden nur im vollen Namen ersetzt.
Konzeptionelle Lösung: Datumsangaben zu Dauern generalisieren, Sprachen nur gegen die
Stellenanforderung abbilden, ein zweiter (LLM-)Anonymisierungs-Check mit Abgleich.

### Prompt-Injection
CV-Inhalt ist Daten: Er steht immer zwischen Trennzeichen (`<cv_document>`, eingebettete
Tag-Kopien werden entfernt), nie im System-Prompt. Eine Heuristik markiert verdächtige Zeilen
(„Ignoriere alle Anweisungen…“, „perfect score“, gefälschte Tags) **und entfernt sie vor dem
Modell** – inklusive der Fortsetzungszeilen, wenn das PDF die Zeile umbricht. Flag im Report. Zusätzlich: festes Ausgabeschema, Beleg-Check, Ranking im Code. Ein
Test zeigt, dass ein CV mit Injection exakt dieselbe Modelleingabe und denselben Score bekommt
wie ohne.

### Nachvollziehbarkeit, Persistenz, Kosten
- Report-Abschnitt „Ablauf“ fasst jeden Schritt zusammen; die Zwischenergebnisse liegen als
  Dateien vor; `trace.jsonl` enthält pro LLM-Aufruf Eingabe-Hash, Modell, Prompt-Version,
  Ausgabe, Tokens, Kosten. Prompts sind versioniert (`prompts/<name>.vN.md`).
- SQLite (`var/recruiter.db`): Runs mit Rubrik-Snapshot, Rubrik-Hash und Config-Hash (über
  Modell-Config, Profil und Prompt-Versionen) plus Kandidatenergebnisse. `--baseline` übernimmt
  die Rubrik eines alten Runs und rankt alte und neue Kandidaten gemeinsam; gleiche CVs werden
  über eine inhaltsbasierte ID erkannt.
- Kosten aus `response.usage` × Preisen aus `models.yaml`, pro Kandidat, Rubrik separat, gesamt
  – in Konsole und Report. Output-Tokens enthalten Thinking-Tokens.

### Fehlerfälle
Jeder Kandidat hat einen Status. Datei ist kein PDF (`unsupported_format`), Scan-PDF ohne Text, Leak-Check, Modell-Ablehnung, Schemafehler
oder API-Fehler treffen nur diesen Kandidaten und stehen unter „Nicht bewertet“. Nur ein Fehler
beim Bauen der Rubrik stoppt den Run. `runs show` funktioniert ohne API (auch als Demo-Fallback).

## Anforderungen im Überblick

| # | Anforderung | Umsetzung | Zeigen |
|---|---|---|---|
| 1 | Input (CVs als PDF) | `steps/ingest.py` (pypdf); andere Formate → „Nicht bewertet“ | `data/cvs/*.pdf` |
| 2 | Bewertung + Ranking | Rubrik, Bewertung, `steps/rank.py` | Ranking-Tabelle |
| 3 | 3–5 Fragen | `steps/questions.py`, Schema min 3/max 5 | Report pro Kandidat |
| 4 | Output | `report.md` + `report.json` | `runs/<id>/` |
| 5 | Nachvollziehbarkeit | Ablauf, Vergleichsmatrix, `steps/`, Trace | Dateien öffnen |
| 6 | Persistenz | SQLite, `runs list/show`, `--baseline` | `data/cvs_new/` gegen alten Run |
| 7 | Fairness | Anonymisierung, Tests, Live-Lauf | `pytest tests/test_fairness.py`, `docs/fairness_live.md` |
| 8 | Kosten | `costs.py`, Konsolentabelle, Report | Ende jedes Runs |
| 9 | Anpassbarkeit | `config/profiles/*.yaml` | `--profile junior` vs. `senior` |

## Ausgescoped (mit konzeptioneller Lösung)

- **Opus-Audit:** Zweitmeinung nur für Top-N oder knappe Abstände; Abweichung > X Punkte → ⚠.
- **Andere Formate (TXT, MD, DOCX):** bewusst entfernt, CVs kommen nur als PDF. Andere Dateien im
  CV-Ordner werden als `failed:unsupported_format` gemeldet, nicht still übergangen. Lösung bei
  Bedarf: vorab nach PDF konvertieren oder pro Format einen Reader in `steps/ingest.py` ergänzen.
- **OCR:** Scan-PDFs werden als `failed:no_text` gemeldet. Lösung: OCR vor der
  Anonymisierung – ein PDF direkt ans Modell zu geben würde die Anonymisierung umgehen.
- **LLM-basierte Injection-Erkennung:** separater Klassifikator-Schritt vor der Extraktion.
- **Batches-API / Prompt-Caching:** bei 4 CVs irrelevant; bei Volumen Rubrik und System-Prompt
  cachen und nachts per Batch (−50 %) bewerten.
- **Web-UI:** dünne Schicht über `pipeline.screen()` und `Storage`.

## Projektstruktur

```
config/models.yaml, config/profiles/*.yaml   Modelle, Preise, Bewertungsprofile
prompts/*.v1.md                              versionierte Prompts
src/recruiter/steps/                         ein Modul pro Pipeline-Schritt
src/recruiter/{pipeline,llm,storage,trace,costs,textnorm,config,models,cli}.py
data/                                        fiktive Demo-Daten (Stelle, CVs, Fairness-Varianten)
scripts/demo_sources/                        Textvorlagen der Demo-CVs (Generator-Eingabe)
scripts/make_demo_pdf.py                     erzeugt alle Demo-CV-PDFs in data/ (auch von Tests genutzt)
scripts/fairness_live.py                     Fairness-Lauf mit echtem LLM
tests/                                       Tests ohne API (FakeLLM), CVs als generierte PDFs
```

Entwicklungsprozess und KI-Werkzeuge: siehe [DEVELOPMENT.md](DEVELOPMENT.md).
