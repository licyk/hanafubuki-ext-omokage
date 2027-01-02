import { expect } from "bun:test";
import * as vue from "vue";
import { mountExtensionComponent, setupExtensionTestHost } from "@hanafubuki/extension-sdk/testing";
import { readFile } from "node:fs/promises";
import type { ExtensionApi, ExtensionPageContribution, ExtensionSlotContribution } from "@hanafubuki/extension-sdk";

const source = await readFile(new URL("../../dist/index.js", import.meta.url), "utf8");
expect(source).not.toMatch(/(?:from\s*|import\s*)["'](?:vue|@hanafubuki\/extension-sdk)/);
expect(source).toContain("globalThis.__hanafubukiRuntime");
const stub = vue.defineComponent({ render: () => vue.h("div") });
Object.assign(globalThis, {
  __hanafubukiRuntime: {
    vue,
    ui: Object.fromEntries(["InfoBar", "PanelHeader", "SettingsGroup", "SettingsRow", "SettingsSwitch", "BaseInput", "LoadingState"].map(x => [x, stub])),
    lucide: { ScanEye: stub },
  },
  document: { documentElement: { lang: "en" } },
  MutationObserver: class { observe() {} disconnect() {} },
});
setupExtensionTestHost();
const module = await import(new URL("../../dist/index.js", import.meta.url).href);
const pages: ExtensionPageContribution[] = [];
const slots: ExtensionSlotContribution[] = [];
const disposers: (() => void)[] = [];
const patches: Record<string, unknown>[] = [];
const settings: Record<string, unknown> = { sdWebuiFolders: "outputs" };
let reconciles = 0;
await module.default.activate({
  meta: { host: { bridgeToken: "fixture" } },
  settings: {
    get: async () => ({ ...settings }),
    patch: async (change: Record<string, unknown>) => {
      patches.push(change);
      Object.assign(settings, change);
      return { ...settings };
    },
  },
  backend: { url: "http://127.0.0.1:12345", fetch: async (path: string) => {
    expect(path).toBe("/reconcile");
    reconciles++;
    return Response.json({ ok: true });
  } },
  contribute: {
    page: (value: ExtensionPageContribution) => { pages.push(value); return { dispose() {} }; },
    slot: (value: ExtensionSlotContribution) => { slots.push(value); return { dispose() {} }; },
  },
  onDispose: (fn: () => void) => { disposers.push(fn); return { dispose() {} }; },
} as unknown as ExtensionApi);
expect(pages.length).toBe(1);
expect(pages[0]).toMatchObject({ id: "omokage", home: true, webuiTab: true, titleBar: false, description: "Interrogate images and generate captions in batches" });
expect(slots.find(x => x.slot === "management:sections")).toMatchObject({ group: "resources", types: ["builtin:sd-webui", "builtin:comfyui", "builtin:invokeai", "builtin:fooocus"] });
expect(slots.find(x => x.slot === "settings:sections")).toMatchObject({ title: "Omokage", order: 10 });
// Mount the production Settings contribution with the official SDK 0.5.5 interactive
// BaseInput stub: commit has zero arguments, and an empty draft explicitly disables tracking.
const section = slots.find(x => x.slot === "settings:sections");
if (!section?.component) throw new Error("Missing Settings component");
const mounted = mountExtensionComponent(section.component as vue.Component);
const flush = async () => { await Promise.resolve(); await vue.nextTick(); await Promise.resolve(); await vue.nextTick(); };
try {
  await flush();
  const field = () => {
    const input = mounted.root.find(node => node.tag === "input" && node.props.id === "omokage-sdWebuiFolders");
    if (!input) throw new Error("Missing output folder input");
    return input;
  };
  expect(field().value).toBe("outputs");
  field().dispatchEvent(new Event("blur"));
  await flush();
  expect(patches).toEqual([]);
  field().value = "custom;other";
  field().dispatchEvent(new Event("input"));
  await flush();
  expect(patches).toEqual([]);
  field().dispatchEvent(new Event("blur"));
  await flush();
  expect(patches).toEqual([{ sdWebuiFolders: "custom;other" }]);
  expect(reconciles).toBe(1);
  field().dispatchEvent(new Event("blur"));
  await flush();
  expect(patches.length).toBe(1);
  field().value = "";
  field().dispatchEvent(new Event("input"));
  await flush();
  field().dispatchEvent(new Event("blur"));
  await flush();
  expect(patches).toEqual([{ sdWebuiFolders: "custom;other" }, { sdWebuiFolders: "" }]);
  expect(reconciles).toBe(2);
} finally { mounted.unmount(); }
disposers.forEach(fn => fn());
console.log("Production ESM loaded from the actual host runtime contract; page, resource, settings contributions and zero-argument settings commit verified.");
