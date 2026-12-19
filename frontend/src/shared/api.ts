/**
 * Same-origin API client. Tokens: access token in memory only; refresh token in sessionStorage
 * (cleared when the tab closes). Never sent to any other origin.
 */
const BASE = "/api/v1";
const REFRESH_KEY = "stratos.refresh";

let accessToken: string | null = null;
let refreshing: Promise<boolean> | null = null;
const listeners = new Set<() => void>();

export function onAuthLost(fn: () => void): () => void {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

export function setTokens(access: string | null, refresh: string | null): void {
  accessToken = access;
  if (refresh) sessionStorage.setItem(REFRESH_KEY, refresh);
  else sessionStorage.removeItem(REFRESH_KEY);
}

export function hasSession(): boolean {
  return accessToken !== null || sessionStorage.getItem(REFRESH_KEY) !== null;
}

/** On page load only the refresh token survives (sessionStorage): exchange it once before any query runs. */
export async function restoreSession(): Promise<boolean> {
  if (accessToken) return true;
  if (!sessionStorage.getItem(REFRESH_KEY)) return false;
  refreshing ??= refresh().finally(() => (refreshing = null));
  return refreshing;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

async function refresh(): Promise<boolean> {
  const token = sessionStorage.getItem(REFRESH_KEY);
  if (!token) return false;
  const r = await fetch(`${BASE}/auth/refresh`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refresh_token: token }),
  });
  if (!r.ok) {
    setTokens(null, null);
    return false;
  }
  const t = await r.json();
  setTokens(t.access_token, t.refresh_token);
  return true;
}

export type Params = Record<string, string | number | boolean | (string | number)[] | null | undefined>;

export function toSearch(params?: Params): string {
  if (!params) return "";
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === null || v === undefined || v === "" || v === false) continue;
    if (Array.isArray(v)) v.forEach((x) => sp.append(k, String(x)));
    else sp.append(k, String(v));
  }
  const s = sp.toString();
  return s ? `?${s}` : "";
}

export async function api<T>(
  path: string,
  opts: { method?: string; params?: Params; body?: unknown; raw?: boolean } = {},
): Promise<T> {
  const doFetch = () =>
    fetch(`${BASE}${path}${toSearch(opts.params)}`, {
      method: opts.method ?? "GET",
      headers: {
        // FormData (file upload): the browser sets the multipart boundary itself
        ...(opts.body !== undefined && !(opts.body instanceof FormData) ? { "Content-Type": "application/json" } : {}),
        ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
      },
      body:
        opts.body instanceof FormData ? opts.body : opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
    });
  let r = await doFetch();
  if (r.status === 401 && sessionStorage.getItem(REFRESH_KEY)) {
    refreshing ??= refresh().finally(() => (refreshing = null));
    if (await refreshing) r = await doFetch();
  }
  if (r.status === 401) {
    setTokens(null, null);
    listeners.forEach((fn) => fn());
  }
  if (!r.ok) {
    let msg = r.statusText;
    try {
      const j = await r.json();
      msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail ?? j);
    } catch {
      /* not JSON */
    }
    throw new ApiError(r.status, msg);
  }
  if (r.status === 204) return undefined as T;
  if (opts.raw) return r as unknown as T;
  return (await r.json()) as T;
}

export async function login(email: string, password: string): Promise<void> {
  const r = await fetch(`${BASE}/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  if (!r.ok) throw new ApiError(r.status, r.status === 401 ? "invalid_credentials" : r.statusText);
  const t = await r.json();
  setTokens(t.access_token, t.refresh_token);
}

export async function logout(): Promise<void> {
  try {
    await api("/auth/logout", { method: "POST" });
  } finally {
    setTokens(null, null);
  }
}

/** Authenticated file download (the token is not in a cookie, so a plain link cannot be used). */
export async function download(path: string, params?: Params): Promise<void> {
  const r = await api<Response>(path, { params, raw: true });
  const blob = await r.blob();
  const cd = r.headers.get("content-disposition") ?? "";
  const name = /filename="([^"]+)"/.exec(cd)?.[1] ?? "download";
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
