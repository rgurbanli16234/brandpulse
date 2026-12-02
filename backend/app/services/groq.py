"""Thin Groq client (chat + vision) used by the AI analyzer, screenshot reader,
reply drafting and the weekly summary.

Design rules:
  - Every public helper returns ``None`` when Groq is not configured or a call
    fails, so callers silently fall back to the rule-based analyzer / templated
    replies and the app keeps working end to end.
  - Authentication uses ``GROQ_API_KEY``; the key and the tokens are never logged.
"""

from __future__ import annotations

import base64
import json
import logging

import httpx

from ..analyzers.base import SENTIMENT_LABELS, TOPICS
from ..config import get_settings

logger = logging.getLogger(__name__)

# Canonical sentiment values returned by the model (validated, never trusted raw).
_SENTIMENT_VALUES = set(SENTIMENT_LABELS)
_SENTIMENT_REPLY = ("positive", "neutral", "negative", "strongly_negative", "spam")

# Map free-text model output onto the app's canonical topic taxonomy.
_TOPIC_ALIASES: dict[str, str] = {
    "food": "Product Quality",
    "product": "Product Quality",
    "quality": "Product Quality",
    "meal": "Product Quality",
    "taste": "Product Quality",
    "service": "Customer Service",
    "customer service": "Customer Service",
    "support": "Customer Service",
    "price": "Price",
    "pricing": "Price",
    "cost": "Price",
    "value": "Price",
    "atmosphere": "Other",
    "ambience": "Other",
    "ambiance": "Other",
    "cleanliness": "Other",
    "delivery": "Delivery/Shipping",
    "shipping": "Delivery/Shipping",
    "courier": "Delivery/Shipping",
    "billing": "Billing/Payment",
    "payment": "Billing/Payment",
    "refund": "Billing/Payment",
    "app": "Website/App Bug",
    "website": "Website/App Bug",
    "bug": "Website/App Bug",
    "staff": "Staff Behavior",
    "employee": "Staff Behavior",
    "other": "Other",
}
_TOPIC_LOOKUP = {t.lower(): t for t in TOPICS}


def _normalize_topic(value: object) -> str:
    """Map a model-provided topic onto one of the canonical ``TOPICS``."""
    raw = str(value or "").strip().lstrip("#").lower()
    if not raw:
        return "Other"
    if raw in _TOPIC_LOOKUP:
        return _TOPIC_LOOKUP[raw]
    if raw in _TOPIC_ALIASES:
        return _TOPIC_ALIASES[raw]
    for alias, topic in _TOPIC_ALIASES.items():
        if alias in raw:
            return topic
    return "Other"


def _normalize_sentiment(value: object) -> str:
    raw = str(value or "").strip().lower().replace(" ", "_").replace("-", "_")
    if raw in _SENTIMENT_VALUES:
        return raw
    if raw in {"very_negative", "extremely_negative", "very_bad"}:
        return "strongly_negative"
    if raw in {"ad", "ads", "advertisement", "promotion", "spam_message", "junk"}:
        return "spam"
    if raw.startswith("strong") or raw.startswith("very_neg"):
        return "strongly_negative"
    if raw in {"pos", "happy"}:
        return "positive"
    if raw in {"neg", "bad", "angry"}:
        return "negative"
    return "neutral"


def _normalize_language(value: object, fallback: str = "en") -> str:
    raw = str(value or "").strip().lower()
    for code in ("az", "ru", "en"):
        if raw.startswith(code):
            return code
    return fallback


def _as_float(value: object, default: float = 0.0) -> float:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    return max(-1.0, min(1.0, number))


def _as_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes", "y"}


def is_enabled() -> bool:
    """True when a Groq API key is configured."""
    return get_settings().groq_enabled


def _chat(
    messages: list[dict],
    *,
    model: str | None = None,
    json_mode: bool = False,
    max_tokens: int | None = None,
) -> str | None:
    """POST to the Groq chat-completions API. Returns the content or ``None``.

    The default chat model is retried once with ``GROQ_FALLBACK_MODEL`` when the
    primary model is unavailable (e.g. a retired model name returning HTTP 404),
    so a stale model id degrades to another model instead of the rules analyzer.
    An explicit ``model`` (e.g. the vision model) is used as-is, with no fallback.
    """
    settings = get_settings()
    if not settings.groq_enabled:
        return None

    payload_base: dict = {"messages": messages, "temperature": 0.2}
    if json_mode:
        payload_base["response_format"] = {"type": "json_object"}
    if max_tokens:
        payload_base["max_tokens"] = max_tokens

    models = [model or settings.groq_model]
    if model is None:
        fallback = (settings.groq_fallback_model or "").strip()
        if fallback and fallback not in models:
            models.append(fallback)

    for name in models:
        try:
            response = httpx.post(
                f"{settings.groq_base_url.rstrip('/')}/chat/completions",
                headers={"Authorization": f"Bearer {settings.groq_api_key}"},
                json={"model": name, **payload_base},
                timeout=settings.groq_timeout_seconds,
            )
            response.raise_for_status()
            data = response.json()
            return data["choices"][0]["message"]["content"]
        except Exception as exc:  # network error, auth error, bad JSON, ...
            # Log the exception *type* only — never the request (it carries the key).
            logger.warning("Groq %s failed (%s); trying next.", name, type(exc).__name__)
    return None


def _loads(content: str | None) -> dict | None:
    """Parse a model JSON reply, tolerating ```json fences and surrounding prose."""
    if not content:
        return None
    text = content.strip()
    if text.startswith("```"):
        text = text[3:]
        if text[:4].lower() == "json":
            text = text[4:]
        text = text.strip().rstrip("`").strip()
    try:
        parsed = json.loads(text)
    except (ValueError, TypeError):
        # Fall back to the outermost {...} block when the model wrapped the JSON.
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            return None
        try:
            parsed = json.loads(text[start : end + 1])
        except (ValueError, TypeError):
            return None
    return parsed if isinstance(parsed, dict) else None


# --------------------------------------------------------------------------- analysis
_CLASSIFY_SYSTEM = (
    "You are a sentiment analyst for a small-business review inbox. "
    "Classify each customer comment written in Azerbaijani, Russian or English, "
    "including informal and colloquial speech. In Azerbaijani, slang words such as "
    "'pisdi', 'pisləşib', 'pisləşdi', 'bərbad', 'rezil', 'xarab' and 'dəhşət' mean "
    "the experience was bad and must be labelled negative or strongly_negative. "
    "Return STRICT JSON only."
)

_CLASSIFY_SCHEMA = (
    'Respond with JSON: {"results":[{"i":<index>,"sentiment":'
    '"positive|negative|neutral|strongly_negative|spam","score":<float -1..1>,'
    '"complaint":<bool>,"topic":"<one topic>","lang":"az|ru|en","spam":<bool>}]}. '
    "Rules: mark emoji-only, pure advertising, bot or unrelated-promo comments as "
    "sentiment=spam and spam=true. A comment is a complaint (complaint=true) only when "
    "it expresses a problem the business can act on (refund, wrong order, rude staff, "
    "late delivery, app error, ...). score runs from -1 (very negative) to 1 (very positive). "
    "Pick exactly ONE topic from: " + "; ".join(TOPICS) + ". "
    "Always echo the same number of items you were given, in the same order."
)


def classify_texts(texts: list[str]) -> list[dict] | None:
    """Classify a batch of comments. Returns one dict per input, or ``None``.

    Each dict has keys ``sentiment``, ``score``, ``is_complaint``, ``topic``,
    ``language`` and ``spam``. ``None`` means Groq is unavailable/failed and the
    caller should fall back to the rules analyzer.
    """
    cleaned = [" ".join((t or "").split()) for t in texts]
    if not cleaned:
        return []
    numbered = "\n".join(f"[{i}] {text[:1500]}" for i, text in enumerate(cleaned))
    content = _chat(
        [
            {"role": "system", "content": _CLASSIFY_SYSTEM},
            {"role": "user", "content": f"{_CLASSIFY_SCHEMA}\n\nComments:\n{numbered}"},
        ],
        json_mode=True,
        max_tokens=min(4000, 220 * len(cleaned) + 200),
    )
    data = _loads(content)
    if not data:
        return None
    rows = data.get("results")
    if not isinstance(rows, list):
        return None

    by_index: dict[int, dict] = {}
    for position, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        try:
            index = int(row.get("i", position))
        except (TypeError, ValueError):
            index = position
        by_index[index] = row

    results: list[dict | None] = []
    for index in range(len(cleaned)):
        row = by_index.get(index)
        if row is None:
            results.append(None)
            continue
        sentiment = _normalize_sentiment(row.get("sentiment"))
        spam = _as_bool(row.get("spam")) or sentiment == "spam"
        if spam:
            sentiment = "spam"
        results.append(
            {
                "sentiment": sentiment,
                "score": _as_float(row.get("score"), 0.0),
                "is_complaint": _as_bool(row.get("complaint")) and not spam,
                "topic": _normalize_topic(row.get("topic")),
                "language": _normalize_language(row.get("lang")),
                "spam": spam,
            }
        )
    return results  # type: ignore[return-value]


# --------------------------------------------------------------------------- vision
_EXTRACT_SCHEMA = (
    'Read this screenshot of customer reviews/comments (Wolt, Bolt Food, Google Maps, '
    'TikTok, WhatsApp, Instagram, ...). Extract EVERY distinct comment you can read. '
    'Return STRICT JSON: {"comments":[{"text":"<comment text>","author":"<name or null>"}]}. '
    'Ignore the business\'s own replies, timestamps, ratings counts and UI chrome. '
    'If nothing is readable, return {"comments":[]}.'
)


def extract_comments(image_bytes: bytes, media_type: str) -> list[dict] | None:
    """Read every comment visible in one screenshot. ``None`` means Groq failed."""
    settings = get_settings()
    if not settings.groq_enabled or not image_bytes:
        return None
    if len(image_bytes) > settings.screenshot_max_bytes:
        return None

    encoded = base64.b64encode(image_bytes).decode("ascii")
    data_url = f"data:{media_type or 'image/png'};base64,{encoded}"
    content = _chat(
        [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": _EXTRACT_SCHEMA},
                    {"type": "image_url", "image_url": {"url": data_url}},
                ],
            }
        ],
        model=settings.groq_vision_model,
        json_mode=True,
        max_tokens=2000,
    )
    data = _loads(content)
    if not data:
        return None
    comments = data.get("comments")
    if not isinstance(comments, list):
        return None
    out: list[dict] = []
    for item in comments:
        if isinstance(item, str):
            text, author = item, None
        elif isinstance(item, dict):
            text = item.get("text")
            author = item.get("author")
        else:
            continue
        text = " ".join(str(text or "").split())
        if text:
            out.append({"text": text[:2000], "author": (str(author).strip() if author else None)})
    return out


# --------------------------------------------------------------------------- replies
_TONE_GUIDE = {
    "friendly": "warm, friendly and personal",
    "formal": "polite, professional and formal",
    "short": "very short (one or two sentences), direct and kind",
}


def draft_reply(
    comment_text: str,
    *,
    tone: str = "friendly",
    business_name: str | None = None,
    business_facts: str | None = None,
    language: str | None = None,
    is_negative: bool = False,
    winback: bool = False,
) -> str | None:
    """Draft a reply to a comment. ``None`` means Groq failed (use a template)."""
    settings = get_settings()
    if not settings.groq_enabled:
        return None

    brand = (business_name or "our business").strip()
    tone_guide = _TONE_GUIDE.get(tone, _TONE_GUIDE["friendly"])
    lang_line = f"Write the reply in {language.upper()}." if language in {"az", "ru", "en"} else (
        "Reply in the same language as the comment."
    )
    facts = f"\nBusiness facts / FAQ you may use:\n{business_facts.strip()}" if business_facts else ""
    goal = (
        "Write a warm customer-retention (win-back) reply: sincerely apologise, offer a "
        "concrete make-good such as a discount or a free item, and invite them back."
        if winback
        else "Write a helpful public reply that addresses the customer."
    )
    system = (
        f"You are the community manager for {brand}. {goal} Keep the tone {tone_guide}. "
        f"{lang_line} Never invent facts, prices or policies that are not given. "
        "Do not include hashtags or emojis spam. Return only the reply text."
    )
    return _chat(
        [
            {"role": "system", "content": system + facts},
            {"role": "user", "content": f"Customer comment:\n{comment_text}"},
        ],
        max_tokens=300,
    )


# --------------------------------------------------------------------------- summary
def weekly_summary(stats: dict) -> str | None:
    """Turn a week of mention stats into a short plain-language summary."""
    if not get_settings().groq_enabled:
        return None
    system = (
        "You write a short weekly review digest for a small business owner. "
        "Use only the numbers provided, 2-4 sentences, plain language, no markdown, "
        "no invented facts. Mention what improved, what needs attention and one action."
    )
    return _chat(
        [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(stats, ensure_ascii=False)},
        ],
        max_tokens=220,
    )
