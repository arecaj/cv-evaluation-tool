"""Erzeugt alle Demo-CVs als PDF (fiktive Daten). Das Tool liest nur PDFs.

- scripts/demo_sources/cvs/*.txt     -> data/cvs/*.pdf
- scripts/demo_sources/cvs_new/*.txt -> data/cvs_new/*.pdf
- data/cvs_new/cv_06_scan.pdf: PDF ohne Textebene (zeigt den Fehlerfall "no_text")

`render_pdf` wird auch von den Tests und von scripts/fairness_live.py benutzt, damit es genau
einen Weg gibt, aus Text ein CV-PDF zu machen.

Aufruf: python scripts/make_demo_pdf.py
"""

from __future__ import annotations

import unicodedata
from pathlib import Path

from fpdf import FPDF

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / "scripts" / "demo_sources"

# Die PDF-Kernschrift (Helvetica) kann nur Latin-1. Keine Font-Datei nötig, dafür werden
# andere Zeichen vorher abgebildet. Das ist deterministisch auf jedem Rechner.
_REPLACE = {
    "–": "-",
    "—": "-",
    "‒": "-",
    "−": "-",
    "„": '"',
    "“": '"',
    "”": '"',
    "‚": "'",
    "‘": "'",
    "’": "'",
    "·": "|",
    "•": "-",
    "…": "...",
    "ı": "i",
    "İ": "I",
    "ł": "l",
    "Ł": "L",
    "đ": "d",
    "Đ": "D",
}


def latin1_safe(text: str) -> str:
    out = []
    for ch in text:
        ch = _REPLACE.get(ch, ch)
        try:
            ch.encode("latin-1")
        except UnicodeEncodeError:
            # Akzent abtrennen (ğ -> g, ș -> s); was dann noch fehlt, wird "?"
            base = "".join(
                c for c in unicodedata.normalize("NFKD", ch) if not unicodedata.combining(c)
            )
            ch = base if base and all(ord(c) < 256 for c in base) else "?"
        out.append(ch)
    return "".join(out)


def render_pdf(text: str, target: Path) -> Path:
    """Schreibt `text` zeilenweise als einfaches CV-PDF."""
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", size=10)
    for line in latin1_safe(text).splitlines():
        pdf.multi_cell(0, 5, line or " ", new_x="LMARGIN", new_y="NEXT")
    target.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(target))
    return target


def scan_pdf(target: Path) -> Path:
    """Eine Seite nur mit Grafik, ohne Text: so sieht ein gescannter CV für pypdf aus."""
    pdf = FPDF()
    pdf.add_page()
    pdf.set_fill_color(200, 200, 200)
    for i in range(12):
        pdf.rect(20, 20 + i * 18, 170 - (i % 3) * 30, 6, style="F")
    target.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(target))
    return target


def main() -> None:
    for folder in ("cvs", "cvs_new"):
        for source in sorted((SOURCES / folder).glob("*.txt")):
            target = ROOT / "data" / folder / f"{source.stem}.pdf"
            render_pdf(source.read_text(encoding="utf-8"), target)
            print(f"{target.relative_to(ROOT)}")
    print(scan_pdf(ROOT / "data" / "cvs_new" / "cv_06_scan.pdf").relative_to(ROOT))


if __name__ == "__main__":
    main()
