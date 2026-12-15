"""JSONL-Trace: ein Eintrag pro Schritt (und Kandidat).

Regel: Hier landen nur anonymisierte Inhalte, Hashes und Zähler, nie Rohtext oder Dateinamen.
"""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from recruiter.models import CostLine


class Tracer:
    def __init__(self, path: Path | None) -> None:
        self.path = path
        self.entries: list[dict[str, Any]] = []
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("", encoding="utf-8")

    def log(
        self,
        step: str,
        *,
        candidate_id: str | None = None,
        input_hash: str | None = None,
        model: str | None = None,
        prompt_version: str | None = None,
        output: Any = None,
        cost: CostLine | None = None,
        duration_ms: float | None = None,
        status: str = "ok",
        **extra: Any,
    ) -> dict[str, Any]:
        if isinstance(output, BaseModel):
            output = output.model_dump(mode="json")
        entry: dict[str, Any] = {
            "ts": datetime.now(UTC).isoformat(timespec="seconds"),
            "step": step,
            "candidate_id": candidate_id,
            "status": status,
            "input_hash": input_hash,
            "model": model,
            "prompt_version": prompt_version,
            "input_tokens": cost.input_tokens if cost else 0,
            "output_tokens": cost.output_tokens if cost else 0,
            "cost_usd": round(cost.cost_usd, 6) if cost else 0.0,
            "duration_ms": round(duration_ms) if duration_ms is not None else None,
            "output": output,
        }
        entry.update(extra)
        self.entries.append(entry)
        if self.path is not None:
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry


class Timer:
    def __enter__(self) -> Timer:
        self.start = time.perf_counter()
        self.ms = 0.0
        return self

    def __exit__(self, *exc: object) -> None:
        self.ms = (time.perf_counter() - self.start) * 1000
