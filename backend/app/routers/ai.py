from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dependencies import require_roles
from app.llm import OllamaClient, get_ollama_client
from app.models.user import User
from app.schemas.ai import (
    AIHealthRead,
    AIHintRead,
    AIHintRequest,
    QuestionGenerateRequest,
    QuestionGenerateResponse,
)
from app.services.ai_service import AIService

router = APIRouter(prefix="/api/v1/ai", tags=["ai"])


def get_ai_service(
    db: Session = Depends(get_db),
    llm: OllamaClient = Depends(get_ollama_client),
) -> AIService:
    """AIService данасын DI арқылы құру."""
    return AIService(db=db, llm=llm)


@router.get(
    "/health",
    response_model=AIHealthRead,
    summary="Жергілікті Ollama LLM күйін тексеру",
)
def ai_health(service: AIService = Depends(get_ai_service)) -> AIHealthRead:
    return service.check_health()


@router.post(
    "/hints",
    response_model=AIHintRead,
    summary="Кодтағы қате бойынша AI нұсқаулығын (hint) алу",
)
def create_ai_hint(
    payload: AIHintRequest,
    current_user: User = Depends(require_roles("student")),
    service: AIService = Depends(get_ai_service),
) -> AIHintRead:
    hint = service.create_hint(payload, current_user=current_user)
    return AIHintRead.model_validate(hint)


@router.post(
    "/hints/stream",
    summary="AI нұсқаулығын ағындық (SSE) режимде алу",
)
def stream_ai_hint(
    payload: AIHintRequest,
    current_user: User = Depends(require_roles("student")),
    service: AIService = Depends(get_ai_service),
) -> StreamingResponse:
    event_stream = service.stream_hint(payload, current_user=current_user)
    return StreamingResponse(event_stream, media_type="text/event-stream")


@router.get(
    "/hints/my",
    response_model=list[AIHintRead],
    summary="Студенттің AI нұсқаулықтар тарихын алу",
)
def list_my_ai_hints(
    assignment_id: UUID | None = Query(
        default=None, description="Тапсырма ID бойынша сүзгі"
    ),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    current_user: User = Depends(require_roles("student")),
    service: AIService = Depends(get_ai_service),
) -> list[AIHintRead]:
    hints = service.list_my_hints(
        current_user,
        assignment_id=assignment_id,
        offset=offset,
        limit=limit,
    )
    return [AIHintRead.model_validate(item) for item in hints]


@router.post(
    "/generate-questions",
    response_model=QuestionGenerateResponse,
    summary="Сабақ материалынан AI арқылы сұрақтар құрастыру (оқытушы/админ)",
)
def generate_questions(
    payload: QuestionGenerateRequest,
    _current_user: User = Depends(require_roles("teacher", "admin")),
    service: AIService = Depends(get_ai_service),
) -> QuestionGenerateResponse:
    return service.generate_questions(payload)
