"""Local question uniqueness / similarity checker (zero extra ML models)."""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass

_STOPWORDS: frozenset[str] = frozenset(
    {
        "a", "an", "and", "are", "as", "at", "be", "been", "by", "can", "could",
        "did", "do", "does", "for", "from", "had", "has", "have", "how", "i",
        "in", "into", "is", "it", "its", "me", "my", "of", "on", "or", "our",
        "please", "should", "so", "tell", "that", "the", "their", "them",
        "there", "these", "they", "this", "through", "to", "us", "walk", "was",
        "we", "were", "what", "when", "where", "which", "who", "why", "will",
        "with", "would", "you", "your",
    }
)

_TOKEN_RE = re.compile(r"[a-z0-9]+")


@dataclass(frozen=True)
class UniquenessResult:
    is_unique: bool
    max_similarity: float
    most_similar_question: str | None
    threshold_used: float


def _normalize(text: str) -> str:
    return " ".join(_TOKEN_RE.findall((text or "").lower()))


def _content_tokens(text: str) -> set[str]:
    tokens = _TOKEN_RE.findall((text or "").lower())
    filtered = {t for t in tokens if t not in _STOPWORDS and len(t) > 1}
    return filtered or set(tokens)


def _char_ngrams(text: str, n: int = 3) -> Counter[str]:
    padded = f" {text} "
    if len(padded) < n:
        return Counter({padded: 1}) if padded.strip() else Counter()
    return Counter(padded[i : i + n] for i in range(len(padded) - n + 1))


def _cosine(c1: Counter[str], c2: Counter[str]) -> float:
    if not c1 or not c2:
        return 0.0
    common = set(c1.keys()) & set(c2.keys())
    dot = sum(c1[k] * c2[k] for k in common)
    n1 = math.sqrt(sum(v * v for v in c1.values()))
    n2 = math.sqrt(sum(v * v for v in c2.values()))
    if n1 == 0.0 or n2 == 0.0:
        return 0.0
    return dot / (n1 * n2)


def question_similarity(q1: str, q2: str) -> float:
    """Hybrid content-word Jaccard + char 3-gram cosine similarity in [0.0, 1.0]."""
    norm1 = _normalize(q1)
    norm2 = _normalize(q2)
    if not norm1 or not norm2:
        return 0.0
    if norm1 == norm2:
        return 1.0

    toks1 = _content_tokens(q1)
    toks2 = _content_tokens(q2)
    union = toks1 | toks2
    jaccard = len(toks1 & toks2) / len(union) if union else 0.0

    char_cos = _cosine(_char_ngrams(norm1, 3), _char_ngrams(norm2, 3))
    return round(0.5 * jaccard + 0.5 * char_cos, 4)


def check_uniqueness(
    candidate_question: str,
    prior_questions: list[str],
    *,
    sim_threshold: float = 0.65,
    is_followup: bool = False,
    parent_question: str | None = None,
    followup_parent_threshold: float = 0.78,
) -> UniquenessResult:
    """Check whether candidate_question is sufficiently distinct from prior questions.

    When is_followup=True, allows slightly higher lexical overlap against the
    immediate parent_question (since both probe the same resume topic), while
    keeping strict sim_threshold against all other prior questions.
    """
    if not prior_questions or not (candidate_question or "").strip():
        return UniquenessResult(
            is_unique=True,
            max_similarity=0.0,
            most_similar_question=None,
            threshold_used=sim_threshold,
        )

    parent_norm = _normalize(parent_question or "")
    max_sim = 0.0
    most_similar: str | None = None
    violated = False
    applied_threshold = sim_threshold

    for prior in prior_questions:
        sim = question_similarity(candidate_question, prior)
        is_parent = is_followup and parent_norm and _normalize(prior) == parent_norm
        thresh = followup_parent_threshold if is_parent else sim_threshold

        if sim > max_sim:
            max_sim = sim
            most_similar = prior
            applied_threshold = thresh

        if sim >= thresh:
            violated = True
            most_similar = prior
            applied_threshold = thresh

    return UniquenessResult(
        is_unique=not violated,
        max_similarity=round(max_sim, 4),
        most_similar_question=most_similar,
        threshold_used=applied_threshold,
    )
