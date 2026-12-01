"""End-to-end API, CV extractor bridge, voice turn, cancel, and report tests."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app
from app.schemas import TranscriptResult, WordTimestamp
from app.storage import Storage

EXAMPLE_RESUME = Path("/home/loq/vernita/cv-insight-extractor/examples/resume.txt")
EXAMPLE_NOT_RESUME = Path("/home/loq/vernita/cv-insight-extractor/examples/not-a-resume.txt")


class FakeLFM3:
    """Deterministic fake LFM3-Omni-2B client exercising every schema path."""

    def __init__(self) -> None:
        self.turn_counter = 0
        self.seen_system_prompts: list[str] = []
        self.tts_calls: list[str] = []

    async def health(self) -> dict:
        return {"reachable": True, "url": "http://fake", "model_id": "fake-lfm3"}

    async def synthesize_speech(self, text: str, *, voice: str = "female") -> bytes:
        self.tts_calls.append(text)
        # Minimal valid 44-byte silent WAV header
        return (
            b"RIFF$\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00"
            b"\x80>\x00\x00\x00}\x00\x00\x02\x00\x10\x00data\x00\x00\x00\x00"
        )

    async def chat_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema_name: str,
        json_schema=None,
        temperature: float = 0.0,
        max_tokens: int = 512,
    ) -> dict:
        if schema_name != "question_plan":
            self.seen_system_prompts.append(system_prompt)

        if schema_name == "question_plan":
            return {
                "items": [
                    {
                        "competency": "Kubernetes migration",
                        "angle": "billing platform migration at Acme Technologies: rollout tradeoffs",
                        "priority": "high",
                    },
                    {
                        "competency": "API performance",
                        "angle": "FastAPI service latency optimization and database indexing",
                        "priority": "high",
                    },
                    {
                        "competency": "Collaboration",
                        "angle": "cross-team reliability incident ownership",
                        "priority": "medium",
                    },
                ]
            }

        if schema_name == "opening_turn":
            return {
                "acknowledgment": "Welcome Jane, thank you for joining today.",
                "transition": "Let's start with an easy warm-up grounded in your resume.",
                "question": "Walk me through your role leading the billing platform migration to Kubernetes at Acme Technologies?",
                "justification": "PRIVATE_OPENING_NOTE",
            }

        if schema_name == "answer_evaluation":
            self.turn_counter += 1
            needs_fu = self.turn_counter == 1  # Trigger 1 followup on first answer
            return {
                "relevance": 4,
                "structure": 4,
                "depth": 3 if needs_fu else 5,
                "evidence": 3 if needs_fu else 4,
                "clarity": 4,
                "demonstrated_level": "basic" if needs_fu else "advanced",
                "strengths": ["Grounded in real billing migration context"],
                "gaps": ["Missing rollback strategy metrics"] if needs_fu else [],
                "needs_followup": needs_fu,
                "followup_reason": "Probe rollback safeguards during cutover." if needs_fu else "",
            }

        if schema_name == "interviewer_turn":
            if "ACTION = END" in user_prompt:
                return {
                    "acknowledgment": "Thank you for sharing those examples.",
                    "transition": "That concludes our interview today.",
                    "question": "",
                    "justification": "PRIVATE_END_NOTE",
                }
            if "ACTION = FOLLOWUP" in user_prompt:
                return {
                    "acknowledgment": "Understood, thanks for that overview.",
                    "transition": "Let's dig into rollout safety a bit more.",
                    "question": "What rollback safeguards protected live billing traffic during the Kubernetes cutover?",
                    "justification": "PRIVATE_FOLLOWUP_NOTE",
                }
            return {
                "acknowledgment": "Thank you for explaining those safeguards.",
                "transition": "Let's shift to API latency and database performance.",
                "question": f"How did you diagnose and optimize slow FastAPI endpoints and PostgreSQL queries in production ({self.turn_counter})?",
                "justification": "PRIVATE_NEXT_NOTE",
            }

        if schema_name == "better_answer":
            return {
                "better_answer": "Explain the canary rollout stages, automated health-check gates, and exact deployment time reduction metrics from 45m to 18m."
            }

        if schema_name == "overall_report":
            return {
                "summary": "Jane demonstrated solid backend engineering fundamentals with strong cloud migration experience.",
                "top_improvements": [
                    "Quantify rollback SLAs and failure recovery metrics earlier.",
                    "Break down database query plans with concrete before/after timings.",
                    "Reduce filler words during complex architectural explanations.",
                ],
                "strengths": [
                    "Clear ownership of Kubernetes infrastructure migrations.",
                    "Structured communication under follow-up probing.",
                ],
            }

        raise AssertionError(f"Unexpected schema_name: {schema_name}")


class FakeParakeetSTT:
    async def transcribe_bytes(self, audio_bytes: bytes) -> TranscriptResult:
        return TranscriptResult(
            text="Um we basically used canary deployments and automated health checks before shifting full traffic.",
            words=[
                WordTimestamp(word="Um", start_s=0.1, end_s=0.3),
                WordTimestamp(word="we", start_s=0.4, end_s=0.55),
                WordTimestamp(word="basically", start_s=0.6, end_s=1.0),
                WordTimestamp(word="used", start_s=1.1, end_s=1.35),
                WordTimestamp(word="canary", start_s=1.4, end_s=1.8),
                WordTimestamp(word="deployments", start_s=4.2, end_s=4.9),  # >2s pause
                WordTimestamp(word="and", start_s=5.0, end_s=5.15),
                WordTimestamp(word="automated", start_s=5.2, end_s=5.7),
                WordTimestamp(word="health", start_s=5.75, end_s=6.0),
                WordTimestamp(word="checks", start_s=6.05, end_s=6.4),
            ],
            duration_s=6.6,
            stt_model="nemo-parakeet-tdt-0.6b-v2",
        )

    def status(self) -> dict:
        return {"loaded": True, "model": "nemo-parakeet-tdt-0.6b-v2", "provider": "CPU"}


def test_full_interview_lifecycle_voice_text_and_report(tmp_path: Path):
    storage = Storage(tmp_path / "vernita.db", tmp_path / "audio")
    fake_llm = FakeLFM3()
    fake_stt = FakeParakeetSTT()
    app = create_app(llm=fake_llm, stt=fake_stt, storage=storage)
    client = TestClient(app)

    # 1. Health & UI
    assert client.get("/health").status_code == 200
    assert "Vernita AI Interviewer" in client.get("/").text

    # 2. Non-resume upload rejected by cv-insight-extractor (422)
    bad = client.post(
        "/api/v1/resumes/extract",
        files={"file": ("recipe.txt", EXAMPLE_NOT_RESUME.read_bytes(), "text/plain")},
    )
    assert bad.status_code == 422
    assert bad.json()["detail"]["code"] == "not_a_resume"

    # 3. Valid resume upload extracted via cv-insight-extractor
    res = client.post(
        "/api/v1/resumes/extract",
        files={"file": ("resume.txt", EXAMPLE_RESUME.read_bytes(), "text/plain")},
    )
    assert res.status_code == 200
    profile = res.json()
    assert profile["candidate_name"] == "Jane Doe"
    assert "Python" in profile["top_skills"]
    resume_id = profile["resume_id"]

    # 4. Start session (2 questions, 10 min duration)
    start = client.post(
        "/api/v1/sessions",
        json={
            "resume_id": resume_id,
            "role": "Senior Backend Engineer",
            "level": "senior",
            "interview_type": "technical",
            "duration_minutes": 10,
            "num_questions": 2,
            "voice": "female",
            "synthesize_audio": True,
        },
    )
    assert start.status_code == 200
    sdata = start.json()
    sid = sdata["session_id"]
    assert len(sdata["plan"]["items"]) == 2
    assert sdata["opening_turn"]["action"] == "OPENING"
    assert sdata["opening_turn"]["audio_url"] is not None
    # Justification MUST NEVER be leaked to candidate or spoken by TTS
    assert sdata["opening_turn"]["debug"] is None
    assert "PRIVATE_OPENING_NOTE" not in sdata["opening_turn"]["text"]
    assert all("PRIVATE_" not in spoken for spoken in fake_llm.tts_calls)

    # Verify audio file endpoint serves WAV
    aud_resp = client.get(sdata["opening_turn"]["audio_url"])
    assert aud_resp.status_code == 200
    assert aud_resp.content.startswith(b"RIFF")

    # 5. Turn 1: Audio answer -> Parakeet STT -> FOLLOWUP action
    t1 = client.post(
        f"/api/v1/sessions/{sid}/answer/audio",
        files={"file": ("ans1.wav", b"RIFFfakewav", "audio/wav")},
        data={"response_latency_s": "1.2", "synthesize_audio": "true"},
    )
    assert t1.status_code == 200
    d1 = t1.json()
    assert d1["action"] == "FOLLOWUP"
    assert d1["followups_used"] == 1
    assert d1["candidate_turn"]["metrics"]["pauses_over_2s"] == 1
    assert d1["candidate_turn"]["metrics"]["total_fillers"] == 2  # um + basically
    assert d1["candidate_turn"]["metrics"]["response_latency_s"] == 1.3  # 1.2 + 0.1 first word
    assert "PRIVATE_FOLLOWUP_NOTE" not in d1["interviewer_turn"]["text"]

    # 6. Turn 2: Text answer -> NEXT action (moves to plan item 1)
    t2 = client.post(
        f"/api/v1/sessions/{sid}/answer/text",
        json={
            "answer_text": "We kept dual-write shadow traffic and automated rollback triggers on 5xx error spikes.",
            "duration_s": 8.0,
            "synthesize_audio": True,
            "include_debug": True,
        },
    )
    assert t2.status_code == 200
    d2 = t2.json()
    assert d2["action"] == "NEXT"
    assert d2["plan_index"] == 1
    assert d2["followups_used"] == 0
    assert d2["debug"]["justification"] == "PRIVATE_NEXT_NOTE"

    # 7. Turn 3: Final text answer -> END action (plan_exhausted)
    t3 = client.post(
        f"/api/v1/sessions/{sid}/answer/text",
        json={
            "answer_text": "We profiled slow SQL queries with EXPLAIN ANALYZE and added composite indexes reducing p99 from 900ms to 70ms.",
            "duration_s": 10.0,
            "synthesize_audio": True,
        },
    )
    assert t3.status_code == 200
    d3 = t3.json()
    assert d3["action"] == "END"
    assert d3["status"] == "completed"
    assert d3["end_reason"] == "plan_exhausted"
    assert d3["interviewer_turn"]["question"] is None

    # Verify static session system prompt was NEVER mutated across all session LLM calls
    assert len(set(fake_llm.seen_system_prompts)) == 1
    assert all("PRIVATE_" not in spoken for spoken in fake_llm.tts_calls)

    # 8. Report generation & missing evaluation backfill test
    # Wipe one stored evaluation directly in SQLite to verify backfill at report time
    with storage._connect() as conn:
        conn.execute(
            "UPDATE turns SET evaluation_json = NULL WHERE session_id = ? AND turn_index = 1",
            (sid,),
        )

    rep_resp = client.get(f"/api/v1/sessions/{sid}/report")
    assert rep_resp.status_code == 200
    rep = rep_resp.json()
    assert rep["evaluations_backfilled"] == 1
    assert len(rep["questions"]) == 3
    assert len(rep["overall"]["top_improvements"]) == 3
    assert len(rep["score_trend"]) == 3
    assert rep["session_metrics"]["total_answers"] == 3
    assert all(q["better_answer"] for q in rep["questions"])

    # Cached report returns immediately without backfilling again
    rep2 = client.get(f"/api/v1/sessions/{sid}/report").json()
    assert rep2["generated_at"] == rep["generated_at"]


def test_user_cancel_ends_session_and_still_produces_report(tmp_path: Path):
    storage = Storage(tmp_path / "vernita.db", tmp_path / "audio")
    app = create_app(llm=FakeLFM3(), stt=FakeParakeetSTT(), storage=storage)
    client = TestClient(app)

    resume_id = client.post(
        "/api/v1/resumes/extract",
        files={"file": ("resume.txt", EXAMPLE_RESUME.read_bytes(), "text/plain")},
    ).json()["resume_id"]

    sid = client.post(
        "/api/v1/sessions",
        json={
            "resume_id": resume_id,
            "role": "Backend Engineer",
            "level": "mid",
            "interview_type": "mixed",
            "duration_minutes": 20,
            "synthesize_audio": False,
        },
    ).json()["session_id"]

    cancel = client.post(f"/api/v1/sessions/{sid}/cancel")
    assert cancel.status_code == 200
    assert cancel.json()["status"] == "cancelled"
    assert cancel.json()["end_reason"] == "user_cancelled"

    # Further answers rejected with 409
    rejected = client.post(
        f"/api/v1/sessions/{sid}/answer/text",
        json={"answer_text": "Too late"},
    )
    assert rejected.status_code == 409

    # Report still works cleanly even with 0 answers
    rep = client.get(f"/api/v1/sessions/{sid}/report")
    assert rep.status_code == 200
    assert len(rep.json()["overall"]["top_improvements"]) == 3
