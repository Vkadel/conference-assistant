import { afterEach, describe, expect, it, vi } from "vitest";

import {
  createProject,
  createRun,
  fetchHealth,
  ingestLocalPath,
  runEventsUrl,
  runResumeUrl,
  uploadArtifact,
} from "../lib/api";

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

describe("createProject", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("POSTs JSON and parses the response", async () => {
    const sent: { url?: string; init?: RequestInit } = {};
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init: RequestInit) => {
        sent.url = url;
        sent.init = init;
        return new Response(
          JSON.stringify({
            id: "p1",
            name: "NeurIPS",
            year: 2026,
            dates_start: "2026-12-01",
            dates_end: "2026-12-06",
            audience_profile: "eng",
            created_at: "2026-05-17T00:00:00Z",
          }),
          { status: 201, headers: { "content-type": "application/json" } },
        );
      }),
    );

    const project = await createProject(
      {
        name: "NeurIPS",
        year: 2026,
        dates_start: "2026-12-01",
        dates_end: "2026-12-06",
        audience_profile: "eng",
      },
      "http://x",
    );

    expect(project.id).toBe("p1");
    expect(sent.url).toBe("http://x/api/projects");
    expect(sent.init?.method).toBe("POST");
    expect(JSON.parse(sent.init?.body as string).name).toBe("NeurIPS");
  });
});

describe("uploadArtifact", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("sends multipart FormData and returns the parsed artifact", async () => {
    const sent: { url?: string; init?: RequestInit } = {};
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init: RequestInit) => {
        sent.url = url;
        sent.init = init;
        return new Response(
          JSON.stringify({
            id: "a1",
            project_id: "p1",
            kind: "photo",
            vfs_path: "dev-user/p1/photos/abc.jpg",
            mime: "image/jpeg",
            sha256: "abc",
            byte_size: 10,
            created_at: "2026-05-17T00:00:00Z",
          }),
          { status: 201, headers: { "content-type": "application/json" } },
        );
      }),
    );

    const file = new File([new Uint8Array([1, 2, 3])], "slide.jpg", {
      type: "image/jpeg",
    });
    const artifact = await uploadArtifact("p1", file, "http://x");

    expect(artifact.id).toBe("a1");
    expect(sent.url).toBe("http://x/api/projects/p1/artifacts");
    expect(sent.init?.method).toBe("POST");
    expect(sent.init?.body).toBeInstanceOf(FormData);
  });
});

describe("ingestLocalPath", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("POSTs the path as JSON", async () => {
    const sent: { url?: string; init?: RequestInit } = {};
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init: RequestInit) => {
        sent.url = url;
        sent.init = init;
        return new Response(JSON.stringify([]), {
          status: 201,
          headers: { "content-type": "application/json" },
        });
      }),
    );

    await ingestLocalPath("p1", "~/pics", "http://x");

    expect(sent.url).toBe("http://x/api/projects/p1/ingest_local_path");
    expect(JSON.parse(sent.init?.body as string)).toEqual({ path: "~/pics" });
  });
});

describe("createRun", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("returns the run row", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(
        async () =>
          new Response(
            JSON.stringify({
              id: "r1",
              project_id: "p1",
              langgraph_thread_id: "t1",
              status: "pending",
              started_at: "2026-05-17T00:00:00Z",
            }),
            { status: 201, headers: { "content-type": "application/json" } },
          ),
      ),
    );

    const run = await createRun("p1", "http://x");
    expect(run.id).toBe("r1");
    expect(run.status).toBe("pending");
  });
});

describe("URL helpers", () => {
  it("compose run-events and resume URLs from project + run", () => {
    expect(runEventsUrl("p1", "r1", "http://x")).toBe("http://x/api/projects/p1/runs/r1/events");
    expect(runResumeUrl("p1", "r1", "http://x")).toBe("http://x/api/projects/p1/runs/r1/resume");
  });
});
