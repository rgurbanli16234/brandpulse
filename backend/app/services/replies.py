"""Reply drafting: Groq AI with a localized template fallback.

The draft is never stored — the UI puts it in an editable box — so only the
text and how it was produced are returned. Sending is handled separately.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Business, BusinessProfile, Mention
from . import groq as groq_client

# Localized fallback replies, used when Groq is unavailable. Kept short and
# safe: no invented facts, prices or policies.
_TEMPLATES: dict[str, dict[str, str]] = {
    "en": {
        "positive": "Thank you so much for the kind words — it truly means a lot to our team!",
        "neutral": "Thanks for taking the time to share your feedback — we really appreciate it.",
        "negative": (
            "We are very sorry about your experience. We would like to make this right — "
            "please reach out to us directly so we can help."
        ),
        "winback": (
            "We are truly sorry for the trouble and we would love to win back your trust. "
            "Please accept our sincere apology and a special discount on your next order — "
            "we hope to welcome you again soon."
        ),
    },
    "az": {
        "positive": "Xoş sözlərə görə çox sağ olun — bu, komandamız üçün həqiqətən dəyərlidir!",
        "neutral": "Rəyinizi bizimlə bölüşdüyünüz üçün təşəkkür edirik — çox dəyər veririk.",
        "negative": (
            "Yaşadığınız təcrübə üçün çox təəssüflənirik. Bunu düzəltmək istərdik — "
            "zəhmət olmasa bizimlə birbaşa əlaqə saxlayın ki, kömək edə bilək."
        ),
        "winback": (
            "Narahatlıq üçün həqiqətən üzr istəyirik və etimadınızı geri qazanmağı çox istərdik. "
            "Üzrxahlığımızı və növbəti sifarişinizə xüsusi endirimimizi qəbul edin — "
            "sizi yenidən görməyə şad olarıq."
        ),
    },
    "ru": {
        "positive": "Большое спасибо за тёплые слова — для нашей команды это очень важно!",
        "neutral": "Спасибо, что нашли время оставить отзыв — мы это очень ценим.",
        "negative": (
            "Нам очень жаль, что так вышло. Мы хотим всё исправить — пожалуйста, "
            "свяжитесь с нами напрямую, и мы поможем."
        ),
        "winback": (
            "Приносим искренние извинения за неудобства и очень хотим вернуть ваше доверие. "
            "Примите наши извинения и специальную скидку на следующий заказ — "
            "будем рады видеть вас снова."
        ),
    },
}


def template_reply(language: str | None, *, is_negative: bool, winback: bool) -> str:
    """A safe localized reply used when the AI analyzer is unavailable."""
    lang = language if language in _TEMPLATES else "en"
    table = _TEMPLATES[lang]
    if winback:
        return table["winback"]
    if is_negative:
        return table["negative"]
    return table["positive"]


def draft_for_mention(
    db: Session,
    business_id: int,
    mention: Mention,
    *,
    tone: str | None = None,
    winback: bool = False,
) -> tuple[str, str]:
    """Return ``(text, generated_by)`` where generated_by is "ai" or "template"."""
    profile = db.scalar(select(BusinessProfile).where(BusinessProfile.business_id == business_id))
    business = db.get(Business, business_id)

    resolved_tone = tone or (profile.reply_style if profile else "friendly")
    is_negative = (mention.sentiment_label or "") in {"negative", "strongly_negative"}

    ai_text = groq_client.draft_reply(
        mention.text,
        tone=resolved_tone,
        business_name=(profile.display_name if profile else None)
        or (business.name if business else None),
        business_facts=profile.info_faq if profile else None,
        language=mention.language,
        is_negative=is_negative,
        winback=winback,
    )
    if ai_text:
        return ai_text.strip(), "ai"

    return template_reply(mention.language, is_negative=is_negative, winback=winback), "template"
