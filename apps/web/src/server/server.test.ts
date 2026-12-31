// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { isSameOrigin } from "./origin";
import { type RefreshResult, createRefresher } from "./refresh";

const jar = vi.hoisted(() => new Map<string, string>());
vi.mock("next/headers", () => ({
  headers: async () => new Headers({ "x-forwarded-for": "203.0.113.7" }),
  cookies: async () => ({
    get: (name: string) => (jar.has(name) ? { value: jar.get(name) } : undefined),
    set: (name: string, value: string) => void jar.set(name, value),
    delete: (name: string) => void jar.delete(name),
  }),
}));

describe("isSameOrigin", () => {
  it.each([
    [{ "sec-fetch-site": "same-origin" }, true],
    [{ "sec-fetch-site": "cross-site" }, false],
    [{ "sec-fetch-site": "same-site" }, false],
    [{ origin: "https://app.test", host: "app.test" }, true],
    [{ origin: "https://evil.test", host: "app.test" }, false],
    [{ origin: "null", host: "app.test" }, false],
    [{}, true],
  ])("%j is %s", (headers, expected) => {
    expect(isSameOrigin(new Headers(headers as Record<string, string>))).toBe(expected);
  });
});

describe("createRefresher", () => {
  it("renews once for requests that arrive together", async () => {
    const renew = vi.fn(async (): Promise<RefreshResult<string>> => ({
      state: "renewed",
      tokens: "new",
    }));
    const refresh = createRefresher(renew);
    const results = await Promise.all([refresh("old"), refresh("old"), refresh("old")]);
    expect(renew).toHaveBeenCalledTimes(1);
    expect(results.every((r) => r.state === "renewed")).toBe(true);
    await refresh("old"); // late, but still with the old cookie
    expect(renew).toHaveBeenCalledTimes(1);
  });
  it("tries again after an outage", async () => {
    const renew = vi
      .fn<(token: string) => Promise<RefreshResult<string>>>()
      .mockRejectedValueOnce(new Error("offline"))
      .mockResolvedValueOnce({ state: "renewed", tokens: "new" });
    const refresh = createRefresher(renew);
    expect((await refresh("old")).state).toBe("unavailable");
    expect((await refresh("old")).state).toBe("renewed");
  });
});

describe("the proxy", () => {
  const api = vi.fn<(url: string, init: RequestInit) => Promise<Response>>();
  const call = async (path: string[], init: RequestInit = {}) => {
    const { GET } = await import("../app/api/v1/[...path]/route");
    const request = new Request(`http://web.test/api/v1/${path.join("/")}?limit=5`, init);
    return GET(request, { params: Promise.resolve({ path }) });
  };
  const authorization = (call: number) =>
    (api.mock.calls[call]?.[1].headers as Record<string, string>).Authorization;

  beforeEach(() => {
    jar.clear();
    api.mockReset();
    vi.stubGlobal("fetch", api);
  });
  afterEach(() => vi.unstubAllGlobals());

  it("adds the token, which the browser never sees", async () => {
    jar.set("tp_access", "secret");
    api.mockResolvedValue(Response.json({ items: [] }, { headers: { "set-cookie": "x=1" } }));
    const answer = await call(["traces"]);
    expect(api.mock.calls[0]?.[0]).toBe("http://localhost:8000/api/v1/traces?limit=5");
    expect(authorization(0)).toBe("Bearer secret");
    expect(answer.headers.get("set-cookie")).toBeNull();
    expect(answer.headers.get("cache-control")).toBe("no-store");
  });

  it("renews an expired token and repeats the request", async () => {
    jar.set("tp_access", "expired").set("tp_refresh", "r1");
    api
      .mockResolvedValueOnce(new Response(null, { status: 401 }))
      .mockResolvedValueOnce(
        Response.json({ access_token: "fresh", refresh_token: "r2", expires_in: 900 }),
      )
      .mockResolvedValueOnce(Response.json({ ok: true }));
    expect((await call(["traces"])).status).toBe(200);
    expect(authorization(2)).toBe("Bearer fresh");
    expect(jar.get("tp_refresh")).toBe("r2");
  });

  it("ends the session only when the API refuses it", async () => {
    jar.set("tp_refresh", "during-outage");
    api.mockResolvedValue(new Response(null, { status: 503 }));
    expect((await call(["traces"])).status).toBe(502);
    expect(jar.has("tp_refresh")).toBe(true);
    api.mockResolvedValue(new Response(null, { status: 401 }));
    expect((await call(["traces"])).status).toBe(401);
    expect(jar.has("tp_refresh")).toBe(false);
  });

  it.each([
    [["auth", "refresh"]],
    [["auth", "login"]],
    [["..", "..", "metrics"]],
    [["x", "..", "auth", "login"]],
  ])("does not forward %j", async (path) => {
    jar.set("tp_access", "secret");
    expect((await call(path)).status).toBe(404);
    expect(api).not.toHaveBeenCalled();
  });

  it("tells the API whose session it renews", async () => {
    jar.set("tp_refresh", "r-address");
    api.mockResolvedValue(new Response(null, { status: 401 }));
    await call(["traces"]);
    expect(api.mock.calls[0]?.[1].headers).toMatchObject({ "X-Forwarded-For": "203.0.113.7" });
  });

  it("reads a body only for a session, and never without end", async () => {
    const { POST } = await import("../app/api/v1/[...path]/route");
    let read = 0;
    const post = () => {
      const body = new ReadableStream<Uint8Array>({
        pull(controller) {
          read += 1;
          controller.enqueue(new Uint8Array(1_000_000));
        },
      });
      const init = { method: "POST", body, duplex: "half" } as RequestInit;
      return POST(new Request("http://web.test/api/v1/projects", init), {
        params: Promise.resolve({ path: ["projects"] }),
      });
    };
    expect((await post()).status).toBe(401);
    expect(read).toBeLessThanOrEqual(1); // the stream fills its own buffer once
    jar.set("tp_access", "anything");
    expect((await post()).status).toBe(413);
    expect(read).toBeLessThan(15);
    expect(api).not.toHaveBeenCalled();
  });

  it("refuses writes from other sites", async () => {
    const { POST } = await import("../app/api/v1/[...path]/route");
    jar.set("tp_access", "secret");
    const request = new Request("http://web.test/api/v1/projects", {
      method: "POST",
      headers: { "sec-fetch-site": "cross-site" },
      body: "{}",
    });
    const answer = await POST(request, { params: Promise.resolve({ path: ["projects"] }) });
    expect(answer.status).toBe(403);
    expect(api).not.toHaveBeenCalled();
  });
});
