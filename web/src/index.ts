import { defineExtension, type Disposable } from "@hanafubuki/extension-sdk";
import { defineComponent, h, type PropType } from "vue";
import OmokageEmbed from "./OmokageEmbed.vue";
import OmokageSettings from "./OmokageSettings.vue";
import { hostComponent, locale, strings } from "./locale";

export const TYPES = ["builtin:sd-webui", "builtin:comfyui", "builtin:invokeai", "builtin:fooocus"];
export default defineExtension({
  activate(api) {
    const Home = defineComponent({ inheritAttrs: false, setup: () => () => h(OmokageEmbed, { api, scoped: false }) });
    const Instance = defineComponent({
      inheritAttrs: false, props: { instanceId: String, detail: Object as PropType<{ instanceIdentity?: string }> },
      setup: props => () => h(OmokageEmbed, { api, scoped: true, instanceId: props.instanceId, instanceIdentity: props.detail?.instanceIdentity }),
    });
    const Settings = defineComponent({ inheritAttrs: false, setup: () => () => h(OmokageSettings, { api }) });
    const icon = hostComponent("lucide", "ScanEye");
    let contributions: Disposable[] = [];
    let last = "";
    function register() {
      const lang = locale();
      if (lang === last) return;
      last = lang;
      const t = strings[lang];
      contributions.forEach(item => item.dispose());
      contributions = [
        api.contribute.page({ id: "omokage", title: t.title, description: t.description, home: true, webuiTab: true, titleBar: false, icon, component: Home }),
        api.contribute.slot({ id: "interrogation", slot: "management:sections", title: t.interrogation, group: "resources", types: TYPES, icon, order: 60, component: Instance }),
        api.contribute.slot({ id: "settings", slot: "settings:sections", title: t.title, order: 10, icon, component: Settings }),
      ];
    }
    register();
    const observer = new MutationObserver(register);
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["lang"] });
    api.onDispose(() => { observer.disconnect(); contributions.forEach(item => item.dispose()); });
  },
});
