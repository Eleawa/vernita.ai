"""Local (non-LLM) speech and answer delivery metrics."""

from __future__ import annotations

import re

from app.schemas import AnswerMetrics, PauseEvent, SessionMetricsSummary, WordTimestamp

# Multi-word fillers checked before single-word fillers to avoid double counting
MULTI_WORD_FILLERS: tuple[str, ...] = (
    "you know",
    "i mean",
    "sort of",
    "kind of",
)

SINGLE_WORD_FILLERS: tuple[str, ...] = (
    "um",
    "uh",
    "er",
    "erm",
    "hmm",
    "basically",
    "actually",
    "literally",
)

ALL_FILLERS: tuple[str, ...] = MULTI_WORD_FILLERS + SINGLE_WORD_FILLERS

_WORD_RE = re.compile(r"[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*")
_MULTI_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (phrase, re.compile(rf"\b{re.escape(phrase)}\b", re.IGNORECASE))
    for phrase in MULTI_WORD_FILLERS
]
_SINGLE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (word, re.compile(rf"\b{re.escape(word)}\b", re.IGNORECASE))
    for word in SINGLE_WORD_FILLERS
]


def count_fillers(text: str) -> dict[str, int]:
    """Count occurrences of tracked filler phrases and words (non-overlapping)."""
    normalized = " ".join((text or "").lower().replace("’", "'").split())
    if not normalized:
        return {}

    counts: dict[str, int] = {}
    masked = normalized

    for phrase, pattern in _MULTI_PATTERNS:
        matches = pattern.findall(masked)
        if matches:
            counts[phrase] = len(matches)
            masked = pattern.sub(" ", masked)

    for word, pattern in _SINGLE_PATTERNS:
        matches = pattern.findall(masked)
        if matches:
            counts[word] = len(matches)

    return counts


def detect_pauses(
    word_timestamps: list[WordTimestamp], *, pause_threshold_s: float = 2.0
) -> list[PauseEvent]:
    """Find inter-word pauses strictly exceeding pause_threshold_s."""
    if len(word_timestamps) < 2:
        return []

    ordered = sorted(word_timestamps, key=lambda w: (w.start_s, w.end_s))
    pauses: list[PauseEvent] = []
    for prev, curr in zip(ordered, ordered[1:]):
        gap = curr.start_s - prev.end_s
        if gap > pause_threshold_s:
            pauses.append(
                PauseEvent(
                    start_s=round(prev.end_s, 3),
                    end_s=round(curr.start_s, 3),
                    duration_s=round(gap, 3),
                    after_word=prev.word,
                )
            )
    return pauses


def compute_answer_metrics(
    text: str,
    *,
    word_timestamps: list[WordTimestamp] | None = None,
    duration_s: float | None = None,
    response_latency_s: float | None = None,
    pause_threshold_s: float = 2.0,
) -> AnswerMetrics:
    """Compute local metrics for a single candidate answer."""
    cleaned = (text or "").strip()
    words = _WORD_RE.findall(cleaned)
    word_count = len(words)
    char_count = len(cleaned)
    ts = word_timestamps or []

    pauses = detect_pauses(ts, pause_threshold_s=pause_threshold_s)
    longest_pause = max((p.duration_s for p in pauses), default=0.0)

    # WPM: prefer word timestamps span, fall back to supplied duration_s
    wpm: float | None = None
    wpm_source: str = "unavailable"
    effective_duration: float | None = duration_s

    if len(ts) >= 2:
        ordered = sorted(ts, key=lambda w: (w.start_s, w.end_s))
        span = ordered[-1].end_s - ordered[0].start_s
        if span > 0.25:
            effective_words = max(word_count, len(ordered))
            wpm = round((effective_words / span) * 60.0, 1)
            wpm_source = "word_timestamps"
            if effective_duration is None:
                effective_duration = round(span, 3)
    elif len(ts) == 1 and (ts[0].end_s - ts[0].start_s) > 0.1:
        span = ts[0].end_s - ts[0].start_s
        wpm = round((max(word_count, 1) / span) * 60.0, 1)
        wpm_source = "word_timestamps"
        if effective_duration is None:
            effective_duration = round(span, 3)

    if wpm is None and duration_s is not None and duration_s > 0.0 and word_count > 0:
        wpm = round((word_count / duration_s) * 60.0, 1)
        wpm_source = "duration_s"

    filler_counts = count_fillers(cleaned)
    total_fillers = sum(filler_counts.values())
    filler_rate = (
        round((total_fillers / word_count) * 100.0, 2) if word_count > 0 else 0.0
    )

    return AnswerMetrics(
        word_count=word_count,
        char_count=char_count,
        duration_s=round(effective_duration, 3) if effective_duration is not None else None,
        wpm=wpm,
        wpm_source=wpm_source,  # type: ignore[arg-type]
        filler_counts=filler_counts,
        total_fillers=total_fillers,
        filler_rate_per_100_words=filler_rate,
        pauses_over_2s=len(pauses),
        pause_events=pauses,
        longest_pause_s=round(longest_pause, 3),
        response_latency_s=(
            round(response_latency_s, 3) if response_latency_s is not None else None
        ),
    )


def aggregate_session_metrics(
    answers: list[AnswerMetrics],
) -> SessionMetricsSummary:
    """Aggregate per-answer local metrics across an entire interview session."""
    if not answers:
        return SessionMetricsSummary()

    total_answers = len(answers)
    total_words = sum(a.word_count for a in answers)
    avg_words = round(total_words / total_answers, 1)

    wpms = [a.wpm for a in answers if a.wpm is not None]
    avg_wpm = round(sum(wpms) / len(wpms), 1) if wpms else None

    combined_fillers: dict[str, int] = {}
    for a in answers:
        for k, v in a.filler_counts.items():
            combined_fillers[k] = combined_fillers.get(k, 0) + v
    total_fillers = sum(combined_fillers.values())
    avg_fillers = round(total_fillers / total_answers, 2)

    total_pauses = sum(a.pauses_over_2s for a in answers)
    longest_pause = round(max((a.longest_pause_s for a in answers), default=0.0), 3)

    latencies = [
        a.response_latency_s for a in answers if a.response_latency_s is not None
    ]
    avg_latency = round(sum(latencies) / len(latencies), 3) if latencies else None

    total_duration = round(sum(a.duration_s or 0.0 for a in answers), 3)

    return SessionMetricsSummary(
        total_answers=total_answers,
        total_words=total_words,
        avg_words_per_answer=avg_words,
        avg_wpm=avg_wpm,
        total_fillers=total_fillers,
        filler_counts=combined_fillers,
        avg_fillers_per_answer=avg_fillers,
        total_pauses_over_2s=total_pauses,
        longest_pause_s=longest_pause,
        avg_response_latency_s=avg_latency,
        total_speaking_duration_s=total_duration,
    )
