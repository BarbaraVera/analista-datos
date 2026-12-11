// Tipos de los eventos SSE que emite el backend (app/api/conversations.py).

export type Status = "answered" | "rejected" | "failed" | "needs_clarification";

export interface QueryResultPayload {
  columns: string[];
  rows: unknown[][];
  row_count: number;
  truncated: boolean;
}

export interface Clarification {
  question: string;
  options: string[];
}

export type KpiChart = { kind: "kpi"; title: string; value: number; label: string };
export type VegaChart = { kind: "vega-lite"; spec: Record<string, unknown> };
export type Chart = KpiChart | VegaChart;

export interface Retrieved {
  tables?: string[];
  glossary?: string[];
  examples?: string[];
}

export interface Done {
  conversation_id: string;
  message_id: string | null;
  status: Status;
  attempts: number;
  input_tokens: number;
  output_tokens: number;
  latency_ms: number;
}

export type AgentEvent =
  | { event: "step"; data: { node: string } }
  | { event: "rewritten"; data: { question: string } }
  | { event: "retrieved"; data: Retrieved }
  | { event: "sql"; data: { sql: string; attempt: number } }
  | { event: "retry"; data: { error: string } }
  | { event: "result"; data: QueryResultPayload }
  | { event: "clarification"; data: Clarification }
  | { event: "token"; data: { text: string } }
  | { event: "answer"; data: { text: string; status: Status } }
  | { event: "chart"; data: Chart }
  | { event: "done"; data: Done }
  | { event: "error"; data: { message: string } };

export interface SchemaInfo {
  context: string;
  tables: {
    name: string;
    description: string | null;
    approx_rows: number;
    columns: { name: string; type: string; description: string | null }[];
  }[];
  suggestions: string[];
}

export interface Candidate {
  id: string;
  message_id: string | null;
  question: string;
  sql: string | null;
  source: "thumbs_up" | "thumbs_down" | "manual";
  comment: string | null;
  status: "pending" | "approved" | "rejected";
  answer: string | null;
  created_at: string;
  reviewed_at: string | null;
}
