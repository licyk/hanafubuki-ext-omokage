import { defineConfig, type Plugin } from "vite";
import vue from "@vitejs/plugin-vue";
import { hanafubukiExtension } from "@hanafubuki/extension-sdk/vite";

// The official 0.5.4 SDK rewrites production host-runtime imports itself.
export default defineConfig({
  plugins: [vue(), hanafubukiExtension({ manifest: "../extension.json" }) as unknown as Plugin],
  build: { outDir: "../dist", emptyOutDir: false },
});
