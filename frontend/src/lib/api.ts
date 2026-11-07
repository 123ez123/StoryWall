import { ApiError, type Card } from "./types.ts";

let csrf = "";

export function setCsrf(token: string) {
  csrf = token;
}

export function getCsrf() {
  return csrf;
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !(init.body instanceof FormData) && !headers.has("content-type")) {
    headers.set("content-type", "application/json");
  }
  if (csrf && init.method && init.method !== "GET") headers.set("x-csrf-token", csrf);
  let response: Response;
  try {
    response = await fetch(path, { ...init, headers, credentials: "same-origin" });
  } catch {
    throw new ApiError(0, "offline", "网络不可用，更改留在本机待同步");
  }
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = data.detail || {};
    throw new ApiError(response.status, detail.code || "error", detail.message || "请求失败", detail.current as Card | undefined);
  }
  return data as T;
}
