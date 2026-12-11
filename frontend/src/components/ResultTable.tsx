import { useMemo, useState } from "react";

import type { QueryResultPayload } from "../api/types";
import { formatCell, hasDecimals, isNumeric } from "../lib/format";

const PAGE_SIZE = 10;

export function ResultTable({ result }: { result: QueryResultPayload }) {
  const [page, setPage] = useState(0);
  const numeric = useMemo(
    () => result.columns.map((_, i) => isNumeric(result.rows.map((row) => row[i]))),
    [result],
  );
  const decimals = useMemo(
    () => result.columns.map((_, i) => hasDecimals(result.rows.map((row) => row[i]))),
    [result],
  );
  const pages = Math.max(1, Math.ceil(result.rows.length / PAGE_SIZE));
  const rows = result.rows.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);

  if (result.row_count === 0) return <p className="muted">La consulta no devolvió filas.</p>;

  return (
    <div className="table-block">
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              {result.columns.map((column, i) => (
                <th key={column} className={numeric[i] ? "num" : undefined}>
                  {column}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, r) => (
              <tr key={page * PAGE_SIZE + r}>
                {row.map((value, i) => (
                  <td key={i} className={numeric[i] ? "num" : undefined}>
                    {formatCell(value, decimals[i])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="table-footer">
        <span className="muted">
          {result.row_count.toLocaleString("es-ES")} {result.row_count === 1 ? "fila" : "filas"}
          {result.truncated && " (se muestran las primeras)"}
        </span>
        {pages > 1 && (
          <span className="pager">
            <button type="button" onClick={() => setPage((p) => p - 1)} disabled={page === 0} aria-label="Página anterior">
              ‹
            </button>
            {page + 1} / {pages}
            <button type="button" onClick={() => setPage((p) => p + 1)} disabled={page >= pages - 1} aria-label="Página siguiente">
              ›
            </button>
          </span>
        )}
      </div>
    </div>
  );
}
