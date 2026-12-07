"""Pydantic-схемы ответов LLM, исключения и дескрипторы задач."""
import re
from typing import Any, List, NamedTuple, Optional
from pydantic import BaseModel, Field, field_validator


def _coerce_to_str(v: Any) -> str:
    """Преобразует строку, словарь или список от LLM в валидную строку для Pydantic."""
    if v is None:
        return ""
    if isinstance(v, str):
        return v
    if isinstance(v, dict):
        # Если модель вложила текст под типичными ключами
        for key in ["text", "cover_letter", "letter", "content", "body", "suggestion", "summary", "answer", "reasoning", "note"]:
            if key in v and isinstance(v[key], str) and v[key].strip():
                return v[key].strip()
        # Иначе формируем читаемый текст из полей словаря
        lines = []
        for k, val in v.items():
            if isinstance(val, dict):
                sub = "; ".join(f"{sk}: {sv}" for sk, sv in val.items())
                lines.append(f"{k}: {sub}")
            elif isinstance(val, list):
                sub = ", ".join(str(item) for item in val)
                lines.append(f"{k}: {sub}")
            else:
                lines.append(f"{k}: {val}")
        return "\n".join(lines).strip()
    if isinstance(v, list):
        return "\n".join(str(item) for item in v if item is not None).strip()
    return str(v)


class QuotaExceededError(Exception):
    """Исключение при исчерпании лимитов / квот всех настроенных LLM провайдеров."""
    pass

class EvaluationScores(BaseModel):
    stack_score: int = Field(default=0, ge=0, le=30, description="Совпадение стека технологий (от 0 до 30 баллов)")
    experience_score: int = Field(default=0, ge=0, le=25, description="Релевантный профильный опыт и стаж в годах (от 0 до 25 баллов)")
    grade_score: int = Field(default=0, ge=0, le=20, description="Соответствие грейду и уровню ответственности (от 0 до 20 баллов)")
    domain_score: int = Field(default=0, ge=0, le=15, description="Совпадение задач и специфики домена (от 0 до 15 баллов)")
    format_score: int = Field(default=0, ge=0, le=10, description="Формат работы, локация и условия (от 0 до 10 баллов)")

    @property
    def total(self) -> int:
        return self.stack_score + self.experience_score + self.grade_score + self.domain_score + self.format_score

class VacancyAnalysis(BaseModel):
    reasoning: str = Field(description="Подробный критический разбор (рассуждение вслух, Chain of Thought): сопоставление стека, стажа в годах, грейда, домена и формата работы ПЕРЕД выставлением оценок")
    scores: Optional[EvaluationScores] = Field(default=None, description="Оценки по 5 шкалам соответствия (суммарно от 0 до 100)")
    has_hard_blocker: bool = Field(default=False, description="True, если есть критическое непреодолимое противоречие (очный офис без переезда, гражданство/гостайна, полное несовпадение направления)")
    blocker_reason: Optional[str] = Field(default=None, description="Описание блокирующего фактора, если has_hard_blocker = True")
    match_score: int = Field(default=0, description="Суммарная оценка соответствия от 0 до 100")
    is_match: bool = Field(default=False, description="Подходит ли вакансия для отклика (True/False)")
    cover_letter: str = Field(default="", description="Краткое (3-5 предложений), персонализированное сопроводительное письмо на русском языке на основе выбранного резюме. Заполняется только если нет блокеров и кандидат подходит.")
    selected_resume_id: Optional[str] = Field(default=None, description="ID выбранного лучшего резюме (если передано несколько резюме)")
    selected_resume_title: Optional[str] = Field(default=None, description="Название/должность выбранного лучшего резюме")
    analyzed_by_provider: Optional[str] = Field(default=None, description="ID или имя провайдера LLM, выполнившего анализ")
    analyzed_by_model: Optional[str] = Field(default=None, description="Название модели LLM, выполнившей анализ")

    @field_validator("reasoning", "cover_letter", mode="before")
    @classmethod
    def _coerce_analysis_strings(cls, v: Any) -> str:
        return _coerce_to_str(v)

    @field_validator("blocker_reason", mode="before")
    @classmethod
    def _coerce_blocker_reason(cls, v: Any) -> Optional[str]:
        if v is None:
            return None
        res = _coerce_to_str(v)
        return res if res.strip() and res.lower() != "null" and res.lower() != "none" else None

    @field_validator("scores", mode="before")
    @classmethod
    def _coerce_scores(cls, v: Any) -> Optional[EvaluationScores]:
        if isinstance(v, EvaluationScores):
            return v
        if isinstance(v, dict):
            return EvaluationScores(
                stack_score=max(0, min(30, int(v.get("stack_score", 0)))),
                experience_score=max(0, min(25, int(v.get("experience_score", 0)))),
                grade_score=max(0, min(20, int(v.get("grade_score", 0)))),
                domain_score=max(0, min(15, int(v.get("domain_score", 0)))),
                format_score=max(0, min(10, int(v.get("format_score", 0))))
            )
        return None

    def calculate_total_score(self) -> int:
        """Пересчитывает match_score как сумму баллов по 5 шкалам, если scores задан."""
        if self.scores:
            calculated = self.scores.total
            self.match_score = max(0, min(100, calculated))
            if self.scores.stack_score < 15 or self.scores.grade_score < 8:
                self.is_match = False
                self.cover_letter = ""
        return self.match_score

class QuestionAnswer(BaseModel):
    id: str = Field(description="Уникальный идентификатор вопроса (или имя поля формы, например task_335457717_text)")
    question_text: str = Field(description="Текст вопроса работодателя")
    answer: str = Field(description="Точный, профессиональный и емкий ответ на русском языке (или выбранный вариант ответа из вариантов options)")
    confidence: int = Field(description="Уверенность модели в правильности/соответствии ответа от 0 до 100")
    requires_user_input: bool = Field(description="True, если вопрос требует индивидуального решения пользователя (например, редкие личные условия, не указанные в резюме/профиле); False, если ответ понятен и уверенно следует из резюме или профиля")
    reasoning: str = Field(description="Краткое обоснование выбранного ответа")

    @field_validator("answer", "reasoning", mode="before")
    @classmethod
    def _coerce_answer_strings(cls, v: Any) -> str:
        return _coerce_to_str(v)

class QuestionsAnalysisResult(BaseModel):
    answers: List[QuestionAnswer] = Field(description="Список ответов на каждый заданный вопрос")
    all_confident: bool = Field(description="True, если все вопросы закрыты уверенно и не требуют ручного ввода")

class CoverLetterResult(BaseModel):
    cover_letter: str = Field(description="Краткое (3-5 предложений), персонализированное сопроводительное письмо на русском языке на основе выбранного резюме.")

    @field_validator("cover_letter", mode="before")
    @classmethod
    def _coerce_cover_letter(cls, v: Any) -> str:
        return _coerce_to_str(v)

class ResumeRequirement(BaseModel):
    requirement: str = Field(default="", description="Требование вакансии")
    status: str = Field(default="нет", description="есть / частично / близко / нет — по резюме",
                        json_schema_extra={"enum": ["есть", "частично", "близко", "нет"]})
    evidence: str = Field(default="", description="id строки или навык из резюме, подтверждающий статус")
    why: str = Field(default="", description="Коротко: почему такой статус")
    add_skill: str = Field(default="", description="Для «близко»: одно название требуемого инструмента из вакансии")
    where: str = Field(default="", description="id мест работы (exp:N), где требование видно")
    question: str = Field(default="", description="Вопрос кандидату, если такой опыт мог быть, но в резюме не написан")

    @field_validator("requirement", "status", "evidence", "why", "add_skill", "where", "question", mode="before")
    @classmethod
    def _coerce_requirement_strings(cls, v: Any) -> str:
        return _coerce_to_str(v)


class ResumeHighlight(BaseModel):
    target_id: str = Field(default="", description="id строки summary:N или exp:N:M")
    parts: List[int] = Field(default_factory=list, description="Номера частей строки {N}, которые нужно вынести вперёд")
    requirement: str = Field(default="", description="Требование вакансии со статусом «есть», ради которого правка")

    @field_validator("target_id", "requirement", mode="before")
    @classmethod
    def _coerce_highlight_strings(cls, v: Any) -> str:
        return _coerce_to_str(v)

    @field_validator("parts", mode="before")
    @classmethod
    def _coerce_parts(cls, v: Any) -> List[int]:
        """Номера частей: [2, 3], "2,3", "{2}" — слабые модели пишут по-разному."""
        return [int(n) for n in re.findall(r"\d+", str(v if not isinstance(v, list) else " ".join(map(str, v))))]


class ResumeAnalysisResult(BaseModel):
    requirements: List[ResumeRequirement] = Field(default_factory=list)
    highlights: List[ResumeHighlight] = Field(default_factory=list)


class ResumeLineRewrite(BaseModel):
    target_id: str = ""
    new_text: str = ""

    @field_validator("target_id", "new_text", mode="before")
    @classmethod
    def _coerce_rewrite_strings(cls, v: Any) -> str:
        return _coerce_to_str(v)


class ResumeRewriteResult(BaseModel):
    lines: List[ResumeLineRewrite] = Field(default_factory=list)


class TelegramApplyChannel(BaseModel):
    kind: str = Field(default="link", description="telegram | bot | email | form | hh | habr | hirify | link | phone")
    target: str = Field(default="", description="Контакт или URL (@username, email, https://...)")
    label: str = Field(default="", description="Короткое описание способа отклика")
    instruction: str = Field(default="", description="Особые требования при отклике (тема письма, кодовое слово, что приложить)")
    is_primary: bool = Field(default=False, description="True для основного рекомендуемого канала отклика")

    @field_validator("kind", "target", "label", "instruction", mode="before")
    @classmethod
    def _coerce_channel_strings(cls, v: Any) -> str:
        return _coerce_to_str(v).strip()


class TelegramPostAnalysis(BaseModel):
    is_vacancy: bool = Field(default=True, description="True если пост — вакансия или дайджест вакансий; False если реклама, статья, мем или резюме соискателя")
    post_kind: str = Field(default="vacancy", description="vacancy | digest | resume_search | ad | news | other")
    non_vacancy_reason: str = Field(default="", description="Причина отсева, если is_vacancy = False")
    title: str = Field(default="", description="Название должности")
    company: str = Field(default="Не указано", description="Название компании или проекта")
    salary: str = Field(default="Не указана", description="Зарплатная вилка или 'Не указана'")
    experience: str = Field(default="Не указан", description="Требуемый опыт / грейд")
    employment: str = Field(default="Не указана", description="Тип занятости")
    schedule: str = Field(default="Не указан", description="Формат работы (удалёнка, гибрид, офис)")
    location: str = Field(default="Не указана", description="Локация / город / часовой пояс")
    skills: List[str] = Field(default_factory=list, description="Ключевые технологии и навыки (до 12)")
    apply_channels: List[TelegramApplyChannel] = Field(default_factory=list, description="Способы отклика, очищенные от мусорных ссылок")
    apply_advice: str = Field(default="", description="Чёткая подсказка, куда и как откликнуться")

    @field_validator(
        "post_kind", "non_vacancy_reason", "title", "company", "salary",
        "experience", "employment", "schedule", "location", "apply_advice",
        mode="before",
    )
    @classmethod
    def _coerce_tg_strings(cls, v: Any) -> str:
        return _coerce_to_str(v).strip()

    @field_validator("skills", mode="before")
    @classmethod
    def _coerce_skills(cls, v: Any) -> List[str]:
        if isinstance(v, list):
            return [str(x).strip() for x in v if str(x).strip()][:12]
        if isinstance(v, str) and v.strip():
            return [s.strip() for s in re.split(r"[,;\n]+", v) if s.strip()][:12]
        return []



class KeyCallError(Exception):
    """Сбой запроса с конкретным ключом.

    kind: rate_limit (429/квота) | auth (ключ невалиден) | unavailable (5xx/перегрузка, повторяется)
          | network (сеть/таймаут) | error (некорректный запрос — другие ключи не помогут).
    """

    def __init__(self, kind: str, detail: str = "", retry_after: Optional[float] = None):
        super().__init__(detail)
        self.kind = kind
        self.detail = detail
        self.retry_after = retry_after


class LLMTask(NamedTuple):
    label: str          # для логов
    schema: Any         # pydantic-схема ответа (structured output Gemini)
    system_prompt: str  # системное сообщение для chat/completions


ANALYSIS_TASK = LLMTask(
    "анализ вакансии", VacancyAnalysis,
    "You are a professional HR recruiter evaluating candidate resumes against job vacancy. Always respond strictly in valid JSON format."
)
QUESTIONS_TASK = LLMTask(
    "ответы на вопросы", QuestionsAnalysisResult,
    "You are a professional career assistant answering job applicant screening questions in Russian. Always return valid JSON matching schema: "
    "{\"answers\": [{\"id\": str, \"question_text\": str, \"answer\": str, \"confidence\": int, \"requires_user_input\": bool, \"reasoning\": str}], \"all_confident\": bool}."
)
COVER_LETTER_TASK = LLMTask(
    "сопроводительное письмо", CoverLetterResult,
    "You are a professional career consultant writing a personalized cover letter in Russian. Return valid JSON matching schema: {\"cover_letter\": str}."
)


RESUME_ANALYSIS_TASK = LLMTask(
    "разбор резюме под вакансию", ResumeAnalysisResult,
    "You are a careful career consultant. Compare an EXISTING resume with a job vacancy honestly: what is there, "
    "what has an equivalent substitute, what is missing, and which resume lines show the matching requirements. "
    "You do not edit anything. Return valid JSON matching schema: {\"requirements\": [{\"requirement\": str, "
    "\"status\": \"есть|частично|близко|нет\", \"evidence\": str, \"where\": str, \"why\": str, \"add_skill\": str, "
    "\"question\": str}], "
    "\"highlights\": [{\"target_id\": str, \"parts\": [int], \"requirement\": str}]}."
)
RESUME_FACTS_TASK = LLMTask(
    "оформление ответов кандидата", ResumeRewriteResult,
    "You are an editor. You turn a candidate's own short answer into one resume line, using only the facts of the "
    "answer. You add nothing. Return valid JSON matching schema: {\"lines\": [{\"target_id\": str, \"new_text\": str}]}."
)
RESUME_REWRITE_TASK = LLMTask(
    "переформулировка строк резюме", ResumeRewriteResult,
    "You are an editor. You rephrase resume lines so that a given point comes first, using only the words and facts "
    "of the line itself. You add nothing. Return valid JSON matching schema: {\"lines\": [{\"target_id\": str, \"new_text\": str}]}."
)
TG_POST_PARSE_TASK = LLMTask(
    "разбор поста Telegram", TelegramPostAnalysis,
    "You are a recruiting analyst parsing Telegram channel posts into structured job vacancies and application instructions. "
    "Always return valid JSON matching schema: {\"is_vacancy\": bool, \"post_kind\": \"vacancy|digest|resume_search|ad|news|other\", "
    "\"non_vacancy_reason\": str, \"title\": str, \"company\": str, \"salary\": str, \"experience\": str, \"employment\": str, "
    "\"schedule\": str, \"location\": str, \"skills\": [str], "
    "\"apply_channels\": [{\"kind\": str, \"target\": str, \"label\": str, \"instruction\": str, \"is_primary\": bool}], "
    "\"apply_advice\": str}."
)

