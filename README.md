# Omokage for Hanafubuki

An independent Hanafubuki extension for the [Omokage](https://github.com/licyk/Omokage)
image interrogation workbench. Requires Hanafubuki 0.4.79 or later and Omokage
0.2.8. The private Python dependency includes the ONNX tagger runtime; other
engines still require their own optional dependencies and weights.

The Home tile opens all tracked groups and one Back action returns to Home.
On each supported instance, the Omokage management section embeds the workbench
for exactly that instance in the management window, also when the instance is
stopped. The extension tracks ready and available instances on activation and each change without owning any of their files; deleting an
instance or turning tracking off forgets tracking data only. An unknown group
stays empty. The bundled app service starts on demand and stops on disable or
shutdown, not when the user simply closes a page. An ended service's
registration is revoked; the next opening starts a fresh service.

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

The service runs on a private loopback port using a random session credential
passed only in the workbench fragment. It registers the port using the SDK's
service-page interface. Instance group filters are workflow context, not a
filesystem security sandbox. Omokage handles reading images and any explicitly
requested caption writing in its own application code.

## Development

Use the repository's `requirements.txt` and the matching Hanafubuki SDK.
`node --test tests/*.test.js`, `python -m pytest -q`, `ruff check .`, `ruff format --check .` and
`python scripts/package.py` validate and package the extension.
Pushing a stable tag matching the manifest builds and publishes the ZIP and
`latest.json`; a manually dispatched release workflow only builds and tests.
