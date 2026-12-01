"""FastAPI entrypoint for the CV Insight Extractor."""

from __future__ import annotations

import logging

from fastapi import FastAPI, File, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.errors import APIError
from app.schemas import CVAnalysis
from app.services.analyzer import analyze_upload
from app.ui import UI_HTML

logger = logging.getLogger("cv_insight_extractor")

app = FastAPI(
    title="CV Insight Extractor",
    version="1.0.0",
    description=(
        "Upload a resume (PDF, DOCX, or TXT) and get structured skills, work "
        "experience, contact details, and education. Non-resume uploads are "
        "rejected with a structured 422 response."
    ),
)


def _safe_filename(raw: str | None) -> str:
    name = (raw or "upload").replace("\\", "/").rsplit("/", 1)[-1].strip()
    return (name or "upload")[:180]


@app.get("/", include_in_schema=False)
def ui() -> HTMLResponse:
    return HTMLResponse(UI_HTML)


@app.get("/api", tags=["meta"])
def root() -> dict[str, str]:
    return {
        "service": "cv-insight-extractor",
        "version": app.version,
        "docs": "/docs",
        "ui": "/",
    }


@app.get("/health", tags=["meta"])
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post(
    "/api/v1/extract",
    response_model=CVAnalysis,
    tags=["resumes"],
    summary="Extract skills and work experience from a resume",
    responses={
        400: {"description": "Empty upload"},
        413: {"description": "File too large"},
        415: {"description": "Unsupported or invalid file type"},
        422: {"description": "Not a resume, or the document could not be parsed"},
    },
)
async def extract_cv(file: UploadFile = File(...)) -> CVAnalysis:
    filename = _safe_filename(file.filename)

    try:
        data = await file.read(settings.max_upload_bytes + 1)
    finally:
        await file.close()

    if len(data) > settings.max_upload_bytes:
        raise APIError(
            413,
            "file_too_large",
            f"The file exceeds the {settings.max_upload_bytes // (1024 * 1024)} MB limit.",
            hints=["Compress the PDF or upload a smaller DOCX/TXT version."],
        )
    if not data:
        raise APIError(
            400,
            "empty_file",
            "The uploaded file is empty.",
            hints=["Choose a resume file that contains data."],
        )

    try:
        return await run_in_threadpool(analyze_upload, filename, data)
    except APIError:
        raise
    except Exception as exc:
        logger.exception("Unexpected error while analyzing %s", filename)
        raise APIError(
            500,
            "internal_error",
            "The resume could not be processed due to an internal error.",
            hints=["Try again, or upload a different PDF/DOCX/TXT copy of the resume."],
        ) from exc


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request, exc: RequestValidationError):
    errors = [
        {
            "loc": error.get("loc", []),
            "msg": error.get("msg", "Invalid value"),
            "type": error.get("type", "value_error"),
        }
        for error in exc.errors()
    ]
    return JSONResponse(
        status_code=422,
        content={
            "detail": {
                "code": "invalid_request",
                "message": "The request is missing a required file field or has an invalid value.",
                "errors": errors,
            }
        },
    )


@app.exception_handler(Exception)
async def unhandled_error_handler(request, exc: Exception):
    logger.exception("Unhandled error for %s", request.url.path)
    return JSONResponse(
        status_code=500,
        content={
            "detail": {
                "code": "internal_error",
                "message": "An unexpected error occurred.",
            }
        },
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=False)
