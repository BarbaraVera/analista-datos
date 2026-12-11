import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ClarificationCard } from "../components/ClarificationCard";
import { ResultTable } from "../components/ResultTable";
import { formatCell } from "../lib/format";
import { renderMarkdown } from "../lib/markdown";

afterEach(cleanup);

describe("renderMarkdown", () => {
  it("renders bold text and never raw HTML", () => {
    const { container } = render(<p>{renderMarkdown("Total: **5.962.902,01** <img src=x onerror=alert(1)>")}</p>);
    expect(container.querySelector("strong")?.textContent).toBe("5.962.902,01");
    expect(container.querySelector("img")).toBeNull();
    expect(container.textContent).toContain("<img src=x");
  });

  it("keeps line breaks", () => {
    const { container } = render(<p>{renderMarkdown("a\nb")}</p>);
    expect(container.querySelectorAll("br")).toHaveLength(1);
  });
});

describe("formatCell", () => {
  it("uses Spanish number formatting", () => {
    expect(formatCell(5962902.01)).toBe("5.962.902,01");
    expect(formatCell(1234)).toBe("1.234");
    expect(formatCell(234223.4)).toBe("234.223,40");
    expect(formatCell(0.031187)).toBe("0,0312");
    expect(formatCell(null)).toBe("—");
    expect(formatCell("SP")).toBe("SP");
  });

  it("keeps decimals uniform within a column", () => {
    render(
      <ResultTable
        result={{ columns: ["cat", "ventas"], rows: [["a", 490596.92], ["b", 473833]], row_count: 2, truncated: false }}
      />,
    );
    expect(screen.getByText("473.833,00")).toBeTruthy();
  });
});

describe("ResultTable", () => {
  it("paginates and right-aligns numbers", () => {
    const rows = Array.from({ length: 23 }, (_, i) => [`E${i}`, i * 1000]);
    render(<ResultTable result={{ columns: ["estado", "ventas"], rows, row_count: 23, truncated: false }} />);

    expect(screen.getByText("23 filas")).toBeTruthy();
    expect(screen.getByText("1 / 3")).toBeTruthy();
    expect(screen.getByText("ventas").className).toBe("num");
    fireEvent.click(screen.getByLabelText("Página siguiente"));
    expect(screen.getByText("E10")).toBeTruthy();
  });
});

describe("ClarificationCard", () => {
  it("answers with an option or free text", () => {
    const onAnswer = vi.fn();
    render(
      <ClarificationCard
        clarification={{ question: "¿Según qué?", options: ["Ventas", "Pedidos"] }}
        active
        onAnswer={onAnswer}
      />,
    );
    fireEvent.click(screen.getByText("Ventas"));
    fireEvent.change(screen.getByLabelText("Otra respuesta"), { target: { value: "Reseñas" } });
    fireEvent.click(screen.getByText("Responder"));
    expect(onAnswer.mock.calls).toEqual([["Ventas"], ["Reseñas"]]);
  });

  it("shows the given answer once resolved", () => {
    render(
      <ClarificationCard
        clarification={{ question: "¿Según qué?", options: ["Ventas"] }}
        answer="Ventas"
        active={false}
        onAnswer={() => {}}
      />,
    );
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.getByText("Respondiste: Ventas")).toBeTruthy();
  });
});
