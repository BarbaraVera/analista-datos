import { useEffect, useState } from "react";

import { getSchema } from "../api/client";
import type { SchemaInfo } from "../api/types";

interface Props {
  disabled: boolean;
  onAsk: (question: string) => void;
  onReset: () => void;
}

export function Sidebar({ disabled, onAsk, onReset }: Props) {
  const [schema, setSchema] = useState<SchemaInfo | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    getSchema().then(setSchema, () => setFailed(true));
  }, []);

  return (
    <aside className="sidebar">
      <div className="brand">
        <span className="logo" aria-hidden="true">◧</span>
        <div>
          <h1>Analista de Datos IA</h1>
          <p className="muted small">E-commerce Olist · 2016–2018</p>
        </div>
      </div>

      <button type="button" className="secondary full" onClick={onReset}>
        + Nueva conversación
      </button>

      <section>
        <h2>Prueba con</h2>
        <ul className="suggestions">
          {(schema?.suggestions ?? []).map((question) => (
            <li key={question}>
              <button type="button" onClick={() => onAsk(question)} disabled={disabled}>
                {question}
              </button>
            </li>
          ))}
        </ul>
      </section>

      <section>
        <h2>Datos disponibles</h2>
        {failed && <p className="muted small">No se pudo cargar el catálogo.</p>}
        <ul className="tables">
          {schema?.tables.map((table) => (
            <li key={table.name}>
              <details>
                <summary>
                  <span>{table.name}</span>
                  <span className="muted small">{table.approx_rows.toLocaleString("es-ES")}</span>
                </summary>
                {table.description && <p className="small">{table.description}</p>}
                <ul className="columns">
                  {table.columns.map((column) => (
                    <li key={column.name} title={column.description ?? undefined}>
                      <code>{column.name}</code>
                      {column.description && <span className="muted"> — {column.description}</span>}
                    </li>
                  ))}
                </ul>
              </details>
            </li>
          ))}
        </ul>
      </section>
    </aside>
  );
}
