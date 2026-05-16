import { afterEach, describe, expect, it, vi } from "vitest";

import { fetchHealth } from "../lib/api";

describe("fetchHealth", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("returns the parsed body on 200", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(
        async () =>
          new Response(JSON.stringify({ status: "ok", db: "ok" }), {
            status: 200,
            headers: { "content-type": "application/json" },
          }),
      ),
    );

    const health = await fetchHealth("http://localhost:8000");
    expect(health).toEqual({ status: "ok", db: "ok" });
  });

  it("throws on non-2xx", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response("", { status: 503 })),
    );

    await expect(fetchHealth("http://localhost:8000")).rejects.toThrow("503");
  });
});
