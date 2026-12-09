import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import engine
from app.llm import FakeOllamaClient, get_ollama_client
from app.main import app
from app.models.assignment import Assignment
from app.models.course import Course
from app.models.quiz import Quiz
from app.models.submission import Submission
from app.models.user import User

client = TestClient(app)
SessionTest = sessionmaker(bind=engine, autocommit=False, autoflush=False)

_VALID_AI_QUESTIONS_JSON = json.dumps(
    {
        "questions": [
            {
                "question": "HTTP хаттамасы қай модель бойынша жұмыс істейді?",
                "question_type": "quiz",
                "options": [
                    "Клиент-сервер моделі бойынша",
                    "Тек жергілікті файлдар арқылы",
                    "Аппараттық үзіліс арқылы",
                    "Компилятор арқылы",
                ],
                "correct_index": 0,
                "hint": "Мәтіннің бірінші сөйлеміне қараңыз.",
            }
        ]
    },
    ensure_ascii=False,
)


# ==============================================================================
# Жергілікті фикстуралар (бар conftest.py::auth_headers фикстурасымен бірге)
# ==============================================================================


@pytest.fixture
def db_session():
    session = SessionTest()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def student_user(db_session: Session) -> User:
    user = User(
        keycloak_id=f"kc-bnd-stu-{uuid4().hex[:10]}",
        email=f"bnd_stu_{uuid4().hex[:8]}@edu.kz",
        full_name="Boundary Student",
        role="student",
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


@pytest.fixture
def teacher_user(db_session: Session) -> User:
    user = User(
        keycloak_id=f"kc-bnd-tch-{uuid4().hex[:10]}",
        email=f"bnd_tch_{uuid4().hex[:8]}@edu.kz",
        full_name="Boundary Teacher",
        role="teacher",
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


@pytest.fixture
def admin_user(db_session: Session) -> User:
    user = User(
        keycloak_id=f"kc-bnd-adm-{uuid4().hex[:10]}",
        email=f"bnd_adm_{uuid4().hex[:8]}@edu.kz",
        full_name="Boundary Admin",
        role="admin",
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


@pytest.fixture
def course_obj(db_session: Session, teacher_user: User) -> Course:
    course = Course(
        title="Шекаралық тест курсы",
        description="Тестке арналған курс",
        teacher_id=teacher_user.id,
    )
    db_session.add(course)
    db_session.commit()
    db_session.refresh(course)
    return course


@pytest.fixture
def assignment_obj(db_session: Session, course_obj: Course) -> Assignment:
    assignment = Assignment(
        title="Шекаралық тест тапсырмасы",
        description="Тестке арналған тапсырма",
        course_id=course_obj.id,
    )
    db_session.add(assignment)
    db_session.commit()
    db_session.refresh(assignment)
    return assignment


@pytest.fixture
def submission_obj(
    db_session: Session, assignment_obj: Assignment, student_user: User
) -> Submission:
    submission = Submission(
        assignment_id=assignment_obj.id,
        student_id=student_user.id,
        code="print('ok')",
        status="submitted",
    )
    db_session.add(submission)
    db_session.commit()
    db_session.refresh(submission)
    return submission


@pytest.fixture
def quiz_obj(db_session: Session, teacher_user: User) -> Quiz:
    quiz = Quiz(
        title="Шекаралық тест",
        description="Сұрақтар тесті",
        author_id=teacher_user.id,
    )
    db_session.add(quiz)
    db_session.commit()
    db_session.refresh(quiz)
    return quiz


@pytest.fixture(autouse=True)
def fake_llm_override():
    """Нақты Ollama/LLM шақырмау үшін FakeOllamaClient орнатады."""
    fake_client = FakeOllamaClient(
        chat_reply="Цикл шекарасын тексеріңіз.",
        stream_chunks=["Цикл ", "шекарасын ", "тексеріңіз."],
    )
    app.dependency_overrides[get_ollama_client] = lambda: fake_client
    try:
        yield fake_client
    finally:
        app.dependency_overrides.pop(get_ollama_client, None)


# ==============================================================================
# 1. AI СХЕМАЛАРЫНЫҢ ШЕКАРАЛЫҚ ТЕСТТЕРІ (docs/ai-feature-spec.md & schemas/ai.py)
# ==============================================================================


@pytest.mark.parametrize(
    ("payload_patch", "expected_field"),
    [
        ({"lesson_text": "abcd"}, "lesson_text"),
        ({"lesson_text": "  abcd  "}, "lesson_text"),
        ({"lesson_text": "a" * 12001}, "lesson_text"),
        ({"count": 0}, "count"),
        ({"count": 11}, "count"),
        ({"language": "fr"}, "language"),
        ({"question_type": "essay"}, "question_type"),
        ({"assignment_id": "not-a-uuid"}, "assignment_id"),
    ],
    ids=[
        "lesson_text_min_minus_1",
        "lesson_text_trimmed_min_minus_1",
        "lesson_text_max_plus_1",
        "count_min_minus_1",
        "count_max_plus_1",
        "language_out_of_list",
        "question_type_out_of_list",
        "assignment_id_invalid_uuid",
    ],
)
def test_generate_questions_out_of_bounds_returns_422(
    teacher_user: User,
    auth_headers,
    payload_patch: dict,
    expected_field: str,
) -> None:
    payload = {
        "lesson_text": "HTTP — клиент-сервер хаттамасы.",
        "count": 3,
        "language": "kk",
        "question_type": "quiz",
        **payload_patch,
    }
    resp = client.post(
        "/api/v1/ai/generate-questions",
        json=payload,
        headers=auth_headers(teacher_user),
    )
    assert resp.status_code == 422
    detail = resp.json()["detail"]
    assert detail[0]["loc"][-1] == expected_field


@pytest.mark.parametrize(
    "payload_patch",
    [
        {"lesson_text": "abcde"},
        {"lesson_text": "  abcde  "},
        {"lesson_text": "a" * 12000},
        {"count": 1},
        {"count": 10},
        {"language": "kk"},
        {"language": "ru"},
        {"language": "en"},
        {"language": None},
        {"question_type": "quiz"},
        {"question_type": "open"},
    ],
    ids=[
        "lesson_text_exact_min_5",
        "lesson_text_trimmed_exact_min_5",
        "lesson_text_exact_max_12000",
        "count_exact_min_1",
        "count_exact_max_10",
        "language_kk",
        "language_ru",
        "language_en",
        "language_none",
        "question_type_quiz",
        "question_type_open",
    ],
)
def test_generate_questions_exact_boundaries_return_200(
    teacher_user: User,
    auth_headers,
    fake_llm_override: FakeOllamaClient,
    payload_patch: dict,
) -> None:
    fake_llm_override.chat_reply = _VALID_AI_QUESTIONS_JSON
    payload = {
        "lesson_text": "HTTP — клиент-сервер хаттамасы.",
        "count": 1,
        "language": "kk",
        "question_type": "quiz",
        **payload_patch,
    }
    resp = client.post(
        "/api/v1/ai/generate-questions",
        json=payload,
        headers=auth_headers(teacher_user),
    )
    assert resp.status_code == 200


@pytest.mark.parametrize(
    ("payload_patch", "expected_field"),
    [
        ({"prompt": "abcd"}, "prompt"),
        ({"prompt": "  abcd  "}, "prompt"),
        ({"prompt": "a" * 4001}, "prompt"),
        ({"code": "x" * 12001}, "code"),
        ({"assignment_id": "invalid-uuid"}, "assignment_id"),
    ],
    ids=[
        "prompt_min_minus_1",
        "prompt_trimmed_min_minus_1",
        "prompt_max_plus_1",
        "code_max_plus_1",
        "assignment_id_invalid_uuid",
    ],
)
def test_ai_hints_out_of_bounds_returns_422(
    student_user: User,
    auth_headers,
    payload_patch: dict,
    expected_field: str,
) -> None:
    payload = {"prompt": "Цикл неге қате береді?", **payload_patch}
    resp = client.post(
        "/api/v1/ai/hints",
        json=payload,
        headers=auth_headers(student_user),
    )
    assert resp.status_code == 422
    assert resp.json()["detail"][0]["loc"][-1] == expected_field

    stream_resp = client.post(
        "/api/v1/ai/hints/stream",
        json=payload,
        headers=auth_headers(student_user),
    )
    assert stream_resp.status_code == 422
    assert stream_resp.json()["detail"][0]["loc"][-1] == expected_field


@pytest.mark.parametrize(
    "payload_patch",
    [
        {"prompt": "abcde"},
        {"prompt": "  abcde  "},
        {"prompt": "a" * 4000},
        {"code": None},
        {"code": ""},
        {"code": "x" * 12000},
    ],
    ids=[
        "prompt_exact_min_5",
        "prompt_trimmed_exact_min_5",
        "prompt_exact_max_4000",
        "code_none",
        "code_empty",
        "code_exact_max_12000",
    ],
)
def test_ai_hints_exact_boundaries_return_200(
    student_user: User,
    auth_headers,
    payload_patch: dict,
) -> None:
    payload = {"prompt": "Цикл неге қате береді?", **payload_patch}
    resp = client.post(
        "/api/v1/ai/hints",
        json=payload,
        headers=auth_headers(student_user),
    )
    assert resp.status_code == 200

    stream_resp = client.post(
        "/api/v1/ai/hints/stream",
        json=payload,
        headers=auth_headers(student_user),
    )
    assert stream_resp.status_code == 200


@pytest.mark.parametrize(
    ("query_params", "expected_field"),
    [
        ({"offset": -1}, "offset"),
        ({"limit": 0}, "limit"),
        ({"limit": 101}, "limit"),
    ],
    ids=[
        "offset_min_minus_1",
        "limit_min_minus_1",
        "limit_max_plus_1",
    ],
)
def test_ai_hints_my_query_out_of_bounds_returns_422(
    student_user: User,
    auth_headers,
    query_params: dict,
    expected_field: str,
) -> None:
    resp = client.get(
        "/api/v1/ai/hints/my",
        params=query_params,
        headers=auth_headers(student_user),
    )
    assert resp.status_code == 422
    assert resp.json()["detail"][0]["loc"][-1] == expected_field


@pytest.mark.parametrize(
    "query_params",
    [
        {"offset": 0},
        {"limit": 1},
        {"limit": 100},
    ],
    ids=[
        "offset_exact_min_0",
        "limit_exact_min_1",
        "limit_exact_max_100",
    ],
)
def test_ai_hints_my_query_exact_boundaries_return_200(
    student_user: User,
    auth_headers,
    query_params: dict,
) -> None:
    resp = client.get(
        "/api/v1/ai/hints/my",
        params=query_params,
        headers=auth_headers(student_user),
    )
    assert resp.status_code == 200


# ==============================================================================
# 2. ҚАЛҒАН СХЕМАЛАРДЫҢ ШЕКАРАЛЫҚ ТЕСТТЕРІ (backend/app/schemas/*.py)
# ==============================================================================


@pytest.mark.parametrize(
    ("title", "expected_status"),
    [
        ("ab", 422),
        ("a" * 201, 422),
        ("abc", 201),
        ("a" * 200, 201),
    ],
    ids=[
        "course_title_min_minus_1",
        "course_title_max_plus_1",
        "course_title_exact_min_3",
        "course_title_exact_max_200",
    ],
)
def test_course_create_title_boundaries(
    teacher_user: User,
    auth_headers,
    title: str,
    expected_status: int,
) -> None:
    resp = client.post(
        "/api/courses",
        json={"title": title},
        headers=auth_headers(teacher_user),
    )
    assert resp.status_code == expected_status
    if expected_status == 422:
        assert resp.json()["detail"][0]["loc"][-1] == "title"


@pytest.mark.parametrize(
    ("title", "expected_status"),
    [
        ("ab", 422),
        ("a" * 201, 422),
        ("abc", 201),
        ("a" * 200, 201),
    ],
    ids=[
        "assignment_title_min_minus_1",
        "assignment_title_max_plus_1",
        "assignment_title_exact_min_3",
        "assignment_title_exact_max_200",
    ],
)
def test_assignment_create_title_boundaries(
    teacher_user: User,
    course_obj: Course,
    auth_headers,
    title: str,
    expected_status: int,
) -> None:
    resp = client.post(
        "/api/v1/assignments",
        json={"title": title, "course_id": str(course_obj.id)},
        headers=auth_headers(teacher_user),
    )
    assert resp.status_code == expected_status
    if expected_status == 422:
        assert resp.json()["detail"][0]["loc"][-1] == "title"


@pytest.mark.parametrize(
    ("query_params", "expected_status", "expected_field"),
    [
        ({"offset": -1}, 422, "offset"),
        ({"limit": 0}, 422, "limit"),
        ({"limit": 101}, 422, "limit"),
        ({"offset": 0}, 200, None),
        ({"limit": 1}, 200, None),
        ({"limit": 100}, 200, None),
    ],
    ids=[
        "assignments_offset_min_minus_1",
        "assignments_limit_min_minus_1",
        "assignments_limit_max_plus_1",
        "assignments_offset_exact_min_0",
        "assignments_limit_exact_min_1",
        "assignments_limit_exact_max_100",
    ],
)
def test_assignments_list_query_boundaries(
    query_params: dict,
    expected_status: int,
    expected_field: str | None,
) -> None:
    resp = client.get("/api/v1/assignments", params=query_params)
    assert resp.status_code == expected_status
    if expected_status == 422:
        assert resp.json()["detail"][0]["loc"][-1] == expected_field


@pytest.mark.parametrize(
    ("payload_patch", "expected_status", "expected_field"),
    [
        ({"code": ""}, 422, "code"),
        ({"file_name": "f" * 256}, 422, "file_name"),
        ({"code": "x"}, 201, None),
        ({"file_name": "f" * 255}, 201, None),
    ],
    ids=[
        "submission_code_min_minus_1",
        "submission_file_name_max_plus_1",
        "submission_code_exact_min_1",
        "submission_file_name_exact_max_255",
    ],
)
def test_submission_create_boundaries(
    assignment_obj: Assignment,
    student_user: User,
    payload_patch: dict,
    expected_status: int,
    expected_field: str | None,
) -> None:
    payload = {
        "assignment_id": str(assignment_obj.id),
        "student_id": str(student_user.id),
        "code": "print(1)",
        **payload_patch,
    }
    resp = client.post("/api/v1/submissions", json=payload)
    assert resp.status_code == expected_status
    if expected_status == 422:
        assert resp.json()["detail"][0]["loc"][-1] == expected_field


@pytest.mark.parametrize(
    ("grade", "expected_status"),
    [
        (-1, 422),
        (101, 422),
        (0, 200),
        (100, 200),
    ],
    ids=[
        "grade_min_minus_1",
        "grade_max_plus_1",
        "grade_exact_min_0",
        "grade_exact_max_100",
    ],
)
def test_submission_grade_boundaries(
    submission_obj: Submission,
    grade: int,
    expected_status: int,
) -> None:
    resp = client.patch(
        f"/api/v1/submissions/{submission_obj.id}/grade",
        json={"grade": grade},
    )
    assert resp.status_code == expected_status
    if expected_status == 422:
        assert resp.json()["detail"][0]["loc"][-1] == "grade"


@pytest.mark.parametrize(
    ("title", "expected_status"),
    [
        ("", 422),
        ("a" * 201, 422),
        ("a", 201),
        ("a" * 200, 201),
    ],
    ids=[
        "quiz_create_title_min_minus_1",
        "quiz_create_title_max_plus_1",
        "quiz_create_title_exact_min_1",
        "quiz_create_title_exact_max_200",
    ],
)
def test_quiz_create_title_boundaries(
    teacher_user: User,
    auth_headers,
    title: str,
    expected_status: int,
) -> None:
    resp = client.post(
        "/api/quizzes",
        json={"title": title},
        headers=auth_headers(teacher_user),
    )
    assert resp.status_code == expected_status
    if expected_status == 422:
        assert resp.json()["detail"][0]["loc"][-1] == "title"


@pytest.mark.parametrize(
    ("title", "expected_status"),
    [
        ("", 422),
        ("a" * 201, 422),
        ("a", 200),
        ("a" * 200, 200),
    ],
    ids=[
        "quiz_update_title_min_minus_1",
        "quiz_update_title_max_plus_1",
        "quiz_update_title_exact_min_1",
        "quiz_update_title_exact_max_200",
    ],
)
def test_quiz_update_title_boundaries(
    teacher_user: User,
    quiz_obj: Quiz,
    auth_headers,
    title: str,
    expected_status: int,
) -> None:
    resp = client.patch(
        f"/api/quizzes/{quiz_obj.id}",
        json={"title": title},
        headers=auth_headers(teacher_user),
    )
    assert resp.status_code == expected_status
    if expected_status == 422:
        assert resp.json()["detail"][0]["loc"][-1] == "title"


@pytest.mark.parametrize(
    ("payload_patch", "expected_status", "expected_field"),
    [
        ({"text": ""}, 422, "text"),
        ({"options": ["only_one"]}, 422, "options"),
        ({"correct_index": -1}, 422, "correct_index"),
        ({"text": "?", "options": ["A", "B"], "correct_index": 0}, 201, None),
    ],
    ids=[
        "question_text_min_minus_1",
        "question_options_min_minus_1",
        "question_correct_index_min_minus_1",
        "question_exact_min_all_fields",
    ],
)
def test_question_create_boundaries(
    teacher_user: User,
    quiz_obj: Quiz,
    auth_headers,
    payload_patch: dict,
    expected_status: int,
    expected_field: str | None,
) -> None:
    payload = {
        "text": "Сұрақ?",
        "options": ["Нұсқа 1", "Нұсқа 2"],
        "correct_index": 0,
        **payload_patch,
    }
    resp = client.post(
        f"/api/quizzes/{quiz_obj.id}/questions",
        json=payload,
        headers=auth_headers(teacher_user),
    )
    assert resp.status_code == expected_status
    if expected_status == 422:
        assert resp.json()["detail"][0]["loc"][-1] == expected_field


# ==============================================================================
# 3. 401 ТОРЫ: PROTECTED ЭНДПОИНТТЕР (токенсіз -> 401)
# ==============================================================================
# Ескерту (docs/api.md мен нақты роутерлер арасындағы алшақтық, А нұсқасы):
# - Роутерлерде courses/users префиксі `/api/...` (docs/api.md-де `/api/v1/...`).
# - Төмендегі docs/api.md маршруттарында ағымдағы роутерлерде auth-тәуелділік жоқ
#   немесе маршрут әлі іске асырылмаған (кодты тестке бейімдемейміз):
#   GET /api/courses, GET /api/courses/{id}, GET /api/v1/assignments,
#   GET /api/v1/assignments/{id}, POST /api/v1/submissions,
#   GET /api/v1/submissions/my, GET /api/v1/submissions/{id},
#   GET /api/v1/assignments/{id}/submissions, PATCH /api/v1/submissions/{id}/grade,
#   PATCH /api/v1/users/{id}/role.

_DUMMY_UUID = "00000000-0000-0000-0000-000000000001"

PROTECTED: list[tuple[str, str, dict | None]] = [
    # Auth & Users
    ("GET", "/api/auth/me", None),
    ("GET", "/api/users/me", None),
    ("GET", "/api/users", None),
    ("GET", f"/api/users/{_DUMMY_UUID}", None),
    ("DELETE", f"/api/users/{_DUMMY_UUID}", None),
    # Courses
    ("POST", "/api/courses", {"title": "Курс атауы"}),
    ("GET", "/api/courses/my", None),
    ("POST", f"/api/courses/{_DUMMY_UUID}/enroll", None),
    ("GET", f"/api/courses/{_DUMMY_UUID}/students", None),
    # Assignments
    ("POST", "/api/v1/assignments", {"title": "Тапсырма", "course_id": _DUMMY_UUID}),
    # Quizzes, Questions, Attempts
    ("GET", "/api/quizzes", None),
    ("POST", "/api/quizzes", {"title": "Тест"}),
    ("GET", f"/api/quizzes/{_DUMMY_UUID}", None),
    ("PATCH", f"/api/quizzes/{_DUMMY_UUID}", {"title": "Тест"}),
    ("DELETE", f"/api/quizzes/{_DUMMY_UUID}", None),
    (
        "POST",
        f"/api/quizzes/{_DUMMY_UUID}/questions",
        {"text": "Сұрақ", "options": ["А", "Б"], "correct_index": 0},
    ),
    ("POST", f"/api/quizzes/{_DUMMY_UUID}/publish", None),
    ("POST", f"/api/quizzes/{_DUMMY_UUID}/attempts", {"answers": [0]}),
    ("PATCH", f"/api/questions/{_DUMMY_UUID}", {"text": "Жаңартылған"}),
    ("DELETE", f"/api/questions/{_DUMMY_UUID}", None),
    ("GET", "/api/attempts/me", None),
    # AI endpoints (docs/api.md + docs/ai-feature-spec.md)
    ("POST", "/api/v1/ai/hints", {"prompt": "Неге қате шықты?"}),
    ("POST", "/api/v1/ai/hints/stream", {"prompt": "Неге қате шықты?"}),
    ("GET", "/api/v1/ai/hints/my", None),
    (
        "POST",
        "/api/v1/ai/generate-questions",
        {"lesson_text": "HTTP — клиент-сервер хаттамасы."},
    ),
]


@pytest.mark.parametrize(
    ("method", "path", "json_body"),
    PROTECTED,
    ids=[f"{method} {path}" for method, path, _ in PROTECTED],
)
def test_protected_endpoints_require_token_401(
    method: str,
    path: str,
    json_body: dict | None,
) -> None:
    kwargs = {"json": json_body} if json_body is not None else {}
    resp = client.request(method, path, **kwargs)
    assert resp.status_code == 401
