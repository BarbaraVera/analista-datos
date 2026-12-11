import { lazy, Suspense } from "react";

import type { Chart } from "../api/types";
import { formatCell } from "../lib/format";

const VegaChart = lazy(() => import("./VegaChart"));

export function ChartView({ chart }: { chart: Chart }) {
  if (chart.kind === "kpi") {
    return (
      <div className="kpi" role="figure" aria-label={`${chart.label}: ${formatCell(chart.value)}`}>
        <span className="kpi-value">{formatCell(chart.value)}</span>
        <span className="kpi-label">{chart.label}</span>
      </div>
    );
  }
  return (
    <Suspense fallback={<div className="chart-placeholder">Cargando gráfico…</div>}>
      <VegaChart spec={chart.spec} />
    </Suspense>
  );
}
