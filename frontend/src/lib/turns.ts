import type {
  AgentEvent,
  Chart,
  Clarification,
  Done,
  QueryResultPayload,
  Retrieved,
  Status,
} from "../api/types";

export interface Turn {
  id: string;
  question: string;
  rewritten?: string;
  steps: string[];
  sqls: { sql: string; attempt: number }[];
  retries: string[];
  retrieved?: Retrieved;
  result?: QueryResultPayload;
  answer: string;
  chart?: Chart;
  clarification?: Clarification;
  clarificationAnswer?: string;
  status: "running" | Status | "error";
  done?: Done;
  error?: string;
  feedback?: 1 | -1;
}

export function newTurn(question: string): Turn {
  return {
    id: crypto.randomUUID(),
    question,
    steps: [],
    sqls: [],
    retries: [],
    answer: "",
    status: "running",
  };
}

/** Reanuda un turno en pausa con la respuesta a la aclaración. */
export function resumeTurn(turn: Turn, answer: string): Turn {
  return { ...turn, clarificationAnswer: answer, status: "running", answer: "" };
}

export function applyEvent(turn: Turn, event: AgentEvent): Turn {
  switch (event.event) {
    case "step":
      return { ...turn, steps: [...turn.steps, event.data.node] };
    case "rewritten":
      return event.data.question.trim() === turn.question.trim()
        ? turn
        : { ...turn, rewritten: event.data.question };
    case "retrieved":
      return { ...turn, retrieved: event.data };
    case "sql":
      return { ...turn, sqls: [...turn.sqls, event.data] };
    case "retry":
      return { ...turn, retries: [...turn.retries, event.data.error] };
    case "result":
      return { ...turn, result: event.data };
    case "clarification":
      return { ...turn, clarification: event.data };
    case "token":
      return { ...turn, answer: turn.answer + event.data.text };
    case "answer":
      // El texto completo sustituye a los tokens (y cubre rechazos y fallos, que no se transmiten).
      return { ...turn, answer: event.data.text ?? turn.answer };
    case "chart":
      return { ...turn, chart: event.data };
    case "done":
      return { ...turn, done: event.data, status: event.data.status };
    case "error":
      return { ...turn, status: "error", error: event.data.message };
  }
}

const NEXT_ACTIVITY: Record<string, string> = {
  "": "Entendiendo la pregunta",
  contextualize: "Comprobando la pregunta",
  guardrail: "Buscando definiciones y tablas",
  retrieve: "Revisando si es ambigua",
  check_ambiguity: "Escribiendo el SQL",
  ask_user: "Escribiendo el SQL",
  generate_sql: "Validando el SQL",
  validate: "Consultando la base de datos",
  execute: "Redactando la respuesta",
  analyze: "Preparando el gráfico",
};

/** Qué está haciendo el agente ahora, según el último paso terminado. */
export function currentActivity(turn: Turn): string {
  const last = turn.steps.at(-1) ?? "";
  const retrying = (last === "validate" || last === "execute") && turn.retries.length >= turn.sqls.length;
  if (retrying && turn.sqls.length > 0) return "Corrigiendo el SQL";
  return NEXT_ACTIVITY[last] ?? "Trabajando";
}
