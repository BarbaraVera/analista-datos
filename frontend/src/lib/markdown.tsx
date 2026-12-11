import { Fragment, type ReactNode } from "react";

/**
 * Markdown mínimo y seguro para las respuestas: **negrita** y saltos de línea.
 * Se construyen elementos de React (nunca HTML crudo), así que no hay riesgo de inyección.
 */
export function renderMarkdown(text: string): ReactNode {
  return text.split("\n").map((line, lineIndex, lines) => (
    <Fragment key={lineIndex}>
      {line.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
        part.startsWith("**") && part.endsWith("**") && part.length > 4 ? (
          <strong key={i}>{part.slice(2, -2)}</strong>
        ) : (
          <Fragment key={i}>{part}</Fragment>
        ),
      )}
      {lineIndex < lines.length - 1 && <br />}
    </Fragment>
  ));
}
