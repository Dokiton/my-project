import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import engine
from app.core.deps import get_ai_service
from app.llm import FakeLLMClient, LLMError, OllamaClient
from app.main import app
from app.models.user import User
from app.services.ai_service import PROMPT_VERSION, AIService

client = TestClient(app)
SessionTest = sessionmaker(bind=engine, autocommit=False, autoflush=False)

_SAMPLE_LESSON = (
    "HTTP — гипермәтінді беру хаттамасы, клиент-сервер моделі бойынша жұмыс істейді. "
    "Сервер әр сұрауға мәртебе кодымен жауап береді."
)


class RaisingLLMClient(OllamaClient):
    """Әр шақыруда LLMError лақтыратын тесттік клиент."""

    def __init__(self) -> None:
        super().__init__(base_url="http://localhost:11434", model="qwen2.5:3b")

    def generate_json(
        self,
        messages: list[dict[str, str]],
        json_schema: dict,
        *,
        temperature: float = 0.4,
        max_tokens: int = 1024,
    ) -> str:
        raise LLMError("LLM уақытша қолжетімсіз")


class InvalidPayloadLLMClient(OllamaClient):
    """Жарамсыз JSON немесе нұсқалар шегінен тыс индекс қайтаратын клиент."""

    def __init__(self, raw_payload: str) -> None:
        super().__init__(base_url="http://localhost:11434", model="qwen2.5:3b")
        self.raw_payload = raw_payload

    def generate_json(
        self,
        messages: list[dict[str, str]],
        json_schema: dict,
        *,
        temperature: float = 0.4,
        max_tokens: int = 1024,
    ) -> str:
        return self.raw_payload


@pytest.fixture
def db_session():
    session = SessionTest()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def teacher_user(db_session: Session) -> User:
    user = User(
        keycloak_id=f"kc-tch-{uuid4().hex[:10]}",
        email=f"tch_{uuid4().hex[:8]}@edu.kz",
        full_name="Оқытушы Тест",
        role="teacher",
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


@pytest.fixture
def student_user(db_session: Session) -> User:
    user = User(
        keycloak_id=f"kc-stu-{uuid4().hex[:10]}",
        email=f"stu_{uuid4().hex[:8]}@edu.kz",
        full_name="Студент Тест",
        role="student",
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


@pytest.fixture
def override_ai_service(db_session: Session):
    def _apply(llm_client: OllamaClient) -> None:
        app.dependency_overrides[get_ai_service] = lambda: AIService(
            db=db_session,
            llm=llm_client,
        )

    try:
        yield _apply
    finally:
        app.dependency_overrides.pop(get_ai_service, None)


def test_generate_questions_fake_llm_returns_200_ai(
    teacher_user: User,
    auth_headers,
    override_ai_service,
) -> None:
    payload = json.dumps(
        {
            "questions": [
                {
                    "question": "HTTP деген не?",
                    "question_type": "quiz",
                    "options": [
                        "Гипермәтінді беру хаттамасы",
                        "Деректер қоры",
                        "Операциялық жүйе",
                        "Компилятор",
                    ],
                    "correct_index": 0,
                    "hint": "Анықтамаға қараңыз.",
                }
            ]
        },
        ensure_ascii=False,
    )
    override_ai_service(FakeLLMClient(chat_reply=payload))

    resp = client.post(
        "/api/v1/ai/generate-questions",
        json={"lesson_text": _SAMPLE_LESSON, "count": 1, "language": "kk"},
        headers=auth_headers(teacher_user),
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["source"] == "ai"
    assert body["warning"] is None
    assert body["prompt_version"] == PROMPT_VERSION
    assert len(body["questions"]) == 1
    assert len(body["questions"][0]["options"]) == 4


def test_generate_questions_llm_error_returns_fallback_with_warning(
    teacher_user: User,
    auth_headers,
    override_ai_service,
) -> None:
    override_ai_service(RaisingLLMClient())

    resp = client.post(
        "/api/v1/ai/generate-questions",
        json={"lesson_text": _SAMPLE_LESSON, "count": 2, "language": "kk"},
        headers=auth_headers(teacher_user),
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["source"] == "fallback"
    assert body["warning"]
    assert len(body["questions"]) == 2


def test_generate_questions_invalid_json_and_oob_index_return_fallback(
    teacher_user: User,
    auth_headers,
    override_ai_service,
) -> None:
    # correct_index=3, бірақ нұсқалар саны тек 2 -> ValidationError -> fallback
    out_of_bounds_json = json.dumps(
        {
            "questions": [
                {
                    "question": "HTTP қай модельмен жұмыс істейді?",
                    "question_type": "quiz",
                    "options": ["Клиент-сервер", "P2P"],
                    "correct_index": 3,
                }
            ]
        },
        ensure_ascii=False,
    )
    override_ai_service(InvalidPayloadLLMClient(out_of_bounds_json))

    resp_oob = client.post(
        "/api/v1/ai/generate-questions",
        json={"lesson_text": _SAMPLE_LESSON, "count": 1, "language": "kk"},
        headers=auth_headers(teacher_user),
    )
    assert resp_oob.status_code == 200
    assert resp_oob.json()["source"] == "fallback"
    assert resp_oob.json()["warning"]

    override_ai_service(InvalidPayloadLLMClient("жарамсыз json мәтіні"))
    resp_bad = client.post(
        "/api/v1/ai/generate-questions",
        json={"lesson_text": _SAMPLE_LESSON, "count": 1, "language": "kk"},
        headers=auth_headers(teacher_user),
    )
    assert resp_bad.status_code == 200
    assert resp_bad.json()["source"] == "fallback"
    assert resp_bad.json()["warning"]

    placeholder_json = json.dumps(
        {
            "questions": [
                {
                    "question": "HTTPS қай хаттамаға жатады?",
                    "question_type": "quiz",
                    "options": ["option A", "option B", "option C", "option D"],
                    "correct_index": 0,
                }
            ]
        },
        ensure_ascii=False,
    )
    override_ai_service(InvalidPayloadLLMClient(placeholder_json))
    resp_placeholder = client.post(
        "/api/v1/ai/generate-questions",
        json={"lesson_text": _SAMPLE_LESSON, "count": 1, "language": "kk"},
        headers=auth_headers(teacher_user),
    )
    assert resp_placeholder.status_code == 200
    assert resp_placeholder.json()["source"] == "fallback"
    assert resp_placeholder.json()["warning"]


def test_generate_questions_forbidden_role_403_and_invalid_input_422(
    teacher_user: User,
    student_user: User,
    auth_headers,
    override_ai_service,
) -> None:
    override_ai_service(FakeLLMClient())

    forbidden = client.post(
        "/api/v1/ai/generate-questions",
        json={"lesson_text": _SAMPLE_LESSON, "count": 1},
        headers=auth_headers(student_user),
    )
    assert forbidden.status_code == 403

    short_text = client.post(
        "/api/v1/ai/generate-questions",
        json={"lesson_text": "Аз", "count": 1},
        headers=auth_headers(teacher_user),
    )
    assert short_text.status_code == 422

    too_many = client.post(
        "/api/v1/ai/generate-questions",
        json={"lesson_text": _SAMPLE_LESSON, "count": 99},
        headers=auth_headers(teacher_user),
    )
    assert too_many.status_code == 422


def test_fallback_places_correct_answer_inside_options() -> None:
    questions = AIService._build_fallback_questions(
        _SAMPLE_LESSON,
        count=2,
        language="kk",
        question_type="quiz",
    )
    assert len(questions) == 2
    for q in questions:
        assert q.correct_index is not None
        assert 0 <= q.correct_index < len(q.options)
        correct_option = q.options[q.correct_index]
        assert correct_option in q.options
        assert len(correct_option.strip()) > 0
    assert "гипермәтінді беру хаттамасы" in questions[0].options[
        questions[0].correct_index
    ]
