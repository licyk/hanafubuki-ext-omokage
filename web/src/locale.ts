import { onBeforeUnmount, onMounted, ref, type Component } from "vue";

export const strings = {
  en: {
    title: "Omokage", interrogation: "Prompt interrogation", description: "Interrogate images and generate captions in batches",
    loading: "Starting the image interrogation workbench…", unavailable: "The workbench is unavailable. Try again.",
    retry: "Retry", settings: "Omokage settings", tracking: "Instance tracking",
    failed: "Could not read or update preferences. Retry.",
    help: "Track output folders automatically for supported instances. Separate directories with semicolons. Relative paths start at the core component; an empty field disables tracking for that family. Removing an instance or turning tracking off never deletes image files.",
  },
  zh: {
    title: "Omokage", interrogation: "提示词反推", description: "反推图片提示词，批量生成标注",
    loading: "正在启动图片反推工作台…", unavailable: "工作台暂不可用，请重试。",
    retry: "重试", settings: "Omokage 设置", tracking: "实例追踪",
    failed: "无法读取或更新设置，请重试。",
    help: "自动追踪受支持实例的输出目录。请使用分号分隔目录，相对路径基于 core 组件，留空时不追踪该类型。移除实例或关闭追踪不会删除图像文件。",
  },
};
export type Locale = keyof typeof strings;
export function locale(): Locale {
  return (document.documentElement.lang || navigator.language).startsWith("zh") ? "zh" : "en";
}
export function useLocale() {
  const current = ref(locale());
  const observer = new MutationObserver(() => { current.value = locale(); });
  onMounted(() => observer.observe(document.documentElement, { attributes: true, attributeFilter: ["lang"] }));
  onBeforeUnmount(() => observer.disconnect());
  return current;
}
export function hostComponent(group: "ui" | "lucide", name: string): Component | undefined {
  const runtime = globalThis as { __hanafubukiRuntime?: Record<string, Record<string, Component>> };
  return runtime.__hanafubukiRuntime?.[group]?.[name];
}
