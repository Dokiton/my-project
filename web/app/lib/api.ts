import { getAccessToken } from "./auth";

export class ApiError extends Error {
  status: number;
  detail: string;

  constructor(status: number, detail: string) {
    super(`${status}: ${detail}`);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

function extractErrorDetail(payload: unknown, fallback: string): string {
  if (!payload || typeof payload !== "object") {
    return fallback;
  }

  const record = payload as Record<string, unknown>;
  const detail = record.detail;

  if (typeof detail === "string" && detail.trim()) {
    return detail;
  }

  if (Array.isArray(detail) && detail.length > 0) {
    const first = detail[0];
    if (first && typeof first === "object") {
      const item = first as Record<string, unknown>;
      const loc = Array.isArray(item.loc) ? item.loc.join(".") : "";
      const msg = typeof item.msg === "string" ? item.msg : fallback;
      return loc ? `${loc}: ${msg}` : msg;
    }
  }

  return fallback;
}

/**
 * Барлық API сұраныстарына арналған жалғыз helper.
 * Тек салыстырмалы `/api/...` жолдарын қабылдайды, жадтағы Bearer токенді қосады.
 */
export async function request<T>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  if (!path.startsWith("/api/")) {
    throw new Error(`Тек салыстырмалы /api/... жолы рұқсат етілген: ${path}`);
  }

  const headers = new Headers(options.headers);
  headers.set("Accept", "application/json");

  if (options.body && !(options.body instanceof FormData)) {
    if (!headers.has("Content-Type")) {
      headers.set("Content-Type", "application/json");
    }
  }

  const token = await getAccessToken();
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const response = await fetch(path, {
    ...options,
    headers,
    cache: "no-store",
  });

  if (!response.ok) {
    let detail = response.statusText || "Сұраныс қатесі";
    try {
      const errBody = (await response.json()) as unknown;
      detail = extractErrorDetail(errBody, detail);
    } catch {
      // JSON емес жауап кезінде statusText қалдырылады
    }
    throw new ApiError(response.status, detail);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  const text = await response.text();
  if (!text) {
    return undefined as T;
  }

  return JSON.parse(text) as T;
}
