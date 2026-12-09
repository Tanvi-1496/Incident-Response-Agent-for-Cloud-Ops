import { create } from "zustand";
import { API_BASE } from "./api/client";
import { useAuth } from "@/stores/auth";

export type ConnectionState = "connecting" | "live" | "reconnecting" | "offline";

export interface StreamEvent {
  id: string;
  type: string;
  data: Record<string, unknown>;
}

type Listener = (e: StreamEvent) => void;

interface StreamStore {
  state: ConnectionState;
  lastEventAt: number | null;
  set: (s: Partial<Pick<StreamStore, "state" | "lastEventAt">>) => void;
}

export const useStream = create<StreamStore>((set) => ({
  state: "offline",
  lastEventAt: null,
  set: (s) => set(s),
}));

/** Parse one SSE frame ("id:", "event:", "data:" lines). Exported for tests. */
export function parseFrame(frame: string): StreamEvent | null {
  let id = "";
  let type = "message";
  const data: string[] = [];
  for (const line of frame.split("\n")) {
    if (line.startsWith(":")) continue; // comment / keep-alive
    const idx = line.indexOf(":");
    const field = idx === -1 ? line : line.slice(0, idx);
    const value = idx === -1 ? "" : line.slice(idx + 1).replace(/^ /, "");
    if (field === "id") id = value;
    else if (field === "event") type = value;
    else if (field === "data") data.push(value);
  }
  if (data.length === 0) return null;
  try {
    return { id, type, data: JSON.parse(data.join("\n")) as Record<string, unknown> };
  } catch {
    return null;
  }
}

/**
 * One fetch-based SSE connection per tab. fetch (rather than EventSource) lets us send the
 * Authorization header and Last-Event-ID, so the token never appears in a URL.
 */
class StreamClient {
  private listeners = new Set<Listener>();
  private controller: AbortController | null = null;
  private lastId = "";
  private retry = 1000;
  private running = false;

  subscribe(fn: Listener): () => void {
    this.listeners.add(fn);
    if (!this.running) void this.run();
    return () => {
      this.listeners.delete(fn);
      if (this.listeners.size === 0) this.stop();
    };
  }

  stop() {
    this.running = false;
    this.controller?.abort();
    useStream.getState().set({ state: "offline" });
  }

  private async run() {
    this.running = true;
    while (this.running) {
      const token = useAuth.getState().token;
      if (!token) {
        useStream.getState().set({ state: "offline" });
        await new Promise((r) => setTimeout(r, 2000));
        continue;
      }
      this.controller = new AbortController();
      useStream.getState().set({ state: this.lastId ? "reconnecting" : "connecting" });
      try {
        const headers: Record<string, string> = { Accept: "text/event-stream", Authorization: `Bearer ${token}` };
        if (this.lastId) headers["Last-Event-ID"] = this.lastId;
        const res = await fetch(`${API_BASE}/stream`, { headers, signal: this.controller.signal });
        if (!res.ok || !res.body) throw new Error(`stream ${res.status}`);
        useStream.getState().set({ state: "live" });
        this.retry = 1000;
        const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
        let buffer = "";
        for (;;) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += value.replace(/\r\n/g, "\n");
          let sep: number;
          while ((sep = buffer.indexOf("\n\n")) !== -1) {
            const frame = buffer.slice(0, sep);
            buffer = buffer.slice(sep + 2);
            const evt = parseFrame(frame);
            if (!evt) continue;
            if (evt.id) this.lastId = evt.id;
            useStream.getState().set({ lastEventAt: Date.now() });
            this.listeners.forEach((l) => l(evt));
          }
        }
      } catch (e) {
        if ((e as Error).name === "AbortError" && !this.running) return;
      }
      if (!this.running) return;
      useStream.getState().set({ state: "reconnecting" });
      await new Promise((r) => setTimeout(r, this.retry));
      this.retry = Math.min(this.retry * 2, 15000);
    }
  }
}

export const stream = new StreamClient();
