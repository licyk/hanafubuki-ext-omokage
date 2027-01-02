# Omokage for Hanafubuki

An independent Hanafubuki extension for the [Omokage](https://github.com/licyk/Omokage)
image interrogation workbench. Requires Hanafubuki 0.5.5 or later (extension system v2) and Omokage
0.2.10. The private Python dependency includes the ONNX tagger runtime; other
engines still require their own optional dependencies and weights.

The Home tile opens a persistent global WebUI tab with all tracked groups, managed by the host tab menu. Instance resource sections use the host-managed scoped component cache.
On each supported instance, the Prompt Interrogation resource section embeds the workbench
for exactly that instance in the management window, also when the instance is
stopped. The extension tracks ready and available instances on activation and each change without owning any of their files; deleting an
instance or turning tracking off forgets tracking data only. An unverified or removed instance cannot receive a view ticket. Empty tracked directories remain an empty scoped view. The bundled app service starts on demand and stops on disable or
shutdown, not when the user simply closes a page. Changes are synchronized from Host Bridge events and a bounded two-second authoritative snapshot fallback. An ended service's
URL is retired; the next opening starts a fresh service. Shutdown is bounded; a timed-out worker stays owned until a later stop can reap it.

Supported built-in types and their default output folders relative to the
resolved core component:

| Instance type | Output |
|---|---|
| Stable Diffusion WebUI | `outputs` |
| ComfyUI | `output` |
| InvokeAI | `outputs/images` |
| Fooocus | `outputs` |

Change each family's output paths in the extension's Settings page when its
WebUI uses nonstandard directories, including shared absolute paths. Separate
paths with semicolons; an empty field disables tracking for that family. The
extension does not indiscriminately scan arbitrary types or whole instance
roots. A directory not yet created becomes available when it appears.

The native Vue entry uses an authenticated local HTTP backend to embed the private loopback workbench. Global pages
receive a global fragment token; instance pages receive a separate one-use ticket
issued only for a currently verified host identity. An instance page browses the
complete scoped output collection, supports pagination, selection and scoped
interrogation jobs, with caption writing opt-in. The page never receives the
global token. Removal, identity changes and directory changes revoke access.
Hanafubuki 0.5.5 keeps recently used management sections mounted with the iframe
connected. If the management iframe is ever detached while caching its Vue section, the
scoped view obtains a fresh ticket on reactivation; it never reuses a consumed
ticket or falls back to the global library. Detached iframe browsing state
cannot be preserved by Vue component caching alone.
Temporary snapshot failures pause scoped access rather than using stale paths.
Files remain owned by the instance and are not deleted by tracking changes.

## Development

Use the repository's `requirements.txt`, `hanafubuki-extension==0.5.5` and the matching official npm SDK. The test tools are `pytest`, `ruff`, `jsonschema`, and `playwright`; install its Chromium with `python -m playwright install chromium` (or use an installed Edge browser by setting `OMOKAGE_E2E_CHANNEL=msedge` and `HF_TEST_BROWSER_CHANNEL=msedge`). Run `npm ci --prefix web`, `npm run build --prefix web`, `npm run test --prefix web`, `npm run test:bundle --prefix web`, `python -m pytest -q`, `ruff check .`, `ruff format --check .` and `python scripts/package.py --out release` to validate and package the extension.
Pushing a stable tag matching the manifest builds and publishes the ZIP and
`latest.json`; a manually dispatched release workflow only builds and tests.

The browser regression mounts the real published workbench in a cross-site iframe and verifies authenticated Blob previews for both global and scoped collections without cookies or external model requests.

## 中文说明

此扩展要求 Hanafubuki 0.5.5 或更新版本，并使用官方 SDK 0.5.5 和 Omokage 0.2.10。
首页入口打开可持久化的 WebUI 标签页；实例管理的「资源 / 提示词反推」页面只访问当前受支持实例的图片。
扩展自动追踪输出目录，并使用独立的实例授权，移除实例或关闭追踪不会删除图片。关闭扩展时服务采用有界等待；
如果服务线程超时退出，扩展保留线程所有权，待后续关闭成功后再启动新的服务。
开发时使用 requirements.txt 和 web/package-lock.json 中的精确依赖版本，测试命令见上方 Development。
