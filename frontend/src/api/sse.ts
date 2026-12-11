// Parser de Server-Sent Events sobre fetch (EventSource no admite POST).

export interface RawEvent {
  event: string;
  data: string;
}

/** Acumula texto y devuelve los eventos completos (separados por una línea en blanco). */
export class SSEParser {
  private buffer = "";

  push(chunk: string): RawEvent[] {
    this.buffer += chunk.replace(/\r\n/g, "\n");
    const events: RawEvent[] = [];
    let boundary = this.buffer.indexOf("\n\n");
    while (boundary !== -1) {
      const block = this.buffer.slice(0, boundary);
      this.buffer = this.buffer.slice(boundary + 2);
      const parsed = parseBlock(block);
      if (parsed) events.push(parsed);
      boundary = this.buffer.indexOf("\n\n");
    }
    return events;
  }
}

function parseBlock(block: string): RawEvent | null {
  let event = "message";
  const data: string[] = [];
  for (const line of block.split("\n")) {
    if (line.startsWith(":") || line === "") continue; // comentario o vacío
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    const value = colon === -1 ? "" : line.slice(colon + 1).replace(/^ /, "");
    if (field === "event") event = value;
    else if (field === "data") data.push(value);
  }
  return data.length ? { event, data: data.join("\n") } : null;
}

/** Lee un cuerpo de respuesta SSE y llama a onEvent por cada evento. */
export async function readSSE(
  body: ReadableStream<Uint8Array>,
  onEvent: (event: RawEvent) => void,
): Promise<void> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  const parser = new SSEParser();
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    for (const event of parser.push(decoder.decode(value, { stream: true }))) onEvent(event);
  }
  for (const event of parser.push(decoder.decode() + "\n\n")) onEvent(event);
}
