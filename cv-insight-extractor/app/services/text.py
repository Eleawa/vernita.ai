"""Shared text normalization, patterns, and lightweight heuristics."""

from __future__ import annotations

import re
import unicodedata

BULLET_RE = re.compile(r"^\s*(?:[-–—•▪◦●○◆■□✓✔*+·]|\d{1,2}[.)])\s+")

PAGE_NUMBER_RE = re.compile(
    r"^\s*(?:[-–—]\s*)?(?:page\s+)?\d{1,3}(?:\s*(?:of|/)\s*\d{1,3})?\s*(?:[-–—])?\s*$",
    re.IGNORECASE,
)

DECORATION_RE = re.compile(r"^\s*[=_*~\-–—]{3,}\s*$")

EMAIL_RE = re.compile(
    r"(?<![\w.+-])[A-Za-z0-9][A-Za-z0-9._%+-]{0,63}"
    r"@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,24}\b"
)

PHONE_RE = re.compile(
    r"(?<![\w])(?:\+\d{1,3}[\s.\-]?)?(?:\(\d{1,4}\)[\s.\-]?)?"
    r"(?:\d[\s.\-]?){6,14}\d(?![\w])"
)

URL_RE = re.compile(
    r"(?:(?:https?://)|(?:www\.))[^\s<>()\[\]]+"
    r"|(?:(?:linkedin|github|gitlab)\.com)/[^\s<>()\[\]]+",
    re.IGNORECASE,
)

# Keywords that usually appear in a job title. Used to tell a title from a
# company name when both are extracted from the same header block.
TITLE_KEYWORDS: frozenset[str] = frozenset(
    {
        "accountant",
        "administrator",
        "advisor",
        "agent",
        "analyst",
        "animator",
        "apprentice",
        "architect",
        "artist",
        "assistant",
        "associate",
        "attorney",
        "auditor",
        "barista",
        "broker",
        "buyer",
        "carpenter",
        "ceo",
        "cfo",
        "chef",
        "cio",
        "clerk",
        "coach",
        "consultant",
        "controller",
        "coordinator",
        "coo",
        "copywriter",
        "cto",
        "curator",
        "dentist",
        "designer",
        "developer",
        "director",
        "driver",
        "editor",
        "electrician",
        "engineer",
        "evp",
        "executive",
        "founder",
        "gm",
        "head",
        "illustrator",
        "instructor",
        "intern",
        "interpreter",
        "lead",
        "lecturer",
        "librarian",
        "manager",
        "marketer",
        "mechanic",
        "nurse",
        "officer",
        "owner",
        "paralegal",
        "partner",
        "pharmacist",
        "photographer",
        "physician",
        "planner",
        "plumber",
        "president",
        "producer",
        "professor",
        "psychologist",
        "recruiter",
        "receptionist",
        "representative",
        "researcher",
        "sales",
        "scientist",
        "secretary",
        "security",
        "social",
        "specialist",
        "strategist",
        "supervisor",
        "surgeon",
        "svp",
        "teacher",
        "technician",
        "therapist",
        "trainer",
        "translator",
        "treasurer",
        "tutor",
        "veterinarian",
        "videographer",
        "vp",
        "waiter",
        "waitress",
        "writer",
        "worker",
    }
)

ORG_SUFFIXES: frozenset[str] = frozenset(
    {
        "agency",
        "association",
        "authority",
        "bank",
        "capital",
        "college",
        "communications",
        "company",
        "consulting",
        "corp",
        "corporation",
        "council",
        "department",
        "enterprises",
        "foundation",
        "gmbh",
        "group",
        "holdings",
        "hospital",
        "inc",
        "industries",
        "institute",
        "international",
        "labs",
        "laboratory",
        "ltd",
        "media",
        "ministry",
        "networks",
        "partners",
        "plc",
        "services",
        "solutions",
        "studio",
        "studios",
        "systems",
        "technologies",
        "technology",
        "university",
        "ventures",
    }
)

SENIORITY_WORDS: frozenset[str] = frozenset(
    {
        "senior",
        "sr",
        "junior",
        "jr",
        "lead",
        "principal",
        "staff",
        "chief",
        "head",
        "vp",
        "svp",
        "evp",
        "trainee",
    }
)

US_STATES: frozenset[str] = frozenset(
    {
        "alabama",
        "alaska",
        "arizona",
        "arkansas",
        "california",
        "colorado",
        "connecticut",
        "delaware",
        "florida",
        "georgia",
        "hawaii",
        "idaho",
        "illinois",
        "indiana",
        "iowa",
        "kansas",
        "kentucky",
        "louisiana",
        "maine",
        "maryland",
        "massachusetts",
        "michigan",
        "minnesota",
        "mississippi",
        "missouri",
        "montana",
        "nebraska",
        "nevada",
        "new hampshire",
        "new jersey",
        "new mexico",
        "new york",
        "north carolina",
        "north dakota",
        "ohio",
        "oklahoma",
        "oregon",
        "pennsylvania",
        "rhode island",
        "south carolina",
        "south dakota",
        "tennessee",
        "texas",
        "utah",
        "vermont",
        "virginia",
        "washington",
        "west virginia",
        "wisconsin",
        "wyoming",
        "district of columbia",
    }
)

_COUNTRIES: frozenset[str] = frozenset(
    {
        "argentina",
        "australia",
        "austria",
        "belgium",
        "brazil",
        "canada",
        "chile",
        "china",
        "colombia",
        "croatia",
        "czech republic",
        "denmark",
        "egypt",
        "estonia",
        "finland",
        "france",
        "germany",
        "greece",
        "hong kong",
        "hungary",
        "iceland",
        "india",
        "indonesia",
        "ireland",
        "israel",
        "italy",
        "japan",
        "kenya",
        "luxembourg",
        "malaysia",
        "mexico",
        "netherlands",
        "new zealand",
        "nigeria",
        "norway",
        "pakistan",
        "peru",
        "philippines",
        "poland",
        "portugal",
        "romania",
        "russia",
        "saudi arabia",
        "singapore",
        "slovakia",
        "slovenia",
        "south africa",
        "south korea",
        "spain",
        "sweden",
        "switzerland",
        "taiwan",
        "thailand",
        "turkey",
        "ukraine",
        "united arab emirates",
        "united kingdom",
        "united states",
        "uruguay",
        "vietnam",
    }
)


def normalize_text(text: str) -> str:
    """Normalize unicode, whitespace, and page furniture in extracted text."""
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\t", "    ")
    for char in ("\u00a0", "\u2007", "\u202f", "\u200b", "\u200c", "\u200d", "\ufeff"):
        text = text.replace(char, " ")
    text = text.replace("\u2010", "-").replace("\u2011", "-")

    lines: list[str] = []
    blank_run = 0
    for raw in text.split("\n"):
        line = re.sub(r" {2,}", " ", raw).rstrip()
        if PAGE_NUMBER_RE.match(line) or DECORATION_RE.match(line):
            continue
        if not line.strip():
            blank_run += 1
            if blank_run > 2:
                continue
            lines.append("")
            continue
        blank_run = 0
        lines.append(line)

    cleaned = "\n".join(lines).strip()
    # Strip remaining control characters while preserving line breaks.
    cleaned = "".join(
        ch
        if ch == "\n" or unicodedata.category(ch)[0] != "C"
        else " "
        for ch in cleaned
    )
    return cleaned


def count_words(text: str) -> int:
    return len(re.findall(r"\b[\w'-]+\b", text, flags=re.UNICODE))


def is_bullet(line: str) -> bool:
    return bool(BULLET_RE.match(line))


def strip_bullet(line: str) -> str:
    return BULLET_RE.sub("", line, count=1).strip()


def clean_piece(piece: str) -> str:
    piece = re.sub(r"\s+", " ", piece).strip()
    piece = piece.strip(" \t|·•,;–—-")
    return piece


def has_title_keyword(text: str) -> bool:
    tokens = re.findall(r"[a-z]+", text.lower())
    return any(token in TITLE_KEYWORDS for token in tokens)


def has_org_suffix(text: str) -> bool:
    tokens = re.findall(r"[a-z]+", text.lower())
    return any(token in ORG_SUFFIXES for token in tokens)


def is_location(text: str) -> bool:
    """Best-effort check for a location string, not an exhaustive geocoder."""
    value = text.strip().strip("()[] ")
    if re.fullmatch(r"(?:remote|hybrid|on[- ]?site|anywhere)", value, re.IGNORECASE):
        return True
    if re.fullmatch(
        r"(?:remote|hybrid)\s*[-–—]\s*[A-Za-z .]+", value, re.IGNORECASE
    ):
        return True

    parts = [part.strip() for part in value.split(",") if part.strip()]
    if len(parts) == 2:
        city, region = parts
        if len(city.split()) <= 4 and region.isupper() and len(region) == 2:
            return True
        if len(city.split()) <= 4 and (
            region.lower() in US_STATES or region.lower() in _COUNTRIES
        ):
            return True
    if len(parts) == 3:
        # City, State, Country
        city, region, country = parts
        if (
            len(city.split()) <= 4
            and (
                (region.isupper() and len(region) == 2)
                or region.lower() in US_STATES
                or region.lower() in _COUNTRIES
            )
            and len(country.split()) <= 3
        ):
            return True
    return False
