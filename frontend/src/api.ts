export type Kind = "text" | "table" | "image" | "link";

export interface Source {
  n: number;
  id: string;
  kind: Kind;
  doc_id: string;
  doc_title: string;
  source: string;
  source_type: string;
  page: number;
  text: string;
  content: string;
  asset_url: string;
  page_url: string;
  meta: Record<string, any>;
  score: number;
}

export interface Doc {
  id: string;
  title: string;
  source: string;
  source_type: string;
  pages: number;
  created_at: string;
  counts: Record<string, number>;
}

export interface Job {
  id?: string;
  job_id?: string;
  source: string;
  status: "queued" | "running" | "done" | "error";
  progress?: number;
  message?: string;
  error?: string | null;
}

export interface Health {
  status: string;
  dev_mode: boolean;
  llm: { ok: boolean; model: string; error?: string | null };
  items: number;
}

const KEY = "mmrag.apiKey";
export const getKey = () => localStorage.getItem(KEY) || "";
export const setKey = (k: string) => (k ? localStorage.setItem(KEY, k) : localStorage.removeItem(KEY));

export class AuthError extends Error {}

async function req<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  const key = getKey();
  if (key) headers.set("X-API-Key", key);
  const r = await fetch(path, { ...init, headers });
  if (r.status === 401 || r.status === 403) throw new AuthError((await r.json().catch(() => ({}))).detail || "Unauthorized");
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || `${r.status} ${r.statusText}`);
  return r.json();
}

export const api = {
  health: () => req<Health>("/api/health"),
  config: () => req<{ title: string; brand: Record<string, string>; admin: boolean }>("/api/config"),
  documents: () => req<Doc[]>("/api/documents"),
  deleteDocument: (id: string) => req(`/api/documents/${id}`, { method: "DELETE" }),
  jobs: () => req<Job[]>("/api/jobs"),
  addUrl: (url: string) =>
    req<Job>("/api/ingest/url", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url }),
    }),
  upload: (files: File[]) => {
    const fd = new FormData();
    files.forEach((f) => fd.append("files", f));
    return req<{ jobs: Job[] }>("/api/ingest/files", { method: "POST", body: fd });
  },
};

export type ChatEvent =
  | { type: "sources"; sources: Source[] }
  | { type: "token"; text: string }
  | { type: "done"; cited: number[] }
  | { type: "error"; message: string };

export async function chat(
  question: string,
  history: { role: string; content: string }[],
  onEvent: (e: ChatEvent) => void,
  signal?: AbortSignal,
) {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  const key = getKey();
  if (key) headers["X-API-Key"] = key;
  const r = await fetch("/api/chat", {
    method: "POST",
    headers,
    body: JSON.stringify({ question, history }),
    signal,
  });
  if (r.status === 401 || r.status === 403) throw new AuthError("Unauthorized");
  if (!r.ok || !r.body) throw new Error(`Request failed (${r.status})`);
  const reader = r.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const line = buf.slice(0, i).trim();
      buf = buf.slice(i + 2);
      if (line.startsWith("data:")) onEvent(JSON.parse(line.slice(5)));
    }
  }
}
