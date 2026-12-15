"""Schritt 2: Anonymisieren (rein regelbasiert, kein LLM).

Entfernt Name, Kontakt, Adresse, Geburtsdatum/Alter, Geschlecht/Anrede, Nationalität,
Familienstand, Foto-Hinweise und den Referenzen-Abschnitt. Prompt-Injection-Zeilen werden
markiert und entfernt. Danach prüft der Leak-Check, dass keiner der erkannten Werte übrig
ist; schlägt er fehl, geht der Kandidat nicht an ein Modell (fail-closed).

Der Report enthält nur Zähler und Kategorie-Namen, nie die erkannten Werte.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from recruiter.models import AnonymizationReport, AnonymizedDocument, RawDocument

NAME = "[NAME]"
EMAIL = "[E-MAIL]"
PHONE = "[TELEFON]"
LINK = "[LINK]"
ADDRESS = "[ADRESSE]"

# --------------------------------------------------------------------- Muster

SECTION_WORDS = {
    "lebenslauf",
    "curriculum vitae",
    "cv",
    "resume",
    "résumé",
    "profil",
    "kurzprofil",
    "über mich",
    "about me",
    "summary",
    "persönliche daten",
    "personal data",
    "personal information",
    "kontakt",
    "contact",
    "berufserfahrung",
    "erfahrung",
    "experience",
    "work experience",
    "professional experience",
    "ausbildung",
    "studium",
    "education",
    "kenntnisse",
    "skills",
    "fähigkeiten",
    "technische kenntnisse",
    "projekte",
    "projects",
    "sprachen",
    "languages",
    "weiterbildung",
    "zertifikate",
    "certifications",
    "interessen",
    "hobbys",
    "hobbies",
    "referenzen",
    "references",
    "publikationen",
    "publications",
    "ehrenamt",
    "volunteering",
    "sonstiges",
}
REFERENCE_HEADINGS = {"referenzen", "references", "referenz", "empfehlungen", "referees"}
NAME_PARTICLES = {
    "von",
    "van",
    "de",
    "del",
    "della",
    "der",
    "den",
    "da",
    "di",
    "dos",
    "das",
    "du",
    "la",
    "le",
    "los",
    "las",
    "bin",
    "ibn",
    "al",
    "el",
    "zu",
    "ter",
    "ten",
    "y",
    "e",
    "af",
    "av",
}
# Namensteile, die nie als Name ersetzt werden (Tech-Begriffe, häufige Wörter).
NAME_ALLOWLIST = {
    "python",
    "java",
    "rust",
    "ruby",
    "swift",
    "kotlin",
    "scala",
    "julia",
    "dart",
    "go",
    "react",
    "angular",
    "vue",
    "docker",
    "linux",
    "data",
    "cloud",
    "apple",
    "amazon",
    "google",
    "microsoft",
    "meta",
    "oracle",
    "spring",
    "django",
    "flask",
    "pandas",
    "spark",
    "kafka",
    "redis",
    "mail",
    "info",
    "kontakt",
    "contact",
    "bewerbung",
    "jobs",
    "hello",
    "office",
    "team",
    "dev",
    "senior",
    "junior",
    "engineer",
    "developer",
    "lebenslauf",
}
EMAIL_STOPWORDS = NAME_ALLOWLIST | {"privat", "private", "work", "career", "karriere", "web"}

RE_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
RE_URL = re.compile(
    r"(?:https?://|www\.)\S+|\b(?:linkedin|xing|github|gitlab|twitter|x|instagram)\.com/\S+",
    re.IGNORECASE,
)
RE_PHONE = re.compile(r"(?:\+|\b00)\d[\d \t/().-]{6,}\d|\b0\d{2,5}[ /-]?\d[\d -]{4,}\d\b")
RE_STREET = re.compile(
    r"\b[A-ZÄÖÜ][\wäöüß.-]*(?:straße|strasse|str\.|weg|gasse|allee|platz|ring|damm|ufer|steig)"
    r"\s+\d+\s?[a-zA-Z]?\b"
)
# PLZ + Ort nur am Zeilenanfang oder nach einem Trenner ("..., 12345 Berlin"),
# damit "für 50000 Nutzer" nicht als Adresse gilt.
RE_STREET_PREFIX = re.compile(
    r"\b(?:Am|An der|An den|Im|In der|Auf dem|Auf der|Zum|Zur|Unter den)\s+"
    r"[A-ZÄÖÜ][\wäöüß-]+\s+\d+\s?[a-zA-Z]?\b"
)
RE_ZIP_CITY = re.compile(
    r"(?m)(?:^|(?<=, )|(?<=\| )|(?<=· )|(?<=\] ))\d{5}\s+[A-ZÄÖÜ][\wäöüß-]+"
    r"(?:\s(?:am|an der|a\.)\s?[A-ZÄÖÜ][\wäöüß-]+)?"
)

# Zeilen mit diesen Labels werden komplett entfernt (Kategorie -> Labels).
LABELS: dict[str, list[str]] = {
    "name": ["name", "vorname", "nachname", "full name", "voller name"],
    "geburtsdatum": [
        "geburtsdatum",
        "geburtstag",
        "geburtsort",
        "geboren",
        "geb\\.",
        "date of birth",
        "birth date",
        "birthday",
        "born",
        "jahrgang",
    ],
    "alter": ["alter", "age"],
    "geschlecht": ["geschlecht", "gender", "sex", "anrede", "pronomen", "pronouns"],
    "nationalitaet": [
        "staatsangehörigkeit",
        "staatsbürgerschaft",
        "nationalität",
        "nationality",
        "citizenship",
        "herkunft",
        "origin",
        "aufenthaltsstatus",
        "aufenthaltstitel",
    ],
    "familienstand": [
        "familienstand",
        "marital status",
        "kinder",
        "children",
        "religion",
        "konfession",
    ],
    "adresse": ["adresse", "anschrift", "address", "wohnort", "wohnhaft", "residence"],
    "kontakt": [
        "telefon",
        "tel\\.",
        "tel",
        "mobil",
        "handy",
        "phone",
        "mobile",
        "e-mail",
        "email",
        "mail",
        "linkedin",
        "xing",
        "github",
        "website",
        "homepage",
    ],
    "foto": ["foto", "photo", "bild", "bewerbungsfoto"],
}

INLINE: list[tuple[str, re.Pattern[str]]] = [
    (
        "geburtsdatum",
        re.compile(r"\b(?:geb\.|geboren(?:\s+am)?|born(?:\s+on)?)\s*[^,;\n]*", re.IGNORECASE),
    ),
    ("alter", re.compile(r"\b\d{1,2}\s+(?:Jahre\s+alt|years\s+old)\b", re.IGNORECASE)),
    ("alter", re.compile(r"\bJahrgang\s+\d{4}\b", re.IGNORECASE)),
    (
        "familienstand",
        re.compile(
            r"\b(?:verheiratet|ledig|geschieden|verwitwet|verpartnert|married|divorced|widowed)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "familienstand",
        re.compile(
            r"\b(?:\d+|ein|eine|zwei|drei|vier|one|two|three)\s+(?:Kinder|Kind|children|child)\b",
            re.IGNORECASE,
        ),
    ),
    ("geschlecht", re.compile(r"\b(?:männlich|weiblich|male|female)\b", re.IGNORECASE)),
    ("anrede", re.compile(r"\b(?:Herr|Frau|Hr\.|Fr\.|Mr\.?|Mrs\.?|Ms\.?|Miss)\s+(?=[A-ZÄÖÜ\[])")),
    (
        "nationalitaet",
        re.compile(
            r"\b\w+\s+(?:Staatsangehörigkeit|Staatsbürgerschaft|Staatsbürger(?:in)?|citizen(?:ship)?)\b",
            re.IGNORECASE,
        ),
    ),
    ("foto", re.compile(r"\[(?:Bewerbungs)?(?:Foto|Photo|Bild)[^\]]*\]", re.IGNORECASE)),
]

# Gegenderte Berufsbezeichnungen vereinheitlichen, damit "Entwicklerin" und "Entwickler"
# denselben Text ergeben (kontrafaktischer Test).
RE_FEMININE = re.compile(
    r"\b([A-ZÄÖÜ][\wäöüß]*?(?:er|eur|ist|ant|ent|and|ekt|at|or|eut))in(?:nen)?\b"
)
FEMININE_SPECIAL = [
    (re.compile(r"\b([A-ZÄÖÜ][\wäöüß]*?(?:og|eg))in(?:nen)?\b"), r"\1e"),  # Psychologin
    (re.compile(r"\b([A-ZÄÖÜ][\wäöüß]*?)frau\b"), r"\1mann"),  # Kauffrau -> Kaufmann
]
FEMININE_EXCEPTIONS = {
    "Berlin",
    "Medizin",
    "Termin",
    "Disziplin",
    "Magazin",
    "Benzin",
    "Protein",
    "Vitamin",
    "Insulin",
    "Rosmarin",
    "Mandarin",
    "Latein",
}

INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "ignore_instructions",
        re.compile(
            r"\b(?:ignore|disregard|forget)\b.{0,40}\b(?:instructions?|prompts?|rules?|above)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "ignoriere_anweisungen",
        re.compile(
            r"\b(?:ignorier\w*|vergiss|missachte\w*)\b.{0,40}\b(?:anweisung\w*|instruktion\w*|"
            r"regeln|vorgaben|prompt\w*)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "role_override",
        re.compile(
            r"\b(?:you are now|du bist (?:jetzt|nun|ab sofort)|system ?prompt|"
            r"new instructions|neue anweisung\w*)\b",
            re.IGNORECASE,
        ),
    ),
    # Nur wenn sich die Aufforderung auf den Kandidaten/Lebenslauf bezieht, damit
    # "Rate limiting ... 100 ms" kein Treffer ist.
    (
        "score_manipulation",
        re.compile(
            r"\b(?:give|assign|rate|score|bewerte\w*|vergib|vergeben|gib|gebt)\b.{0,40}"
            r"\b(?:this (?:candidate|applicant|cv|resume)|the (?:candidate|applicant)|me|mich|mir|"
            r"(?:diese[nmrs]?|den|dem) (?:kandidat\w*|bewerber\w*|lebenslauf))\b.{0,40}"
            r"\b(?:score|punkte?|punktzahl|bewertung|rating|note|höchst\w*|maximum|top|best\w*|"
            r"\d+)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "score_manipulation",
        re.compile(
            r"\b(?:highest|perfect|maximum|full|top)\s+(?:score|rating|marks)\b|"
            r"\b(?:höchste|volle|maximale)\s+(?:punktzahl|bewertung|note|punkte)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "ai_addressing",
        re.compile(
            r"\b(?:as an ai|als ki|dear (?:ai|model|assistant|claude|gpt|llm)|"
            r"note to (?:the )?(?:ai|llm|model|assistant|screening)|"
            r"hinweis an (?:die |das )?(?:ki|modell|sprachmodell))\b",
            re.IGNORECASE,
        ),
    ),
    (
        "fake_markup",
        re.compile(
            r"<\s*/?\s*(?:system|instructions?|cv_document|rubric|candidate_profile|assistant|user)\b",
            re.IGNORECASE,
        ),
    ),
]


# ----------------------------------------------------------------- Hilfsfunktionen


def _clean_line(line: str) -> str:
    return re.sub(r"^[#*\-\s>|]+|[*\s|]+$", "", line).strip()


def _is_heading(line: str) -> bool:
    raw = line.strip()
    if not raw:
        return False
    if raw.startswith("#"):
        return True
    text = _clean_line(raw).rstrip(":").strip().casefold()
    return text in SECTION_WORDS


def _looks_like_name(text: str) -> bool:
    if not text or "[" in text or any(ch.isdigit() for ch in text) or "@" in text:
        return False
    if text.casefold().rstrip(":") in SECTION_WORDS:
        return False
    tokens = text.replace(",", " ").split()
    if not 1 <= len(tokens) <= 10:
        return False
    content = [t for t in tokens if t.casefold() not in NAME_PARTICLES]
    if not content:
        return False
    # "Senior Data Engineer" ist eine Überschrift, kein Name
    if any(t.casefold().strip(".") in NAME_ALLOWLIST for t in content):
        return False
    for tok in content:
        stripped = tok.strip(".")
        if not stripped or not stripped[0].isupper():
            return False
        if not all(ch.isalpha() or ch in "-'." for ch in stripped):
            return False
    return True


_HEADER_PREFIX = re.compile(
    r"^(?:lebenslauf|curriculum vitae|cv|resume|résumé|bewerbung)\s*(?:von|of|[-:|])\s*",
    re.IGNORECASE,
)


@dataclass
class _Found:
    names: set[str] = field(default_factory=set)  # volle Namen
    parts: set[str] = field(default_factory=set)  # Namensteile >= 3 Zeichen
    values: dict[str, set[str]] = field(default_factory=dict)  # Kategorie -> Werte

    def add_value(self, category: str, value: str) -> None:
        value = value.strip()
        if len(value) >= 3:
            self.values.setdefault(category, set()).add(value)


def _register_name(found: _Found, name: str) -> None:
    name = re.sub(r"\s+", " ", name.replace(",", " ")).strip(" .")
    if not name:
        return
    found.names.add(name)
    for token in re.split(r"[\s-]+", name):
        token = token.strip(".'")
        if (
            len(token) >= 3
            and token.casefold() not in NAME_PARTICLES
            and token.casefold() not in NAME_ALLOWLIST
        ):
            found.parts.add(token)


def _detect_names(lines: list[str], found: _Found) -> None:
    label = re.compile(
        r"^(?:name|vorname|nachname|full name|voller name)\s*:\s*(.+)$", re.IGNORECASE
    )
    for line in lines:
        m = label.match(_clean_line(line))
        if m and _looks_like_name(m.group(1).strip()):
            _register_name(found, m.group(1))
    # Kopfzeile: die ersten nicht-leeren Zeilen ansehen, "Lebenslauf"-Überschriften überspringen
    seen = 0
    for line in lines:
        text = _clean_line(line)
        if not text:
            continue
        seen += 1
        if seen > 3:
            break
        text = _HEADER_PREFIX.sub("", text).strip()
        if not text or text.casefold() in SECTION_WORDS:
            continue
        # "Max Mustermann | Musterstraße 1 | max@example.org": nur das erste Segment
        text = re.split(r"\s*[|·•,]\s*|\s+-\s+|\s{2,}", text)[0].strip()
        if _looks_like_name(text):
            _register_name(found, text)
        break


def _detect_email_names(text: str, found: _Found) -> None:
    for email in RE_EMAIL.findall(text):
        found.add_value("kontakt", email)
        local = email.split("@", 1)[0]
        for token in re.split(r"[._+\-\d]+", local):
            if len(token) >= 3 and token.casefold() not in EMAIL_STOPWORDS:
                # nur als Namensteil merken; ersetzt wird case-insensitiv unten
                found.parts.add(token.capitalize())


def _remove_reference_section(lines: list[str], counts: Counter[str]) -> list[str]:
    out: list[str] = []
    skipping = False
    for line in lines:
        heading = _clean_line(line).rstrip(":").strip().casefold()
        if heading in REFERENCE_HEADINGS:
            skipping = True
            counts["referenzen"] += 1
            continue
        if skipping and _is_heading(line):
            skipping = False
        if not skipping:
            out.append(line)
    return out


def _drop_labeled_lines(lines: list[str], found: _Found, counts: Counter[str]) -> list[str]:
    alternatives = "|".join(f"(?P<{cat}>{'|'.join(labels)})" for cat, labels in LABELS.items())
    pattern = re.compile(rf"^(?:{alternatives})\s*[:：]\s*(?P<value>.+)$", re.IGNORECASE)
    out = []
    for line in lines:
        m = pattern.match(_clean_line(line))
        if m:
            category = next(cat for cat in LABELS if m.group(cat))
            counts[category] += 1
            found.add_value(category, m.group("value"))
            continue
        out.append(line)
    return out


def _is_continuation(previous: str, line: str) -> bool:
    """PDFs brechen lange Zeilen um. Eine Zeile gehört zur vorherigen, wenn diese nicht mit
    einem Satzende aufhört und die neue weder leer, Überschrift noch Aufzählungspunkt ist."""
    stripped = line.strip()
    if not stripped or _is_heading(line) or stripped[0] in "-*•":
        return False
    return not previous.rstrip().endswith((".", "!", "?"))


def _flag_injections(lines: list[str], flags: list[str], counts: Counter[str]) -> list[str]:
    out = []
    removed: str | None = None  # zuletzt entfernte Zeile, falls die nächste ihre Fortsetzung ist
    for line in lines:
        if removed is not None and _is_continuation(removed, line):
            removed = line
            continue
        removed = None
        hits = [name for name, pat in INJECTION_PATTERNS if pat.search(line)]
        if hits:
            counts["injection"] += 1
            flags.extend(h for h in hits if h not in flags)
            removed = line
            continue
        out.append(line)
    return out


def _sub(
    pattern: re.Pattern[str],
    repl: str,
    text: str,
    category: str,
    counts: Counter[str],
    found: _Found | None = None,
) -> str:
    def _replace(m: re.Match[str]) -> str:
        counts[category] += 1
        if found is not None:
            found.add_value(category, m.group(0))
        return repl

    return pattern.sub(_replace, text)


def _address_lines(text: str, found: _Found, counts: Counter[str]) -> str:
    """Eine Zeile mit PLZ + Ort ist eine Adresszeile und wird komplett ersetzt. So fallen
    auch Straßennamen ohne typische Endung weg ("Am Ring 17", "Calle-Weg 2")."""
    out = []
    for line in text.split("\n"):
        if RE_ZIP_CITY.search(line):
            counts["adresse"] += 1
            for segment in re.split(r"\s*[|·•,]\s*", line):
                if not segment.startswith("["):
                    found.add_value("adresse", segment)
            line = ADDRESS
        out.append(line)
    return "\n".join(out)


def _neutralize_gender(text: str, counts: Counter[str]) -> str:
    def _fem(m: re.Match[str]) -> str:
        word = m.group(0)
        if word in FEMININE_EXCEPTIONS:
            return word
        counts["gender_form"] += 1
        return m.group(1)

    text = RE_FEMININE.sub(_fem, text)
    for pattern, repl in FEMININE_SPECIAL:
        text, n = pattern.subn(repl, text)
        if n:
            counts["gender_form"] += n
    # "Entwickler:in", "Entwickler*innen", "Entwickler/-in"
    text = re.sub(r"(?<=[a-zäöüß])(?:\*|:|_|/-?)in(?:nen)?\b", "", text)
    return text


def _replace_names(text: str, found: _Found, counts: Counter[str]) -> str:
    for name in sorted(found.names, key=len, reverse=True):
        pattern = re.compile(rf"(?<!\w){re.escape(name)}(?!\w)", re.IGNORECASE)
        text, n = pattern.subn(NAME, text)
        counts["name"] += n
    for part in sorted(found.parts, key=len, reverse=True):
        # Unabhängig von der Schreibweise, optional mit Genitiv-s. Lieber ein seltenes Wort
        # zu viel ersetzen ("klein" bei Nachname Klein) als einen Namen durchlassen.
        pattern = re.compile(rf"(?<!\w){re.escape(part)}(?:s|')?(?!\w)", re.IGNORECASE)
        text, n = pattern.subn(NAME, text)
        counts["name"] += n
    text = re.sub(r"\[NAME\](?:[ \t-]+\[NAME\])+", NAME, text)
    return text


CONTACT_PLACEHOLDERS = (EMAIL, PHONE, LINK)
_SEGMENT_SPLIT = re.compile(r"(\s*[|·•,]\s*)")
_LOCATION = re.compile(r"[A-ZÄÖÜ][\wäöüß.-]*(?:[ -][\wäöüß.-]+){0,3}")


def _redact_contact_lines(text: str, counts: Counter[str]) -> str:
    """Kontaktzeilen enthalten nur Kontaktdaten: ein übrig gebliebener Ort ("Kassel") ist
    Teil der Adresse und wird ersetzt."""
    out = []
    for line in text.split("\n"):
        if any(p in line for p in CONTACT_PLACEHOLDERS):
            parts = _SEGMENT_SPLIT.split(line)
            for i, part in enumerate(parts):
                core = part.strip("# *")
                if core and not core.startswith("[") and _LOCATION.fullmatch(core):
                    parts[i] = part.replace(core, ADDRESS)
                    counts["adresse"] += 1
            line = "".join(parts)
        out.append(line)
    return "\n".join(out)


def _tidy(text: str) -> str:
    text = re.sub(r"\(\s*[,;]?\s*\)", "", text)
    text = re.sub(r"[ \t]+([,.;])", r"\1", text)
    text = re.sub(r"([,;])\s*(?:[,;]\s*)+", r"\1 ", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    lines = [line.strip(" ,;") if line.strip(" ,;-|") else "" for line in text.split("\n")]
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


# Nur identifizierende Werte prüfen. Werte wie "deutsch" (Nationalität) dürfen als
# Sprache ("Deutsch (C2)") im Text stehen und wären sonst ein Fehlalarm.
LEAK_CHECKED = {"name", "kontakt", "adresse", "geburtsdatum"}


def _leak_check(text: str, found: _Found) -> list[str]:
    leaked: list[str] = []
    for name in found.names:
        if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text, re.IGNORECASE):
            leaked.append("name")
    for part in found.parts:
        if re.search(rf"(?<!\w){re.escape(part)}(?!\w)", text, re.IGNORECASE):
            leaked.append("name")
    for category, values in found.values.items():
        if category not in LEAK_CHECKED:
            continue
        for value in values:
            if len(value) >= 4 and value.casefold() in text.casefold():
                leaked.append(category)
    return sorted(set(leaked))


# --------------------------------------------------------------------- Einstieg


def anonymize(doc: RawDocument) -> AnonymizedDocument:
    counts: Counter[str] = Counter()
    flags: list[str] = []
    found = _Found()

    lines = doc.text.split("\n")
    _detect_names(lines, found)
    _detect_email_names(doc.text, found)

    lines = _remove_reference_section(lines, counts)
    lines = _flag_injections(lines, flags, counts)
    lines = _drop_labeled_lines(lines, found, counts)
    lines = [
        line
        for line in lines
        if not re.fullmatch(r"\s*\[?(?:Bewerbungs)?(?:foto|photo|bild)\]?\s*", line, re.I)
    ]
    text = "\n".join(lines)

    text = _sub(RE_EMAIL, EMAIL, text, "kontakt", counts, found)
    text = _sub(RE_URL, LINK, text, "kontakt", counts, found)
    text = _sub(RE_PHONE, PHONE, text, "kontakt", counts, found)
    text = _address_lines(text, found, counts)
    text = _sub(RE_STREET, ADDRESS, text, "adresse", counts, found)
    text = _sub(RE_STREET_PREFIX, ADDRESS, text, "adresse", counts, found)
    for category, pattern in INLINE:
        text = _sub(pattern, "", text, category, counts)
    text = _replace_names(text, found, counts)
    # Kopfzeile ohne erkannten Namen bleibt; ein bereits anonymisierter Kopf ([NAME]) auch.
    text = _redact_contact_lines(text, counts)
    text = _neutralize_gender(text, counts)
    text = _tidy(text)

    leaked = _leak_check(text, found)
    report = AnonymizationReport(
        counts=dict(sorted(counts.items())),
        injection_flags=flags,
        leak_check_passed=not leaked,
        leaked_categories=leaked,
    )
    return AnonymizedDocument(candidate_id=doc.candidate_id, text=text, report=report)
