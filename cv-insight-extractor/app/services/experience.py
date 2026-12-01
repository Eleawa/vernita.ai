"""Work-experience extraction from resume section text."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from app.config import settings
from app.schemas import WorkExperience
from app.services.sections import ResumeSections
from app.services.text import (
    SENIORITY_WORDS,
    clean_piece,
    has_org_suffix,
    has_title_keyword,
    is_bullet,
    is_location,
    strip_bullet,
)

_MONTH_PATTERN = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|"
    r"nov(?:ember)?|dec(?:ember)?)"
)
_YEAR_PATTERN = r"(?:19|20)\d{2}"
_MONTH_YEAR = (
    rf"(?:{_MONTH_PATTERN}\.?\s*'?\s*(?:{_YEAR_PATTERN}|\d{{2}})|{_YEAR_PATTERN})"
)
_SLASH_DATE = r"(?:0?[1-9]|1[0-2])/\d{4}"
_DOT_DATE = r"(?:0?[1-9]|1[0-2])\.\d{4}"
_YEAR_SLASH_MONTH = r"\d{4}/(?:0?[1-9]|1[0-2])"
_DATE_PART = (
    rf"(?<!\d)(?:{_SLASH_DATE}|{_DOT_DATE}|{_YEAR_SLASH_MONTH}|{_MONTH_YEAR})(?!\d)"
)

RANGE_RE = re.compile(
    rf"(?P<start>{_DATE_PART})\s*(?:-|–|—|to|until|through)\s*"
    rf"(?P<end>(?:present|current|now|ongoing)|{_DATE_PART})",
    re.IGNORECASE,
)

_MONTH_VALUES = {
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "may": 5,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}

_PROSE_STARTERS = {
    "achieved",
    "analyzed",
    "assisted",
    "automated",
    "built",
    "collaborated",
    "conducted",
    "created",
    "delivered",
    "designed",
    "developed",
    "ensured",
    "helped",
    "implemented",
    "improved",
    "increased",
    "launched",
    "led",
    "maintained",
    "managed",
    "migrated",
    "performed",
    "provided",
    "reduced",
    "responsible",
    "supported",
    "using",
    "worked",
    "wrote",
}

_EMPLOYMENT_META_RE = re.compile(
    r"^(?:(?:full|part)[ -]?time|contract(?:or)?|internship|temporary|temp|"
    r"permanent|freelance|remote|hybrid|on[- ]?site)$",
    re.IGNORECASE,
)
_DURATION_RE = re.compile(
    r"^(?:\d+\s*(?:yrs?|years?)(?:\s*,?\s*\d+\s*(?:mos?|months?))?|"
    r"\d+\s*(?:mos?|months?)|duration\s*:.*)$",
    re.IGNORECASE,
)


@dataclass
class _Entry:
    start: tuple[int, int] | None
    start_year_only: bool
    end: tuple[int, int] | None
    end_year_only: bool
    end_is_present: bool
    start_display: str | None
    end_display: str | None
    header_parts: list[str] = field(default_factory=list)
    highlights: list[str] = field(default_factory=list)
    location: str | None = None
    header_needs: int = 0
    start_index: int | None = None
    end_index: int | None = None
    duration_months: int | None = None
    title: str | None = None
    company: str | None = None


@dataclass
class ExperienceResult:
    entries: list[WorkExperience] = field(default_factory=list)
    total_months: int = 0
    warnings: list[str] = field(default_factory=list)


def parse_date_token(token: str) -> tuple[int, int, bool] | None:
    """Parse a date token into (year, month, was_year_only)."""
    value = re.sub(r"\s+", "", token.strip())
    if not value:
        return None

    if re.fullmatch(_YEAR_PATTERN, value):
        return int(value), 1, True

    match = re.fullmatch(r"(\d{1,2})[/.](\d{4})", value)
    if match:
        month, year = int(match.group(1)), int(match.group(2))
        if 1 <= month <= 12:
            return year, month, False
        return None

    match = re.fullmatch(r"(\d{4})/(\d{1,2})", value)
    if match:
        year, month = int(match.group(1)), int(match.group(2))
        if 1 <= month <= 12:
            return year, month, False
        return None

    match = re.fullmatch(
        rf"({_MONTH_PATTERN})\.?'?(\d{{2,4}})", value, re.IGNORECASE
    )
    if match:
        month_name = match.group(1).lower()
        month = _MONTH_VALUES.get(month_name[:3])
        if month is None:
            return None
        year = int(match.group(2))
        if year < 100:
            year = 2000 + year if year <= 50 else 1900 + year
        return year, month, False

    return None


def _format_date(parsed: tuple[int, int] | None, year_only: bool) -> str | None:
    if parsed is None:
        return None
    year, month = parsed
    return f"{year:04d}" if year_only else f"{year:04d}-{month:02d}"


def _find_date_range(line: str) -> re.Match[str] | None:
    if is_bullet(line) or len(line) > 160:
        return None
    match = RANGE_RE.search(line)
    if not match:
        return None
    # Ignore prose that merely mentions two years in the middle of a sentence.
    if match.start() > 70 and match.end() < len(line) - 15:
        return None
    return match


def _looks_headerish(line: str) -> bool:
    value = line.strip()
    if not value or len(value) > 90:
        return False
    if is_bullet(value):
        return False
    if value.endswith(("!", "?", ";", ":")):
        return False
    if value.endswith(".") and not has_org_suffix(value):
        return False
    lowered = value.lower()
    if "@" in value or "http" in lowered or "www." in lowered:
        return False
    if re.match(r"^(?:tel|phone|mobile|email|e-mail|address)\b", lowered):
        return False

    words = re.findall(r"[A-Za-z][A-Za-z'’&.-]*", value)
    if len(words) > 9:
        return False

    first_word = re.match(r"[A-Za-z]+", value)
    if first_word and first_word.group(0).lower() in _PROSE_STARTERS:
        return False

    if has_org_suffix(value) or has_title_keyword(value):
        return True

    if re.fullmatch(r"[a-z]+[A-Z][A-Za-z&.'-]*", value):
        return True

    if value.isupper() and sum(char.isalpha() for char in value) >= 2:
        return True

    letter_words = re.findall(r"[A-Za-z][A-Za-z'’&.-]*", value)
    if 1 <= len(letter_words) <= 7:
        capitalized = sum(1 for word in letter_words if word[0].isupper())
        if capitalized >= len(letter_words) - 1:
            return True

    return False


def _should_split_commas(piece: str) -> bool:
    if is_location(piece):
        return False
    chunks = [clean_piece(chunk) for chunk in piece.split(",")]
    if any(
        chunk.lower().strip(".") in {"jr", "sr", "ii", "iii", "iv", "phd"}
        for chunk in chunks
    ):
        return False
    if len(chunks) >= 3:
        return True
    if has_title_keyword(piece):
        return True
    return bool(re.search(r",\s*[A-Z]{2}\s*$", piece))


def _split_trailing_location(piece: str) -> tuple[str, str] | None:
    parts = [clean_piece(part) for part in piece.split(",") if clean_piece(part)]
    if len(parts) < 2:
        return None
    # City, ST / City, State / Remote / Hybrid
    for trailing_count in (2, 1):
        if len(parts) <= trailing_count:
            continue
        location = ", ".join(parts[-trailing_count:])
        if is_location(location):
            organization = ", ".join(parts[:-trailing_count])
            if organization:
                return organization, location
    return None


def _split_header_parts(parts: list[str]) -> list[str]:
    pieces: list[str] = []
    for part in parts:
        value = clean_piece(part)
        if not value:
            continue
        for chunk in re.split(r"\s*(?:\||·|•|;|\s[-–—]\s)\s*", value):
            chunk = clean_piece(chunk)
            if not chunk:
                continue
            at_match = re.match(
                r"^(?P<title>.+?)\s+(?:at|@)\s+(?P<company>.+)$",
                chunk,
                re.IGNORECASE,
            )
            if at_match:
                pieces.append(clean_piece(at_match.group("title")))
                pieces.append(clean_piece(at_match.group("company")))
            else:
                pieces.append(chunk)

    expanded: list[str] = []
    queue = list(pieces)
    while queue:
        piece = queue.pop(0)
        location_split = _split_trailing_location(piece)
        if location_split:
            organization, location = location_split
            expanded.append(location)
            queue.insert(0, organization)
            continue
        if "," in piece and _should_split_commas(piece):
            queue[0:0] = [
                chunk
                for chunk in (clean_piece(part) for part in piece.split(","))
                if chunk
            ]
            continue
        expanded.append(piece)

    # "Senior" on its own line is usually part of the following title.
    merged: list[str] = []
    index = 0
    while index < len(expanded):
        token = expanded[index].lower().strip(".")
        if (
            index + 1 < len(expanded)
            and token in SENIORITY_WORDS
            and len(expanded[index].split()) == 1
        ):
            merged.append(f"{expanded[index]} {expanded[index + 1]}")
            index += 2
        else:
            merged.append(expanded[index])
            index += 1
    return merged


def _extract_parenthetical_location(piece: str) -> tuple[str, str | None]:
    match = re.search(r"[\(\[]\s*([^()\[\]]{1,40})\s*[\)\]]\s*$", piece)
    if match:
        inner = match.group(1).strip()
        if is_location(inner) or re.fullmatch(
            r"(?:remote|hybrid|on[- ]?site)", inner, re.IGNORECASE
        ):
            return clean_piece(piece[: match.start()]), inner
    return piece, None


def _is_employment_meta(piece: str) -> bool:
    value = piece.strip(" .")
    return bool(
        _EMPLOYMENT_META_RE.fullmatch(value) or _DURATION_RE.fullmatch(value)
    )


def _title_score(piece: str) -> float:
    score = 0.0
    if has_title_keyword(piece):
        score += 3.0
    tokens = {token.lower() for token in re.findall(r"[A-Za-z]+", piece)}
    if tokens & SENIORITY_WORDS:
        score += 0.75
    if has_org_suffix(piece):
        score -= 1.5
    if len(piece.split()) <= 8:
        score += 0.25
    return score


def _company_score(piece: str) -> float:
    score = 0.0
    if has_org_suffix(piece):
        score += 3.0
    if has_title_keyword(piece):
        score -= 2.0
    if len(piece.split()) <= 6:
        score += 0.5
    if piece.isupper() and len(piece.split()) <= 4:
        score += 0.5
    return score


def _assign_title_company(
    pieces: list[str],
) -> tuple[str | None, str | None, str | None]:
    expanded_parts: list[str] = []
    for part in pieces:
        expanded_parts.extend(_split_header_parts([part]))

    location: str | None = None
    cleaned: list[str] = []
    for piece in expanded_parts:
        piece, parenthetical_location = _extract_parenthetical_location(piece)
        if parenthetical_location and not location:
            location = parenthetical_location
        piece = clean_piece(piece)
        if not piece:
            continue
        if not re.search(r"[A-Za-z0-9]", piece):
            continue
        if is_location(piece):
            if not location:
                location = piece
            continue
        if _is_employment_meta(piece):
            continue
        if len(piece) > 120:
            piece = piece[:117].rstrip() + "..."
        cleaned.append(piece)

    unique: list[str] = []
    seen: set[str] = set()
    for piece in cleaned:
        key = piece.lower()
        if key in seen:
            continue
        seen.add(key)
        unique.append(piece)

    if not unique:
        return None, None, location
    if len(unique) == 1:
        if has_title_keyword(unique[0]):
            return unique[0], None, location
        return None, unique[0], location

    title_index = max(
        range(len(unique)), key=lambda index: (_title_score(unique[index]), -index)
    )
    if _title_score(unique[title_index]) <= 0:
        if _company_score(unique[0]) >= 1.0 and all(
            _company_score(piece) < 1.0 for piece in unique[1:]
        ):
            title_index = 1
        else:
            title_index = 0

    title = unique[title_index]
    company_candidates = [
        (index, piece) for index, piece in enumerate(unique) if index != title_index
    ]
    if not company_candidates:
        return title, None, location
    company_index, company = max(
        company_candidates, key=lambda item: _company_score(item[1])
    )
    if len(company_candidates) > 1 and _company_score(company) <= 0:
        company = company_candidates[0][1]
    return title, company, location


def _clean_highlights(
    raw_highlights: list[str], title: str | None, company: str | None
) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in raw_highlights:
        line = clean_piece(raw)
        if not line or len(line) < 2:
            continue
        if len(line) > 500:
            line = line[:497].rstrip() + "..."
        if re.fullmatch(r"(?:references? available.*|page \d+.*)", line, re.IGNORECASE):
            continue
        if title and line.lower() == title.lower():
            continue
        if company and line.lower() == company.lower():
            continue
        if line.lower() in seen:
            continue

        if cleaned and (
            line[0].islower()
            or cleaned[-1].endswith((",", ";", ":", "/"))
        ):
            if not cleaned[-1].endswith((".", "!", "?")):
                cleaned[-1] = f"{cleaned[-1]} {line}"
                seen.add(line.lower())
                continue

        cleaned.append(line)
        seen.add(line.lower())
        if len(cleaned) >= settings.max_highlights_per_role:
            break
    return cleaned


def _finalize_entry(entry: _Entry, today: date) -> WorkExperience:
    title, company, location = _assign_title_company(entry.header_parts)
    entry.title = title
    entry.company = company
    if location and not entry.location:
        entry.location = location
    entry.highlights = _clean_highlights(entry.highlights, title, company)

    if entry.start is not None and entry.end_is_present:
        entry.end = (today.year, today.month)
        entry.end_year_only = False
        entry.end_display = "present"

    if entry.start is not None and entry.end is not None:
        start_month = entry.start[1]
        end_month = 12 if entry.end_year_only else entry.end[1]
        start_index = entry.start[0] * 12 + (start_month - 1)
        end_index = entry.end[0] * 12 + (end_month - 1)
        if end_index >= start_index:
            entry.start_index = start_index
            entry.end_index = end_index
            entry.duration_months = end_index - start_index

    return WorkExperience(
        title=title,
        company=company,
        location=entry.location,
        start_date=entry.start_display,
        end_date=entry.end_display,
        duration_months=entry.duration_months,
        highlights=entry.highlights,
    )


def _parse_lines(lines: list[str], today: date) -> tuple[list[_Entry], list[str]]:
    entries: list[_Entry] = []
    warnings: list[str] = []
    current: _Entry | None = None
    pending: list[str] = []

    for raw in lines:
        line = raw.strip()
        if not line:
            continue

        date_match = _find_date_range(line)
        if date_match:
            if current is not None:
                entries.append(current)
                current = None

            start_token = date_match.group("start")
            end_token = date_match.group("end")
            start = parse_date_token(start_token)
            end_is_present = bool(
                re.fullmatch(r"(?:present|current|now|ongoing)", end_token, re.IGNORECASE)
            )
            end = None if end_is_present else parse_date_token(end_token)

            if start is None:
                warnings.append(
                    f"Could not interpret a start date ('{start_token}'); "
                    "its duration was skipped."
                )
            if not end_is_present and end is None:
                warnings.append(
                    f"Could not interpret an end date ('{end_token}'); "
                    "its duration was skipped."
                )

            start_display = _format_date(
                (start[0], start[1]) if start else None,
                start[2] if start else False,
            )
            end_display = (
                "present"
                if end_is_present
                else _format_date((end[0], end[1]) if end else None, end[2] if end else False)
            )

            parts: list[str] = list(pending)
            pending = []
            before = clean_piece(line[: date_match.start()]).rstrip(" ([")
            after = clean_piece(line[date_match.end() :])
            after = after.lstrip(" )]").lstrip("|·•,; ").strip()
            if before:
                parts.append(before)
            if after:
                parts.append(after)

            preview_title, preview_company, _ = _assign_title_company(parts)
            header_needs = 0
            if not parts:
                header_needs = 2
            elif not preview_title or not preview_company:
                header_needs = 1

            current = _Entry(
                start=(start[0], start[1]) if start else None,
                start_year_only=start[2] if start else False,
                end=(end[0], end[1]) if end else None,
                end_year_only=end[2] if end else False,
                end_is_present=end_is_present,
                start_display=start_display,
                end_display=end_display,
                header_parts=parts,
                header_needs=header_needs,
            )
            continue

        if is_bullet(line):
            if current is None:
                pending = []
                continue
            if pending:
                current.highlights.extend(pending)
                pending = []
            current.highlights.append(strip_bullet(line))
            continue

        if current is None:
            if _looks_headerish(line):
                pending.append(line)
                if len(pending) > 3:
                    pending.pop(0)
            continue

        if (
            current.header_needs > 0
            and not current.highlights
            and _looks_headerish(line)
        ):
            current.header_parts.append(line)
            current.header_needs -= 1
            continue

        if _looks_headerish(line):
            pending.append(line)
            if len(pending) > 2:
                current.highlights.append(pending.pop(0))
            continue

        if pending:
            current.highlights.extend(pending)
            pending = []
        current.highlights.append(line)

    if current is not None:
        if pending:
            current.highlights.extend(pending)
        entries.append(current)

    return entries, warnings


def _total_months(entries: list[_Entry]) -> int:
    intervals = [
        (entry.start_index, entry.end_index)
        for entry in entries
        if entry.start_index is not None
        and entry.end_index is not None
        and entry.end_index >= entry.start_index
    ]
    if not intervals:
        return 0

    intervals.sort()
    total = 0
    current_start, current_end = intervals[0]
    for start, end in intervals[1:]:
        if start <= current_end:
            current_end = max(current_end, end)
        else:
            total += current_end - current_start
            current_start, current_end = start, end
    total += current_end - current_start
    return max(total, 0)


def extract_experience(
    sections: ResumeSections, text: str, today: date | None = None
) -> ExperienceResult:
    today = today or date.today()
    entries, warnings = _parse_lines(sections.get("experience"), today)
    inferred = False

    if not entries:
        excluded = {
            "education",
            "skills",
            "certifications",
            "awards",
            "publications",
            "languages",
            "interests",
            "references",
            "contact",
            "projects",
        }
        fallback_lines = list(sections.preamble)
        for section, lines in sections.by_name.items():
            if section not in excluded:
                fallback_lines.extend(lines)
        fallback_entries, fallback_warnings = _parse_lines(fallback_lines, today)
        filtered_fallback: list[_Entry] = []
        for entry in fallback_entries:
            title, company, _ = _assign_title_company(entry.header_parts)
            entry.title = title
            entry.company = company
            if title and has_title_keyword(title):
                filtered_fallback.append(entry)
        fallback_entries = filtered_fallback
        if fallback_entries:
            entries = fallback_entries
            warnings.extend(fallback_warnings)
            inferred = True

    if inferred:
        warnings.append(
            "Work history was inferred from date ranges because no dated "
            "Experience section was found."
        )
    if not entries:
        warnings.append("No dated work experience entries were detected.")

    finalized = [_finalize_entry(entry, today) for entry in entries]
    return ExperienceResult(
        entries=finalized,
        total_months=_total_months(entries),
        warnings=warnings,
    )
