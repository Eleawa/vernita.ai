"""Shared test fixtures and document builders."""

from __future__ import annotations

import io
import zipfile

from docx import Document
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

RESUME_TEXT = """Jane Doe
Senior Software Engineer
jane.doe@example.com | +1 (415) 555-0198 | linkedin.com/in/janedoe | github.com/janedoe

SUMMARY
Backend engineer with eight years of experience designing APIs, data pipelines, and cloud infrastructure for high-growth teams.

SKILLS
Python, TypeScript, JavaScript, FastAPI, Django, React, PostgreSQL, Redis, Docker, Kubernetes, AWS, Terraform, Git, CI/CD, Agile

EXPERIENCE
Senior Software Engineer | Acme Technologies | San Francisco, CA
Jan 2021 - Present
- Led migration of the billing platform to Kubernetes, cutting infrastructure costs by 32%.
- Built high-throughput REST APIs in Python and FastAPI serving 12M requests/day.
- Mentored four engineers and introduced trunk-based development.

Software Engineer | Beta Labs | Remote
Jun 2018 - Dec 2020
- Designed ETL pipelines with Airflow and PostgreSQL processing 2TB per day.
- Developed React dashboards used by 500+ internal customers.
- Automated deployments with Docker, GitHub Actions, and Terraform.

EDUCATION
BSc Computer Science, University of California, Berkeley
2012 - 2016

CERTIFICATIONS
AWS Certified Solutions Architect - Associate
"""

COVER_LETTER_TEXT = """Dear Hiring Manager,

I am writing to apply for the Senior Software Engineer position at your company. With over seven years of experience building web applications in Python and React, I believe I would be a strong addition to your team.

In my current role at Acme Corp, I led the migration of our billing platform to Kubernetes and mentored four engineers. I have also built REST APIs and data pipelines used by millions of customers.

I would welcome the opportunity to discuss how my experience can help your team. Thank you for your time and consideration.

Sincerely,
John Smith
john.smith@example.com
+1 415 555 0100
"""

RECIPE_TEXT = """Grandma's Banana Bread
Prep time: 15 minutes
Cook time: 60 minutes
Serves 8

Ingredients
3 ripe bananas
1/2 cup melted butter
1 teaspoon baking soda
1 1/2 cups flour

Instructions
1. Preheat the oven to 350 degrees.
2. Mash the bananas and mix in the butter.
3. Bake for 60 minutes.
"""

JOB_POSTING_TEXT = """Senior Backend Engineer
We are looking for an experienced backend engineer to join our platform team.

What you'll do
- Design and build scalable APIs in Python
- Own services running on AWS and Kubernetes
- Partner with product and design teams

Requirements
- 5+ years of software engineering experience
- Strong knowledge of PostgreSQL and Redis
- Experience with Docker and CI/CD

Benefits
- Competitive salary range
- Health insurance
We are an equal opportunity employer. Apply now at jobs@example.com.
"""

INVOICE_TEXT = """INVOICE
Invoice #: 1042
Bill To: Acme Inc.
Date: 2026-01-15
Due Date: 2026-02-15

Design services .......... $1,200.00
Subtotal ................. $1,200.00
Tax ...................... $96.00
Total Due ................ $1,296.00
Payment terms: Net 30
"""

ESSAY_TEXT = """The History of Computing

The history of computing spans many decades and includes contributions from mathematicians, engineers, and inventors around the world. Early mechanical calculators gave way to programmable machines, and eventually to the electronic computers that define modern life.

During the twentieth century, researchers developed new architectures and programming languages. These advances made computers smaller, faster, and more accessible. The invention of the microprocessor was a turning point, enabling personal computers and later the internet.

Today computing touches nearly every aspect of society. Questions about privacy, access, and automation continue to shape the field.
"""


def upload(client, filename: str, data: bytes, content_type: str = "application/octet-stream"):
    return client.post(
        "/api/v1/extract",
        files={"file": (filename, data, content_type)},
    )


def make_pdf(text: str) -> bytes:
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=letter)
    width, height = letter
    y = height - 50
    for line in text.splitlines():
        if y < 60:
            pdf.showPage()
            y = height - 50
        pdf.drawString(45, y, line[:110])
        y -= 14
    pdf.save()
    return buffer.getvalue()


def make_docx(text: str) -> bytes:
    document = Document()
    for line in text.splitlines():
        document.add_paragraph(line)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def make_blank_pdf() -> bytes:
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def make_encrypted_pdf() -> bytes:
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    writer.encrypt("secret-password")
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def make_fake_docx() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("hello.txt", "this is not a word document")
    return buffer.getvalue()
