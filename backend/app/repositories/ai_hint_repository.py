from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.ai_hint import AIHint


class AIHintRepository:
    """ЖИ нұсқаулықтары (ai_hints) репозиторийі."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def create(self, hint: AIHint) -> AIHint:
        self.db.add(hint)
        self.db.commit()
        self.db.refresh(hint)
        return hint

    def list_by_user(
        self,
        user_id: UUID,
        *,
        assignment_id: UUID | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> Sequence[AIHint]:
        statement = select(AIHint).where(AIHint.user_id == user_id)
        if assignment_id is not None:
            statement = statement.where(AIHint.assignment_id == assignment_id)
        statement = (
            statement.order_by(AIHint.created_at.desc())
            .offset(offset)
            .limit(limit)
        )
        return self.db.scalars(statement).all()
