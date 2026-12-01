"""Unit tests for work-experience extraction."""

from __future__ import annotations

from datetime import date

import pytest

from app.services.experience import (
    extract_experience,
    parse_date_token,
)
from app.services.sections import split_sections

TODAY = date(2026, 11, 4)


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        ("Jan 2021", (2021, 1, False)),
        ("January 2021", (2021, 1, False)),
        ("Sept. 2020", (2020, 9, False)),
        ("01/2020", (2020, 1, False)),
        ("01.2020", (2020, 1, False)),
        ("2020/01", (2020, 1, False)),
        ("2020", (2020, 1, True)),
        ("Jan '21", (2021, 1, False)),
        ("Jan 21", (2021, 1, False)),
        ("not a date", None),
    ],
)
def test_parse_date_token(token, expected):
    assert parse_date_token(token) == expected


def _extract(text: str):
    return extract_experience(split_sections(text), text, today=TODAY)


def test_year_slash_month_range():
    text = """EXPERIENCE
Software Engineer | Acme Corp
2020/01 - 2021/12
- Built APIs.
"""
    result = _extract(text)
    entry = result.entries[0]
    assert entry.start_date == "2020-01"
    assert entry.end_date == "2021-12"
    assert entry.duration_months == 23


def test_title_company_on_separate_lines():
    text = """EXPERIENCE
Senior Software Engineer
Acme Corp
Jan 2021 - Present
- Built APIs in Python.
"""
    result = _extract(text)
    assert len(result.entries) == 1
    entry = result.entries[0]
    assert entry.title == "Senior Software Engineer"
    assert entry.company == "Acme Corp"
    assert entry.start_date == "2021-01"
    assert entry.end_date == "present"
    assert entry.highlights == ["Built APIs in Python."]


def test_company_on_line_after_date():
    text = """EXPERIENCE
Software Engineer
Jan 2021 - Present
Acme Corp
- Built APIs.
"""
    result = _extract(text)
    entry = result.entries[0]
    assert entry.title == "Software Engineer"
    assert entry.company == "Acme Corp"
    assert entry.highlights == ["Built APIs."]


def test_parenthesized_date_line():
    text = """EXPERIENCE
Senior Software Engineer (Jan 2021 - Present)
Acme Corp
- Built APIs.
"""
    result = _extract(text)
    entry = result.entries[0]
    assert entry.title == "Senior Software Engineer"
    assert entry.company == "Acme Corp"
    assert entry.highlights == ["Built APIs."]


def test_date_first_layout():
    text = """EXPERIENCE
Jan 2021 - Present
Senior Software Engineer
Acme Technologies
- Built APIs.
- Led four engineers.
"""
    result = _extract(text)
    entry = result.entries[0]
    assert entry.title == "Senior Software Engineer"
    assert entry.company == "Acme Technologies"
    assert entry.highlights == ["Built APIs.", "Led four engineers."]


def test_pipe_layout_and_location():
    text = """EXPERIENCE
Senior Software Engineer | Acme Technologies | San Francisco, CA
Jan 2021 - Present
- Built APIs.
"""
    result = _extract(text)
    entry = result.entries[0]
    assert entry.title == "Senior Software Engineer"
    assert entry.company == "Acme Technologies"
    assert entry.location == "San Francisco, CA"


def test_title_at_company_with_location_suffix():
    text = """EXPERIENCE
Senior Software Engineer at Acme Technologies, San Francisco, CA
Jan 2021 - Present
- Built APIs.
"""
    result = _extract(text)
    entry = result.entries[0]
    assert entry.title == "Senior Software Engineer"
    assert entry.company == "Acme Technologies"
    assert entry.location == "San Francisco, CA"


def test_company_name_with_period_and_remote_location():
    text = """WORK EXPERIENCE
Acme Inc.
Jan 2021 - Present
Software Engineer
- Built APIs.

Beta Labs, Remote
Jun 2018 - Dec 2020
Software Engineer
- Built dashboards.
"""
    result = _extract(text)
    assert len(result.entries) == 2
    first, second = result.entries
    assert first.company == "Acme Inc."
    assert first.title == "Software Engineer"
    assert second.company == "Beta Labs"
    assert second.location == "Remote"


def test_total_experience_merges_overlaps():
    text = """EXPERIENCE
Acme
Jan 2020 - Dec 2021
Engineer
- One.

Beta
Jun 2021 - Present
Engineer
- Two.
"""
    result = _extract(text)
    assert len(result.entries) == 2
    assert result.entries[0].duration_months == 23
    assert result.entries[1].duration_months == 65
    # Jan 2020 -> Nov 2026, with the overlapping second role counted once.
    assert result.total_months == 82


def test_fallback_without_experience_heading():
    text = """Jane Doe
jane@example.com

Backend engineer with eight years of experience building APIs and services for growing teams.

Senior Software Engineer
Acme Technologies
Jan 2021 - Present
- Built APIs.
- Led four engineers.

Software Engineer
Beta Labs
Jun 2018 - Dec 2020
- Built dashboards.
- Migrated services to AWS.
"""
    result = _extract(text)
    assert [entry.title for entry in result.entries] == [
        "Senior Software Engineer",
        "Software Engineer",
    ]
    assert any("inferred" in warning for warning in result.warnings)


def test_education_dates_are_not_treated_as_work_history():
    text = """Jane Doe
jane@example.com

EDUCATION
BSc Computer Science, University of California, Berkeley
2012 - 2016
"""
    result = _extract(text)
    assert result.entries == []


def test_no_dates_produces_warning():
    text = """EXPERIENCE
Senior Software Engineer
Acme Corp
- Built APIs.
"""
    result = _extract(text)
    assert result.entries == []
    assert any("No dated work experience" in warning for warning in result.warnings)
