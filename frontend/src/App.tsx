import { useEffect, useRef } from "react";

import { Composer } from "./components/Composer";
import { Sidebar } from "./components/Sidebar";
import { TurnView } from "./components/TurnView";
import { useConversation } from "./lib/useConversation";

export default function App() {
  const { turns, busy, pendingClarification, ask, clarify, reset, cancel, markFeedback } =
    useConversation();
  const bottom = useRef<HTMLDivElement>(null);
  const last = turns.at(-1);

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [turns.length, last?.answer, last?.status]);

  return (
    <div className="layout">
      <Sidebar disabled={busy || Boolean(pendingClarification)} onAsk={ask} onReset={reset} />
      <main className="main">
        <div className="conversation">
          {turns.length === 0 ? (
            <div className="empty">
              <h2>Pregunta a tus datos en lenguaje natural</h2>
              <p className="muted">
                El agente busca las definiciones de negocio, escribe el SQL, lo valida y lo ejecuta en solo
                lectura, y te explica el resultado con una tabla y un gráfico. Puedes hacer preguntas de
                seguimiento como «¿y en 2018?».
              </p>
            </div>
          ) : (
            turns.map((turn, i) => (
              <TurnView
                key={turn.id}
                turn={turn}
                isLast={i === turns.length - 1}
                onClarify={clarify}
                onFeedback={markFeedback}
              />
            ))
          )}
          <div ref={bottom} />
        </div>
        <Composer
          busy={busy}
          disabled={busy || Boolean(pendingClarification)}
          hint={pendingClarification ? "Responde primero a la aclaración de arriba" : undefined}
          onSend={ask}
          onCancel={cancel}
        />
      </main>
    </div>
  );
}
