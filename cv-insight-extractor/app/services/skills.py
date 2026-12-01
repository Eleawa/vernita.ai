"""Taxonomy-driven skill extraction."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.schemas import Skill
from app.services.sections import ResumeSections

_DATA_PATH = Path(__file__).resolve().parents[1] / "data" / "skills.json"


@dataclass(frozen=True)
class _CompiledSkill:
    name: str
    category: str
    aliases: tuple[re.Pattern[str], ...]
    ambiguous_aliases: tuple[re.Pattern[str], ...]


def _alias_pattern(alias: str) -> re.Pattern[str]:
    normalized = alias.strip().lower()
    raw_parts = normalized.split(".")
    escaped = re.escape(raw_parts[0])
    for index, part in enumerate(raw_parts[1:], start=1):
        # A leading dot is meaningful (.NET). Internal dots are optional so
        # both "node.js" and "nodejs" are recognized.
        escaped += (r"\." if index == 1 and raw_parts[0] == "" else r"\.?")
        escaped += re.escape(part)
    escaped = escaped.replace(r"\ ", r"[\s\-]+")

    if len(normalized) <= 2:
        prefix = r"(?<![A-Za-z0-9+#.])"
    else:
        prefix = r"(?<![A-Za-z0-9+#])"
    if len(normalized) == 1:
        suffix = r"(?![A-Za-z0-9+#&\-])"
    else:
        suffix = r"(?![A-Za-z0-9+#&])"
    return re.compile(prefix + escaped + suffix, re.IGNORECASE)


@lru_cache(maxsize=1)
def _taxonomy() -> tuple[_CompiledSkill, ...]:
    raw = json.loads(_DATA_PATH.read_text(encoding="utf-8"))
    compiled: list[_CompiledSkill] = []
    seen: set[str] = set()
    for group in raw:
        category = group["category"]
        for item in group["skills"]:
            name = item["name"]
            if name in seen:
                raise ValueError(f"Duplicate skill in taxonomy: {name}")
            seen.add(name)
            compiled.append(
                _CompiledSkill(
                    name=name,
                    category=category,
                    aliases=tuple(_alias_pattern(alias) for alias in item.get("aliases", [])),
                    ambiguous_aliases=tuple(
                        _alias_pattern(alias) for alias in item.get("ambiguous", [])
                    ),
                )
            )
    return tuple(compiled)


def _merge_span_count(spans: list[tuple[int, int]]) -> int:
    if not spans:
        return 0
    spans.sort()
    count = 1
    current_end = spans[0][1]
    for start, end in spans[1:]:
        if start < current_end:
            current_end = max(current_end, end)
        else:
            count += 1
            current_end = end
    return count


def _guess_skill_lines(text: str) -> str:
    """Find skill-list-shaped lines when no Skills heading was detected."""
    candidates: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not 15 <= len(line) <= 400:
            continue
        parts = [part.strip() for part in re.split(r"\s*[,|;•·]\s*", line) if part.strip()]
        if len(parts) < 3:
            continue
        short_items = sum(len(part.split()) <= 4 for part in parts)
        if short_items >= len(parts) - 1:
            candidates.append(line)
    return "\n".join(candidates)


def extract_skills(text: str, sections: ResumeSections) -> list[Skill]:
    skills_text = sections.content("skills")
    if not skills_text.strip():
        skills_text = _guess_skill_lines(text)

    found: list[Skill] = []
    for entry in _taxonomy():
        spans: list[tuple[int, int]] = []
        for pattern in entry.aliases:
            spans.extend(match.span() for match in pattern.finditer(text))

        contextual_spans: list[tuple[int, int]] = []
        if entry.ambiguous_aliases and skills_text:
            for pattern in entry.ambiguous_aliases:
                contextual_spans.extend(
                    match.span() for match in pattern.finditer(skills_text)
                )

        mentions = _merge_span_count(spans) + _merge_span_count(contextual_spans)
        if mentions:
            found.append(
                Skill(
                    name=entry.name,
                    category=entry.category,
                    mentions=min(mentions, 20),
                )
            )

    return found
