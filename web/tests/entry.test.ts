import { test, expect } from "bun:test";
import type { ExtensionApi } from "@hanafubuki/extension-sdk";
import { backendJson, createEntryLoader, entryPath, entryUrl, type EntryState } from "../src/client";

const globalUrl = "http://127.0.0.1:12349/#/inspect?tracked=1&access_token=global-token";
const scopedUrl = "http://127.0.0.1:12349/#/inspect?collection=1&collection_ticket=opaque";
const scope = { scoped: true, instanceId: "opaque/a", instanceIdentity: "identity +?" };
const ready = (url: string) => new Response(JSON.stringify({ ready: true, url }));
function api(fetch: (path: string, init?: RequestInit) => Promise<Response>, url = "http://127.0.0.1:12345") {
  return { meta: { host: { bridgeToken: "fixture" } }, backend: { url, fetch } } as unknown as ExtensionApi;
}

test("scoped entry must select both opaque identifiers and use only tickets", () => {
  expect(entryPath(scope)).toBe("/entry?instanceId=opaque%2Fa&instanceIdentity=identity+%2B%3F");
  expect(entryPath({ scoped: false })).toBe("/entry");
  expect(() => entryPath({ scoped: true, instanceId: "id" })).toThrow();
  expect(() => entryPath({ ...scope, instanceIdentity: "x\n" })).toThrow();
  expect(entryUrl({ ready: false }, true)).toBeNull();
  expect(entryUrl({ ready: true, url: scopedUrl }, true)).toBe(scopedUrl);
  expect(entryUrl({ ready: true, url: globalUrl }, false)).toBe(globalUrl);
  expect(() => entryUrl({ ready: true, url: globalUrl }, true)).toThrow();
  expect(() => entryUrl({ ready: true, url: scopedUrl }, false)).toThrow();
  for (const unsafe of [
    scopedUrl.replace("127.0.0.1", "127.0.0.1.example.org"), scopedUrl.replace("http:", "https:"),
    scopedUrl.replace("#/", "?token=leak#/"), scopedUrl.replace("/inspect", "/browse"), scopedUrl + "&access_token=global",
    scopedUrl.replace("opaque", ""), scopedUrl + "&collection=1", scopedUrl.replace("127.0.0.1", "user@127.0.0.1"),
  ]) expect(() => entryUrl({ ready: true, url: unsafe }, true)).toThrow();
});

test("host token is sent only to exact supervised loopback with no redirect or cache", async () => {
  let requests = 0;
  const mock = async (path: string, init?: RequestInit) => {
    requests++;
    expect(path).toBe("/entry");
    expect(init?.headers).toEqual({ Authorization: "Bearer fixture" });
    expect(init?.redirect).toBe("error");
    expect(init?.cache).toBe("no-store");
    return ready(globalUrl);
  };
  expect(await backendJson(api(mock), "/entry", "GET")).toEqual({ ready: true, url: globalUrl });
  for (const invalid of ["http://127.0.0.1.example.org:9", "http://127.0.0.1:9/path", "https://127.0.0.1:9", "http://user@127.0.0.1:9"])
    expect(backendJson(api(mock, invalid), "/entry", "GET")).rejects.toThrow();
  expect(requests).toBe(1);
});

test("coalesces requests, retries not-ready once, and supports explicit retry", async () => {
  const states: EntryState[] = [];
  let requests = 0;
  const loader = createEntryLoader(api(async () => {
    requests++;
    if (requests === 1) return new Response(JSON.stringify({ ready: false }));
    if (requests === 2) throw Error("Sensitive URL");
    return ready(globalUrl);
  }), state => states.push(state), 1);
  const initial = loader.load({ scoped: false });
  expect(loader.load({ scoped: false })).toBe(initial);
  await initial;
  expect(states).toEqual([{phase: "loading"}, {phase: "failed"}]);
  await loader.load({ scoped: false });
  expect(states.at(-1)).toEqual({ phase: "ready", url: globalUrl });
  expect(requests).toBe(3);
});

test("stale ticket cannot mount after instance change or unmount", async () => {
  const states: EntryState[] = [];
  let release: ((response: Response) => void) | undefined;
  let firstSignal: AbortSignal | undefined | null;
  let requests = 0;
  const loader = createEntryLoader(api(async (_, init) => {
    if (++requests === 1) {
      firstSignal = init?.signal;
      return new Promise(resolve => release = resolve);
    }
    return ready(scopedUrl);
  }), state => states.push(state));
  const obsolete = loader.load(scope);
  await loader.load({ ...scope, instanceIdentity: "replacement" });
  expect(firstSignal?.aborted).toBe(true);
  release?.(ready(scopedUrl.replace("opaque", "old")));
  await obsolete;
  expect(states.filter(state => state.phase === "ready")).toEqual([{ phase: "ready", url: scopedUrl }]);
  loader.dispose();
});
