from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

LanguageCode = Literal["kk", "ru", "en"]
QuestionType = Literal["quiz", "open"]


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
        StringConstraints(strip_whitespace=True, min_length=20, max_length=12000),
    ] = Field(..., description="Сабақ мәтіні немесе тақырыбы (кемінде 20 таңба)")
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


class GeneratedQuestion(BaseModel):
    """AI арқылы генерацияланған бір сұрақ үлгісі."""

    question: str
    question_type: str = "quiz"
    options: list[str] = Field(default_factory=list)
    correct_index: int | None = Field(default=None, ge=0, le=3)
    hint: str | None = None


class QuestionGenerateResponse(BaseModel):
    """Генерацияланған сұрақтар тізімі."""

    model: str
    prompt_version: str
    language: LanguageCode
    questions: list[GeneratedQuestion]


class AIHealthRead(BaseModel):
    """Жергілікті Ollama AI сервисінің күйі."""

    status: str
    base_url: str
    model: str
    model_installed: bool
    available_models: list[str]
