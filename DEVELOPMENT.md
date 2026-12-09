# DEVELOPMENT.md

## 1. Eingesetzte Tools

- **Claude (Chat):** Aufgabenanalyse, Anforderungen 1–9 in Architekturentscheidungen
  übersetzt, Risiken und Fallstricke gesammelt.
- **Claude Code:** Planung (Plan Mode) und später Implementierung.
- **Projektkonfiguration:** `CLAUDE.md` (Architektur, Befehle, Regeln),
  `.claude/settings.json` (Deny-Regeln für `.env`, `curl`, `wget`).

## 2. Wie ich sie eingesetzt habe

**Schritt 0: Aufgabenanalyse.** Die Anforderungen habe ich vor dem Coden
in Entscheidungen übersetzt:

- orchestrierte Pipeline statt freiem Agent (Nachvollziehbarkeit, Kosten),
- Ranking im Code, nicht im LLM,
- regelbasierte Anonymisierung vor jedem LLM-Aufruf,
- Evidence-Check (Zitate müssen im anonymisierten Text vorkommen),
- Modellwahl pro Schritt (Haiku/Sonnet/Opus) mit Begründung.

**Schritt 1: CLAUDE.md und Berechtigungen.**
Kurze Projektanweisungen. Secrets sind per Deny-Regel gesperrt.
Ich habe geprüft, dass die Regel greift (Test mit Dummy-`.env`): [Ergebnis eintragen].

**Schritt 2: Plan Mode.** Claude Code hat einen Implementierungsplan erstellt
(Pipeline-Schritte, Module, Tests, Demo-Daten, 5 Stufen).

**Schritt 3: Plan-Review.** Ich habe den Plan gegen Anforderungen 1–9 geprüft
und Claude Code zur Selbstkritik aufgefordert.
Änderungen mit Begründung:

| Änderung | Grund |
| --- | --- |
| Anonymisierungs-Testfälle (bereits anonym, Einzelname, langer Name, Name im Fließtext) | Edge Cases, die regelbasierte Anonymisierung brechen können |
| PDF-Normalisierung (NFKC, Silbentrennung, Anführungszeichen; leerer Text ⇒ failed: no_text) bereits bei Schritt 1 (Einlesen) | Models sollen bereits mit normalisiertem Text arbeiten, spätere Normalisierungs-Schritte entfallen |
| Profilzitate bei der Extraktion prüfen. | er Bewerter sieht nur das Profil. Seine Zitate stammen also aus den Profil-Zitaten. Haiku nutzt standardmäßig effort: medium |
| Fehlgeschlagene Kandidaten tauchen auch im Report auf und werden nicht stillschweigend ausgelassen. Pro Schritt wird eine Datei angelegt. | Verbessert die Transparenz und Nachvollziehbarkeit

## 3. Wo AI gut funktioniert hat / wo ich korrigiert habe

- Gut: [z. B. Planstruktur, Modulaufteilung, Testliste]
- Korrigiert: [z. B. Python-Version im Plan war nicht plausibel und wurde geprüft;
  Pfad `src/steps/` in CLAUDE.md an `src/recruiter/steps/` angepasst]

## 4. Wie ich Ergebnisse prüfe

- Plan manuell gegen Anforderungen 1–9 abgeglichen.
- Geplant: pytest (inkl. Fairness- und Evidence-Tests), ruff, manuelle Läufe,
  Review der Diffs vor jedem Commit.