import { useCallback, useEffect, useRef, useState } from "react";

import { ApiError, createConversation, sendClarification, sendQuestion } from "../api/client";
import type { AgentEvent } from "../api/types";
import { applyEvent, newTurn, resumeTurn, type Turn } from "./turns";

const STORAGE_KEY = "analista-datos-ia:conversation";

interface Stored {
  conversationId: string | null;
  turns: Turn[];
}

function load(): Stored {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) {
      const stored = JSON.parse(raw) as Stored;
      // Un turno que estaba en curso al recargar ya no recibirá eventos.
      const turns = stored.turns.map((t) =>
        t.status === "running" ? { ...t, status: "error" as const, error: "Interrumpido al recargar." } : t,
      );
      return { ...stored, turns };
    }
  } catch {
    /* almacenamiento corrupto: se empieza de cero */
  }
  return { conversationId: null, turns: [] };
}

export function useConversation() {
  const [state, setState] = useState<Stored>(load);
  const abort = useRef<AbortController | null>(null);

  useEffect(() => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
  }, [state]);

  const lastTurn = state.turns.at(-1);
  const busy = lastTurn?.status === "running";
  const pendingClarification =
    lastTurn?.status === "needs_clarification" ? lastTurn.clarification ?? null : null;

  const run = useCallback(
    async (
      turnId: string,
      call: (id: string, onEvent: (e: AgentEvent) => void, signal: AbortSignal) => Promise<void>,
    ) => {
      abort.current = new AbortController();
      const updateTurn = (update: (turn: Turn) => Turn) =>
        setState((s) => ({ ...s, turns: s.turns.map((t) => (t.id === turnId ? update(t) : t)) }));
      try {
        let conversationId = state.conversationId;
        if (!conversationId) {
          conversationId = await createConversation();
          const id = conversationId;
          setState((s) => ({ ...s, conversationId: id }));
        }
        await call(conversationId, (event) => updateTurn((t) => applyEvent(t, event)), abort.current.signal);
        updateTurn((t) =>
          t.status === "running" ? { ...t, status: "error", error: "La respuesta terminó de forma inesperada." } : t,
        );
      } catch (error) {
        if ((error as Error).name === "AbortError") {
          updateTurn((t) => ({ ...t, status: "error", error: "Cancelado." }));
          return;
        }
        const message =
          error instanceof ApiError ? error.message : "No se pudo conectar con el servidor.";
        updateTurn((t) => ({ ...t, status: "error", error: message }));
      }
    },
    [state.conversationId],
  );

  const ask = useCallback(
    (question: string) => {
      const turn = newTurn(question);
      setState((s) => ({ ...s, turns: [...s.turns, turn] }));
      void run(turn.id, (id, onEvent, signal) => sendQuestion(id, question, onEvent, signal));
    },
    [run],
  );

  const clarify = useCallback(
    (answer: string) => {
      if (!lastTurn) return;
      const turnId = lastTurn.id;
      setState((s) => ({
        ...s,
        turns: s.turns.map((t) => (t.id === turnId ? resumeTurn(t, answer) : t)),
      }));
      void run(turnId, (id, onEvent, signal) => sendClarification(id, answer, onEvent, signal));
    },
    [lastTurn, run],
  );

  const reset = useCallback(() => {
    abort.current?.abort();
    setState({ conversationId: null, turns: [] });
  }, []);

  const cancel = useCallback(() => abort.current?.abort(), []);

  const markFeedback = useCallback((turnId: string, rating: 1 | -1) => {
    setState((s) => ({
      ...s,
      turns: s.turns.map((t) => (t.id === turnId ? { ...t, feedback: rating } : t)),
    }));
  }, []);

  return {
    turns: state.turns,
    busy,
    pendingClarification,
    ask,
    clarify,
    reset,
    cancel,
    markFeedback,
  };
}
