import { useState, type FormEvent } from "react";

import { sendFeedback } from "../api/client";

interface Props {
  messageId: string;
  given?: 1 | -1;
  onGiven: (rating: 1 | -1) => void;
}

/** 👍 propone la respuesta como ejemplo; 👎 pide qué estaba mal para que alguien la corrija. */
export function FeedbackBar({ messageId, given, onGiven }: Props) {
  const [askingWhy, setAskingWhy] = useState(false);
  const [comment, setComment] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [sending, setSending] = useState(false);

  const send = async (rating: 1 | -1, text?: string) => {
    setSending(true);
    setError(null);
    try {
      await sendFeedback(messageId, rating, text);
      onGiven(rating);
      setAskingWhy(false);
    } catch {
      setError("No se pudo enviar.");
    } finally {
      setSending(false);
    }
  };

  const submitWhy = (event: FormEvent) => {
    event.preventDefault();
    void send(-1, comment.trim());
  };

  if (given) {
    return (
      <p className="feedback-done muted small">
        {given === 1
          ? "Gracias. La respuesta queda propuesta como ejemplo para el agente."
          : "Gracias. Alguien revisará la consulta para que el agente aprenda la correcta."}
      </p>
    );
  }

  return (
    <div className="feedback">
      <span className="muted small">¿Es correcta?</span>
      <button type="button" className="icon" onClick={() => send(1)} disabled={sending} aria-label="Respuesta correcta">
        👍
      </button>
      <button
        type="button"
        className="icon"
        onClick={() => setAskingWhy(true)}
        disabled={sending}
        aria-label="Respuesta incorrecta"
      >
        👎
      </button>
      {askingWhy && (
        <form className="feedback-why" onSubmit={submitWhy}>
          <input
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            placeholder="¿Qué estaba mal? (opcional)"
            aria-label="Qué estaba mal"
            maxLength={1000}
            autoFocus
          />
          <button type="submit" disabled={sending}>
            Enviar
          </button>
        </form>
      )}
      {error && <span className="error small">{error}</span>}
    </div>
  );
}
