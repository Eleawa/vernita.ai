"""End-to-end resume analysis orchestration."""

from __future__ import annotations

from app.errors import APIError
from app.schemas import CVAnalysis, DocumentInfo
from app.services.classifier import TYPE_LABELS, assess_resume
from app.services.contact import extract_contact
from app.services.documents import ExtractedDocument, extract_document
from app.services.education import extract_education
from app.services.experience import extract_experience
from app.services.sections import ResumeSections, split_sections
from app.services.skills import extract_skills
from app.services.text import count_words


def _extract_summary(sections: ResumeSections) -> str | None:
    if not sections.has("summary"):
        return None
    lines = [line.strip() for line in sections.get("summary") if line.strip()]
    if not lines:
        return None
    summary = " ".join(lines)
    if len(summary) > 1200:
        summary = summary[:1197].rsplit(" ", 1)[0].rstrip() + "..."
    return summary


def _dedupe(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result


def analyze_document(document: ExtractedDocument) -> CVAnalysis:
    text = document.text
    word_count = count_words(text)
    sections = split_sections(text)
    contact = extract_contact(text)
    assessment = assess_resume(text, sections, contact, word_count)

    if not assessment.is_resume:
        label = TYPE_LABELS.get(assessment.detected_type or "")
        message = (
            f"This file looks like {label}, not a resume/CV."
            if label
            else "The uploaded file doesn't look like a resume/CV."
        )
        raise APIError(
            422,
            "not_a_resume",
            message,
            hints=[
                "Upload a resume or CV in PDF, DOCX, or TXT format.",
                "A resume normally contains contact details, a work history "
                "with dates, and skills or education sections.",
            ],
            resume_confidence=assessment.confidence,
            detected_type=assessment.detected_type,
            signals=assessment.signals,
            reasons=assessment.reasons,
        )

    skills = extract_skills(text, sections)
    experience = extract_experience(sections, text)
    education = extract_education(sections)
    summary = _extract_summary(sections)

    warnings = list(document.warnings)
    warnings.extend(experience.warnings)
    if not skills:
        warnings.append(
            "No known skills were recognized. The skill list may use niche "
            "tools or a different language."
        )
    if not contact.email and not contact.phone:
        warnings.append("No email address or phone number was detected.")
    warnings = _dedupe(warnings)

    return CVAnalysis(
        is_resume=True,
        resume_confidence=assessment.confidence,
        document=DocumentInfo(
            filename=document.filename,
            format=document.format,
            size_bytes=document.size_bytes,
            pages=document.pages,
            word_count=word_count,
            character_count=len(text),
        ),
        contact=contact,
        summary=summary,
        skills=skills,
        experience=experience.entries,
        total_experience_months=experience.total_months,
        total_experience_years=round(experience.total_months / 12, 1),
        education=education,
        warnings=warnings,
    )


def analyze_upload(filename: str, data: bytes) -> CVAnalysis:
    document = extract_document(filename, data)
    return analyze_document(document)
