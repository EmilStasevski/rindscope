/** Typed client for rindapi, generated types plus a thin fetch wrapper.
 *
 * Errors are values here, not exceptions: a dashboard that throws on a 422 would hide the one thing
 * the user needs to see, which is *why* the profile was rejected.
 */
import type { ApiError, Health, ModelInfo, Prediction, Profile } from "./types";

export type Result<T> = { ok: true; value: T } | { ok: false; status: number; error: string };

const BASE: string = import.meta.env.VITE_API_BASE ?? "http://localhost:8080";

async function request<T>(path: string, init?: RequestInit): Promise<Result<T>> {
  try {
    const response = await fetch(`${BASE}${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    });
    const text = await response.text();
    if (!response.ok) {
      let message = text || response.statusText;
      try {
        message = (JSON.parse(text) as ApiError).error ?? message;
      } catch {
        // The body was not JSON; the raw text is the better message.
      }
      return { ok: false, status: response.status, error: message };
    }
    return { ok: true, value: JSON.parse(text) as T };
  } catch (cause) {
    // A failed fetch here almost always means the service is not running, which is worth saying
    // plainly rather than surfacing "Failed to fetch".
    return {
      ok: false,
      status: 0,
      error: `cannot reach the API at ${BASE} (${cause instanceof Error ? cause.message : "unknown"}). Is rindapi running?`,
    };
  }
}

export const api = {
  base: BASE,
  health: () => request<Health>("/healthz"),
  model: () => request<ModelInfo>("/model"),
  predict: (profile: Profile) =>
    request<Prediction>("/predict", { method: "POST", body: JSON.stringify(profile) }),
};
