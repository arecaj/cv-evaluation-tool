# DEVELOPMENT.md

## 1. Eingesetzte Tools

- **Claude (Chat):** Aufgabenanalyse, Anforderungen 1–9 in Architekturentscheidungen
  übersetzt, Risiken und Fallstricke gesammelt.
- **Claude Code:** Planung (Plan Mode) und später Implementierung.
- **Projektkonfiguration:** `CLAUDE.md` (Architektur, Befehle, Regeln),
  `.claude/settings.json` (Deny-Regeln für `.env`, `curl`, `wget`).
- **Custom Command `/verify`** (`.claude/commands/verify.md`): pytest + `ruff check` +
  `ruff format --check`, knapper Bericht, repariert nichts automatisch.
- **Subagent `reviewer`** (`.claude/agents/reviewer.md`): prüft Diffs read-only gegen die
  CLAUDE.md-Regeln (PII, Fairness, Beleg-Check, Modell-IDs, Injection, Tests, Secrets).
- **Hook** (`.claude/hooks/ruff-on-edit.sh`, PostToolUse auf Edit/Write): formatiert und lintet
  jede geänderte Python-Datei; verbleibende Lint-Fehler gehen per Exit-Code 2 an Claude zurück.
- **Skill `claude-api`:** aktuelle API-Fakten statt Trainingswissen (Preise, `messages.parse`,
  kein `temperature` auf Sonnet/Haiku 5.5).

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

- Gut: Planstruktur, Modulaufteilung, Testliste
- Korrigiert: CVs nur als PDF und nicht txt oder md-Dateien

## 4. Wie ich Ergebnisse prüfe

- Plan manuell gegen Anforderungen 1–9 abgeglichen.
- Geplant: pytest (inkl. Fairness- und Evidence-Tests), ruff, manuelle Läufe

**Selbstkorrekturen der KI, gefunden durch Tests oder Prüfung (keine manuellen Eingriffe):**

- Plan v1 sah `temperature=0` vor; der claude-api-Skill zeigte, dass Sonnet/Haiku 5.5 das mit
  HTTP 400 ablehnen → `effort` statt `temperature`, Streuung wird im Live-Lauf gemessen.
- Der kontrafaktische Test fand Straßen ohne typische Endung („Am Ring 17“, „Calle-Weg 2“)
  → Zeilen mit PLZ + Ort werden komplett ersetzt.
- Injection-Heuristik war zu breit („Rate limiting … 100 ms“, „an KI-Projekten“) → Muster nur
  mit Bezug auf Kandidat/Lebenslauf, Negativ-Tests ergänzt.
- Namensteile wurden nur in Großschreibung ersetzt, ein kleingeschriebener Name wäre
  unbemerkt durchgerutscht → Ersetzung und Leak-Check unabhängig von der Schreibweise.
- Leak-Check prüfte auch Nationalitätswerte („deutsch“) und hätte Kandidaten mit
  „Deutsch (C2)“ gestoppt → nur identifizierende Werte (Name, Kontakt, Adresse, Geburtsdatum).

**Prüfung:** 65 Tests ohne API (FakeLLM, Stub-Client), Ruff sauber.
