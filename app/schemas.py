"""Pydantic data models for Vernita AI Interviewer."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

RoleLevel = Literal["junior", "mid", "senior"]
InterviewType = Literal["technical", "behavioral", "system_design", "mixed"]
DemonstratedLevel = Literal["novice", "basic", "advanced", "expert"]
PriorityLevel = Literal["high", "medium", "low"]
TurnAction = Literal["OPENING", "FOLLOWUP", "NEXT", "END"]
SessionStatus = Literal["active", "completed", "cancelled"]
EndReason = Literal["plan_exhausted", "duration_elapsed", "user_cancelled"]
VoiceOption = Literal["female", "male"]


# ---------------------------------------------------------------------------
# Resume Summary (bridged from cv-insight-extractor)
# ---------------------------------------------------------------------------


class ResumeRoleSummary(BaseModel):
    title: str | None = None
    company: str | None = None
    dates: str | None = None
    duration_months: int | None = None
    highlights: list[str] = Field(default_factory=list)


class ResumeProfile(BaseModel):
    resume_id: str
    filename: str
    candidate_name: str | None = None
    total_experience_years: float = 0.0
    summary: str | None = None
    top_skills: list[str] = Field(default_factory=list)
    skills_by_category: dict[str, list[str]] = Field(default_factory=dict)
    roles: list[ResumeRoleSummary] = Field(default_factory=list)
    education: list[str] = Field(default_factory=list)
    compact_text: str = ""
    raw_analysis: dict[str, Any] = Field(default_factory=dict)
    created_at: str = ""


# ---------------------------------------------------------------------------
# Question Plan
# ---------------------------------------------------------------------------


class PlanItem(BaseModel):
    competency: str
    angle: str
    priority: PriorityLevel = "medium"


class QuestionPlan(BaseModel):
    items: list[PlanItem] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Audio Transcription & Local Speech Metrics
# ---------------------------------------------------------------------------


class WordTimestamp(BaseModel):
    word: str
    start_s: float = Field(ge=0.0)
    end_s: float = Field(ge=0.0)


class TranscriptResult(BaseModel):
    text: str
    words: list[WordTimestamp] = Field(default_factory=list)
    duration_s: float | None = None
    stt_model: str = "nemo-parakeet-tdt-0.6b-v2"


class PauseEvent(BaseModel):
    start_s: float
    end_s: float
    duration_s: float
    after_word: str = ""


class AnswerMetrics(BaseModel):
    word_count: int = 0
    char_count: int = 0
    duration_s: float | None = None
    wpm: float | None = None
    wpm_source: Literal["word_timestamps", "duration_s", "unavailable"] = "unavailable"
    filler_counts: dict[str, int] = Field(default_factory=dict)
    total_fillers: int = 0
    filler_rate_per_100_words: float = 0.0
    pauses_over_2s: int = 0
    pause_events: list[PauseEvent] = Field(default_factory=list)
    longest_pause_s: float = 0.0
    response_latency_s: float | None = None


class SessionMetricsSummary(BaseModel):
    total_answers: int = 0
    total_words: int = 0
    avg_words_per_answer: float = 0.0
    avg_wpm: float | None = None
    total_fillers: int = 0
    filler_counts: dict[str, int] = Field(default_factory=dict)
    avg_fillers_per_answer: float = 0.0
    total_pauses_over_2s: int = 0
    longest_pause_s: float = 0.0
    avg_response_latency_s: float | None = None
    total_speaking_duration_s: float = 0.0


# ---------------------------------------------------------------------------
# Per-Turn Evaluation, Generation & Expertise Profiling
# ---------------------------------------------------------------------------


class AnswerEvaluation(BaseModel):
    relevance: int = Field(ge=1, le=5)
    structure: int = Field(ge=1, le=5)
    depth: int = Field(ge=1, le=5)
    evidence: int = Field(ge=1, le=5)
    clarity: int = Field(ge=1, le=5)
    demonstrated_level: DemonstratedLevel
    strengths: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    needs_followup: bool = False
    followup_reason: str = ""

    @property
    def average_score(self) -> float:
        return round(
            (self.relevance + self.structure + self.depth + self.evidence + self.clarity)
            / 5.0,
            2,
        )


class GeneratedTurn(BaseModel):
    acknowledgment: str = ""
    transition: str = ""
    question: str = ""
    justification: str = ""
    spoken_text: str = ""
    regeneration_count: int = 0
    validation_repairs: list[str] = Field(default_factory=list)
    max_similarity: float = 0.0


class ExpertiseState(BaseModel):
    history: list[DemonstratedLevel] = Field(default_factory=list)
    running_score: float = 1.0
    current_level: DemonstratedLevel = "basic"
    difficulty_hint: DemonstratedLevel = "advanced"
    role_ceiling: DemonstratedLevel = "expert"


# ---------------------------------------------------------------------------
# Session & Turn Records
# ---------------------------------------------------------------------------


class TurnRecord(BaseModel):
    turn_id: int | None = None
    session_id: str
    turn_index: int
    role: Literal["interviewer", "candidate"]
    action: TurnAction | None = None
    plan_index: int = 0
    is_followup: bool = False
    text: str
    acknowledgment: str | None = None
    transition: str | None = None
    question: str | None = None
    justification: str | None = None
    audio_filename: str | None = None
    evaluation: AnswerEvaluation | None = None
    metrics: AnswerMetrics | None = None
    word_timestamps: list[WordTimestamp] = Field(default_factory=list)
    validation_meta: dict[str, Any] = Field(default_factory=dict)
    created_at: str = ""


class SessionRecord(BaseModel):
    session_id: str
    resume_id: str
    role: str
    level: RoleLevel
    interview_type: InterviewType
    voice: VoiceOption = "female"
    duration_minutes: int
    num_questions: int
    status: SessionStatus = "active"
    end_reason: EndReason | None = None
    system_prompt: str
    plan: QuestionPlan
    plan_pointer: int = 0
    followups_used: int = 0
    expertise: ExpertiseState
    started_at: str
    ended_at: str | None = None
    created_at: str
    updated_at: str


# ---------------------------------------------------------------------------
# API Request / Response Schemas
# ---------------------------------------------------------------------------


class CreateSessionRequest(BaseModel):
    resume_id: str
    role: str = Field(..., min_length=2, max_length=120)
    level: RoleLevel = "mid"
    interview_type: InterviewType = "mixed"
    duration_minutes: int = Field(default=15, ge=2, le=120)
    num_questions: int | None = Field(default=None, ge=1, le=20)
    voice: VoiceOption = "female"
    synthesize_audio: bool = True


class TextAnswerRequest(BaseModel):
    answer_text: str = Field(..., min_length=1, max_length=20000)
    duration_s: float | None = Field(default=None, ge=0.0)
    response_latency_s: float | None = Field(default=None, ge=0.0)
    word_timestamps: list[WordTimestamp] = Field(default_factory=list)
    synthesize_audio: bool = True
    include_debug: bool = False


class PublicTurnView(BaseModel):
    turn_index: int
    role: Literal["interviewer", "candidate"]
    action: TurnAction | None = None
    plan_index: int = 0
    is_followup: bool = False
    text: str
    acknowledgment: str | None = None
    transition: str | None = None
    question: str | None = None
    audio_url: str | None = None
    metrics: AnswerMetrics | None = None
    created_at: str
    debug: dict[str, Any] | None = None


class SessionStartResponse(BaseModel):
    session_id: str
    resume_id: str
    role: str
    level: RoleLevel
    interview_type: InterviewType
    voice: VoiceOption
    status: SessionStatus
    duration_minutes: int
    duration_seconds: int
    elapsed_seconds: float
    remaining_seconds: float
    num_questions: int
    plan: QuestionPlan
    opening_turn: PublicTurnView
    debug: dict[str, Any] | None = None


class TurnStepResponse(BaseModel):
    session_id: str
    status: SessionStatus
    end_reason: EndReason | None = None
    action: TurnAction
    plan_index: int
    total_plan_items: int
    followups_used: int
    max_followups: int
    elapsed_seconds: float
    remaining_seconds: float
    duration_seconds: int
    candidate_turn: PublicTurnView
    interviewer_turn: PublicTurnView
    debug: dict[str, Any] | None = None


class SessionDetailResponse(BaseModel):
    session_id: str
    resume_id: str
    candidate_name: str | None = None
    role: str
    level: RoleLevel
    interview_type: InterviewType
    voice: VoiceOption
    status: SessionStatus
    end_reason: EndReason | None = None
    duration_minutes: int
    duration_seconds: int
    elapsed_seconds: float
    remaining_seconds: float
    num_questions: int
    plan_pointer: int
    followups_used: int
    max_followups: int
    plan: QuestionPlan
    turns: list[PublicTurnView]
    debug: dict[str, Any] | None = None


class CancelSessionResponse(BaseModel):
    session_id: str
    status: SessionStatus
    end_reason: EndReason
    elapsed_seconds: float
    message: str


# ---------------------------------------------------------------------------
# Report Schemas
# ---------------------------------------------------------------------------


class QuestionReportItem(BaseModel):
    turn_index: int
    plan_index: int
    competency: str
    angle: str
    is_followup: bool
    question: str
    answer: str
    evaluation: AnswerEvaluation
    metrics: AnswerMetrics
    better_answer: str


class OverallReportSummary(BaseModel):
    summary: str
    top_improvements: list[str] = Field(default_factory=list)
    strengths: list[str] = Field(default_factory=list)


class TrendPoint(BaseModel):
    question_number: int
    turn_index: int
    plan_index: int
    competency: str
    average_score: float
    demonstrated_level: DemonstratedLevel
    level_score: int


class InterviewReport(BaseModel):
    session_id: str
    candidate_name: str | None = None
    role: str
    level: RoleLevel
    interview_type: InterviewType
    status: SessionStatus
    end_reason: EndReason | None = None
    duration_minutes: int
    elapsed_seconds: float
    generated_at: str
    overall_score: float
    dimension_averages: dict[str, float]
    score_trend: list[TrendPoint]
    final_expertise_level: DemonstratedLevel
    final_expertise_score: float
    session_metrics: SessionMetricsSummary
    overall: OverallReportSummary
    questions: list[QuestionReportItem]
    evaluations_backfilled: int = 0
