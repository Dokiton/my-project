from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterator, Sequence
from typing import cast
from uuid import UUID

from fastapi import HTTPException, status
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.llm import (
    PROMPT_VERSION,
    QUESTION_GENERATION_SYSTEM_PROMPT,
    LLMError,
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
    LLMQuestionsPayload,
    QuestionGenerateRequest,
    QuestionGenerateResponse,
)

logger = logging.getLogger(__name__)
SYSTEM_PROMPT = QUESTION_GENERATION_SYSTEM_PROMPT
_UNAVAILABLE_DETAIL = "ЖИ көмекшісі уақытша қолжетімсіз"
_FALLBACK_WARNING_KZ = (
    "Жергілікті LLM қолжетімсіз немесе жарамсыз формат қайтарды; "
    "мәтін негізінде резервтік дайындама жасалды."
)
_FALLBACK_WARNING_RU = (
    "Локальная LLM недоступна или вернула невалидный формат; "
    "сформирована резервная заготовка по тексту."
)
_FALLBACK_WARNING_EN = (
    "Local LLM was unavailable or returned invalid output; "
    "rule-based fallback questions were generated."
)


def build_prompt(
    req: QuestionGenerateRequest,
    *,
    assignment_title: str | None = None,
) -> list[dict[str, str]]:
    """Пайдаланушы мәтінін <<< >>> ішіне орап, LLM промптын құру."""
    return build_question_generation_messages(
        req.lesson_text,
        count=req.count,
        language=req.language,
        question_type=req.question_type,
        assignment_title=assignment_title,
    )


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
            logger.warning(
                "AI hint failed reason=%s prompt_version=%s",
                type(exc).__name__,
                PROMPT_VERSION,
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=_UNAVAILABLE_DETAIL,
            ) from exc
        except OllamaModelError as exc:
            logger.warning(
                "AI hint model error reason=%s prompt_version=%s",
                type(exc).__name__,
                PROMPT_VERSION,
            )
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
        """Сабақ материалынан сұрақтар жасау (қате болса — fallback + warning)."""
        assignment = self._get_assignment_or_404(data.assignment_id)
        resolved_language = cast(
            LanguageCode,
            data.language or detect_prompt_language(data.lesson_text),
        )
        messages = build_prompt(
            data,
            assignment_title=assignment.title if assignment else None,
        )
        logger.info(
            "AI generate questions model=%s prompt_version=%s language=%s",
            self.llm.model,
            PROMPT_VERSION,
            resolved_language,
        )

        try:
            raw_output = self.llm.generate_json(
                messages,
                LLMQuestionsPayload.model_json_schema(),
            )
            cleaned = self._strip_code_fences(raw_output)
            payload = LLMQuestionsPayload.model_validate_json(cleaned)
        except (LLMError, ValidationError) as exc:
            logger.warning(
                "AI question generation fallback reason=%s prompt_version=%s model=%s",
                type(exc).__name__,
                PROMPT_VERSION,
                self.llm.model,
            )
            return self._build_fallback_response(data, resolved_language)

        if not payload.questions:
            logger.warning(
                "AI question generation fallback reason=empty_questions "
                "prompt_version=%s model=%s",
                PROMPT_VERSION,
                self.llm.model,
            )
            return self._build_fallback_response(data, resolved_language)

        return QuestionGenerateResponse(
            model=self.llm.model,
            prompt_version=PROMPT_VERSION,
            language=resolved_language,
            source="ai",
            warning=None,
            questions=payload.questions[: data.count],
        )

    @staticmethod
    def _strip_code_fences(raw_output: str) -> str:
        cleaned = raw_output.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
            cleaned = re.sub(r"\s*```$", "", cleaned)
        return cleaned

    @classmethod
    def _build_fallback_response(
        cls,
        data: QuestionGenerateRequest,
        language: LanguageCode,
    ) -> QuestionGenerateResponse:
        warning_map = {
            "kk": _FALLBACK_WARNING_KZ,
            "ru": _FALLBACK_WARNING_RU,
            "en": _FALLBACK_WARNING_EN,
        }
        questions = cls._build_fallback_questions(
            data.lesson_text,
            count=data.count,
            language=language,
            question_type=data.question_type,
        )
        return QuestionGenerateResponse(
            model="rule-based-fallback",
            prompt_version=PROMPT_VERSION,
            language=language,
            source="fallback",
            warning=warning_map[language],
            questions=questions,
        )

    @classmethod
    def _build_fallback_questions(
        cls,
        lesson_text: str,
        *,
        count: int,
        language: LanguageCode,
        question_type: str,
    ) -> list[GeneratedQuestion]:
        sentences = [
            s.strip()
            for s in re.split(r"(?<=[.!?])\s+|\n+", lesson_text.strip())
            if len(s.strip()) >= 12
        ]
        if not sentences:
            sentences = [lesson_text.strip()[:160]]

        questions: list[GeneratedQuestion] = []
        for idx in range(count):
            sentence = sentences[idx % len(sentences)]
            questions.append(
                cls._sentence_to_question(
                    sentence,
                    language=language,
                    question_type=question_type,
                )
            )
        return questions

    @staticmethod
    def _sentence_to_question(
        sentence: str,
        *,
        language: LanguageCode,
        question_type: str,
    ) -> GeneratedQuestion:
        snippet = sentence[:140].rstrip(" .")
        match = re.match(r"^([^—:-]{2,60})\s*[—:-]\s*(.+)$", snippet)

        if question_type == "quiz":
            if match:
                term = match.group(1).strip()
                definition = match.group(2).strip()
                if language == "ru":
                    q_text = f"Что согласно материалу урока означает «{term}»?"
                    options = [
                        definition,
                        f"{term} не используется в рамках данного урока",
                        f"{term} является устаревшим аппаратным интерфейсом",
                        f"{term} заменяет операционную систему целиком",
                    ]
                    hint = f"Проверьте определение «{term}» в тексте урока."
                elif language == "kk":
                    q_text = f"Сабақ мәтіні бойынша «{term}» деген не?"
                    options = [
                        definition,
                        f"«{term}» осы сабақта мүлде қолданылмайды",
                        f"«{term}» тек аппараттық құрылғыны білдіреді",
                        f"«{term}» операциялық жүйені толық алмастырады",
                    ]
                    hint = f"Сабақ мәтініндегі «{term}» анықтамасын қараңыз."
                else:
                    q_text = f"According to the lesson text, what is '{term}'?"
                    options = [
                        definition,
                        f"'{term}' is unrelated to the lesson topic",
                        f"'{term}' is strictly a physical hardware cable",
                        f"'{term}' replaces the entire operating system",
                    ]
                    hint = f"Check the definition of '{term}' in the lesson text."
            else:
                if language == "ru":
                    q_text = "Какое утверждение соответствует тексту урока?"
                    options = [
                        snippet,
                        "В материале урока утверждается противоположное",
                        "Данная тема не рассматривается в тексте урока",
                        "Описанный механизм полностью запрещён к применению",
                    ]
                    hint = "Сверьте варианты с исходным текстом урока."
                elif language == "kk":
                    q_text = "Төмендегі тұжырымдардың қайсысы сабақ мәтініне сай?"
                    options = [
                        snippet,
                        "Сабақ мәтінінде бұған қарама-қарсы пікір айтылған",
                        "Бұл тақырып сабақ материалында мүлде қарастырылмайды",
                        "Сипатталған тәсілді қолдануға толық тыйым салынған",
                    ]
                    hint = "Нұсқаларды сабақтың бастапқы мәтінімен салыстырыңыз."
                else:
                    q_text = "Which statement matches the lesson material?"
                    options = [
                        snippet,
                        "The lesson text states the exact opposite",
                        "This topic is not mentioned in the lesson material",
                        "The described approach is strictly forbidden",
                    ]
                    hint = "Compare the options against the lesson text."

            return GeneratedQuestion(
                question=q_text,
                question_type="quiz",
                options=options,
                correct_index=0,
                hint=hint,
            )

        if language == "ru":
            q_text = f"Объясните своими словами утверждение из урока: «{snippet}»."
            hint = "Опирайтесь на факты из предоставленного фрагмента."
        elif language == "kk":
            q_text = (
                f"Сабақтағы мына тұжырымды өз сөзіңізбен түсіндіріңіз: «{snippet}»."
            )
            hint = "Берілген мәтін үзіндісіндегі фактілерге сүйеніңіз."
        else:
            q_text = f"Explain in your own words: '{snippet}'."
            hint = "Base your answer on the provided lesson excerpt."

        return GeneratedQuestion(
            question=q_text,
            question_type="open",
            options=[],
            correct_index=None,
            hint=hint,
        )
