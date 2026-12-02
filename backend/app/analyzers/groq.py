"""Groq-backed analyzer (``llama-3.3-70b-versatile`` via ``GROQ_API_KEY``).

Classifies a comment into the app's sentiment/topic taxonomy in Azerbaijani,
Russian or English. When ``GROQ_API_KEY`` is unset — or any call fails — it
silently falls back to the rule-based analyzer, so the app never breaks.
"""

from __future__ import annotations

import logging

from .base import AnalysisResult, Analyzer
from .rules import RuleAnalyzer

logger = logging.getLogger(__name__)


def _to_result(row: dict) -> AnalysisResult:
    return AnalysisResult(
        sentiment_label=row["sentiment"],
        sentiment_score=float(row["score"]),
        is_complaint=bool(row["is_complaint"]),
        topic=row["topic"],
        language=row["language"],
    )


class GroqAnalyzer(Analyzer):
    """AI analyzer with a transparent rule-based fallback."""

    def __init__(self) -> None:
        self._fallback = RuleAnalyzer()

    def analyze(self, text: str) -> AnalysisResult:
        from ..services.groq import classify_texts

        rows = classify_texts([text])
        if rows and rows[0]:
            try:
                return _to_result(rows[0])
            except (KeyError, TypeError, ValueError):  # pragma: no cover - defensive
                logger.warning("Groq result could not be parsed; falling back to rules.")
        return self._fallback.analyze(text)

    def analyze_batch(self, texts: list[str]) -> list[AnalysisResult]:
        """Classify many comments in a single Groq request (falls back per item)."""
        if not texts:
            return []
        from ..services.groq import classify_texts

        rows = classify_texts(texts)
        if not rows:
            return [self._fallback.analyze(t) for t in texts]
        results: list[AnalysisResult] = []
        for index, text in enumerate(texts):
            row = rows[index] if index < len(rows) else None
            if row:
                try:
                    results.append(_to_result(row))
                    continue
                except (KeyError, TypeError, ValueError):  # pragma: no cover - defensive
                    pass
            results.append(self._fallback.analyze(text))
        return results
