import { call, locale, onBackend, onLocale, openServiceWebview, ready } from "../__hanafubuki/frame.js";
import { createLauncher } from "./launch.js";

const status = document.querySelector("#status");
const button = document.querySelector("#open");
const text = {
  idle: ["Preparing Omokage…", "正在准备 Omokage…"],
  opening: ["Opening Omokage…", "正在打开 Omokage…"],
  ready: ["Open the image interrogation workbench.", "打开图片反推工作台。"],
  open: ["Open Omokage", "打开 Omokage"],
  failed: ["Could not open Omokage. Try again.", "无法打开 Omokage，请重试。"],
  unavailable: ["The extension backend is not ready.", "扩展后端尚未就绪。"],
  retry: ["Retry", "重试"],
};
const word = (key) => text[key][locale()?.startsWith("zh") ? 1 : 0];
let phase = "idle";
let active = false;
function render() {
  status.textContent = word(phase);
  button.textContent = word(phase === "failed" ? "retry" : "open");
  button.disabled = !active || phase === "opening";
}
const launcher = createLauncher(
  () => call("open"),
  (serviceId, relativePath) => openServiceWebview(serviceId, relativePath),
  (state) => { phase = state; render(); },
);
onLocale(render);
onBackend(({ state }) => {
  active = state === "active";
  if (!active) phase = ["failed", "stopped"].includes(state) ? "unavailable" : "idle";
  void launcher.setBackend(state);
  render();
});
button.onclick = () => launcher.launch();
render();
ready();
