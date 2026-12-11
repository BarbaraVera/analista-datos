import { readSSE } from "./sse";
import type { AgentEvent, Candidate, SchemaInfo } from "./types";

const BASE = "/api/v1";

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

async function errorFrom(response: Response): Promise<ApiError> {
  let message = `Error ${response.status}`;
  try {
    const body = await response.json();
    if (typeof body?.detail === "string") message = body.detail;
  } catch {
    /* cuerpo no JSON */
  }
  return new ApiError(response.status, message);
}

export async function createConversation(): Promise<string> {
  const response = await fetch(`${BASE}/conversations`, { method: "POST" });
  if (!response.ok) throw await errorFrom(response);
  return (await response.json()).conversation_id;
}

export async function getSchema(): Promise<SchemaInfo> {
  const response = await fetch(`${BASE}/schema`);
  if (!response.ok) throw await errorFrom(response);
  return response.json();
}

async function stream(
  url: string,
  body: Record<string, string>,
  onEvent: (event: AgentEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
    body: JSON.stringify(body),
    signal,
  });
  if (!response.ok || !response.body) throw await errorFrom(response);
  await readSSE(response.body, (raw) => {
    onEvent({ event: raw.event, data: JSON.parse(raw.data) } as AgentEvent);
  });
}

export function sendQuestion(
  conversationId: string,
  question: string,
  onEvent: (event: AgentEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  return stream(`${BASE}/conversations/${conversationId}/messages`, { question }, onEvent, signal);
}

export function sendClarification(
  conversationId: string,
  answer: string,
  onEvent: (event: AgentEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  return stream(`${BASE}/conversations/${conversationId}/resume`, { answer }, onEvent, signal);
}

export async function sendFeedback(
  messageId: string,
  rating: 1 | -1,
  comment?: string,
): Promise<void> {
  const response = await fetch(`${BASE}/messages/${messageId}/feedback`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ rating, comment: comment || null }),
  });
  if (!response.ok) throw await errorFrom(response);
}

// ------------------------------------------------------------------ admin

async function admin<T>(token: string, path: string, body?: unknown): Promise<T> {
  const response = await fetch(`${BASE}/admin${path}`, {
    method: body === undefined ? "GET" : "POST",
    headers: { "X-Admin-Token": token, "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) throw await errorFrom(response);
  return response.json();
}

export function listCandidates(token: string, status = "pending"): Promise<Candidate[]> {
  return admin(token, `/examples?status=${status}`);
}

export function approveCandidate(
  token: string,
  id: string,
  changes: { question?: string; sql?: string },
): Promise<{ candidate: Candidate; row_count: number }> {
  return admin(token, `/examples/${id}/approve`, changes);
}

export function rejectCandidate(token: string, id: string): Promise<Candidate> {
  return admin(token, `/examples/${id}/reject`, {});
}
