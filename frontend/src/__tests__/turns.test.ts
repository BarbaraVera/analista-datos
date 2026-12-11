import { describe, expect, it } from "vitest";

import type { AgentEvent } from "../api/types";
import { applyEvent, currentActivity, newTurn, resumeTurn, type Turn } from "../lib/turns";

function play(turn: Turn, events: AgentEvent[]): Turn {
  return events.reduce(applyEvent, turn);
}

describe("applyEvent", () => {
  it("builds a full answered turn from the stream", () => {
    const turn = play(newTurn("¿Ventas de 2017?"), [
      { event: "step", data: { node: "contextualize" } },
      { event: "sql", data: { sql: "SELECT nada", attempt: 1 } },
      { event: "retry", data: { error: 'column "nada" does not exist' } },
      { event: "sql", data: { sql: "SELECT sum(price)", attempt: 2 } },
      { event: "result", data: { columns: ["ventas"], rows: [[5962902.01]], row_count: 1, truncated: false } },
      { event: "token", data: { text: "Las ventas " } },
      { event: "token", data: { text: "fueron…" } },
      { event: "answer", data: { text: "Las ventas fueron 5.962.902,01.", status: "answered" } },
      { event: "chart", data: { kind: "kpi", title: "t", value: 5962902.01, label: "ventas" } },
      {
        event: "done",
        data: { conversation_id: "c", message_id: "m1", status: "answered", attempts: 2, input_tokens: 10, output_tokens: 5, latency_ms: 900 },
      },
    ]);

    expect(turn.status).toBe("answered");
    expect(turn.sqls.map((s) => s.attempt)).toEqual([1, 2]);
    expect(turn.retries).toHaveLength(1);
    expect(turn.answer).toBe("Las ventas fueron 5.962.902,01."); // el texto final sustituye a los tokens
    expect(turn.chart?.kind).toBe("kpi");
  });

  it("keeps the rewritten question only when it differs", () => {
    const same = applyEvent(newTurn("¿Ventas?"), { event: "rewritten", data: { question: "¿Ventas?" } });
    const followUp = applyEvent(newTurn("¿Y en 2018?"), {
      event: "rewritten",
      data: { question: "¿Cuántos pedidos hubo en 2018?" },
    });
    expect(same.rewritten).toBeUndefined();
    expect(followUp.rewritten).toBe("¿Cuántos pedidos hubo en 2018?");
  });

  it("pauses on a clarification and resumes on the same turn", () => {
    const paused = play(newTurn("¿Mejor vendedor?"), [
      { event: "clarification", data: { question: "¿Según qué?", options: ["Ventas", "Pedidos"] } },
      {
        event: "done",
        data: { conversation_id: "c", message_id: "m1", status: "needs_clarification", attempts: 0, input_tokens: 1, output_tokens: 1, latency_ms: 1 },
      },
    ]);
    expect(paused.status).toBe("needs_clarification");

    const resumed = resumeTurn(paused, "Ventas");
    expect(resumed.status).toBe("running");
    expect(resumed.clarificationAnswer).toBe("Ventas");
    expect(resumed.clarification).toEqual(paused.clarification);
  });

  it("records server errors", () => {
    const turn = applyEvent(newTurn("x"), { event: "error", data: { message: "Error interno" } });
    expect(turn).toMatchObject({ status: "error", error: "Error interno" });
  });
});

describe("currentActivity", () => {
  it("describes what the agent is doing next", () => {
    const start = newTurn("x");
    expect(currentActivity(start)).toBe("Entendiendo la pregunta");
    const generating = play(start, [{ event: "step", data: { node: "check_ambiguity" } }]);
    expect(currentActivity(generating)).toBe("Escribiendo el SQL");
  });

  it("says it is fixing the SQL after an error", () => {
    const turn = play(newTurn("x"), [
      { event: "sql", data: { sql: "SELECT nada", attempt: 1 } },
      { event: "step", data: { node: "execute" } },
      { event: "retry", data: { error: "no existe" } },
    ]);
    expect(currentActivity(turn)).toBe("Corrigiendo el SQL");
  });
});
