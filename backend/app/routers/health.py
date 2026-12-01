from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings
from app.core.database import engine
from app.llm import LLMError, OllamaClient, get_ollama_client
from app.schemas.health import HealthRead

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health", response_model=HealthRead)
def health(llm: OllamaClient = Depends(get_ollama_client)) -> HealthRead:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        db = "up"
    except SQLAlchemyError:
        db = "down"

    try:
        llm_info = llm.check_health()
        llm_status = "up" if llm_info.get("status") == "up" else "down"
    except LLMError:
        llm_status = "down"

    all_up = db == "up" and llm_status == "up"
    return HealthRead(
        status="ok" if all_up else "degraded",
        environment=settings.environment,
        services={"database": db, "llm": llm_status},
    )
