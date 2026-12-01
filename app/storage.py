"""SQLite persistence layer for resumes, interview sessions, turns, and reports."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.schemas import (
    AnswerEvaluation,
    AnswerMetrics,
    ExpertiseState,
    InterviewReport,
    QuestionPlan,
    ResumeProfile,
    SessionRecord,
    TurnRecord,
    WordTimestamp,
)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_iso(ts: str) -> datetime:
    dt = datetime.fromisoformat(ts)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


class Storage:
    """Thread-safe SQLite store for Vernita."""

    def __init__(self, db_path: Path, audio_dir: Path) -> None:
        self.db_path = db_path
        self.audio_dir = audio_dir
        self._lock = threading.Lock()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.audio_dir.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS resumes (
                    resume_id TEXT PRIMARY KEY,
                    filename TEXT NOT NULL,
                    profile_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    resume_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    level TEXT NOT NULL,
                    interview_type TEXT NOT NULL,
                    voice TEXT NOT NULL,
                    duration_minutes INTEGER NOT NULL,
                    num_questions INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    end_reason TEXT,
                    system_prompt TEXT NOT NULL,
                    plan_json TEXT NOT NULL,
                    plan_pointer INTEGER NOT NULL,
                    followups_used INTEGER NOT NULL,
                    expertise_json TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    ended_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (resume_id) REFERENCES resumes(resume_id)
                );

                CREATE TABLE IF NOT EXISTS turns (
                    turn_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    turn_index INTEGER NOT NULL,
                    role TEXT NOT NULL,
                    action TEXT,
                    plan_index INTEGER NOT NULL,
                    is_followup INTEGER NOT NULL DEFAULT 0,
                    text TEXT NOT NULL,
                    acknowledgment TEXT,
                    transition TEXT,
                    question TEXT,
                    justification TEXT,
                    audio_filename TEXT,
                    evaluation_json TEXT,
                    metrics_json TEXT,
                    word_timestamps_json TEXT,
                    validation_json TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (session_id) REFERENCES sessions(session_id)
                );

                CREATE INDEX IF NOT EXISTS idx_turns_session_idx
                    ON turns(session_id, turn_index);

                CREATE TABLE IF NOT EXISTS reports (
                    session_id TEXT PRIMARY KEY,
                    report_json TEXT NOT NULL,
                    generated_at TEXT NOT NULL,
                    FOREIGN KEY (session_id) REFERENCES sessions(session_id)
                );
                """
            )

    # ------------------------------------------------------------------
    # Audio file storage
    # ------------------------------------------------------------------

    def save_audio(self, session_id: str, filename: str, wav_bytes: bytes) -> str:
        safe_name = Path(filename).name
        target_dir = self.audio_dir / session_id
        target_dir.mkdir(parents=True, exist_ok=True)
        (target_dir / safe_name).write_bytes(wav_bytes)
        return safe_name

    def get_audio_path(self, session_id: str, filename: str) -> Path | None:
        safe_name = Path(filename).name
        path = (self.audio_dir / session_id / safe_name).resolve()
        root = (self.audio_dir / session_id).resolve()
        if not str(path).startswith(str(root)) or not path.is_file():
            return None
        return path

    # ------------------------------------------------------------------
    # Resumes
    # ------------------------------------------------------------------

    def save_resume(self, profile: ResumeProfile) -> None:
        created_at = profile.created_at or utc_now_iso()
        profile.created_at = created_at
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO resumes (resume_id, filename, profile_json, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (
                    profile.resume_id,
                    profile.filename,
                    profile.model_dump_json(),
                    created_at,
                ),
            )

    def get_resume(self, resume_id: str) -> ResumeProfile | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT profile_json FROM resumes WHERE resume_id = ?", (resume_id,)
            ).fetchone()
        if not row:
            return None
        return ResumeProfile.model_validate_json(row["profile_json"])

    # ------------------------------------------------------------------
    # Sessions
    # ------------------------------------------------------------------

    def create_session(self, session: SessionRecord) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sessions (
                    session_id, resume_id, role, level, interview_type, voice,
                    duration_minutes, num_questions, status, end_reason,
                    system_prompt, plan_json, plan_pointer, followups_used,
                    expertise_json, started_at, ended_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session.session_id,
                    session.resume_id,
                    session.role,
                    session.level,
                    session.interview_type,
                    session.voice,
                    session.duration_minutes,
                    session.num_questions,
                    session.status,
                    session.end_reason,
                    session.system_prompt,
                    session.plan.model_dump_json(),
                    session.plan_pointer,
                    session.followups_used,
                    session.expertise.model_dump_json(),
                    session.started_at,
                    session.ended_at,
                    session.created_at,
                    session.updated_at,
                ),
            )

    def update_session(self, session: SessionRecord) -> None:
        session.updated_at = utc_now_iso()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                UPDATE sessions
                SET status = ?,
                    end_reason = ?,
                    plan_pointer = ?,
                    followups_used = ?,
                    expertise_json = ?,
                    ended_at = ?,
                    updated_at = ?
                WHERE session_id = ?
                """,
                (
                    session.status,
                    session.end_reason,
                    session.plan_pointer,
                    session.followups_used,
                    session.expertise.model_dump_json(),
                    session.ended_at,
                    session.updated_at,
                    session.session_id,
                ),
            )

    def get_session(self, session_id: str) -> SessionRecord | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM sessions WHERE session_id = ?", (session_id,)
            ).fetchone()
        if not row:
            return None
        return self._row_to_session(row)

    def list_sessions(self, limit: int = 50) -> list[SessionRecord]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM sessions ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [self._row_to_session(r) for r in rows]

    @staticmethod
    def _row_to_session(row: sqlite3.Row) -> SessionRecord:
        return SessionRecord(
            session_id=row["session_id"],
            resume_id=row["resume_id"],
            role=row["role"],
            level=row["level"],
            interview_type=row["interview_type"],
            voice=row["voice"],
            duration_minutes=row["duration_minutes"],
            num_questions=row["num_questions"],
            status=row["status"],
            end_reason=row["end_reason"],
            system_prompt=row["system_prompt"],
            plan=QuestionPlan.model_validate_json(row["plan_json"]),
            plan_pointer=row["plan_pointer"],
            followups_used=row["followups_used"],
            expertise=ExpertiseState.model_validate_json(row["expertise_json"]),
            started_at=row["started_at"],
            ended_at=row["ended_at"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    # ------------------------------------------------------------------
    # Turns
    # ------------------------------------------------------------------

    def add_turn(self, turn: TurnRecord) -> TurnRecord:
        created_at = turn.created_at or utc_now_iso()
        turn.created_at = created_at
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO turns (
                    session_id, turn_index, role, action, plan_index, is_followup,
                    text, acknowledgment, transition, question, justification,
                    audio_filename, evaluation_json, metrics_json,
                    word_timestamps_json, validation_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    turn.session_id,
                    turn.turn_index,
                    turn.role,
                    turn.action,
                    turn.plan_index,
                    1 if turn.is_followup else 0,
                    turn.text,
                    turn.acknowledgment,
                    turn.transition,
                    turn.question,
                    turn.justification,
                    turn.audio_filename,
                    turn.evaluation.model_dump_json() if turn.evaluation else None,
                    turn.metrics.model_dump_json() if turn.metrics else None,
                    json.dumps([w.model_dump() for w in turn.word_timestamps]),
                    json.dumps(turn.validation_meta),
                    created_at,
                ),
            )
            turn.turn_id = int(cur.lastrowid)
        return turn

    def update_turn_evaluation(
        self, turn_id: int, evaluation: AnswerEvaluation
    ) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE turns SET evaluation_json = ? WHERE turn_id = ?",
                (evaluation.model_dump_json(), turn_id),
            )

    def get_turns(self, session_id: str) -> list[TurnRecord]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM turns WHERE session_id = ? ORDER BY turn_index ASC",
                (session_id,),
            ).fetchall()
        return [self._row_to_turn(r) for r in rows]

    @staticmethod
    def _row_to_turn(row: sqlite3.Row) -> TurnRecord:
        eval_obj = (
            AnswerEvaluation.model_validate_json(row["evaluation_json"])
            if row["evaluation_json"]
            else None
        )
        metrics_obj = (
            AnswerMetrics.model_validate_json(row["metrics_json"])
            if row["metrics_json"]
            else None
        )
        words_raw = json.loads(row["word_timestamps_json"] or "[]")
        words = [WordTimestamp.model_validate(w) for w in words_raw]
        val_meta: dict[str, Any] = json.loads(row["validation_json"] or "{}")
        return TurnRecord(
            turn_id=row["turn_id"],
            session_id=row["session_id"],
            turn_index=row["turn_index"],
            role=row["role"],
            action=row["action"],
            plan_index=row["plan_index"],
            is_followup=bool(row["is_followup"]),
            text=row["text"],
            acknowledgment=row["acknowledgment"],
            transition=row["transition"],
            question=row["question"],
            justification=row["justification"],
            audio_filename=row["audio_filename"],
            evaluation=eval_obj,
            metrics=metrics_obj,
            word_timestamps=words,
            validation_meta=val_meta,
            created_at=row["created_at"],
        )

    # ------------------------------------------------------------------
    # Reports
    # ------------------------------------------------------------------

    def save_report(self, report: InterviewReport) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO reports (session_id, report_json, generated_at)
                VALUES (?, ?, ?)
                """,
                (report.session_id, report.model_dump_json(), report.generated_at),
            )

    def get_report(self, session_id: str) -> InterviewReport | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT report_json FROM reports WHERE session_id = ?", (session_id,)
            ).fetchone()
        if not row:
            return None
        return InterviewReport.model_validate_json(row["report_json"])

    def delete_report(self, session_id: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM reports WHERE session_id = ?", (session_id,))
