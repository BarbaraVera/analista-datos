import { useEffect, useRef, useState } from "react";

// vega-embed pesa bastante: este componente se carga de forma diferida (ver ChartView).
import embed, { type VisualizationSpec } from "vega-embed";

// Separadores en español para los ejes y tooltips: 1.000.000,5
const SPANISH_LOCALE = { decimal: ",", thousands: ".", grouping: [3], currency: ["", " €"] as [string, string] };

function themeConfig(dark: boolean) {
  const text = dark ? "#c9d1d9" : "#3b4252";
  const grid = dark ? "#30363d" : "#e5e7eb";
  return {
    background: "transparent",
    font: "Inter, system-ui, sans-serif",
    title: { color: text, fontSize: 13, fontWeight: 600, anchor: "start" as const, offset: 12 },
    axis: { labelColor: text, titleColor: text, gridColor: grid, domainColor: grid, tickColor: grid },
    legend: { labelColor: text, titleColor: text },
    range: { category: ["#4f6bed", "#16a34a", "#f59e0b", "#e11d48", "#0ea5e9", "#a855f7", "#64748b", "#14b8a6"] },
    mark: { color: "#4f6bed" },
    line: { strokeWidth: 2.5 },
    point: { filled: true, size: 45 },
    bar: { cornerRadiusEnd: 3 },
  };
}

export default function VegaChart({ spec }: { spec: Record<string, unknown> }) {
  const container = useRef<HTMLDivElement>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!container.current) return;
    const dark = window.matchMedia("(prefers-color-scheme: dark)").matches;
    let finalize: (() => void) | undefined;
    embed(container.current, { ...spec, config: themeConfig(dark) } as VisualizationSpec, {
      actions: false,
      renderer: "svg",
      formatLocale: SPANISH_LOCALE,
    })
      .then((result) => (finalize = () => result.finalize()))
      .catch(() => setFailed(true));
    return () => finalize?.();
  }, [spec]);

  if (failed) return <p className="muted">No se pudo dibujar el gráfico.</p>;
  return <div ref={container} className="vega-chart" />;
}
