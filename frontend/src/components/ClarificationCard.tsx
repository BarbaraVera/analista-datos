import { useState, type FormEvent } from "react";

import type { Clarification } from "../api/types";

interface Props {
  clarification: Clarification;
  answer?: string;
  active: boolean;
  onAnswer: (answer: string) => void;
}

export function ClarificationCard({ clarification, answer, active, onAnswer }: Props) {
  const [text, setText] = useState("");

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (text.trim()) onAnswer(text.trim());
  };

  return (
    <div className="clarification" role="group" aria-label="Aclaración">
      <p className="clarification-question">{clarification.question}</p>
      {active ? (
        <>
          <div className="options">
            {clarification.options.map((option) => (
              <button key={option} type="button" className="option" onClick={() => onAnswer(option)}>
                {option}
              </button>
            ))}
          </div>
          <form onSubmit={submit} className="clarification-form">
            <input
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder="U otra respuesta…"
              aria-label="Otra respuesta"
            />
            <button type="submit" disabled={!text.trim()}>
              Responder
            </button>
          </form>
        </>
      ) : (
        answer && <p className="muted small">Respondiste: {answer}</p>
      )}
    </div>
  );
}
