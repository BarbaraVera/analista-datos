import { useState, type FormEvent, type KeyboardEvent } from "react";

interface Props {
  disabled: boolean;
  hint?: string;
  busy: boolean;
  onSend: (question: string) => void;
  onCancel: () => void;
}

export function Composer({ disabled, hint, busy, onSend, onCancel }: Props) {
  const [text, setText] = useState("");

  const send = () => {
    const question = text.trim();
    if (!question || disabled) return;
    onSend(question);
    setText("");
  };

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    send();
  };

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      send();
    }
  };

  return (
    <form className="composer" onSubmit={onSubmit}>
      <textarea
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={onKeyDown}
        placeholder={hint ?? "Pregunta algo sobre los pedidos, ventas, clientes o vendedores…"}
        aria-label="Pregunta"
        rows={1}
        maxLength={500}
        disabled={disabled}
      />
      {busy ? (
        <button type="button" className="secondary" onClick={onCancel}>
          Detener
        </button>
      ) : (
        <button type="submit" disabled={disabled || !text.trim()}>
          Preguntar
        </button>
      )}
    </form>
  );
}
