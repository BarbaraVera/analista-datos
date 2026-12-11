const integerFormat = new Intl.NumberFormat("es-ES", { maximumFractionDigits: 0 });
const decimalFormat = new Intl.NumberFormat("es-ES", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const smallFormat = new Intl.NumberFormat("es-ES", { maximumSignificantDigits: 3 });

/**
 * Formatea una celda en español. Con `decimals`, los enteros también llevan ",00" para que
 * toda la columna sea uniforme (p. ej. importes donde alguno resulta redondo).
 */
export function formatCell(value: unknown, decimals = false): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "number") {
    if (Number.isInteger(value) && decimals) return decimalFormat.format(value);
    if (Number.isInteger(value)) {
      // es-ES no agrupa los números de 4 cifras; en tablas de importes queda raro.
      return integerFormat.format(value).replace(/^(-?\d)(\d{3})$/, "$1.$2");
    }
    return Math.abs(value) < 1 ? smallFormat.format(value) : decimalFormat.format(value);
  }
  return String(value);
}

/** La columna tiene algún valor con decimales (≥ 1): se mostrará toda con 2 decimales. */
export function hasDecimals(column: unknown[]): boolean {
  return column.some((v) => typeof v === "number" && !Number.isInteger(v) && Math.abs(v) >= 1);
}

export function isNumeric(column: unknown[]): boolean {
  const values = column.filter((v) => v !== null && v !== undefined);
  return values.length > 0 && values.every((v) => typeof v === "number");
}
