import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "./client";
import { useAuth } from "@/stores/auth";

afterEach(() => vi.restoreAllMocks());

describe("api client", () => {
  it("sends the bearer token and parses JSON", async () => {
    useAuth.getState().setSession("tok", { id: "1", username: "u", display_name: "U", role: "viewer" });
    const spy = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify({ ok: true }), { status: 200 }));
    await expect(api<{ ok: boolean }>("/x", { query: { a: 1, skip: undefined } })).resolves.toEqual({ ok: true });
    const [url, init] = spy.mock.calls[0]!;
    expect(url).toBe("/api/v1/x?a=1");
    expect((init!.headers as Record<string, string>).Authorization).toBe("Bearer tok");
  });

  it("maps error envelopes to ApiError with correlation id", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ error: { code: "not_found", message: "No such incident" } }), {
        status: 404,
        headers: { "x-correlation-id": "cid-1" },
      }),
    );
    const err = await api("/incidents/INC-9").catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).code).toBe("not_found");
    expect((err as ApiError).correlationId).toBe("cid-1");
  });

  it("clears the session on 401", async () => {
    useAuth.getState().setSession("tok", { id: "1", username: "u", display_name: "U", role: "viewer" });
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}", { status: 401 }));
    await api("/me").catch(() => undefined);
    expect(useAuth.getState().token).toBeNull();
  });

  it("reports an unreachable backend clearly", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("fetch failed"));
    await expect(api("/me")).rejects.toMatchObject({ code: "network_error" });
  });
});
