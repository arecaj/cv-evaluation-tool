---
description: Tests und Ruff ausführen und das Ergebnis knapp berichten
allowed-tools: Bash(.venv/bin/pytest:*), Bash(.venv/bin/ruff:*)
---

Führe nacheinander aus und brich nicht beim ersten Fehler ab:

1. `.venv/bin/pytest -q`
2. `.venv/bin/ruff check .`
3. `.venv/bin/ruff format --check .`

Berichte in höchstens fünf Zeilen:
- Anzahl Tests bestanden/fehlgeschlagen, bei Fehlern Testname und die eine relevante Assertion.
- Ruff: sauber oder die Datei:Zeile-Liste.
- Ob `tests/test_fairness.py` grün ist (muss laut CLAUDE.md immer grün bleiben).

Repariere nichts automatisch. Wenn etwas rot ist, schlage die kleinste Korrektur vor und warte.
