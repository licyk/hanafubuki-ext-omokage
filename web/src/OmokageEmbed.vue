<script setup lang="ts">
import type { ExtensionApi } from "@hanafubuki/extension-sdk";
import { InfoBar } from "@hanafubuki/extension-sdk/ui";
import { computed, onActivated, onBeforeUnmount, onDeactivated, ref, watch } from "vue";
import { createEntryLoader, type EntryState } from "./client";
import { hostComponent, strings, useLocale } from "./locale";

const props = defineProps<{ api: ExtensionApi; scoped: boolean; instanceId?: string; instanceIdentity?: string }>();
const current = useLocale();
const t = computed(() => strings[current.value]);
const LoadingState = hostComponent("ui", "LoadingState");
const state = ref<EntryState>({ phase: "loading" });
const section = ref<HTMLElement | null>(null);
let reloadDetachedScope = false;
const url = computed(() => state.value.phase === "ready" ? state.value.url : null);
const failed = computed(() => state.value.phase === "failed");
const loader = createEntryLoader(props.api, next => state.value = next);
function load() { return loader.load({ scoped: props.scoped, instanceId: props.instanceId, instanceIdentity: props.instanceIdentity }); }
watch(() => [props.scoped, props.instanceId, props.instanceIdentity], load, { immediate: true });
// A KeepAlive host can move the iframe out of the document, which destroys its
// browsing context. Discard a potentially consumed scoped ticket only on that
// physical detachment; a host using v-show retains the live iframe untouched.
onDeactivated(() => {
  if (!props.scoped || section.value?.isConnected !== false) return;
  reloadDetachedScope = true;
  loader.dispose();
  state.value = { phase: "loading" };
});
onActivated(() => {
  if (!reloadDetachedScope) return;
  reloadDetachedScope = false;
  void load();
});
onBeforeUnmount(loader.dispose);
</script>

<template>
  <section ref="section" class="hf-omokage-embed">
    <iframe v-if="url" :src="url" :title="t.title" referrerpolicy="no-referrer"
      sandbox="allow-scripts allow-same-origin allow-forms allow-downloads allow-popups"
      allow="clipboard-read; clipboard-write"
    />
    <InfoBar v-else-if="failed" severity="error" :message="t.unavailable">
      <template #action><button type="button" class="btn" @click="load">{{ t.retry }}</button></template>
    </InfoBar>
    <component v-else-if="LoadingState" :is="LoadingState" :text="t.loading" />
    <p v-else role="status">{{ t.loading }}</p>
  </section>
</template>

<style scoped>
.hf-omokage-embed {
  display: flex;
  flex-direction: column;
  width: 100%;
  height: 100%;
  min-height: 24rem;
  min-width: 0;
  overflow: hidden;
}
.hf-omokage-embed iframe { display: block; flex: 1 1 0; width: 100%; min-height: 0; border: 0; }
</style>
