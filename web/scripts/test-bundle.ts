import { expect } from "bun:test";
import * as vue from "vue";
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
const module = await import(new URL("../../dist/index.js", import.meta.url).href);
const pages: ExtensionPageContribution[] = [];
const slots: ExtensionSlotContribution[] = [];
const disposers: (() => void)[] = [];
await module.default.activate({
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
disposers.forEach(fn => fn());
console.log("Production ESM loaded from the actual host runtime contract; page, resource and settings contributions verified.");
