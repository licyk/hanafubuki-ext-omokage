import type { ExtensionApi } from "@hanafubuki/extension-sdk";

/** Authentication is only sent to the supervised loopback backend. */
export function loopback(input: string): URL {
  const url = new URL(input);
  if (url.protocol !== "http:" || url.hostname !== "127.0.0.1" || !url.port || url.username || url.password)
    throw Error("Not a loopback service");
  return url;
}

export async function backendJson(api: ExtensionApi, path: string, method: "GET" | "POST", signal?: AbortSignal): Promise<unknown> {
  const base = loopback(api.backend.url ?? "");
  if (base.pathname !== "/" || base.search || base.hash || !/^\/(entry|reconcile)(\?|$)/.test(path))
    throw Error("Invalid service request");
  const token = api.meta.host?.bridgeToken;
  if (!token) throw Error("Missing host authentication");
  const response = await api.backend.fetch(path, {
    method,
    headers: { Authorization: "Bearer " + token },
    redirect: "error",
    cache: "no-store",
    signal,
  });
  if (!response.ok) throw Error("Service unavailable");
  return response.json();
}

/** Reject any global credential in scoped mode, unknown paths, extra keys, or non-loopback URLs. */
export function entryUrl(response: unknown, scoped: boolean): string | null {
  if (!response || typeof response !== "object" || !("ready" in response)) throw Error("Invalid entry");
  if (response.ready === false) return null;
  if (response.ready !== true || !("url" in response) || typeof response.url !== "string")
    throw Error("Invalid entry");
  const url = loopback(response.url);
  if (url.pathname !== "/" || url.search) throw Error("Invalid workbench path");
  const [route, raw = ""] = url.hash.slice(1).split("?", 2);
  const fragment = new URLSearchParams(raw);
  const flag = scoped ? "collection" : "tracked";
  const secret = scoped ? "collection_ticket" : "access_token";
  if (route !== "/inspect" || fragment.get(flag) !== "1" || !fragment.get(secret) ||
    [...fragment.keys()].length !== 2 || fragment.getAll(secret).length !== 1 || fragment.getAll(flag).length !== 1)
    throw Error("Invalid workbench route");
  return url.href;
}

export interface EntryScope { scoped: boolean; instanceId?: string; instanceIdentity?: string; }
export function entryPath({ scoped, instanceId, instanceIdentity }: EntryScope): string {
  if (!scoped) return "/entry";
  const valid = (value: unknown): value is string => typeof value === "string" && !!value && value.length <= 512 && !/[\x00-\x1f\x7f]/.test(value);
  if (!valid(instanceId) || !valid(instanceIdentity)) throw Error("Missing instance scope");
  return "/entry?" + new URLSearchParams({ instanceId, instanceIdentity });
}

export type EntryState = { phase: "loading" | "failed" } | { phase: "ready"; url: string };
/** Abort obsolete requests, never attach a late ticket from an old instance. */
export function createEntryLoader(api: ExtensionApi, onState: (state: EntryState) => void, pollMs = 750, timeoutMs = 30000) {
  let controller: AbortController | null = null;
  let currentPath = "";
  let pending: Promise<void> | null = null;
  function dispose() { controller?.abort(); controller = null; pending = null; currentPath = ""; }
  function load(scope: EntryScope): Promise<void> {
    let path: string;
    try { path = entryPath(scope); } catch { dispose(); onState({ phase: "failed" }); return Promise.resolve(); }
    if (pending && path === currentPath) return pending;
    dispose();
    const request = new AbortController();
    controller = request;
    currentPath = path;
    onState({ phase: "loading" });
    pending = (async () => {
      const timeout = setTimeout(() => request.abort(), timeoutMs);
      try {
        for (;;) {
          const response = await backendJson(api, path, "GET", request.signal);
          if (controller !== request) return;
          if (request.signal.aborted) throw Error("Startup timeout");
          const url = entryUrl(response, scope.scoped);
          if (url !== null) { onState({ phase: "ready", url }); return; }
          await new Promise(resolve => setTimeout(resolve, pollMs));
          if (controller !== request) return;
          if (request.signal.aborted) throw Error("Startup timeout");
        }
      } catch {
        // Network errors may include a URL/token. Only display generic localized status.
        if (controller === request) onState({ phase: "failed" });
      } finally {
        clearTimeout(timeout);
        if (controller === request) { controller = null; pending = null; }
      }
    })();
    return pending;
  }
  return { load, dispose };
}
