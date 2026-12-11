import { describe, expect, it } from "vitest";

import { readSSE, SSEParser } from "../api/sse";

describe("SSEParser", () => {
  it("parses complete events", () => {
    const parser = new SSEParser();
    const events = parser.push('event: sql\ndata: {"sql":"SELECT 1"}\n\nevent: done\ndata: {}\n\n');
    expect(events).toEqual([
      { event: "sql", data: '{"sql":"SELECT 1"}' },
      { event: "done", data: "{}" },
    ]);
  });

  it("waits for an event split across chunks", () => {
    const parser = new SSEParser();
    expect(parser.push('event: token\ndata: {"te')).toEqual([]);
    expect(parser.push('xt":"Hola"}\n')).toEqual([]);
    expect(parser.push("\n")).toEqual([{ event: "token", data: '{"text":"Hola"}' }]);
  });

  it("handles CRLF line endings, comments and multi-line data", () => {
    const parser = new SSEParser();
    const events = parser.push(": keep-alive\r\n\r\nevent: x\r\ndata: a\r\ndata: b\r\n\r\n");
    expect(events).toEqual([{ event: "x", data: "a\nb" }]);
  });

  it("defaults the event name to message", () => {
    expect(new SSEParser().push("data: 1\n\n")).toEqual([{ event: "message", data: "1" }]);
  });
});

describe("readSSE", () => {
  it("reads a byte stream, including multi-byte characters split across chunks", async () => {
    const bytes = new TextEncoder().encode('event: answer\ndata: {"text":"¿Más ventas?"}\n\n');
    const cut = bytes.indexOf(0xc2) + 1; // parte el carácter «¿» por la mitad
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(bytes.slice(0, cut));
        controller.enqueue(bytes.slice(cut));
        controller.close();
      },
    });
    const seen: string[] = [];
    await readSSE(body, (e) => seen.push(JSON.parse(e.data).text));
    expect(seen).toEqual(["¿Más ventas?"]);
  });
});
