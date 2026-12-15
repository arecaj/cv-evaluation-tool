"""Schritt 8: Report als Markdown und JSON. Nur anonymisierte Inhalte, Kandidaten per ID."""

from __future__ import annotations

from recruiter.models import CandidateResult, RunResult

REVIEW = "⚠"


def _usd(value: float) -> str:
    return f"${value:.4f}"


def _md_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def all_candidates(run: RunResult) -> dict[str, CandidateResult]:
    pool = {c.candidate_id: c for c in run.baseline_candidates}
    pool.update({c.candidate_id: c for c in run.candidates})
    return pool


def render_markdown(run: RunResult) -> str:
    pool = all_candidates(run)
    rubric = run.rubric
    out: list[str] = []
    add = out.append

    add(f"# Screening-Report `{run.run_id}`\n")
    add(f"- Erstellt: {run.created_at}")
    add(f"- Profil: **{run.profile}**")
    add(f"- Rubrik-Hash: `{rubric.rubric_hash}` · Config-Hash: `{run.config_hash}`")
    if run.baseline_run:
        add(f"- Verglichen mit Run `{run.baseline_run}` (gleiche Rubrik)")
    add("- Kandidaten sind anonymisiert; die Zuordnung zur Datei steht nur in `mapping.json`.\n")

    # ------------------------------------------------------------- Ablauf
    current = run.candidates
    failed = [c for c in current if not c.ok]
    ok = [c for c in current if c.ok]
    add("## Ablauf\n")
    add(f"1. **Einlesen:** {len(current)} CVs gelesen.")
    anon_failed = [c for c in failed if c.status.startswith("failed:anonymization")]
    injected = [c for c in current if c.anonymization and c.anonymization.injection_flags]
    add(
        f"2. **Anonymisieren:** regelbasiert; {len(anon_failed)} wegen Leak-Check gestoppt, "
        f"{len(injected)} mit Prompt-Injection-Verdacht (Zeilen entfernt)."
    )
    add(f"3. **Profil extrahieren:** {sum(c.profile is not None for c in current)} Profile.")
    add(f"4. **Rubrik:** {len(rubric.criteria)} Kriterien, Gewichte aus Profil `{run.profile}`.")
    add(
        f"5. **Bewerten:** {len(ok)} bewertet, Beleg-Check auf jedes Zitat; "
        f"{sum(1 for c in ok if c.evaluation and c.evaluation.retried)} mit Retry."
    )
    add(f"6. **Ranking:** gewichtete Summe im Code, {len(run.ranking)} Kandidaten.")
    add(f"7. **Fragen:** {sum(1 for c in ok if c.questions)} Fragensets.")
    add("8. **Report:** dieser Bericht, `report.json`, `trace.jsonl`.\n")

    # ------------------------------------------------------------ Ranking
    add("## Ranking\n")
    add("| Rang | Kandidat | Score (0-100) | Knockout | Beleg-Quote | Hinweise | Run |")
    add("|---:|---|---:|---|---:|---|---|")
    for r in run.ranking:
        c = pool[r.candidate_id]
        notes = []
        if c.anonymization and c.anonymization.injection_flags:
            notes.append("Injection-Verdacht")
        if c.evaluation and any(s.needs_review for s in c.evaluation.scores):
            notes.append(f"{REVIEW} manuell prüfen")
        if c.error:
            notes.append(_md_cell(c.error))
        ko = ", ".join(r.knockout_criteria) if r.knockout else "-"
        rate = f"{c.evaluation.evidence_rate:.0%}" if c.evaluation else "-"
        origin = r.from_run or "aktuell"
        add(
            f"| {r.rank} | `{r.candidate_id}` | {r.total:.1f} | {ko} | {rate} | "
            f"{'; '.join(notes) or '-'} | {origin} |"
        )
    add("")

    # --------------------------------------------------- Vergleichsmatrix
    ranked_ids = [r.candidate_id for r in run.ranking]
    if ranked_ids:
        add("## Vergleichsmatrix (Score 0-4 je Kriterium)\n")
        add("| Kriterium | Gewicht | " + " | ".join(f"`{cid}`" for cid in ranked_ids) + " |")
        add("|---|---:|" + "---:|" * len(ranked_ids))
        for crit in rubric.criteria:
            cells = []
            for cid in ranked_ids:
                ev = pool[cid].evaluation
                s = next((x for x in ev.scores if x.criterion_id == crit.id), None) if ev else None
                cells.append(
                    "-" if s is None else f"{s.effective_score}{REVIEW if s.needs_review else ''}"
                )
            must = " (Must)" if crit.must_have else ""
            add(f"| {_md_cell(crit.name)}{must} | {crit.weight:.0%} | " + " | ".join(cells) + " |")
        add(f"\n{REVIEW} = Score ohne gültigen Beleg, zählt 0 Punkte.\n")

    # ------------------------------------------------------------- Rubrik
    add("## Rubrik\n")
    add("| ID | Kriterium | Dimension | Gewicht | Must-have |")
    add("|---|---|---|---:|---|")
    for crit in rubric.criteria:
        add(
            f"| `{crit.id}` | {_md_cell(crit.name)} | {crit.dimension} | {crit.weight:.1%} | "
            f"{'ja' if crit.must_have else 'nein'} |"
        )
    for w in rubric.warnings:
        add(f"\n> Hinweis: {w}")
    add("")

    # --------------------------------------------------------- Kandidaten
    add("## Kandidaten im Detail\n")
    criteria = rubric.by_id()
    for r in run.ranking:
        c = pool[r.candidate_id]
        add(f"### {r.rank}. `{c.candidate_id}` – {r.total:.1f} Punkte\n")
        if r.from_run:
            add(f"_Aus Run `{r.from_run}` übernommen._\n")
        if c.profile:
            add(f"**Profil:** {c.profile.summary}\n")
            if c.dropped_profile_items:
                add(
                    f"_{c.dropped_profile_items} Profil-Angaben ohne wörtlichen Beleg verworfen._\n"
                )
        if c.anonymization and c.anonymization.injection_flags:
            flags = ", ".join(c.anonymization.injection_flags)
            add(
                f"> Prompt-Injection-Verdacht ({flags}): betroffene Zeilen wurden vor der "
                "Bewertung entfernt.\n"
            )
        if c.evaluation:
            add("| Kriterium | Score | Begründung | Belege |")
            add("|---|---:|---|---|")
            for s in c.evaluation.scores:
                name = (
                    criteria[s.criterion_id].name if s.criterion_id in criteria else s.criterion_id
                )
                score = f"{s.effective_score}/4"
                if s.needs_review:
                    score += f" {REVIEW} (Modell: {s.raw_score})"
                evidence = "<br>".join(f"„{_md_cell(q)}“" for q in s.evidence) or "-"
                add(f"| {_md_cell(name)} | {score} | {_md_cell(s.reasoning)} | {evidence} |")
            add("")
        if c.questions:
            add("**Interviewfragen**\n")
            for i, q in enumerate(c.questions, 1):
                add(f"{i}. {q.question}  \n   _Kriterium `{q.criterion_id}`: {q.rationale}_")
            add("")
        if c.error:
            add(f"> Hinweis: {c.error}\n")

    if failed:
        add("## Nicht bewertet\n")
        add("| Kandidat | Status | Grund |")
        add("|---|---|---|")
        for c in failed:
            add(f"| `{c.candidate_id}` | {c.status} | {_md_cell(c.error or '-')} |")
        add("")

    # ------------------------------------------------------------- Kosten
    add("## Kosten\n")
    add("| Posten | Input-Tokens | Output-Tokens | Kosten (USD) |")
    add("|---|---:|---:|---:|")
    for c in run.candidates:
        add(
            f"| `{c.candidate_id}` | {c.cost.input_tokens:,} | {c.cost.output_tokens:,} | "
            f"{_usd(c.cost.cost_usd)} |"
        )
    s = run.shared_cost
    add(f"| Rubrik (geteilt) | {s.input_tokens:,} | {s.output_tokens:,} | {_usd(s.cost_usd)} |")
    t = run.total_cost
    add(
        f"| **Gesamt** | **{t.input_tokens:,}** | **{t.output_tokens:,}** | "
        f"**{_usd(t.cost_usd)}** |"
    )
    add("\nOutput-Tokens enthalten Thinking-Tokens. Preise aus `config/models.yaml`.")
    return "\n".join(out) + "\n"


def render_json(run: RunResult) -> str:
    return run.model_dump_json(indent=2)
