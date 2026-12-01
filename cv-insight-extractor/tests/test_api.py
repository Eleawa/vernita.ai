"""API-level tests."""

from __future__ import annotations

import pytest

from tests.helpers import (
    COVER_LETTER_TEXT,
    ESSAY_TEXT,
    INVOICE_TEXT,
    JOB_POSTING_TEXT,
    RECIPE_TEXT,
    RESUME_TEXT,
    make_blank_pdf,
    make_docx,
    make_encrypted_pdf,
    make_fake_docx,
    make_pdf,
    upload,
)


def test_root_ui_and_health(client):
    ui_response = client.get("/")
    assert ui_response.status_code == 200
    assert "text/html" in ui_response.headers["content-type"]
    assert "CV Insight Extractor" in ui_response.text
    assert "/api/v1/extract" in ui_response.text
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/api").json()["service"] == "cv-insight-extractor"


def test_extract_txt_resume(client):
    response = upload(client, "jane_doe.txt", RESUME_TEXT.encode("utf-8"), "text/plain")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["is_resume"] is True
    assert body["resume_confidence"] >= 0.42
    assert body["document"]["format"] == "txt"
    assert body["document"]["filename"] == "jane_doe.txt"
    assert body["document"]["word_count"] > 50

    assert body["contact"]["name"] == "Jane Doe"
    assert body["contact"]["email"] == "jane.doe@example.com"
    assert "linkedin.com/in/janedoe" in body["contact"]["links"]
    assert body["summary"].startswith("Backend engineer")

    skill_names = {skill["name"] for skill in body["skills"]}
    assert {"Python", "FastAPI", "PostgreSQL", "Docker", "AWS", "React"} <= skill_names
    assert all(skill["category"] for skill in body["skills"])

    assert len(body["experience"]) == 2
    first, second = body["experience"]
    assert first["title"] == "Senior Software Engineer"
    assert first["company"] == "Acme Technologies"
    assert first["location"] == "San Francisco, CA"
    assert first["start_date"] == "2021-01"
    assert first["end_date"] == "present"
    assert first["duration_months"] > 0
    assert any("Kubernetes" in item for item in first["highlights"])

    assert second["title"] == "Software Engineer"
    assert second["company"] == "Beta Labs"
    assert second["location"] == "Remote"
    assert second["start_date"] == "2018-06"
    assert second["end_date"] == "2020-12"

    assert body["total_experience_months"] > 0
    assert body["total_experience_years"] > 0
    assert body["education"]
    assert body["education"][0]["year"] == 2016


def test_extract_docx_resume(client):
    response = upload(
        client,
        "jane_doe.docx",
        make_docx(RESUME_TEXT),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["document"]["format"] == "docx"
    assert body["document"]["pages"] is None
    assert body["contact"]["email"] == "jane.doe@example.com"
    assert body["experience"][0]["company"] == "Acme Technologies"


def test_extract_pdf_resume(client):
    response = upload(client, "jane_doe.pdf", make_pdf(RESUME_TEXT), "application/pdf")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["document"]["format"] == "pdf"
    assert body["document"]["pages"] == 1
    assert body["contact"]["email"] == "jane.doe@example.com"
    assert body["experience"][0]["title"] == "Senior Software Engineer"
    assert body["experience"][1]["company"] == "Beta Labs"


@pytest.mark.parametrize(
    ("filename", "text", "expected_type"),
    [
        ("recipe.txt", RECIPE_TEXT, "recipe"),
        ("cover_letter.txt", COVER_LETTER_TEXT, "cover_letter"),
        ("job.txt", JOB_POSTING_TEXT, "job_posting"),
        ("invoice.txt", INVOICE_TEXT, "invoice"),
        ("essay.txt", ESSAY_TEXT, None),
    ],
)
def test_rejects_non_resume_text(client, filename, text, expected_type):
    response = upload(client, filename, text.encode("utf-8"), "text/plain")
    assert response.status_code == 422, response.text

    detail = response.json()["detail"]
    assert detail["code"] == "not_a_resume"
    assert detail["detected_type"] == expected_type
    assert detail["resume_confidence"] < 0.42
    assert detail["reasons"]
    assert "signals" in detail
    assert detail["signals"]["word_count"] > 0


def test_rejects_non_resume_pdf(client):
    response = upload(client, "recipe.pdf", make_pdf(RECIPE_TEXT), "application/pdf")
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["code"] == "not_a_resume"


def test_empty_file(client):
    response = upload(client, "empty.txt", b"", "text/plain")
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "empty_file"


def test_image_upload_is_rejected(client):
    png = b"\x89PNG\r\n\x1a\n" + b"fakepixels"
    response = upload(client, "resume.png", png, "image/png")
    assert response.status_code == 415
    detail = response.json()["detail"]
    assert detail["code"] == "unsupported_file_type"
    assert detail["hints"]


def test_mislabeled_pdf_is_rejected(client):
    response = upload(client, "resume.pdf", b"plain text pretending to be a pdf", "application/pdf")
    assert response.status_code == 415
    assert response.json()["detail"]["code"] == "invalid_file"


def test_legacy_doc_is_rejected(client):
    ole_header = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64
    response = upload(client, "resume.doc", ole_header, "application/msword")
    assert response.status_code == 415
    assert response.json()["detail"]["code"] == "legacy_doc_unsupported"


def test_unsupported_text_extension_is_rejected(client):
    response = upload(client, "resume.md", RESUME_TEXT.encode("utf-8"), "text/markdown")
    assert response.status_code == 415
    assert response.json()["detail"]["code"] == "unsupported_file_type"


def test_corrupt_docx_is_rejected(client):
    response = upload(
        client,
        "resume.docx",
        make_fake_docx(),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "corrupt_document"


def test_blank_pdf_reports_no_extractable_text(client):
    response = upload(client, "scanned.pdf", make_blank_pdf(), "application/pdf")
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["code"] == "no_extractable_text"
    assert detail["hints"]


def test_encrypted_pdf_is_rejected(client):
    response = upload(client, "locked.pdf", make_encrypted_pdf(), "application/pdf")
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "encrypted_pdf"


def test_corrupt_pdf_is_rejected(client):
    response = upload(client, "broken.pdf", b"%PDF-1.4\nthis is not a real pdf", "application/pdf")
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "corrupt_document"


def test_missing_file_field(client):
    response = client.post("/api/v1/extract", files={})
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "invalid_request"


def test_uppercase_extension(client):
    response = upload(client, "RESUME.TXT", RESUME_TEXT.encode("utf-8"), "text/plain")
    assert response.status_code == 200
    assert response.json()["document"]["format"] == "txt"


def test_utf16_text_file(client):
    response = upload(
        client,
        "resume_utf16.txt",
        RESUME_TEXT.encode("utf-16"),
        "text/plain",
    )
    assert response.status_code == 200, response.text
    assert response.json()["contact"]["email"] == "jane.doe@example.com"


def test_filename_is_sanitized(client):
    response = upload(
        client,
        "../../private/jane.txt",
        RESUME_TEXT.encode("utf-8"),
        "text/plain",
    )
    assert response.status_code == 200
    assert response.json()["document"]["filename"] == "jane.txt"


def test_file_size_limit(client):
    oversized = b"a" * (8 * 1024 * 1024 + 1)
    response = upload(client, "huge.txt", oversized, "text/plain")
    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "file_too_large"


def test_openapi_schema_is_generated(client):
    response = client.get("/openapi.json")
    assert response.status_code == 200, response.text
    schema = response.json()
    assert schema["openapi"].startswith("3.")
    paths = schema["paths"]
    assert "/api/v1/extract" in paths
    assert "/health" in paths
    assert "/api" in paths
    assert schema["info"]["title"] == "CV Insight Extractor"
    extract = paths["/api/v1/extract"]["post"]
    assert "requestBody" in extract
    assert "responses" in extract
