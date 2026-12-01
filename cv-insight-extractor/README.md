# CV Insight Extractor

A small FastAPI service that accepts a resume/CV upload and returns structured
insights: contact details, summary, skills, work experience, education, and total
experience. It also detects when the uploaded document is **not** a resume and
returns a clear, structured error instead of garbage output.

No external API keys, no LLM calls, and no persistence of uploaded files. The
service parses uploads in-process with deterministic heuristics and a curated
skill taxonomy.

## Features

- **Upload formats:** PDF, DOCX, TXT (UTF-8, UTF-16, or Windows-1252)
- **File validation:** content sniffing (not just the extension), size limits,
  encrypted/corrupt/scanned PDF handling
- **Resume detection:** rejects recipes, invoices, cover letters, job postings,
  essays, and other non-resume text with a `422` response
- **Skills:** 240+ skills across languages, frontend, backend, data/ML, databases,
  cloud/DevOps, tools, methodologies, and soft skills
- **Work experience:** title, company, location, start/end dates, duration,
  highlights, and merged total experience (overlapping roles are not double-counted)
- **Extras:** contact info, summary, education, warnings, per-document confidence
- **OpenAPI docs:** interactive Swagger UI at `/docs`

## Quick start

Requires Python 3.10+.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open <http://127.0.0.1:8000/docs> for the interactive API docs.

### Extract a resume

```bash
curl -s -X POST http://127.0.0.1:8000/api/v1/extract \
  -F "file=@examples/resume.txt" | python -m json.tool
```

Truncated response:

```json
{
  "is_resume": true,
  "resume_confidence": 0.85,
  "document": {
    "filename": "resume.txt",
    "format": "txt",
    "size_bytes": 1141,
    "pages": null,
    "word_count": 150,
    "character_count": 1140
  },
  "contact": {
    "name": "Jane Doe",
    "email": "jane.doe@example.com",
    "phone": "+1 (415) 555-0198",
    "links": ["linkedin.com/in/janedoe", "github.com/janedoe"]
  },
  "summary": "Backend engineer with eight years of experience...",
  "skills": [
    {"name": "Python", "category": "Programming Languages", "mentions": 2},
    {"name": "FastAPI", "category": "Backend & APIs", "mentions": 1}
  ],
  "experience": [
    {
      "title": "Senior Software Engineer",
      "company": "Acme Technologies",
      "location": "San Francisco, CA",
      "start_date": "2021-01",
      "end_date": "present",
      "duration_months": 70,
      "highlights": [
        "Led migration of the billing platform to Kubernetes..."
      ]
    }
  ],
  "total_experience_months": 100,
  "total_experience_years": 8.3,
  "education": [
    {
      "degree": "BSc Computer Science",
      "institution": "University of California",
      "year": 2016
    }
  ],
  "warnings": []
}
```

### Non-resume upload

```bash
curl -i -X POST http://127.0.0.1:8000/api/v1/extract \
  -F "file=@examples/not-a-resume.txt"
```

```json
{
  "detail": {
    "code": "not_a_resume",
    "message": "This file looks like a recipe, not a resume/CV.",
    "hints": [
      "Upload a resume or CV in PDF, DOCX, or TXT format.",
      "A resume normally contains contact details, a work history with dates, and skills or education sections."
    ],
    "resume_confidence": 0.0,
    "detected_type": "recipe",
    "signals": {
      "word_count": 53,
      "resume_sections": [],
      "has_email": false,
      "has_phone": false,
      "date_ranges": 0,
      "penalties": {"recipe": 0.4}
    },
    "reasons": [
      "The content looks like a recipe rather than a CV.",
      "No standard CV sections (Experience, Education, Skills) were found."
    ]
  }
}
```

## Error handling

| Status | `code` | Meaning |
| --- | --- | --- |
| `400` | `empty_file` | The upload is zero bytes |
| `413` | `file_too_large` | Exceeds `CV_MAX_UPLOAD_BYTES` (8 MB default) |
| `415` | `unsupported_file_type` | Images, ZIPs, RTF, binaries, unsupported extensions |
| `415` | `legacy_doc_unsupported` | Old `.doc` files; save as `.docx` or PDF |
| `415` | `invalid_file` | Extension/content mismatch (e.g. a `.pdf` that is plain text) |
| `422` | `not_a_resume` | Format is readable, but the content does not look like a CV |
| `422` | `encrypted_pdf` | Password-protected PDF |
| `422` | `no_extractable_text` | Scanned/image-only PDF or empty document |
| `422` | `corrupt_document` | Malformed PDF/DOCX |
| `422` | `invalid_request` | Missing `file` field |
| `500` | `internal_error` | Unexpected processing failure |

Every error body has the same shape: `{"detail": {"code", "message", ...}}`.
The non-resume response also includes confidence, detected document type, the
signals that were checked, and human-readable reasons.

## How it works

1. **Read and validate** the upload in memory, sniff the real format from its
   magic bytes, enforce the size limit, and decode text.
2. **Extract text** with `pypdf` (PDF), `python-docx` (DOCX, including tables and
   text boxes), or a BOM/encoding-aware plain-text decoder.
3. **Normalize** line endings, unicode, page numbers, decorative rules, and noise.
4. **Detect sections** (`EXPERIENCE`, `SKILLS`, `EDUCATION`, etc.), including
   common variants and inline headers such as `Skills: Python, Go`.
5. **Classify** the document using weighted signals: contact info, section
   headings, date ranges, title keywords, bullet density, word count, and
   negative markers for cover letters, invoices, recipes, job posts, and legal
   documents. Below the threshold, the request is rejected with `422`.
6. **Extract skills** by matching a curated taxonomy with word-boundary-safe
   patterns and context-aware handling for ambiguous one-word skills (React, Go,
   R, C, Swift, etc.).
7. **Parse experience** by finding date ranges and nearby title/company/location
   blocks, supporting title-first, date-first, pipe-separated, and
   `Title at Company` layouts. Overlapping roles are merged for the total.
8. **Return** a typed, documented JSON response.

### Why heuristics instead of an LLM?

This is deterministic, fast, private, free to run, and does not send resumes to a
third party. The trade-off is that a heuristic parser will not understand every
possible resume layout. The modules are intentionally separable, so you can swap
`experience.py` or `skills.py` for an LLM-backed implementation while keeping the
API and validation layer unchanged.

## Configuration

Environment variables (set before starting the app):

| Variable | Default | Description |
| --- | --- | --- |
| `CV_MAX_UPLOAD_BYTES` | `8388608` (8 MB) | Maximum upload size |
| `CV_MAX_TEXT_CHARS` | `200000` | Extracted text is truncated beyond this |
| `CV_RESUME_THRESHOLD` | `0.42` | Minimum confidence to accept a document |
| `CV_MAX_HIGHLIGHTS_PER_ROLE` | `30` | Highlight cap per role |

## Tests

```bash
pip install -r requirements-dev.txt
pytest -q
```

The suite covers TXT/DOCX/PDF extraction, non-resume rejection (recipe, cover
letter, job post, invoice, essay), corrupt/encrypted/scanned files, image
uploads, size limits, UTF-16 input, skill-boundary false positives, and multiple
experience layouts.

## Docker

```bash
docker build -t cv-insight-extractor .
docker run --rm -p 8000:8000 cv-insight-extractor
```

## Project layout

```
app/
  main.py                 FastAPI app and upload endpoint
  schemas.py              Pydantic response models
  errors.py               Structured HTTP errors
  config.py               Environment-driven settings
  data/skills.json        Skill taxonomy (extend this to add skills)
  services/
    documents.py          Format detection and PDF/DOCX/TXT text extraction
    sections.py           Resume section heading detection
    contact.py            Name, email, phone, and links
    classifier.py         Resume vs. non-resume scoring
    skills.py             Taxonomy matching
    experience.py         Work-history parsing and durations
    education.py          Best-effort education parsing
    analyzer.py           Orchestration
tests/
examples/
```

## Limitations

- **English-first.** Section headings and date formats are English-oriented.
  Skill names are language-independent, but a non-English CV will often fail the
  resume-section heuristics. Add localized aliases in `sections.py` to support
  another language.
- **No OCR.** Scanned/image-only PDFs return `no_extractable_text`. Upload a
  text-based PDF, DOCX, or TXT instead.
- **DOCX headers/footers are not read.** Content in the document body, tables,
  and text boxes is supported.
- **Heuristic parsing is best-effort.** Unusual layouts, undated roles, or
  multi-column PDFs may lose details. `warnings` in the response flags common
  problems.
- **Dates are approximate.** Year-only ranges are treated as January–December
  for duration calculation. Overlapping roles are merged only for the total, not
  per-entry.
- **No authentication or rate limiting.** Put the service behind your own
  gateway/auth layer if it is exposed publicly.
