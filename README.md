# Omokage for Hanafubuki

An independent Hanafubuki extension for the [Omokage](https://github.com/licyk/Omokage)
image interrogation workbench. Requires Hanafubuki 0.4.79 or later and Omokage
0.2.8. The private Python dependency includes the ONNX tagger runtime; other
engines still require their own optional dependencies and weights.

The Home tile or WebUI tab picker opens all tracked groups.
On each supported instance, the Prompt Interrogation resource section embeds the workbench
for exactly that instance in the management window, also when the instance is
stopped. The extension tracks ready and available instances on activation and each change without owning any of their files; deleting an
instance or turning tracking off forgets tracking data only. An unverified or removed instance cannot receive a view ticket. Empty tracked directories remain an empty scoped view. The bundled app service starts on demand and stops on disable or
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

The private loopback service uses the SDK's service-page interface. Global pages
receive a global fragment token; instance pages receive a separate one-use ticket
issued only for a currently verified host identity. An instance page browses the
complete scoped output collection, supports pagination, selection and scoped
interrogation jobs, with caption writing opt-in. The page never receives the
global token. Removal, identity changes and directory changes revoke access.
Temporary snapshot failures pause scoped access rather than using stale paths.
Files remain owned by the instance and are not deleted by tracking changes.

## Development

Use the repository's `requirements.txt` and the matching Hanafubuki SDK.
`node --test tests/*.test.js`, `python -m pytest -q`, `ruff check .`, `ruff format --check .` and
`python scripts/package.py` validate and package the extension.
Pushing a stable tag matching the manifest builds and publishes the ZIP and
`latest.json`; a manually dispatched release workflow only builds and tests.
