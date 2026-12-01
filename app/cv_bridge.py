"""Bridge to cv-insight-extractor and compact resume summary builder.

Supports either:
- Calling an external cv-insight-extractor service if CV_EXTRACTOR_URL is set.
- Invoking the local cv-insight-extractor package directly in an isolated worker
  subprocess so its `app.*` namespace never collides with Vernita's `app.*`.
"""

from __future__ import annotations

import json
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

import httpx
from fastapi import HTTPException

from app.config import settings
from app.schemas import ResumeProfile, ResumeRoleSummary
from app.storage import utc_now_iso

_LOCAL_WORKER_CODE = """
import json, sys
from app.errors import APIError
from app.services.analyzer import analyze_upload

filename = sys.argv[1]
data = sys.stdin.buffer.read()
try:
    result = analyze_upload(filename, data)
    sys.stdout.write(json.dumps({"ok": True, "data": result.model_dump()}))
except APIError as exc:
    sys.stdout.write(json.dumps({
        "ok": False,
        "status_code": exc.status_code,
        "detail": exc.detail,
    }))
except Exception as exc:
    sys.stdout.write(json.dumps({
        "ok": False,
        "status_code": 500,
        "detail": {"code": "cv_extraction_failed", "message": str(exc)},
    }))
"""


class CVExtractionError(HTTPException):
    """Propagates structured errors from cv-insight-extractor."""

    def __init__(self, status_code: int, detail: Any) -> None:
        super().__init__(status_code=status_code, detail=detail)


async def extract_resume(
    filename: str,
    data: bytes,
    *,
    extractor_url: str | None = None,
    extractor_dir: Path | None = None,
) -> ResumeProfile:
    """Run cv-insight-extractor on raw uploaded bytes and build a ResumeProfile."""
    url = (extractor_url if extractor_url is not None else settings.cv_extractor_url).strip()
    if url:
        raw = await _extract_via_http(url, filename, data)
    else:
        raw = _extract_via_local_service(
            extractor_dir or settings.cv_extractor_dir, filename, data
        )
    return build_resume_profile(filename=filename, analysis=raw)


async def _extract_via_http(base_url: str, filename: str, data: bytes) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(
            f"{base_url.rstrip('/')}/api/v1/extract",
            files={"file": (filename, data)},
        )
    if resp.status_code >= 400:
        try:
            detail = resp.json().get("detail", resp.text)
        except Exception:
            detail = {"code": "cv_extractor_error", "message": resp.text}
        raise CVExtractionError(resp.status_code, detail)
    return resp.json()


def _extract_via_local_service(
    extractor_dir: Path, filename: str, data: bytes
) -> dict[str, Any]:
    if not (extractor_dir / "app" / "services" / "analyzer.py").is_file():
        raise CVExtractionError(
            500,
            {
                "code": "cv_extractor_missing",
                "message": f"cv-insight-extractor not found at {extractor_dir}",
            },
        )
    proc = subprocess.run(
        [sys.executable, "-c", _LOCAL_WORKER_CODE, filename],
        input=data,
        capture_output=True,
        cwd=str(extractor_dir),
        timeout=30,
        check=False,
    )
    stdout = proc.stdout.decode("utf-8", errors="replace").strip()
    if not stdout:
        stderr = proc.stderr.decode("utf-8", errors="replace").strip()
        raise CVExtractionError(
            500,
            {
                "code": "cv_extractor_crash",
                "message": f"CV extractor failed: {stderr or 'no output'}",
            },
        )
    payload = json.loads(stdout)
    if not payload.get("ok"):
        raise CVExtractionError(
            int(payload.get("status_code", 422)),
            payload.get("detail", {"code": "cv_error", "message": "Extraction failed"}),
        )
    return payload["data"]


def _truncate(text: str, max_chars: int) -> str:
    cleaned = " ".join(text.split())
    if len(cleaned) <= max_chars:
        return cleaned
    return cleaned[: max_chars - 3].rsplit(" ", 1)[0].rstrip(" ,;:") + "..."


def build_resume_profile(
    filename: str,
    analysis: dict[str, Any],
    *,
    resume_id: str | None = None,
) -> ResumeProfile:
    """Convert CVAnalysis dict into a compact ResumeProfile sized for a 2B LLM."""
    contact = analysis.get("contact") or {}
    candidate_name = contact.get("name")
    total_years = float(analysis.get("total_experience_years") or 0.0)
    summary_raw = analysis.get("summary")
    summary = _truncate(summary_raw, 260) if summary_raw else None

    # Skills sorted by mention count descending
    skills_raw = analysis.get("skills") or []
    skills_sorted = sorted(
        skills_raw,
        key=lambda s: (-int(s.get("mentions", 1)), str(s.get("name", ""))),
    )
    top_skills = [str(s["name"]) for s in skills_sorted[:18] if s.get("name")]
    skills_by_cat: dict[str, list[str]] = {}
    for s in skills_sorted:
        name = str(s.get("name") or "").strip()
        cat = str(s.get("category") or "Other").strip()
        if not name:
            continue
        bucket = skills_by_cat.setdefault(cat, [])
        if len(bucket) < 6 and name not in bucket:
            bucket.append(name)

    # Top 4 experience entries, max 3 short highlights each
    roles: list[ResumeRoleSummary] = []
    for entry in (analysis.get("experience") or [])[:4]:
        start = entry.get("start_date") or ""
        end = entry.get("end_date") or ""
        dates = f"{start}–{end}".strip("–") if (start or end) else None
        highlights = [
            _truncate(str(h), 130)
            for h in (entry.get("highlights") or [])[:3]
            if str(h).strip()
        ]
        roles.append(
            ResumeRoleSummary(
                title=entry.get("title"),
                company=entry.get("company"),
                dates=dates,
                duration_months=entry.get("duration_months"),
                highlights=highlights,
            )
        )

    education: list[str] = []
    for edu in (analysis.get("education") or [])[:2]:
        parts = [
            str(edu.get("degree") or "").strip(),
            str(edu.get("institution") or "").strip(),
            str(edu.get("year") or "").strip(),
        ]
        line = ", ".join(p for p in parts if p)
        if line:
            education.append(line)

    compact_lines: list[str] = []
    header_parts = []
    if candidate_name:
        header_parts.append(f"Candidate: {candidate_name}")
    if total_years > 0:
        header_parts.append(f"Experience: {total_years:.1f} yrs")
    if header_parts:
        compact_lines.append(" | ".join(header_parts))
    if summary:
        compact_lines.append(f"Summary: {summary}")
    if top_skills:
        compact_lines.append(f"Skills: {', '.join(top_skills[:14])}")
    if roles:
        compact_lines.append("Roles:")
        for r in roles:
            title_co = " at ".join(p for p in [r.title, r.company] if p) or "Role"
            date_str = f" ({r.dates})" if r.dates else ""
            compact_lines.append(f"- {title_co}{date_str}")
            for h in r.highlights[:2]:
                compact_lines.append(f"  * {h}")
    if education:
        compact_lines.append(f"Education: {'; '.join(education)}")

    compact_text = "\n".join(compact_lines)
    # Hard safety cap for 2B context efficiency (~1200 chars ~= 280-320 tokens)
    if len(compact_text) > 1300:
        compact_text = compact_text[:1297].rstrip() + "..."

    return ResumeProfile(
        resume_id=resume_id or uuid.uuid4().hex[:12],
        filename=filename,
        candidate_name=candidate_name,
        total_experience_years=total_years,
        summary=summary,
        top_skills=top_skills,
        skills_by_category=skills_by_cat,
        roles=roles,
        education=education,
        compact_text=compact_text,
        raw_analysis=analysis,
        created_at=utc_now_iso(),
    )
