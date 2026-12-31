import { call, locale, onLocale, openServiceWebview, ready } from "../__hanafubuki/frame.js";

const status = document.querySelector("#status");
const button = document.querySelector("#open");
const text = {
  opening: ["Opening Omokage…", "正在打开 Omokage…"],
  ready: ["Open the image interrogation workbench.", "打开图片反推工作台。"],
  open: ["Open Omokage", "打开 Omokage"],
  failed: ["Could not open Omokage. Try again.", "无法打开 Omokage，请重试。"],
};
const word = (key) => text[key][locale()?.startsWith("zh") ? 1 : 0];
let phase = "opening";
function render() {
  status.textContent = word(phase);
  button.textContent = word("open");
  button.disabled = phase === "opening";
}
async function open() {
  phase = "opening";
  render();
  try {
    const { serviceId, relativePath } = await call("open");
    await openServiceWebview(serviceId, relativePath);
    phase = "ready";
  } catch {
    // The returned path carries a session credential. Do not write it or bridge errors to any log.
    phase = "failed";
  }
  render();
}
onLocale(render);
button.onclick = open;
ready();
void open();
