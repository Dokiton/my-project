"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

import { ApiError, request } from "./lib/api";
import { initAuth, login, logout } from "./lib/auth";

type UserRole = "student" | "teacher" | "admin";

interface UserProfile {
  id: string;
  keycloak_id: string;
  email: string;
  full_name: string;
  role: UserRole;
}

interface GeneratedQuestion {
  question: string;
  question_type: "quiz" | "open" | string;
  options: string[];
  correct_index: number | null;
  hint: string | null;
}

interface QuestionGenerateResponse {
  model: string;
  prompt_version: string;
  language: "kk" | "ru" | "en";
  source: "ai" | "fallback";
  warning: string | null;
  questions: GeneratedQuestion[];
}

interface QuizSummary {
  id: string;
  title: string;
  description: string | null;
  is_published: boolean;
}

interface AIHintRead {
  id: string;
  prompt: string;
  response: string;
  assignment_id: string | null;
  user_id: string;
  created_at: string;
}

interface DraftQuestionState extends GeneratedQuestion {
  saved?: boolean;
}

function formatError(err: unknown): string {
  if (err instanceof ApiError) {
    return `Қате ${err.status}: ${err.detail}`;
  }
  if (err instanceof Error) {
    return err.message;
  }
  return "Белгісіз қате орын алды";
}

export default function HomePage() {
  const [authReady, setAuthReady] = useState(false);
  const [user, setUser] = useState<UserProfile | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);

  // Teacher state (US-2.4)
  const [lessonText, setLessonText] = useState(
    "HTTP — гипермәтінді беру хаттамасы, клиент-сервер моделі бойынша TCP үстінде жұмыс істейді. Негізгі әдістері: GET және POST."
  );
  const [count, setCount] = useState(2);
  const [language, setLanguage] = useState<string>("kk");
  const [questionType, setQuestionType] = useState<"quiz" | "open">("quiz");
  const [aiThinking, setAiThinking] = useState(false);
  const [aiResult, setAiResult] = useState<QuestionGenerateResponse | null>(
    null
  );
  const [draftQuestions, setDraftQuestions] = useState<DraftQuestionState[]>(
    []
  );
  const [quizzes, setQuizzes] = useState<QuizSummary[]>([]);
  const [selectedQuizId, setSelectedQuizId] = useState<string>("");
  const [newQuizTitle, setNewQuizTitle] = useState("");
  const [savingIdx, setSavingIdx] = useState<number | null>(null);

  // Student state (US-1.2)
  const [hintPrompt, setHintPrompt] = useState("");
  const [hintCode, setHintCode] = useState("");
  const [hintThinking, setHintThinking] = useState(false);
  const [latestHint, setLatestHint] = useState<AIHintRead | null>(null);
  const [hintHistory, setHintHistory] = useState<AIHintRead[]>([]);

  const loadRoleData = useCallback(async (profile: UserProfile) => {
    if (profile.role === "teacher" || profile.role === "admin") {
      const list = await request<QuizSummary[]>("/api/quizzes");
      const drafts = list.filter((q) => !q.is_published);
      setQuizzes(drafts);
      if (drafts.length > 0) {
        setSelectedQuizId((prev) => prev || drafts[0].id);
      }
    } else {
      const history = await request<AIHintRead[]>("/api/v1/ai/hints/my");
      setHintHistory(history);
    }
  }, []);

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const authenticated = await initAuth();
        if (!active) return;
        if (authenticated) {
          const profile = await request<UserProfile>("/api/users/me");
          if (!active) return;
          setUser(profile);
          await loadRoleData(profile);
        }
      } catch (err) {
        if (active) {
          setErrorMessage(formatError(err));
        }
      } finally {
        if (active) {
          setAuthReady(true);
        }
      }
    })();
    return () => {
      active = false;
    };
  }, [loadRoleData]);

  const userStoryText = useMemo(() => {
    if (!user) {
      return "Платформаға кіру тек Keycloak (OIDC + PKCE S256) арқылы орындалады.";
    }
    if (user.role === "teacher" || user.role === "admin") {
      return "Оқытушы ретінде мен сабақ мәтінінен AI арқылы тест сұрақтарын алып, тексеріп, тестке сақтағым келеді, себебі бақылау материалдарын дайындауға кететін уақытты үнемдеу қажет.";
    }
    return "Студент ретінде мен кодымдағы қате бойынша AI-дан нұсқаулық алып, тарихын көргім келеді, себебі дайын шешімді көшірмей, себебін өзім түсінуім керек.";
  }, [user]);

  async function handleLogin() {
    setErrorMessage(null);
    try {
      await login();
    } catch (err) {
      setErrorMessage(formatError(err));
    }
  }

  async function handleLogout() {
    setErrorMessage(null);
    try {
      setUser(null);
      await logout();
    } catch (err) {
      setErrorMessage(formatError(err));
    }
  }

  async function handleGenerateQuestions(e: React.FormEvent) {
    e.preventDefault();
    setErrorMessage(null);
    setStatusMessage(null);
    setAiThinking(true);
    try {
      const payload = {
        lesson_text: lessonText,
        count,
        language: language || null,
        question_type: questionType,
      };
      const res = await request<QuestionGenerateResponse>(
        "/api/v1/ai/generate-questions",
        {
          method: "POST",
          body: JSON.stringify(payload),
        }
      );
      setAiResult(res);
      setDraftQuestions(res.questions.map((q) => ({ ...q, saved: false })));
    } catch (err) {
      setErrorMessage(formatError(err));
    } finally {
      setAiThinking(false);
    }
  }

  async function handleCreateQuiz(e: React.FormEvent) {
    e.preventDefault();
    setErrorMessage(null);
    setStatusMessage(null);
    try {
      const created = await request<QuizSummary>("/api/quizzes", {
        method: "POST",
        body: JSON.stringify({ title: newQuizTitle }),
      });
      setQuizzes((prev) => [created, ...prev]);
      setSelectedQuizId(created.id);
      setNewQuizTitle("");
      setStatusMessage(`«${created.title}» тесті құрылды.`);
    } catch (err) {
      setErrorMessage(formatError(err));
    }
  }

  async function handleSaveQuestion(idx: number) {
    setErrorMessage(null);
    setStatusMessage(null);
    if (!selectedQuizId) {
      setErrorMessage("Алдымен сұрақты сақтайтын жарияланбаған тестті таңдаңыз немесе құрыңыз.");
      return;
    }

    const item = draftQuestions[idx];
    if (item.options.length < 2) {
      setErrorMessage(
        "Тест сұрағын сақтау үшін кемінде 2 жауап нұсқасы қажет (POST /api/quizzes/{id}/questions)."
      );
      return;
    }

    setSavingIdx(idx);
    try {
      await request(`/api/quizzes/${selectedQuizId}/questions`, {
        method: "POST",
        body: JSON.stringify({
          text: item.question,
          options: item.options,
          correct_index: item.correct_index ?? 0,
        }),
      });
      setDraftQuestions((prev) =>
        prev.map((q, i) => (i === idx ? { ...q, saved: true } : q))
      );
      setStatusMessage("Сұрақ тексеріліп, тестке сақталды.");
    } catch (err) {
      setErrorMessage(formatError(err));
    } finally {
      setSavingIdx(null);
    }
  }

  async function handleAskHint(e: React.FormEvent) {
    e.preventDefault();
    setErrorMessage(null);
    setStatusMessage(null);
    setHintThinking(true);
    try {
      const created = await request<AIHintRead>("/api/v1/ai/hints", {
        method: "POST",
        body: JSON.stringify({
          prompt: hintPrompt,
          code: hintCode.trim() ? hintCode : null,
        }),
      });
      setLatestHint(created);
      setHintHistory((prev) => [created, ...prev]);
      setHintPrompt("");
    } catch (err) {
      setErrorMessage(formatError(err));
    } finally {
      setHintThinking(false);
    }
  }

  if (!authReady) {
    return (
      <main className="mx-auto max-w-4xl p-6">
        <div className="rounded-lg border border-slate-200 bg-white p-6 text-slate-600">
          Сессия тексерілуде…
        </div>
      </main>
    );
  }

  return (
    <main className="mx-auto max-w-4xl space-y-6 p-6">
      <header className="flex flex-wrap items-center justify-between gap-4 rounded-lg border border-slate-200 bg-white p-5">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">
            Educational AI Platform
          </h1>
          <p className="mt-1 text-sm text-slate-600">{userStoryText}</p>
        </div>

        {user ? (
          <div className="flex items-center gap-3">
            <div className="text-right text-sm">
              <div className="font-medium text-slate-900">{user.full_name}</div>
              <div className="text-xs text-slate-500">
                {user.email} ·{" "}
                <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-slate-800">
                  {user.role}
                </span>
              </div>
            </div>
            <button
              type="button"
              onClick={handleLogout}
              className="rounded-md border border-slate-300 px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-100"
            >
              Шығу
            </button>
          </div>
        ) : (
          <button
            type="button"
            onClick={handleLogin}
            className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800"
          >
            Keycloak арқылы кіру
          </button>
        )}
      </header>

      {errorMessage && (
        <div
          role="alert"
          className="rounded-lg border border-red-300 bg-red-50 p-4 text-sm text-red-800"
        >
          {errorMessage}
        </div>
      )}

      {statusMessage && (
        <div className="rounded-lg border border-emerald-300 bg-emerald-50 p-4 text-sm text-emerald-800">
          {statusMessage}
        </div>
      )}

      {!user && (
        <section className="rounded-lg border border-slate-200 bg-white p-6 text-sm text-slate-600">
          Жұмысты бастау үшін жоғарыдағы «Keycloak арқылы кіру» батырмасын
          басыңыз. Кіру деректері мен токендер тек Keycloak арқылы өңделеді.
        </section>
      )}

      {user && (user.role === "teacher" || user.role === "admin") && (
        <div className="space-y-6">
          <section className="rounded-lg border border-slate-200 bg-white p-5 space-y-4">
            <h2 className="text-base font-semibold">
              1. Сұрақтар сақталатын тест (черновик)
            </h2>
            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-600">
                  Бар тестті таңдау
                </label>
                <select
                  value={selectedQuizId}
                  onChange={(e) => setSelectedQuizId(e.target.value)}
                  className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
                >
                  <option value="">-- Тест таңдаңыз --</option>
                  {quizzes.map((q) => (
                    <option key={q.id} value={q.id}>
                      {q.title}
                    </option>
                  ))}
                </select>
              </div>

              <form onSubmit={handleCreateQuiz} className="flex items-end gap-2">
                <div className="flex-1">
                  <label className="mb-1 block text-xs font-medium text-slate-600">
                    Немесе жаңа тест құру
                  </label>
                  <input
                    type="text"
                    value={newQuizTitle}
                    onChange={(e) => setNewQuizTitle(e.target.value)}
                    placeholder="Мысалы: HTTP хаттамасы"
                    className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <button
                  type="submit"
                  className="rounded-md border border-slate-300 px-3 py-2 text-sm font-medium hover:bg-slate-100"
                >
                  Құру
                </button>
              </form>
            </div>
          </section>

          <section className="rounded-lg border border-slate-200 bg-white p-5 space-y-4">
            <h2 className="text-base font-semibold">
              2. Сабақ мәтінінен AI сұрақтар ұсынысы
            </h2>
            <form onSubmit={handleGenerateQuestions} className="space-y-4">
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-600">
                  Сабақ мәтіні (5–12000 таңба)
                </label>
                <textarea
                  rows={4}
                  value={lessonText}
                  onChange={(e) => setLessonText(e.target.value)}
                  className="w-full rounded-md border border-slate-300 p-3 text-sm"
                />
              </div>

              <div className="grid gap-4 sm:grid-cols-3">
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-600">
                    Сұрақ саны (1–10)
                  </label>
                  <input
                    type="number"
                    min={1}
                    max={10}
                    value={count}
                    onChange={(e) => setCount(Number(e.target.value))}
                    className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-600">
                    Тіл
                  </label>
                  <select
                    value={language}
                    onChange={(e) => setLanguage(e.target.value)}
                    className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
                  >
                    <option value="">Авто</option>
                    <option value="kk">kk</option>
                    <option value="ru">ru</option>
                    <option value="en">en</option>
                  </select>
                </div>
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-600">
                    Түрі
                  </label>
                  <select
                    value={questionType}
                    onChange={(e) =>
                      setQuestionType(e.target.value as "quiz" | "open")
                    }
                    className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
                  >
                    <option value="quiz">quiz</option>
                    <option value="open">open</option>
                  </select>
                </div>
              </div>

              <button
                type="submit"
                disabled={aiThinking}
                className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-60"
              >
                {aiThinking ? "ойлануда…" : "AI сұрақтар ұсынысы"}
              </button>
            </form>

            {aiResult && (
              <div className="space-y-4 border-t border-slate-200 pt-4">
                <div className="flex flex-wrap items-center gap-3 text-xs">
                  <span className="rounded bg-slate-100 px-2 py-1 font-mono">
                    source: {aiResult.source}
                  </span>
                  <span className="rounded bg-slate-100 px-2 py-1 font-mono">
                    model: {aiResult.model}
                  </span>
                  <span className="rounded bg-slate-100 px-2 py-1 font-mono">
                    prompt: {aiResult.prompt_version}
                  </span>
                </div>

                {aiResult.warning && (
                  <div
                    role="status"
                    className="rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900"
                  >
                    <strong>warning:</strong> {aiResult.warning}
                  </div>
                )}

                <div className="space-y-3">
                  {draftQuestions.map((item, idx) => (
                    <div
                      key={idx}
                      className="rounded-md border border-slate-200 p-4 space-y-3"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-semibold text-slate-500">
                          Сұрақ #{idx + 1}
                        </span>
                        {item.saved && (
                          <span className="text-xs font-medium text-emerald-700">
                            Сақталды ✓
                          </span>
                        )}
                      </div>

                      <input
                        type="text"
                        value={item.question}
                        onChange={(e) =>
                          setDraftQuestions((prev) =>
                            prev.map((q, i) =>
                              i === idx ? { ...q, question: e.target.value } : q
                            )
                          )
                        }
                        className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
                      />

                      {item.options.length > 0 && (
                        <ul className="space-y-1 text-sm">
                          {item.options.map((opt, optIdx) => (
                            <li key={optIdx} className="flex items-center gap-2">
                              <input
                                type="radio"
                                name={`correct-${idx}`}
                                checked={(item.correct_index ?? 0) === optIdx}
                                onChange={() =>
                                  setDraftQuestions((prev) =>
                                    prev.map((q, i) =>
                                      i === idx
                                        ? { ...q, correct_index: optIdx }
                                        : q
                                    )
                                  )
                                }
                              />
                              <input
                                type="text"
                                value={opt}
                                onChange={(e) =>
                                  setDraftQuestions((prev) =>
                                    prev.map((q, i) => {
                                      if (i !== idx) return q;
                                      const nextOptions = [...q.options];
                                      nextOptions[optIdx] = e.target.value;
                                      return { ...q, options: nextOptions };
                                    })
                                  )
                                }
                                className="flex-1 rounded border border-slate-200 px-2 py-1 text-sm"
                              />
                            </li>
                          ))}
                        </ul>
                      )}

                      {item.hint && (
                        <p className="text-xs text-slate-500">
                          Кеңес: {item.hint}
                        </p>
                      )}

                      <button
                        type="button"
                        disabled={savingIdx === idx || item.saved}
                        onClick={() => handleSaveQuestion(idx)}
                        className="rounded-md border border-slate-900 px-3 py-1.5 text-sm font-medium text-slate-900 hover:bg-slate-900 hover:text-white disabled:opacity-50"
                      >
                        {savingIdx === idx ? "Сақталуда…" : "Тексердім, сақтау"}
                      </button>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </section>
        </div>
      )}

      {user && user.role === "student" && (
        <div className="space-y-6">
          <section className="rounded-lg border border-slate-200 bg-white p-5 space-y-4">
            <h2 className="text-base font-semibold">
              Кодтағы қате бойынша AI нұсқаулығы
            </h2>
            <form onSubmit={handleAskHint} className="space-y-4">
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-600">
                  Сұрақ немесе қате сипаттамасы (5–4000 таңба)
                </label>
                <textarea
                  rows={3}
                  value={hintPrompt}
                  onChange={(e) => setHintPrompt(e.target.value)}
                  placeholder="Мысалы: Неге цикл соңғы элементті шығармайды?"
                  className="w-full rounded-md border border-slate-300 p-3 text-sm"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-600">
                  Код (міндетті емес)
                </label>
                <textarea
                  rows={4}
                  value={hintCode}
                  onChange={(e) => setHintCode(e.target.value)}
                  placeholder="for i in range(1, n): print(i)"
                  className="w-full rounded-md border border-slate-300 p-3 font-mono text-sm"
                />
              </div>
              <button
                type="submit"
                disabled={hintThinking}
                className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-60"
              >
                {hintThinking ? "ойлануда…" : "AI нұсқаулық алу"}
              </button>
            </form>

            {latestHint && (
              <div className="rounded-md border border-slate-200 bg-slate-50 p-4 text-sm space-y-1">
                <div className="text-xs font-semibold text-slate-500">
                  Соңғы жауап
                </div>
                <p className="whitespace-pre-wrap text-slate-800">
                  {latestHint.response}
                </p>
              </div>
            )}
          </section>

          <section className="rounded-lg border border-slate-200 bg-white p-5 space-y-3">
            <h2 className="text-base font-semibold">Нұсқаулықтар тарихы</h2>
            {hintHistory.length === 0 ? (
              <p className="text-sm text-slate-500">Әзірше кеңестер жоқ.</p>
            ) : (
              <ul className="space-y-3">
                {hintHistory.map((item) => (
                  <li
                    key={item.id}
                    className="rounded-md border border-slate-200 p-3 text-sm space-y-1"
                  >
                    <div className="font-medium text-slate-900">
                      {item.prompt}
                    </div>
                    <p className="whitespace-pre-wrap text-slate-700">
                      {item.response}
                    </p>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      )}
    </main>
  );
}
