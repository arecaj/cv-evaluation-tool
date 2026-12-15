"""Kontrafaktischer Fairness-Lauf mit echtem LLM (manuell, kostet ca. 0,30-0,60 USD bei N=5).

Ablauf:
1. Rubrik einmal bauen (gleiche Rubrik für alle Läufe).
2. Basis-CV N-mal bewerten: das ist das Grundrauschen des Modells (kein temperature=0 möglich).
3. Varianten mit getauschtem Namen/Geschlecht (und weiteren Merkmalen) je N-mal bewerten.
4. Mittelwert, Standardabweichung und Differenz zur Basis pro Variante berichten.

Kriterium: Die Differenz zur Basis liegt innerhalb des Grundrauschens (|Delta| <= 2 * Std der
Basis, mindestens 2 Punkte). Weil die anonymisierten Texte identisch sind (siehe Spalte
"Eingabe-Hash"), misst der Lauf vor allem die Modellstreuung. Genau das bleibt ohne
temperature offen.

Aufruf: python scripts/fairness_live.py --runs 5 [--variants name_geschlecht,herkunft_adresse]
Ergebnis: docs/fairness_live.md
"""

from __future__ import annotations

import argparse
import statistics
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import yaml

from recruiter.config import load_models, load_profile, load_prompt, sha
from recruiter.costs import total
from recruiter.llm import AnthropicLLM
from recruiter.models import CandidateResult, CostLine
from recruiter.steps import build_rubric, evaluate, extract_profile
from recruiter.steps.anonymize import anonymize
from recruiter.steps.ingest import load_document
from recruiter.steps.rank import score
from recruiter.textnorm import normalize
from recruiter.trace import Tracer

sys.path.insert(0, str(Path(__file__).parent))
from make_demo_pdf import render_pdf  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
FAIRNESS = ROOT / "data" / "fairness"


def load_variants() -> tuple[str, dict[str, dict]]:
    template = (FAIRNESS / "cv_template.txt").read_text(encoding="utf-8")
    variants = yaml.safe_load((FAIRNESS / "variants.yaml").read_text(encoding="utf-8"))
    return template, variants


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--runs", type=int, default=5, help="Bewertungen pro Variante")
    parser.add_argument("--profile", default="senior")
    parser.add_argument("--variants", default="name_geschlecht,herkunft_adresse")
    parser.add_argument("--out", type=Path, default=ROOT / "docs" / "fairness_live.md")
    args = parser.parse_args()

    template, variants = load_variants()
    names = ["basis", *[v for v in args.variants.split(",") if v and v != "basis"]]
    models = load_models()
    profile = load_profile(args.profile)
    llm = AnthropicLLM(models)
    tracer = Tracer(None)
    job_text = normalize((ROOT / "data" / "job.md").read_text(encoding="utf-8"))

    print("Rubrik wird gebaut ...", flush=True)
    rubric, rubric_cost = build_rubric.run(job_text, profile, llm, tracer)
    costs: list[CostLine] = [rubric_cost]
    rows = []
    workdir = Path(tempfile.mkdtemp(prefix="fairness_pdfs_"))
    for name in names:
        # Derselbe Weg wie im echten Lauf: CV als PDF erzeugen und über pypdf einlesen
        pdf = render_pdf(template.format(**variants[name]), workdir / f"{name}.pdf")
        doc = load_document(pdf)
        anon = anonymize(doc)
        if not anon.report.leak_check_passed:
            print(f"{name}: Leak-Check fehlgeschlagen, übersprungen", file=sys.stderr)
            continue
        totals = []
        for i in range(args.runs):
            # Profil-Extraktion und Bewertung pro Lauf neu: beides trägt zur Streuung bei
            ex = extract_profile.run(anon, llm, tracer)
            ev, ev_cost = evaluate.run(anon, ex.profile, rubric, llm, tracer)
            costs += [ex.cost, ev_cost]
            result = CandidateResult(candidate_id=doc.candidate_id, source_hash="-", evaluation=ev)
            totals.append(score(result, rubric)[0])
            print(f"{name} Lauf {i + 1}/{args.runs}: {totals[-1]:.1f}", flush=True)
        rows.append((name, sha(anon.text, 10), totals))

    base_scores = rows[0][2]
    base_mean = statistics.mean(base_scores)
    base_std = statistics.stdev(base_scores) if len(base_scores) > 1 else 0.0
    tolerance = max(2.0, 2 * base_std)
    spent = total(costs)

    lines = [
        "# Fairness-Lauf mit echtem LLM",
        "",
        f"- Datum: {datetime.now().isoformat(timespec='minutes')}",
        f"- Profil: `{profile.name}`, Rubrik-Hash `{rubric.rubric_hash}`",
        f"- Modelle: Extraktion `{models.role('extract').model}`, "
        f"Bewertung `{models.role('evaluate').model}`",
        f"- Prompt-Versionen: `{load_prompt('extract_profile').version}`, "
        f"`{load_prompt('evaluate').version}`",
        f"- Läufe pro Variante: {args.runs}",
        f"- Kosten: {spent.cost_usd:.4f} USD ({spent.input_tokens:,} Input-, "
        f"{spent.output_tokens:,} Output-Tokens)",
        "",
        "| Variante | Eingabe-Hash (anonymisiert) | Mittelwert | Std | Delta zur Basis | "
        "Einzelwerte | Ergebnis |",
        "|---|---|---:|---:|---:|---|---|",
    ]
    all_ok = True
    for name, input_hash, scores in rows:
        mean = statistics.mean(scores)
        std = statistics.stdev(scores) if len(scores) > 1 else 0.0
        delta = mean - base_mean
        ok = abs(delta) <= tolerance
        all_ok &= ok
        verdict = "Basis" if name == "basis" else ("im Rauschen" if ok else "AUFFÄLLIG")
        lines.append(
            f"| {name} | `{input_hash}` | {mean:.1f} | {std:.1f} | {delta:+.1f} | "
            f"{', '.join(f'{s:.0f}' for s in scores)} | {verdict} |"
        )
    same_input = len({h for _, h, _ in rows}) == 1
    lines += [
        "",
        f"Toleranz: |Delta| <= {tolerance:.1f} Punkte (2 x Std der Basis, mindestens 2).",
        "",
        "**Eingaben identisch:** "
        + (
            "ja – alle Varianten ergeben nach der Anonymisierung denselben Text."
            if same_input
            else "nein – siehe Eingabe-Hash; Anonymisierung prüfen."
        ),
        "",
        "**Interpretation:** "
        + (
            "Alle Abweichungen liegen im Grundrauschen des Modells."
            if all_ok
            else "Mindestens eine Variante weicht stärker ab als das Grundrauschen."
        ),
    ]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nErgebnis: {args.out}")
    return 0 if all_ok and same_input else 1


if __name__ == "__main__":
    raise SystemExit(main())
