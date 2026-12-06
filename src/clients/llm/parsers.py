"""Парсеры JSON-ответов LLM с защитой от markdown-обёрток и нестрогого вывода."""
import json
import re
from typing import Any, Dict, List

from .schemas import (
    CoverLetterResult,
    QuestionAnswer,
    QuestionsAnalysisResult,
    ResumeAnalysisResult,
    ResumeHighlight,
    ResumeLineRewrite,
    ResumeRequirement,
    ResumeRewriteResult,
    TelegramPostAnalysis,
    VacancyAnalysis,
    _coerce_to_str,
)


def _strip_code_fence(text: str) -> str:
    """Убирает markdown-обёртку ```json ... ``` вокруг ответа модели."""
    raw = (text or "").strip()
    if raw.startswith("```"):
        lines = raw.splitlines()[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        raw = "\n".join(lines).strip()
    return raw


def _parse_analysis(text: str) -> VacancyAnalysis:
    return VacancyAnalysis.model_validate_json(_strip_code_fence(text))


def _parse_questions(text: str) -> QuestionsAnalysisResult:
    """Разбирает ответы на вопросы, допуская типичные отклонения моделей от схемы."""
    parsed = json.loads(_strip_code_fence(text))
    if isinstance(parsed, list):
        parsed = {"answers": parsed}
    elif isinstance(parsed, dict) and "answers" not in parsed:
        alt = next((parsed[k] for k in ("questions_analysis", "questions", "results", "items", "data")
                    if isinstance(parsed.get(k), list)), None)
        parsed = {**parsed, "answers": alt} if alt is not None else {"answers": [parsed]}
    if "all_confident" not in parsed:
        parsed["all_confident"] = all(
            isinstance(a, dict) and a.get("confidence", 100) >= 85 and not a.get("requires_user_input", False)
            for a in parsed.get("answers", [])
        )
    return QuestionsAnalysisResult.model_validate(parsed)


RESUME_ID_RE = re.compile(r"^\[?(\w+(?::\d+)*)\]?((?::\d+)*)\]?$")
REQUIREMENT_STATUS_RE = re.compile(r"\s*\((есть|частично|близко|нет)\)\s*$", re.I)


def _resume_id(value: Any) -> str:
    """Слабые модели пишут id как в резюме: [exp:1], [summary]:1 — приводим к exp:1."""
    raw = re.sub(r"\s+", "", _coerce_to_str(value)).strip("«»\"'")
    m = RESUME_ID_RE.match(raw)
    return m.group(1) + m.group(2) if m else raw


def _loose_json(text: str) -> Any:
    """JSON из ответа модели: без обёртки ```, без текста до и после объекта."""
    raw = _strip_code_fence(text)
    raw = raw[min((i for i in (raw.find("{"), raw.find("[")) if i >= 0), default=0):]
    return json.JSONDecoder().raw_decode(raw)[0]


def _parse_resume_analysis(text: str) -> ResumeAnalysisResult:
    parsed = _loose_json(text)
    if isinstance(parsed, list):
        parsed = {"requirements": parsed}
    highlights = [{**h, "target_id": _resume_id(h.get("target_id"))}
                  for h in parsed.get("highlights") or [] if isinstance(h, dict)]
    return ResumeAnalysisResult.model_validate({"requirements": _requirements(parsed.get("requirements")),
                                                "highlights": highlights})


def _parse_resume_rewrite(text: str) -> ResumeRewriteResult:
    parsed = _loose_json(text)
    if isinstance(parsed, list):
        parsed = {"lines": parsed}
    lines = [{**l, "target_id": _resume_id(l.get("target_id"))} for l in parsed.get("lines") or [] if isinstance(l, dict)]
    return ResumeRewriteResult.model_validate({"lines": lines})


def _requirements(items: Any) -> List[Dict[str, Any]]:
    """Требования из ответа модели; слабые модели пишут их строкой «Python 5+ лет (есть)»."""
    out = []
    for r in items or []:
        if isinstance(r, str):
            m = REQUIREMENT_STATUS_RE.search(r)
            r = {"requirement": REQUIREMENT_STATUS_RE.sub("", r), "status": m.group(1).lower() if m else "нет"}
        if isinstance(r, dict):
            out.append(r)
    return out


def _parse_cover_letter(text: str) -> str:
    """Текст письма из JSON {"cover_letter": ...}; если модель вернула не JSON — сам текст."""
    raw = _strip_code_fence(text)
    try:
        parsed = json.loads(raw)
    except ValueError:
        letter = raw
    else:
        if isinstance(parsed, dict):
            letter = _coerce_to_str(parsed["cover_letter"] if "cover_letter" in parsed else next(iter(parsed.values()), ""))
        else:
            letter = _coerce_to_str(parsed)
    letter = letter.strip()
    if not letter:
        raise ValueError("Модель вернула пустое сопроводительное письмо")
    return letter


def _parse_tg_post(text: str) -> TelegramPostAnalysis:
    """Разбирает ответ LLM по Telegram-посту, допуская обёртки и мелкие отклонения слабых моделей."""
    parsed = _loose_json(text)
    if not isinstance(parsed, dict):
        raise ValueError("Ожидался JSON-объект при разборе Telegram-поста")
    channels = parsed.get("apply_channels")
    if isinstance(channels, list):
        parsed = {**parsed, "apply_channels": [c for c in channels if isinstance(c, dict)]}
    elif channels is not None:
        parsed = {**parsed, "apply_channels": []}
    return TelegramPostAnalysis.model_validate(parsed)

