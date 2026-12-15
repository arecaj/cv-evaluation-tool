"""Text normalization shared by ingest and the evidence check.

Both sides of the evidence check (model quote and anonymized text) go through the same
functions, so PDF artifacts like ligatures, hyphenation and typographic quotes cannot make
a correct quote fail.
"""

from __future__ import annotations

import re
import unicodedata

_QUOTES = {
    "„": '"',  # „
    "“": '"',  # “
    "”": '"',  # ”
    "‟": '"',
    "«": '"',  # «
    "»": '"',  # »
    "‚": "'",  # ‚
    "‘": "'",  # ‘
    "’": "'",  # ’
    "‛": "'",
    "‹": "'",
    "›": "'",
    "‐": "-",
    "‑": "-",
    "‒": "-",
    "–": "-",  # –
    "—": "-",  # —
    "−": "-",  # −
    "•": "-",  # •
    "●": "-",
}
_QUOTE_TABLE = str.maketrans(_QUOTES)

_SOFT_HYPHEN = "­"
# "Entwick-\nlung" -> "Entwicklung" (line-break hyphenation before a lowercase letter)
_HYPHEN_LOWER = re.compile(r"(\w)-[ \t]*\n[ \t]*([a-zäöüß])")
# "Software-\nEntwicklung" -> "Software-Entwicklung" (real compound hyphen, keep it)
_HYPHEN_UPPER = re.compile(r"(\w)-[ \t]*\n[ \t]*([A-ZÄÖÜ])")


def normalize(text: str) -> str:
    """Normalize document text while keeping line structure."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = unicodedata.normalize("NFKC", text)  # ligatures (ﬁ -> fi), nbsp, …
    text = text.replace(_SOFT_HYPHEN, "")
    text = text.translate(_QUOTE_TABLE)
    text = _HYPHEN_LOWER.sub(r"\1\2", text)
    text = _HYPHEN_UPPER.sub(r"\1-\2", text)
    text = text.replace("\t", " ")
    text = re.sub(r"[ ]{2,}", " ", text)
    text = "\n".join(line.strip() for line in text.split("\n"))
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def canonical(text: str) -> str:
    """Comparison form: normalized, whitespace collapsed, casefolded."""
    return re.sub(r"\s+", " ", normalize(text)).strip().casefold()


_STRIP_CHARS = " \"'.,;:-"


class EvidenceIndex:
    """Canonicalizes the source text once and checks quotes against it."""

    def __init__(self, text: str) -> None:
        self._canon = canonical(text)

    def contains(self, quote: str) -> bool:
        q = canonical(quote).strip(_STRIP_CHARS)
        if len(q) < 3 or "..." in q:
            return False
        return q in self._canon


def quote_in_text(quote: str, text: str) -> bool:
    """True if the quote occurs verbatim (after canonicalization) in the text."""
    return EvidenceIndex(text).contains(quote)
