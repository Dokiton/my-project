from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterator, Sequence
from typing import cast
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.llm import (
    PROMPT_VERSION,
    OllamaClient,
    OllamaModelError,
    OllamaUnavailableError,
    build_hint_messages,
    build_question_generation_messages,
    detect_prompt_language,
)
from app.models.ai_hint import AIHint
from app.models.assignment import Assignment
from app.models.user import User
from app.repositories.ai_hint_repository import AIHintRepository
from app.schemas.ai import (
    AIHealthRead,
    AIHintRequest,
    GeneratedQuestion,
    LanguageCode,
    QuestionGenerateRequest,
    QuestionGenerateResponse,
)

logger = logging.getLogger(__name__)
_UNAVAILABLE_DETAIL = "ЖИ көмекшісі уақытша қолжетімсіз"


class AIService:
    """Жергілікті Ollama LLM интеграциясының сервис қабаты."""

    def __init__(self, db: Session, llm: OllamaClient) -> None:
        self.db = db
        self.llm = llm
        self.repo = AIHintRepository(db)

    def check_health(self) -> AIHealthRead:
        """Ollama сервисі мен модельдің қолжетімділігін тексеру."""
        try:
            info = self.llm.check_health()
            return AIHealthRead(**info)
        except OllamaUnavailableError:
            return AIHealthRead(
                status="down",
                base_url=self.llm.base_url,
                model=self.llm.model,
                model_installed=False,
                available_models=[],
            )

    def _get_assignment_or_404(
        self, assignment_id: UUID | None
    ) -> Assignment | None:
        if assignment_id is None:
            return None
        assignment = self.db.get(Assignment, assignment_id)
        if assignment is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Тапсырма табылмады",
            )
        return assignment

    @staticmethod
    def _format_stored_prompt(data: AIHintRequest) -> str:
        if data.code and data.code.strip():
            return f"{data.prompt}\n\n[Code]\n{data.code.strip()}"
        return data.prompt

    def create_hint(self, data: AIHintRequest, current_user: User) -> AIHint:
        """Студентке код/сұрақ бойынша AI нұсқаулығын алу және сақтау."""
        assignment = self._get_assignment_or_404(data.assignment_id)
        messages = build_hint_messages(
            data.prompt,
            code=data.code,
            assignment_title=assignment.title if assignment else None,
            assignment_description=assignment.description if assignment else None,
        )
        logger.info(
            "AI hint request model=%s prompt_version=%s",
            self.llm.model,
            PROMPT_VERSION,
        )

        try:
            answer = self.llm.chat(messages, temperature=0.3)
        except OllamaUnavailableError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=_UNAVAILABLE_DETAIL,
            ) from exc
        except OllamaModelError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc),
            ) from exc

        hint = AIHint(
            prompt=self._format_stored_prompt(data),
            response=answer,
            assignment_id=data.assignment_id,
            user_id=current_user.id,
        )
        return self.repo.create(hint)

    def stream_hint(
        self, data: AIHintRequest, current_user: User
    ) -> Iterator[str]:
        """AI нұсқаулығын ағындық (SSE) режимде беру және соңында сақтау."""
        assignment = self._get_assignment_or_404(data.assignment_id)
        messages = build_hint_messages(
            data.prompt,
            code=data.code,
            assignment_title=assignment.title if assignment else None,
            assignment_description=assignment.description if assignment else None,
        )
        logger.info(
            "AI hint stream model=%s prompt_version=%s",
            self.llm.model,
            PROMPT_VERSION,
        )

        stream = self.llm.stream_chat(messages, temperature=0.3)
        try:
            first_chunk = next(stream)
        except StopIteration as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Ollama бос жауап қайтарды",
            ) from exc
        except OllamaUnavailableError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=_UNAVAILABLE_DETAIL,
            ) from exc
        except OllamaModelError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc),
            ) from exc

        def _event_generator() -> Iterator[str]:
            chunks: list[str] = [first_chunk]
            yield f"data: {json.dumps({'chunk': first_chunk}, ensure_ascii=False)}\n\n"
            for chunk in stream:
                chunks.append(chunk)
                yield f"data: {json.dumps({'chunk': chunk}, ensure_ascii=False)}\n\n"

            full_answer = "".join(chunks).strip()
            if full_answer:
                hint = AIHint(
                    prompt=self._format_stored_prompt(data),
                    response=full_answer,
                    assignment_id=data.assignment_id,
                    user_id=current_user.id,
                )
                saved = self.repo.create(hint)
                done_payload = {"done": True, "hint_id": str(saved.id)}
            else:
                done_payload = {"done": True}
            yield f"data: {json.dumps(done_payload, ensure_ascii=False)}\n\n"

        return _event_generator()

    def list_my_hints(
        self,
        current_user: User,
        *,
        assignment_id: UUID | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> Sequence[AIHint]:
        """Ағымдағы студенттің AI нұсқаулықтар тарихын алу."""
        return self.repo.list_by_user(
            current_user.id,
            assignment_id=assignment_id,
            offset=offset,
            limit=limit,
        )

    def generate_questions(
        self, data: QuestionGenerateRequest
    ) -> QuestionGenerateResponse:
        """Сабақ материалы негізінде AI арқылы сұрақтар үлгісін жасау."""
        assignment = self._get_assignment_or_404(data.assignment_id)
        resolved_language = cast(
            LanguageCode,
            data.language or detect_prompt_language(data.lesson_text),
        )
        messages = build_question_generation_messages(
            data.lesson_text,
            count=data.count,
            language=resolved_language,
            question_type=data.question_type,
            assignment_title=assignment.title if assignment else None,
        )
        logger.info(
            "AI generate questions model=%s prompt_version=%s language=%s",
            self.llm.model,
            PROMPT_VERSION,
            resolved_language,
        )

        try:
            raw_output = self.llm.chat(
                messages, temperature=0.4, max_tokens=1024, response_format="json"
            )
        except OllamaUnavailableError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=_UNAVAILABLE_DETAIL,
            ) from exc
        except OllamaModelError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc),
            ) from exc

        questions = self._parse_generated_questions(
            raw_output,
            limit=data.count,
            default_type=data.question_type,
        )
        if not questions:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="AI сұрақтарды құрастыра алмады",
            )

        return QuestionGenerateResponse(
            model=self.llm.model,
            prompt_version=PROMPT_VERSION,
            language=resolved_language,
            questions=questions,
        )

    @staticmethod
    def _parse_correct_index(item: dict, options: list[str]) -> int | None:
        raw_index = item.get("correct_index")
        if isinstance(raw_index, int) and not isinstance(raw_index, bool):
            if 0 <= raw_index < len(options):
                return raw_index
        elif isinstance(raw_index, str) and raw_index.isdigit():
            idx = int(raw_index)
            if 0 <= idx < len(options):
                return idx

        correct_answer = item.get("correct_answer")
        if isinstance(correct_answer, str) and correct_answer.strip() in options:
            return options.index(correct_answer.strip())
        return None

    @classmethod
    def _parse_generated_questions(
        cls,
        raw_output: str,
        *,
        limit: int,
        default_type: str = "quiz",
    ) -> list[GeneratedQuestion]:
        cleaned = raw_output.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
            cleaned = re.sub(r"\s*```$", "", cleaned)

        try:
            parsed = json.loads(cleaned)
        except json.JSONDecodeError:
            parsed = None

        items: list[object] = []
        if isinstance(parsed, dict) and isinstance(parsed.get("questions"), list):
            items = parsed["questions"]
        elif isinstance(parsed, list):
            items = parsed

        questions: list[GeneratedQuestion] = []
        for item in items:
            if isinstance(item, str) and item.strip():
                questions.append(
                    GeneratedQuestion(question=item.strip(), question_type=default_type)
                )
            elif isinstance(item, dict):
                text = str(item.get("question", "")).strip()
                if not text:
                    continue
                q_type = str(item.get("question_type", default_type)).strip()
                q_type = q_type or default_type

                raw_options = item.get("options")
                options: list[str] = []
                if isinstance(raw_options, list):
                    options = [
                        str(opt).strip() for opt in raw_options if str(opt).strip()
                    ][:4]

                correct_index = cls._parse_correct_index(item, options)
                raw_hint = item.get("hint")
                hint = str(raw_hint).strip() if raw_hint else None
                questions.append(
                    GeneratedQuestion(
                        question=text,
                        question_type=q_type,
                        options=options,
                        correct_index=correct_index,
                        hint=hint,
                    )
                )

        if not questions:
            for line in cleaned.splitlines():
                text = re.sub(r"^\s*\d+[.)]\s*", "", line).strip(" -*\t")
                if len(text) >= 5:
                    questions.append(
                        GeneratedQuestion(question=text, question_type=default_type)
                    )

        return questions[:limit]
