"""Best-effort contact extraction from the top of a resume."""

from __future__ import annotations

import re

from app.schemas import ContactInfo
from app.services.text import (
    EMAIL_RE,
    PHONE_RE,
    URL_RE,
    has_org_suffix,
    has_title_keyword,
    is_location,
)

_BLOCKED_NAME_WORDS = {
    "address",
    "certifications",
    "contact",
    "curriculum",
    "cv",
    "education",
    "email",
    "experience",
    "name",
    "objective",
    "phone",
    "profile",
    "projects",
    "resume",
    "skills",
    "summary",
    "vitae",
}

_CREDENTIALS = {
    "bsc",
    "cpa",
    "esq",
    "jd",
    "ma",
    "mba",
    "md",
    "msc",
    "pe",
    "phd",
    "pmp",
    "rn",
}

_NAME_TOKEN_RE = re.compile(r"^[^\W\d_][\w'’.\-]*$", re.UNICODE)
_NAME_CREDENTIAL_RE = re.compile(
    r"^(?P<name>[^,]+),\s*(?:"
    + "|".join(sorted(_CREDENTIALS))
    + r")\.?$",
    re.IGNORECASE,
)


def _looks_like_name(candidate: str) -> bool:
    candidate = candidate.strip(" \t|·•-–—")
    credential_match = _NAME_CREDENTIAL_RE.match(candidate)
    if credential_match:
        candidate = credential_match.group("name").strip()

    if not candidate or len(candidate) > 60:
        return False
    if any(char.isdigit() for char in candidate):
        return False
    if any(char in candidate for char in "@:/\\"):
        return False

    words = candidate.split()
    if not 2 <= len(words) <= 4:
        return False
    if not all(_NAME_TOKEN_RE.match(word) for word in words):
        return False

    # Require proper capitalization at the edges while allowing lowercase
    # particles such as "van" or "de" in the middle.
    if not words[0][0].isupper() or not words[-1][0].isupper():
        return False

    lowered = {word.lower().strip(".") for word in words}
    if lowered & _BLOCKED_NAME_WORDS:
        return False
    if has_title_keyword(candidate) or has_org_suffix(candidate):
        return False
    if is_location(candidate):
        return False
    return True


def _find_name(text: str) -> str | None:
    non_empty = [line.strip() for line in text.splitlines() if line.strip()]
    for line in non_empty[:15]:
        segments = re.split(r"\s*[|·•]\s*", line)
        for segment in segments:
            segment = segment.strip()
            if _looks_like_name(segment):
                return segment
    return None


def _valid_phone(raw: str) -> bool:
    raw = raw.strip(" .,;:()[]")
    if not re.fullmatch(r"[\d\s().+\-]+", raw):
        return False
    digits = re.sub(r"\D", "", raw)
    if not 9 <= len(digits) <= 15:
        return False
    # Avoid treating date ranges as phone numbers.
    if re.fullmatch(r"\(?\d{4}\)?\s*[-–—]\s*\(?\d{4}\)?", raw):
        return False
    return True


def _find_phone(header_text: str) -> str | None:
    for match in PHONE_RE.finditer(header_text):
        candidate = match.group(0).strip(" .,;:")
        if _valid_phone(candidate):
            return re.sub(r"\s+", " ", candidate)
    return None


def _find_links(text: str) -> list[str]:
    links: list[str] = []
    seen: set[str] = set()
    for match in URL_RE.finditer(text):
        url = match.group(0).strip().rstrip(".,;:!?)]}'\"")
        lowered = url.lower()
        if "example.com" in lowered or "domain.com" in lowered:
            continue
        key = lowered.removeprefix("https://").removeprefix("http://").rstrip("/")
        if key in seen:
            continue
        seen.add(key)
        links.append(url)
        if len(links) >= 6:
            break
    return links


def extract_contact(text: str) -> ContactInfo:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    header_text = "\n".join(lines[:30])

    email_match = EMAIL_RE.search(header_text) or EMAIL_RE.search(text)
    email = email_match.group(0).rstrip(".") if email_match else None

    return ContactInfo(
        name=_find_name(text),
        email=email,
        phone=_find_phone(header_text),
        links=_find_links(text),
    )
