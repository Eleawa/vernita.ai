"""Validation and deterministic repair for generated interviewer turns."""

from __future__ import annotations

import re

from app.schemas import PlanItem, TurnAction

# Banned praise words & phrases (word-boundary safe, case-insensitive)
BANNED_PRAISE_PHRASES: tuple[str, ...] = (
    "great",
    "excellent",
    "amazing",
    "perfect",
    "awesome",
    "fantastic",
    "wonderful",
    "good job",
    "well done",
    "nice job",
    "nice work",
    "good answer",
    "great job",
    "brilliant",
    "impressive",
    "superb",
    "outstanding",
    "terrific",
    "love that",
    "loved that",
)

_PRAISE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (phrase, re.compile(rf"\b{re.escape(phrase)}\b", re.IGNORECASE))
    for phrase in BANNED_PRAISE_PHRASES
]

# Closed yes/no question starters forbidden by spec
CLOSED_QUESTION_STARTERS: frozenset[str] = frozenset(
    {
        "is",
        "are",
        "was",
        "were",
        "do",
        "does",
        "did",
        "has",
        "have",
        "had",
        "will",
        # Contracted negative forms of the same starters
        "isn't",
        "aren't",
        "wasn't",
        "weren't",
        "don't",
        "doesn't",
        "didn't",
        "hasn't",
        "haven't",
        "hadn't",
        "won't",
    }
)

_NEUTRAL_ACKNOWLEDGMENTS: tuple[str, ...] = (
    "Thank you for sharing that context.",
    "Understood, thanks for explaining your approach.",
    "Got it, appreciate the detail.",
)

_OPENING_ACKNOWLEDGMENTS: tuple[str, ...] = (
    "Welcome, thank you for joining today.",
)

_CLOSED_REWRITES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"^did\s+you\s+", re.IGNORECASE), "How did you "),
    (re.compile(r"^do\s+you\s+", re.IGNORECASE), "How do you "),
    (re.compile(r"^does\s+", re.IGNORECASE), "How does "),
    (re.compile(r"^have\s+you\s+", re.IGNORECASE), "How have you "),
    (re.compile(r"^has\s+", re.IGNORECASE), "How has "),
    (re.compile(r"^had\s+you\s+", re.IGNORECASE), "How had you "),
    (re.compile(r"^were\s+you\s+", re.IGNORECASE), "What was your role in "),
    (re.compile(r"^was\s+there\s+", re.IGNORECASE), "What "),
    (re.compile(r"^was\s+", re.IGNORECASE), "How was "),
    (re.compile(r"^are\s+there\s+", re.IGNORECASE), "What "),
    (re.compile(r"^are\s+you\s+", re.IGNORECASE), "How are you "),
    (re.compile(r"^is\s+there\s+", re.IGNORECASE), "What "),
    (re.compile(r"^is\s+", re.IGNORECASE), "How is "),
    (re.compile(r"^will\s+you\s+", re.IGNORECASE), "How would you "),
    (re.compile(r"^will\s+", re.IGNORECASE), "How will "),
]


def _word_count(text: str) -> int:
    return len(re.findall(r"[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*", text))


def _first_word(text: str) -> str:
    stripped = text.strip().lstrip("\"'`“‘(-—• ")
    match = re.match(r"([A-Za-z]+(?:'[A-Za-z]+)?)", stripped)
    return match.group(1).lower() if match else ""


def find_praise_words(text: str) -> list[str]:
    found: list[str] = []
    for phrase, pat in _PRAISE_PATTERNS:
        if pat.search(text or ""):
            found.append(phrase)
    return found


def validate_turn(
    acknowledgment: str,
    transition: str,
    question: str,
    *,
    action: TurnAction,
) -> list[str]:
    """Validate generated turn parts; returns a list of rule violations."""
    violations: list[str] = []

    ack = " ".join((acknowledgment or "").split())
    trans = " ".join((transition or "").split())
    q = " ".join((question or "").split())

    # 1. Acknowledgment checks
    if not ack:
        violations.append("acknowledgment must not be empty.")
    else:
        wc = _word_count(ack)
        if wc >= 10:
            violations.append(
                f"acknowledgment must be under 10 words (got {wc} words)."
            )
        if "?" in ack:
            violations.append("acknowledgment must not contain '?'.")
        if not ack.endswith("."):
            violations.append("acknowledgment must end with '.'.")
        praise = find_praise_words(ack)
        if praise:
            violations.append(
                f"acknowledgment must be neutral; remove praise words: {', '.join(praise)}."
            )

    # 2. Transition checks
    if not trans:
        violations.append("transition must not be empty.")
    else:
        if "?" in trans:
            violations.append("transition must not contain '?'.")
        if not trans.endswith("."):
            violations.append("transition must end with '.'.")

    # 3. Question checks
    if action == "END":
        if q:
            violations.append("question must be empty when action is END.")
    else:
        if not q:
            violations.append("question must not be empty.")
        else:
            if not q.endswith("?"):
                violations.append("question must end with '?'.")
            first = _first_word(q)
            if first in CLOSED_QUESTION_STARTERS:
                violations.append(
                    f"question must be open-ended and not start with '{first}'."
                )

    return violations


def _repair_acknowledgment(
    raw: str, *, action: TurnAction
) -> tuple[str, list[str]]:
    repairs: list[str] = []
    ack = " ".join((raw or "").split())

    fallback = (
        _OPENING_ACKNOWLEDGMENTS[0]
        if action == "OPENING"
        else _NEUTRAL_ACKNOWLEDGMENTS[0]
    )

    if not ack:
        return fallback, ["replaced empty acknowledgment with neutral fallback"]

    if "?" in ack:
        ack = ack.replace("?", ".").strip()
        repairs.append("removed '?' from acknowledgment")

    praise = find_praise_words(ack)
    if praise:
        repairs.append(f"replaced praised acknowledgment ({', '.join(praise)}) with neutral fallback")
        return fallback, repairs

    # Trim to strictly under 10 words
    tokens = ack.split()
    if _word_count(ack) >= 10:
        kept: list[str] = []
        for tok in tokens:
            candidate = " ".join([*kept, tok])
            if _word_count(candidate) >= 10:
                break
            kept.append(tok)
        ack = " ".join(kept).rstrip(" ,;:-!")
        repairs.append("trimmed acknowledgment under 10 words")

    if not ack or _word_count(ack) == 0:
        return fallback, [*repairs, "used neutral acknowledgment fallback"]

    if not ack.endswith("."):
        ack = ack.rstrip("!;:,. ") + "."
        repairs.append("appended '.' to acknowledgment")

    # Final safety verification
    if _word_count(ack) >= 10 or "?" in ack or find_praise_words(ack) or not ack.endswith("."):
        return fallback, [*repairs, "applied final neutral acknowledgment fallback"]

    return ack, repairs


def _repair_transition(
    raw: str, *, action: TurnAction, plan_item: PlanItem
) -> tuple[str, list[str]]:
    repairs: list[str] = []
    trans = " ".join((raw or "").split())

    fallbacks: dict[TurnAction, str] = {
        "OPENING": f"Let's begin with a brief warm-up on {plan_item.competency.lower()}.",
        "FOLLOWUP": "Let's explore one part of that a bit further.",
        "NEXT": f"Let's move on to {plan_item.competency.lower()}.",
        "END": "Thank you for your time today; that concludes our interview.",
    }

    if not trans:
        return fallbacks[action], ["replaced empty transition with fallback"]

    if "?" in trans:
        trans = trans.replace("?", ".").strip()
        repairs.append("removed '?' from transition")

    if not trans.endswith("."):
        trans = trans.rstrip("!;:,. ") + "."
        repairs.append("appended '.' to transition")

    if not trans or trans == ".":
        return fallbacks[action], [*repairs, "used fallback transition"]

    return trans, repairs


def _fallback_question(action: TurnAction, plan_item: PlanItem) -> str:
    angle = plan_item.angle.rstrip(".? ")
    if action == "OPENING":
        return f"Walk me through your background with {angle} and what your main responsibilities were?"
    if action == "FOLLOWUP":
        return f"What specific challenges or tradeoffs came up around {angle}, and how did you handle them?"
    return f"How did you approach {angle}, and what tradeoffs influenced your decisions?"


def _repair_question(
    raw: str, *, action: TurnAction, plan_item: PlanItem
) -> tuple[str, list[str]]:
    if action == "END":
        if (raw or "").strip():
            return "", ["cleared question on END action"]
        return "", []

    repairs: list[str] = []
    q = " ".join((raw or "").split()).strip("\"'` ")

    if not q:
        return _fallback_question(action, plan_item), ["replaced empty question with topic fallback"]

    # If model returned multiple sentences with a question at the end, keep clean question
    if not q.endswith("?"):
        q = q.rstrip(".!;: ") + "?"
        repairs.append("appended '?' to question")

    first = _first_word(q)
    if first in CLOSED_QUESTION_STARTERS:
        rewritten = q
        for pattern, replacement in _CLOSED_REWRITES:
            if pattern.match(rewritten):
                rewritten = pattern.sub(replacement, rewritten, count=1)
                break
        if _first_word(rewritten) in CLOSED_QUESTION_STARTERS or rewritten == q:
            rewritten = _fallback_question(action, plan_item)
            repairs.append(f"replaced closed '{first}' question with open-ended fallback")
        else:
            repairs.append(f"rewrote closed '{first}' opener to open-ended question")
        q = rewritten

    if not q.endswith("?") or _first_word(q) in CLOSED_QUESTION_STARTERS:
        q = _fallback_question(action, plan_item)
        repairs.append("applied final open-ended question fallback")

    return q, repairs


def repair_turn(
    acknowledgment: str,
    transition: str,
    question: str,
    *,
    action: TurnAction,
    plan_item: PlanItem,
) -> tuple[str, str, str, list[str]]:
    """Deterministically repair any remaining violations so the turn is 100% valid."""
    repairs: list[str] = []
    ack, r1 = _repair_acknowledgment(acknowledgment, action=action)
    trans, r2 = _repair_transition(transition, action=action, plan_item=plan_item)
    q, r3 = _repair_question(question, action=action, plan_item=plan_item)
    repairs.extend(r1)
    repairs.extend(r2)
    repairs.extend(r3)
    return ack, trans, q, repairs


def compose_spoken_text(
    acknowledgment: str, transition: str, question: str
) -> str:
    """Combine only candidate-facing fields (never justification) for TTS & display."""
    parts = [p.strip() for p in (acknowledgment, transition, question) if p and p.strip()]
    return " ".join(parts)
