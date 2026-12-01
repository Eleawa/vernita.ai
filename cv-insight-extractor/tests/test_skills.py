"""Unit tests for skill matching and section detection."""

from __future__ import annotations

from app.services.sections import classify_header, split_sections
from app.services.skills import extract_skills


def _skills(text: str) -> dict[str, int]:
    sections = split_sections(text)
    return {skill.name: skill.mentions for skill in extract_skills(text, sections)}


def test_javascript_does_not_trigger_java():
    found = _skills("Jane Doe\n\nSKILLS\nJavaScript, TypeScript\n")
    assert "JavaScript" in found
    assert "Java" not in found


def test_ambiguous_skills_require_skills_section():
    body_only = _skills(
        "Jane Doe\n\nEXPERIENCE\nEngineer\n- React to customer requests quickly.\n"
    )
    assert "React" not in body_only

    with_skills = _skills("Jane Doe\n\nSKILLS\nReact, TypeScript\n")
    assert "React" in with_skills


def test_single_letter_skills_only_match_in_skills_context():
    found = _skills(
        "Jane Doe\n\nSUMMARY\nLed R&D projects and a go-to-market strategy.\n"
        "\nSKILLS\nC, R, Go, Python\n"
    )
    assert {"C", "R", "Go", "Python"} <= set(found)


def test_dotnet_is_not_matched_inside_aspnet():
    found = _skills("Jane Doe\n\nSKILLS\nASP.NET\n")
    assert "ASP.NET" in found
    assert ".NET" not in found


def test_nodejs_does_not_trigger_javascript():
    found = _skills("Jane Doe\n\nSKILLS\nNode.js, Express.js\n")
    assert "Node.js" in found
    assert "Express.js" in found
    assert "JavaScript" not in found


def test_inline_skills_header():
    found = _skills("Jane Doe\n\nTechnical Skills: Python, FastAPI, PostgreSQL\n")
    assert {"Python", "FastAPI", "PostgreSQL"} <= set(found)


def test_skill_list_without_header():
    found = _skills(
        "Jane Doe\njane@example.com\n\n"
        "Python, FastAPI, React, PostgreSQL, Docker, AWS\n"
    )
    assert "React" in found


def test_section_headers():
    assert classify_header("TECHNICAL SKILLS")[0] == "skills"
    assert classify_header("Work Experience (cont.)")[0] == "experience"
    assert classify_header("Professional Experience:")[0] == "experience"
    assert classify_header("Skills: Python, Go")[1] == "Python, Go"
    assert classify_header("Experience in building distributed systems") is None


def test_sections_capture_inline_content():
    sections = split_sections("Jane Doe\n\nSkills: Python, Go\n\nEducation\nBSc CS\n")
    assert [line for line in sections.get("skills") if line] == ["Python, Go"]
    assert [line for line in sections.get("education") if line] == ["BSc CS"]
