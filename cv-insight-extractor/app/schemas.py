"""Pydantic response models."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ContactInfo(BaseModel):
    name: str | None = None
    email: str | None = None
    phone: str | None = None
    links: list[str] = Field(default_factory=list)


class DocumentInfo(BaseModel):
    filename: str
    format: Literal["pdf", "docx", "txt"]
    size_bytes: int
    pages: int | None = None
    word_count: int
    character_count: int


class Skill(BaseModel):
    name: str
    category: str
    mentions: int = 1


class WorkExperience(BaseModel):
    title: str | None = None
    company: str | None = None
    location: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    duration_months: int | None = None
    highlights: list[str] = Field(default_factory=list)


class EducationEntry(BaseModel):
    degree: str
    institution: str | None = None
    year: int | None = None


class CVAnalysis(BaseModel):
    is_resume: bool = True
    resume_confidence: float = Field(ge=0, le=1)
    document: DocumentInfo
    contact: ContactInfo
    summary: str | None = None
    skills: list[Skill]
    experience: list[WorkExperience]
    total_experience_months: int
    total_experience_years: float
    education: list[EducationEntry]
    warnings: list[str] = Field(default_factory=list)
