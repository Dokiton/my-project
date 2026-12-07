import re
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

_PLACEHOLDER_OPTION_RE = re.compile(
    r"^(?:option|variant|вариант|нұсқа)\s*[a-d1-4]$",
    re.IGNORECASE,
)

LanguageCode = Literal["kk", "ru", "en"]
QuestionType = Literal["quiz", "open"]
ResponseSource = Literal["ai", "fallback"]


class AIHintRequest(BaseModel):
    """Студенттің AI көмекшісінен нұсқаулық сұрау схемасы."""

    prompt: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=5, max_length=4000),
    ] = Field(..., description="Сұрақ немесе қате сипаттамасы (кемінде 5 таңба)")
    code: str | None = Field(
        default=None,
        max_length=12000,
        description="Студенттің коды (қосымша контекст)",
    )
    assignment_id: UUID | None = Field(
        default=None,
        description="Қатысты тапсырма ID-і (міндетті емес)",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "prompt": "Цикл неге соңғы санды шығармайды?",
                "code": "for i in range(1, n): print(i)",
                "assignment_id": None,
            }
        }
    )


class AIHintRead(BaseModel):
    """Сақталған AI нұсқаулығын қайтару схемасы."""

    id: UUID
    prompt: str
    response: str
    assignment_id: UUID | None
    user_id: UUID
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class QuestionGenerateRequest(BaseModel):
    """Сабақ материалынан сұрақтар генерациялау сұранысы."""

    lesson_text: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=5, max_length=12000),
    ] = Field(..., description="Сабақ мәтіні немесе тақырыбы (кемінде 5 таңба)")
    count: int = Field(
        default=3,
        ge=1,
        le=10,
        description="Генерацияланатын сұрақтар саны (1-10)",
    )
    language: LanguageCode | None = Field(
        default=None,
        description="Сұрақтар тілі: kk, ru немесе en (бос болса — авто-анықтау)",
    )
    question_type: QuestionType = Field(
        default="quiz",
        description="Сұрақ түрі: quiz (4 нұсқа) немесе open",
    )
    assignment_id: UUID | None = Field(
        default=None,
        description="Тапсырма ID-і (тақырып контексті үшін, міндетті емес)",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "lesson_text": (
                    "HTTP — гипермәтінді беру хаттамасы, клиент-сервер моделі "
                    "бойынша TCP үстінде жұмыс істейді. Негізгі әдістері: GET, POST."
                ),
                "count": 2,
                "language": "kk",
                "question_type": "quiz",
                "assignment_id": None,
            }
        }
    )


class GeneratedQuestion(BaseModel):
    """AI арқылы генерацияланған бір сұрақ үлгісі."""

    question: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=5),
    ]
    question_type: str = "quiz"
    options: list[str] = Field(default_factory=list, max_length=4)
    correct_index: int | None = Field(default=None, ge=0, le=3)
    hint: str | None = None

    @model_validator(mode="after")
    def validate_correct_index_in_options(self) -> "GeneratedQuestion":
        """Нұсқалардың сапасын және correct_index шегін тексеру."""
        cleaned = [opt.strip() for opt in self.options]
        if any(not opt or _PLACEHOLDER_OPTION_RE.match(opt) for opt in cleaned):
            raise ValueError("Жауап нұсқалары үлгі сөздер немесе бос болмауы тиіс")
        if len({opt.lower() for opt in cleaned}) != len(cleaned):
            raise ValueError("Жауап нұсқалары қайталанбауы тиіс")
        self.options = cleaned

        if self.correct_index is not None and self.correct_index >= len(self.options):
            raise ValueError("correct_index нұсқалар санынан асып кетті")
        return self


class LLMQuestionsPayload(BaseModel):
    """LLM-нен күтілетін JSON жауаптың схемасы (model_json_schema үшін)."""

    questions: list[GeneratedQuestion]


class QuestionGenerateResponse(BaseModel):
    """Генерацияланған сұрақтар тізімі (шығыс схемасы)."""

    model: str
    prompt_version: str
    language: LanguageCode
    source: ResponseSource = "ai"
    warning: str | None = None
    questions: list[GeneratedQuestion]


class AIHealthRead(BaseModel):
    """Жергілікті Ollama AI сервисінің күйі."""

    status: str
    base_url: str
    model: str
    model_installed: bool
    available_models: list[str]
