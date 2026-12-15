"""Loads config/models.yaml, config/profiles/*.yaml and prompts/*.vN.md."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = ROOT / "config"
PROMPTS_DIR = ROOT / "prompts"


@dataclass(frozen=True)
class RoleConfig:
    model: str
    effort: str
    max_tokens: int


@dataclass(frozen=True)
class Price:
    input: float
    output: float
    cache_read: float


@dataclass(frozen=True)
class ModelsConfig:
    roles: dict[str, RoleConfig]
    prices: dict[str, Price]
    raw: bytes

    def role(self, name: str) -> RoleConfig:
        return self.roles[name]


def load_models(path: Path | None = None) -> ModelsConfig:
    path = path or CONFIG_DIR / "models.yaml"
    raw = path.read_bytes()
    data = yaml.safe_load(raw)
    roles = {name: RoleConfig(**cfg) for name, cfg in data["roles"].items()}
    prices = {model: Price(**p) for model, p in data["prices_per_mtok"].items()}
    return ModelsConfig(roles=roles, prices=prices, raw=raw)


@dataclass(frozen=True)
class Dimension:
    key: str
    weight: float
    description: str


@dataclass(frozen=True)
class Profile:
    name: str
    description: str
    expected_years: str
    dimensions: list[Dimension]
    raw: bytes

    def as_prompt_text(self) -> str:
        lines = [
            f"Profil: {self.name}",
            self.description,
            f"Erwartete Erfahrung: {self.expected_years}",
            "Dimensionen:",
        ]
        lines += [f"- {d.key}: {d.description}" for d in self.dimensions]
        return "\n".join(lines)


def available_profiles() -> list[str]:
    return sorted(p.stem for p in (CONFIG_DIR / "profiles").glob("*.yaml"))


def load_profile(name: str) -> Profile:
    path = CONFIG_DIR / "profiles" / f"{name}.yaml"
    if not path.exists():
        raise ValueError(
            f"Unbekanntes Profil '{name}'. Verfügbar: {', '.join(available_profiles())}"
        )
    raw = path.read_bytes()
    data = yaml.safe_load(raw)
    dims = [
        Dimension(key=k, weight=float(v["weight"]), description=v["description"])
        for k, v in data["dimensions"].items()
    ]
    return Profile(
        name=data["name"],
        description=data["description"],
        expected_years=data["expected_years"],
        dimensions=dims,
        raw=raw,
    )


@dataclass(frozen=True)
class Prompt:
    name: str
    version: str  # z. B. "evaluate.v1"
    text: str


_VERSION = re.compile(r"\.v(\d+)\.md$")


def load_prompt(name: str, prompts_dir: Path | None = None) -> Prompt:
    """Loads the highest version of prompts/<name>.vN.md."""
    prompts_dir = prompts_dir or PROMPTS_DIR
    candidates = []
    for path in prompts_dir.glob(f"{name}.v*.md"):
        match = _VERSION.search(path.name)
        if match:
            candidates.append((int(match.group(1)), path))
    if not candidates:
        raise FileNotFoundError(f"Kein Prompt für '{name}' in {prompts_dir}")
    number, path = max(candidates)
    return Prompt(name=name, version=f"{name}.v{number}", text=path.read_text("utf-8"))


PROMPT_NAMES = ("extract_profile", "build_rubric", "evaluate", "questions")


def config_hash(models: ModelsConfig, profile: Profile) -> str:
    h = hashlib.sha256()
    h.update(models.raw)
    h.update(profile.raw)
    for name in PROMPT_NAMES:
        prompt = load_prompt(name)
        h.update(prompt.version.encode())
        h.update(prompt.text.encode())
    return h.hexdigest()[:16]


def sha(text: str | bytes, length: int = 16) -> str:
    data = text.encode("utf-8") if isinstance(text, str) else text
    return hashlib.sha256(data).hexdigest()[:length]
