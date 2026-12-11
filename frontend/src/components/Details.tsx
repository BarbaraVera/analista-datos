import { useState } from "react";

import { formatCell } from "../lib/format";
import type { Turn } from "../lib/turns";

/** SQL ejecutado, intentos fallidos, conocimiento usado y coste: plegado por defecto. */
export function Details({ turn }: { turn: Turn }) {
  const [copied, setCopied] = useState(false);
  const finalSql = turn.sqls.at(-1)?.sql;
  if (!finalSql && !turn.retrieved) return null;

  const copy = async () => {
    if (!finalSql) return;
    await navigator.clipboard.writeText(finalSql);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };

  const definitions = turn.retrieved?.glossary ?? [];
  return (
    <details className="details">
      <summary>
        Ver SQL y detalles
        {turn.sqls.length > 1 && <span className="badge">{turn.sqls.length} intentos</span>}
      </summary>
      {finalSql && (
        <div className="sql-block">
          <button type="button" className="copy" onClick={copy}>
            {copied ? "Copiado" : "Copiar"}
          </button>
          <pre>
            <code>{finalSql}</code>
          </pre>
        </div>
      )}
      {turn.retries.length > 0 && (
        <div className="detail-section">
          <h4>Errores corregidos por el agente</h4>
          <ol>
            {turn.retries.map((error, i) => (
              <li key={i}>{error}</li>
            ))}
          </ol>
        </div>
      )}
      {definitions.length > 0 && (
        <div className="detail-section">
          <h4>Definiciones de negocio consultadas</h4>
          <p>{definitions.join(" · ")}</p>
        </div>
      )}
      {turn.done && (
        <p className="muted small">
          {formatCell(turn.done.latency_ms / 1000)} s · {formatCell(turn.done.input_tokens)} tokens de entrada ·{" "}
          {formatCell(turn.done.output_tokens)} de salida
        </p>
      )}
    </details>
  );
}
