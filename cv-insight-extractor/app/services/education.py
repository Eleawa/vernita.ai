"""Best-effort education extraction."""

from __future__ import annotations

import re

from app.schemas import EducationEntry
from app.services.sections import ResumeSections

_DEGREE_RE = re.compile(
    r"\b(?:bachelor(?:'s)?|master(?:'s)?|mba|b\.?\s?sc|m\.?\s?sc|b\.?\s?a\b|"
    r"m\.?\s?a\b|ph\.?\s?d|doctorate|associate(?:'s)?|diploma|certificate|"
    r"high\s+school|ged|b\.?\s?eng|m\.?\s?eng|llb|llm|md|dds|rn)\b",
    re.IGNORECASE,
)
_INSTITUTION_RE = re.compile(
    r"\b(?:university|college|institute|school|academy|polytechnic|faculty)\b",
    re.IGNORECASE,
)
_YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b")


def extract_education(sections: ResumeSections) -> list[EducationEntry]:
    if not sections.has("education"):
        return []

    lines = [line.strip() for line in sections.get("education") if line.strip()]
    entries: list[EducationEntry] = []
    seen: set[tuple[str, str]] = set()

    for index, line in enumerate(lines):
        if not _DEGREE_RE.search(line):
            continue

        segments = [
            segment.strip()
            for segment in re.split(r"\s*[|·]\s*|,\s*", line)
            if segment.strip()
        ]
        degree = next(
            (segment for segment in segments if _DEGREE_RE.search(segment)),
            line,
        )

        institution = next(
            (segment for segment in segments if _INSTITUTION_RE.search(segment)),
            None,
        )
        if institution is None:
            window = lines[max(0, index - 1) : index + 3]
            institution = next(
                (
                    candidate
                    for candidate in window
                    if candidate != line and _INSTITUTION_RE.search(candidate)
                ),
                None,
            )

        year_window = [line] + lines[index + 1 : index + 2]
        years = [
            int(match.group(0))
            for candidate in year_window
            for match in _YEAR_RE.finditer(candidate)
        ]
        year = max(years) if years else None

        degree = degree[:200].strip()
        institution = institution[:200].strip() if institution else None
        key = (degree.lower(), (institution or "").lower())
        if key in seen:
            continue
        seen.add(key)
        entries.append(
            EducationEntry(degree=degree, institution=institution, year=year)
        )
        if len(entries) >= 10:
            break

    return entries
