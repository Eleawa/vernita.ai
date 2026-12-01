"""Resume section detection."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

SECTION_ALIASES: dict[str, set[str]] = {
    "summary": {
        "summary",
        "professional summary",
        "career summary",
        "executive summary",
        "profile",
        "professional profile",
        "personal profile",
        "personal statement",
        "objective",
        "career objective",
        "professional objective",
        "career profile",
        "about",
        "about me",
    },
    "experience": {
        "experience",
        "work experience",
        "professional experience",
        "employment",
        "employment experience",
        "employment history",
        "work history",
        "career history",
        "relevant experience",
        "selected experience",
        "professional background",
        "work background",
        "internships",
        "professional internships",
        "technical background",
    },
    "education": {
        "education",
        "education and training",
        "academic background",
        "academic history",
        "academic qualifications",
        "qualifications",
        "training",
        "courses",
    },
    "skills": {
        "skills",
        "technical skills",
        "technical skills and tools",
        "technical skills and expertise",
        "core skills",
        "key skills",
        "professional skills",
        "skills and tools",
        "tools and skills",
        "competencies",
        "core competencies",
        "technical competencies",
        "expertise",
        "technical expertise",
        "areas of expertise",
        "technologies",
        "tools and technologies",
        "skills and technologies",
        "technical proficiencies",
        "proficiencies",
        "programming languages",
        "languages and frameworks",
        "frameworks",
        "libraries",
        "tools",
    },
    "projects": {
        "projects",
        "personal projects",
        "selected projects",
        "key projects",
        "technical projects",
        "side projects",
        "portfolio",
        "open source",
        "open source projects",
    },
    "certifications": {
        "certifications",
        "certificates",
        "certification",
        "licenses",
        "licenses and certifications",
        "certifications and licenses",
        "certifications and training",
        "professional certifications",
        "professional development",
    },
    "awards": {
        "awards",
        "honors",
        "honors and awards",
        "awards and honors",
        "achievements",
        "accomplishments",
        "key achievements",
    },
    "publications": {
        "publications",
        "research",
        "papers",
        "presentations",
        "research and publications",
        "patents",
    },
    "languages": {
        "languages",
        "language skills",
        "spoken languages",
    },
    "interests": {
        "interests",
        "hobbies",
        "hobbies and interests",
        "activities",
    },
    "volunteer": {
        "volunteer",
        "volunteering",
        "volunteer experience",
        "community involvement",
        "community service",
    },
    "references": {
        "references",
        "referees",
    },
    "contact": {
        "contact",
        "contact information",
        "contact details",
    },
    "additional": {
        "additional information",
        "miscellaneous",
        "other",
        "affiliations",
    },
}

# Normalized alias -> canonical section name
_ALIAS_LOOKUP: dict[str, str] = {}
for _section, _aliases in SECTION_ALIASES.items():
    for _alias in _aliases:
        _normalized = " ".join(_alias.replace("&", " and ").split())
        _ALIAS_LOOKUP[_normalized] = _section


def _normalize_header(value: str) -> str:
    value = value.lower().strip()
    value = value.replace("&", " and ")
    value = re.sub(r"\(\s*cont(?:inued)?\.?\s*\)", "", value)
    value = re.sub(r"\s*[-–—_=]{2,}\s*$", "", value)
    value = re.sub(r"\s+", " ", value)
    return value.strip(" :.-–—")


def _clean_header_line(line: str) -> str:
    line = line.strip()
    line = re.sub(r"^[•▪◦●○◆■□*#>|]+\s*", "", line)
    line = re.sub(r"\s*[|•]+\s*$", "", line)
    line = re.sub(r"\s*[-–—_=]{3,}\s*$", "", line)
    return line.strip()


_INLINE_HEADER_RE = re.compile(
    r"^(?P<header>[A-Za-z][A-Za-z0-9 &/,'()+#.\-]{1,49}?)\s*:\s*(?P<rest>\S.*)$"
)
_INLINE_PIPE_RE = re.compile(
    r"^(?P<header>[A-Za-z][A-Za-z0-9 &/,'()+#.\-]{1,39}?)\s*[|·]\s*(?P<rest>\S.*)$"
)


def classify_header(line: str) -> tuple[str, str] | None:
    """Return (section, inline content) if the line is a section heading."""
    raw = _clean_header_line(line)
    if not raw or len(raw) > 100:
        return None

    if len(raw) <= 60:
        section = _ALIAS_LOOKUP.get(_normalize_header(raw))
        if section:
            return section, ""

    match = _INLINE_HEADER_RE.match(raw) or _INLINE_PIPE_RE.match(raw)
    if match:
        section = _ALIAS_LOOKUP.get(_normalize_header(match.group("header")))
        if section:
            return section, match.group("rest").strip()

    return None


@dataclass
class ResumeSections:
    preamble: list[str] = field(default_factory=list)
    by_name: dict[str, list[str]] = field(default_factory=dict)
    headers: list[str] = field(default_factory=list)

    def get(self, section: str) -> list[str]:
        return self.by_name.get(section, [])

    def has(self, section: str) -> bool:
        return bool(self.by_name.get(section))

    def content(self, section: str) -> str:
        return "\n".join(self.by_name.get(section, []))


def split_sections(text: str) -> ResumeSections:
    result = ResumeSections()
    current: str | None = None

    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if not stripped:
            if current:
                result.by_name[current].append("")
            else:
                result.preamble.append("")
            continue

        header = classify_header(stripped)
        if header:
            section, inline = header
            current = section
            result.headers.append(stripped)
            result.by_name.setdefault(section, [])
            if inline:
                result.by_name[section].append(inline)
            continue

        if current:
            result.by_name[current].append(stripped)
        else:
            result.preamble.append(stripped)

    return result
