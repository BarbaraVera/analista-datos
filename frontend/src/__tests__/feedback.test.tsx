import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Candidate } from "../api/types";
import { CandidateCard } from "../components/AdminPage";
import { FeedbackBar } from "../components/FeedbackBar";

const fetchMock = vi.fn();

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function ok(body: unknown = {}) {
  return Promise.resolve(new Response(JSON.stringify(body), { status: 200 }));
}

function lastRequest() {
  const [url, init] = fetchMock.mock.calls.at(-1)!;
  return { url: String(url), init: init as RequestInit, body: JSON.parse(String((init as RequestInit).body)) };
}

describe("FeedbackBar", () => {
  it("sends a thumbs up right away", async () => {
    fetchMock.mockReturnValue(ok());
    const onGiven = vi.fn();
    render(<FeedbackBar messageId="m1" onGiven={onGiven} />);

    fireEvent.click(screen.getByLabelText("Respuesta correcta"));

    await waitFor(() => expect(onGiven).toHaveBeenCalledWith(1));
    expect(lastRequest()).toMatchObject({ url: "/api/v1/messages/m1/feedback", body: { rating: 1, comment: null } });
  });

  it("asks what was wrong before sending a thumbs down", async () => {
    fetchMock.mockReturnValue(ok());
    const onGiven = vi.fn();
    render(<FeedbackBar messageId="m1" onGiven={onGiven} />);

    fireEvent.click(screen.getByLabelText("Respuesta incorrecta"));
    expect(fetchMock).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText("Qué estaba mal"), { target: { value: "Cuenta pedidos, no clientes" } });
    fireEvent.click(screen.getByText("Enviar"));

    await waitFor(() => expect(onGiven).toHaveBeenCalledWith(-1));
    expect(lastRequest().body).toEqual({ rating: -1, comment: "Cuenta pedidos, no clientes" });
  });

  it("shows a thank-you once given", () => {
    render(<FeedbackBar messageId="m1" given={-1} onGiven={() => {}} />);
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.getByText(/revisará la consulta/)).toBeTruthy();
  });
});

const candidate: Candidate = {
  id: "c1",
  message_id: "m1",
  question: "¿Clientes nuevos en 2018?",
  sql: "SELECT count(DISTINCT customer_id) FROM olist.orders",
  source: "thumbs_down",
  comment: "Cuenta compradores, no clientes nuevos",
  status: "pending",
  answer: "Hubo 54.011 clientes.",
  created_at: "2026-12-09T10:00:00Z",
  reviewed_at: null,
};

describe("CandidateCard", () => {
  it("approves with the corrected SQL only", async () => {
    fetchMock.mockReturnValue(ok({ candidate: { ...candidate, status: "approved" }, row_count: 1 }));
    const onDone = vi.fn();
    render(<CandidateCard candidate={candidate} token="secreto" onDone={onDone} />);

    expect(screen.getByText(/corrige el SQL/)).toBeTruthy();
    fireEvent.change(screen.getByDisplayValue(candidate.sql!), { target: { value: "SELECT 1" } });
    fireEvent.click(screen.getByText("Aprobar con esta corrección"));

    await waitFor(() => expect(onDone).toHaveBeenCalledWith("c1"));
    const request = lastRequest();
    expect(request.url).toBe("/api/v1/admin/examples/c1/approve");
    expect(request.body).toEqual({ sql: "SELECT 1" }); // la pregunta no cambió: no se envía
    expect((request.init.headers as Record<string, string>)["X-Admin-Token"]).toBe("secreto");
  });

  it("shows the validation error and keeps the card", async () => {
    fetchMock.mockReturnValue(
      Promise.resolve(new Response(JSON.stringify({ detail: "Solo se permiten consultas SELECT" }), { status: 422 })),
    );
    const onDone = vi.fn();
    render(<CandidateCard candidate={candidate} token="t" onDone={onDone} />);

    fireEvent.click(screen.getByText("Aprobar con esta corrección"));

    await waitFor(() => expect(screen.getByText(/Solo se permiten consultas SELECT/)).toBeTruthy());
    expect(onDone).not.toHaveBeenCalled();
  });
});
