"""CLI: screen, runs list, runs show."""

from __future__ import annotations

from pathlib import Path

import anthropic
import typer
from rich.console import Console
from rich.markdown import Markdown
from rich.table import Table

from recruiter.config import available_profiles, load_models
from recruiter.llm import AnthropicLLM, LLMError
from recruiter.models import RunResult
from recruiter.pipeline import ScreenOptions, screen
from recruiter.steps.report import render_markdown
from recruiter.storage import RunNotFound, Storage

app = typer.Typer(help="HR Recruiting Assistant", no_args_is_help=True)
runs_app = typer.Typer(help="Gespeicherte Runs ansehen (ohne API-Aufruf)", no_args_is_help=True)
app.add_typer(runs_app, name="runs")
console = Console()

NO_CREDENTIALS = (
    "[red]Kein API-Zugang.[/red] Setze die Umgebungsvariable ANTHROPIC_API_KEY "
    "(oder melde dich mit `ant auth login` an) und starte erneut.\n"
    "Gespeicherte Runs gehen ohne API: `python -m recruiter runs list`."
)

DB = typer.Option(Path("var/recruiter.db"), "--db", help="SQLite-Datei")


def print_costs(run: RunResult) -> None:
    table = Table(title=f"Kostenübersicht Run {run.run_id}")
    table.add_column("Posten")
    table.add_column("Input-Tokens", justify="right")
    table.add_column("Output-Tokens", justify="right")
    table.add_column("Kosten (USD)", justify="right")
    for c in run.candidates:
        label = c.candidate_id + ("" if c.ok else f" ({c.status})")
        table.add_row(
            label, f"{c.cost.input_tokens:,}", f"{c.cost.output_tokens:,}", f"{c.cost.cost_usd:.4f}"
        )
    s, t = run.shared_cost, run.total_cost
    table.add_row(
        "Rubrik (geteilt)", f"{s.input_tokens:,}", f"{s.output_tokens:,}", f"{s.cost_usd:.4f}"
    )
    table.add_row(
        "[bold]Gesamt",
        f"[bold]{t.input_tokens:,}",
        f"[bold]{t.output_tokens:,}",
        f"[bold]{t.cost_usd:.4f}",
    )
    console.print(table)


def print_ranking(run: RunResult) -> None:
    table = Table(title=f"Ranking ({run.profile})")
    for col in ("Rang", "Kandidat", "Score", "Knockout", "Run"):
        table.add_column(col)
    for r in run.ranking:
        table.add_row(
            str(r.rank),
            r.candidate_id,
            f"{r.total:.1f}",
            ", ".join(r.knockout_criteria) or "-",
            r.from_run or "aktuell",
        )
    console.print(table)


@app.command("screen")
def screen_cmd(
    job: Path = typer.Option(..., exists=True, dir_okay=False, help="Stellenbeschreibung"),
    cvs: Path = typer.Option(..., exists=True, file_okay=False, help="Ordner mit CVs"),
    profile: str = typer.Option(
        "senior", help=f"Bewertungsprofil: {', '.join(available_profiles())}"
    ),
    baseline: str | None = typer.Option(
        None, help="Run-ID: Rubrik übernehmen und Kandidaten mit-ranken"
    ),
    runs_dir: Path = typer.Option(Path("runs"), help="Ausgabeordner"),
    db: Path = DB,
) -> None:
    """CVs gegen eine Stelle screenen: Bewertung, Ranking, Fragen, Report."""

    models = load_models()
    opts = ScreenOptions(
        job=job, cvs=cvs, profile=profile, runs_dir=runs_dir, db_path=db, baseline=baseline
    )
    try:
        run = screen(
            opts,
            AnthropicLLM(models),
            models,
            progress=lambda msg: console.print(f"[dim]·[/dim] {msg}"),
        )
    except (ValueError, RunNotFound) as exc:
        console.print(f"[red]Fehler:[/red] {exc}")
        raise typer.Exit(1) from exc
    except TypeError as exc:
        if "authentication" not in str(exc):
            raise
        console.print(NO_CREDENTIALS)
        raise typer.Exit(1) from exc
    except (anthropic.AnthropicError, LLMError) as exc:
        # Nur der Rubrik-Schritt stoppt den Run; Kandidatenfehler landen im Report
        console.print(f"[red]Run abgebrochen beim Bauen der Rubrik:[/red] {exc}")
        raise typer.Exit(1) from exc
    print_ranking(run)
    print_costs(run)
    console.print(f"Report: {runs_dir / run.run_id / 'report.md'}")


@runs_app.command("list")
def runs_list(db: Path = DB) -> None:
    """Alle gespeicherten Runs."""
    table = Table(title="Runs")
    table.add_column("Run", no_wrap=True, min_width=20)
    for col in ("Erstellt", "Profil", "Kand.", "Rubrik", "Baseline", "USD"):
        table.add_column(col, overflow="fold")
    for r in Storage(db).list_runs():
        table.add_row(
            r["id"],
            r["created_at"].replace("T", " "),
            r["profile"],
            str(r["candidates"]),
            r["rubric_hash"][:8],
            r["baseline_run"] or "-",
            f"{r['cost_usd']:.4f}",
        )
    console.print(table)


@runs_app.command("show")
def runs_show(run_id: str, db: Path = DB) -> None:
    """Report eines gespeicherten Runs aus SQLite (ohne API-Aufruf)."""
    try:
        run = Storage(db).load_run(run_id)
    except RunNotFound as exc:
        console.print(f"[red]Run nicht gefunden:[/red] {run_id}")
        raise typer.Exit(1) from exc
    console.print(Markdown(render_markdown(run)))
