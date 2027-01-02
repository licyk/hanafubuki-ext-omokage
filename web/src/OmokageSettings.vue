<script setup lang="ts">
import type { ExtensionApi } from "@hanafubuki/extension-sdk";
import { BaseInput, InfoBar, PanelHeader, SettingsGroup, SettingsRow, SettingsSwitch } from "@hanafubuki/extension-sdk/ui";
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { backendJson } from "./client";
import { strings, useLocale } from "./locale";
import preferences from "./preferences.json";

const props = defineProps<{ api: ExtensionApi }>();
const lang = useLocale();
const t = computed(() => strings[lang.value]);
const values = ref<Record<string, unknown>>({});
const drafts = ref<Record<string, string>>({});
const loading = ref(true);
const saving = ref(false);
const failed = ref(false);
let alive = true;
let controller: AbortController | null = null;


function value(item: typeof preferences[number]): string | number | boolean {
  const data = values.value[item.key];
  return typeof data === typeof item.default ? data as string | number | boolean : item.default;
}
async function load() {
  loading.value = true;
  failed.value = false;
  try {
    const result = await props.api.settings.get();
    if (alive) { values.value = result; drafts.value = {}; }
  } catch { if (alive) failed.value = true; }
  finally { if (alive) loading.value = false; }
}
async function save(key: string, next: unknown) {
  const item = preferences.find(row => row.key === key);
  if (!item || saving.value || loading.value) return;
  if (item.kind === "boolean" ? typeof next !== "boolean" : typeof next !== "string") {
    delete drafts.value[key];
    return;
  }
  saving.value = true;
  failed.value = false;
  const request = new AbortController();
  controller = request;
  const timeout = setTimeout(() => request.abort(), 5000);
  try {
    const result = await props.api.settings.patch({ [key]: next });
    if (alive) { values.value = result; delete drafts.value[key]; }
    // Prompt tracking synchronization after authoritative setting persistence.
    // The backend's periodic snapshot also catches edits from another window.
    await backendJson(props.api, "/reconcile", "POST", request.signal);
  } catch { if (alive) failed.value = true; }
  finally { clearTimeout(timeout); if (alive) saving.value = false; }
}
function commitDraft(key: string) {
  // The host BaseInput commit event carries no value; update:modelValue owns the draft.
  const draft = drafts.value[key];
  if (draft !== undefined) return save(key, draft);
}
onMounted(load);
onBeforeUnmount(() => { alive = false; controller?.abort(); });
</script>

<template>
  <section class="hf-omokage-settings">
    <PanelHeader :title="t.settings" :description="t.help" description-as-help />
    <InfoBar v-if="failed" severity="error" :message="t.failed">
      <template #action><button class="btn" type="button" :disabled="loading || saving" @click="load">{{ t.retry }}</button></template>
    </InfoBar>
    <SettingsGroup :title="t.tracking">
      <SettingsRow v-for="item in preferences" :key="item.key" :title="item.label.text[lang]" :description="item.help.text[lang]" :control-id="'omokage-' + item.key">
        <SettingsSwitch v-if="item.kind === 'boolean'" :id="'omokage-' + item.key" :model-value="Boolean(value(item))"
          :aria-label="item.label.text[lang]" :disabled="loading || saving" @update:model-value="(next: boolean) => save(item.key, next)" />
        <BaseInput v-else type="text" :id="'omokage-' + item.key" :model-value="drafts[item.key] ?? String(value(item))"
          :aria-label="item.label.text[lang]" :disabled="loading || saving"
          @update:model-value="(next: string | number | null) => drafts[item.key] = String(next ?? '')"
          @commit="commitDraft(item.key)" />
      </SettingsRow>
    </SettingsGroup>
  </section>
</template>

<style scoped>
.hf-omokage-settings { display: grid; gap: var(--space-6, 24px); padding: var(--space-4, 16px); min-width: 0; }
</style>
