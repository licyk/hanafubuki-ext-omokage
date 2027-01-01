"""Exercise the published workbench in the real cross-site iframe used by v2 hosts."""

import os
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qs, urlsplit

from PIL import Image
from playwright.sync_api import sync_playwright

from test_backend import Running, until
from test_tracking import instance


def test_embedded_global_and_scoped_previews_need_no_cross_site_cookie(tmp_path):
    instances = []
    for key, name, color in [("first", "inside.png", "red"), ("other", "outside.png", "blue")]:
        root = tmp_path / key
        output = root / "output"
        output.mkdir(parents=True)
        Image.new("RGB", (6, 8), color).save(output / name)
        instances.append(instance(root, "builtin:comfyui", key, id=key))
    running = Running(tmp_path / "state", instances)
    parent = None
    try:
        until(lambda: len(running.backend.groups) == 2)
        entries = {"/global": running.entry(), "/scoped": running.entry(instances[0])}

        class Parent(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path not in entries:
                    self.send_error(404)
                    return
                # The parent is localhost (a distinct site), the actual app is
                # 127.0.0.1. SameSite=Strict cookies cannot authenticate media.
                body = (
                    '<!doctype html><iframe id="workbench" title="Omokage" referrerpolicy="no-referrer" '
                    'sandbox="allow-scripts allow-same-origin allow-forms allow-downloads allow-popups" '
                    'allow="clipboard-read; clipboard-write" '
                    f'width="980" height="900" src="{escape(entries[self.path], quote=True)}"></iframe>'
                ).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        parent = ThreadingHTTPServer(("127.0.0.1", 0), Parent)
        parent_worker = Thread(target=parent.serve_forever, daemon=True)
        parent_worker.start()
        parent_origin = f"http://localhost:{parent.server_port}"
        app_origin = running.backend.server.url
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                headless=True, channel=os.getenv("OMOKAGE_E2E_CHANNEL") or None
            )
            try:
                # Fresh profile and only loopback requests: no real model downloads, user files,
                # previous credentials, or remote inference are used during the test.
                context = browser.new_context(locale="en-US", viewport={"width": 1100, "height": 960})
                page = context.new_page()
                allowed = {urlsplit(parent_origin).netloc, urlsplit(app_origin).netloc}
                page.route(
                    "**/*",
                    lambda route: (
                        route.continue_() if urlsplit(route.request.url).netloc in allowed else route.abort()
                    ),
                )
                media = []

                def response_record(response):
                    path = urlsplit(response.url).path
                    if (
                        path == "/api/v1/storage/image"
                        or path.startswith("/api/v1/collection/images/")
                        and path.endswith("/preview")
                    ):
                        # Record only status and header presence, not bearer contents or file paths.
                        headers = response.request.all_headers()
                        media.append(
                            (
                                path.split("/")[3],
                                response.status,
                                headers.get("authorization", "").startswith("Bearer "),
                                "cookie" in headers,
                            )
                        )

                page.on("response", response_record)
                page.goto(parent_origin + "/global", wait_until="domcontentloaded")
                iframe = page.frame_locator("#workbench")
                for name in ("inside.png", "outside.png"):
                    image = iframe.locator(f'img[alt="{name}"]').first
                    image.wait_for(state="visible", timeout=20000)
                    image.evaluate("img => img.scrollIntoView()")
                    until(
                        lambda image=image: image.evaluate(
                            "img => img.complete && img.naturalWidth === 6 && img.src.startsWith('blob:')"
                        )
                    )
                assert any(row[:3] == ("storage", 200, True) and not row[3] for row in media)
                # The scoped page has no global token and renders only the selected instance.
                page.goto(parent_origin + "/scoped", wait_until="domcontentloaded")
                iframe = page.frame_locator("#workbench")
                iframe.get_by_text("Instance images", exact=True).wait_for(timeout=20000)
                image = iframe.locator('img[alt="inside.png"]').first
                image.wait_for(state="visible", timeout=20000)
                until(
                    lambda image=image: image.evaluate(
                        "img => img.complete && img.naturalWidth === 6 && img.src.startsWith('blob:')"
                    )
                )
                assert iframe.locator('img[alt="outside.png"]').count() == 0
                assert any(row[:3] == ("collection", 200, True) and not row[3] for row in media)
                assert all(row[1] == 200 and row[2] and not row[3] for row in media)
                context.close()
            finally:
                browser.close()
    finally:
        if parent is not None:
            parent.shutdown()
            parent.server_close()
            parent_worker.join(3)
        running.close()


def test_production_embed_recovers_detached_scope_without_global_token(tmp_path):
    """Use the real ESM contribution under the host's KeepAlive versus v-show cache."""
    root = tmp_path / "instance"
    output = root / "output"
    output.mkdir(parents=True)
    Image.new("RGB", (6, 8), "red").save(output / "inside.png")
    unrelated = tmp_path / "unrelated" / "output"
    unrelated.mkdir(parents=True)
    Image.new("RGB", (6, 8), "blue").save(unrelated / "outside.png")
    selected = instance(root, "builtin:comfyui", "first", id="first")
    running = Running(
        tmp_path / "state", [selected, instance(unrelated.parent, "builtin:comfyui", "other", id="other")]
    )
    parent = None
    calls = []
    try:
        until(lambda: len(running.backend.groups) == 2)
        project = Path(__file__).resolve().parents[1]
        bundle = (project / "dist/index.js").read_bytes()
        vue = (project / "web/node_modules/vue/dist/vue.global.prod.js").read_bytes()
        scope = {"instanceId": [selected["id"]], "instanceIdentity": [selected["instanceIdentity"]]}

        class Parent(BaseHTTPRequestHandler):
            def do_GET(self):
                path = urlsplit(self.path)
                content_type = "application/javascript"
                if path.path == "/vue.js":
                    body = vue
                elif path.path == "/extension.js":
                    body = bundle
                elif path.path == "/entry":
                    assert parse_qs(path.query) == scope
                    assert self.headers["Authorization"] == running.headers["Authorization"]
                    response = running.client.get(self.path, headers=running.headers)
                    response.raise_for_status()
                    url = response.json()["url"]
                    fragment = parse_qs(urlsplit(url).fragment.split("?", 1)[1])
                    assert set(fragment) == {"collection", "collection_ticket"}
                    calls.append(True)
                    body = response.content
                    content_type = "application/json"
                elif path.path == "/":
                    content_type = "text/html; charset=utf-8"
                    body = b"""<!doctype html><html lang="en"><div id="root"></div>
<script src="/vue.js"></script><script type="module">
const {h, ref, createApp, KeepAlive, defineComponent} = Vue;
const stub = defineComponent({render(){ return h('div'); }});
window.__hanafubukiRuntime = {vue: Vue, ui: new Proxy({}, {get: () => stub}), lucide: {ScanEye: stub}};
const {default: extension} = await import('/extension.js');
let section;
const api = { meta: {host: {bridgeToken: 'mock-host-token'}},
  backend: {url: 'http://127.0.0.1:12345', fetch: (path, init) => fetch(path, init)},
  contribute: {page(){return {dispose(){}}}, slot(slot){if(slot.slot==='management:sections')section=slot;
    return {dispose(){}}}}, onDispose(){}};
await extension.activate(api);
const show = ref(true), active = ref(true);
window.hidePane = () => show.value = !show.value;
window.switchSection = () => active.value = !active.value;
const Other = defineComponent({render(){return h('div', 'Other section');}});
createApp({render(){ return h('div', {style: {display: show.value ? 'block' : 'none'}}, [
  h(KeepAlive, null, () => active.value ? h(section.component, {instanceId: 'first',
    detail: {instanceIdentity: 'first'}}) : h(Other))]); }}).mount('#root');
</script></html>"""
                    # Use the authoritative fixture identity, not an identifier inferred from the type.
                    body = body.replace(
                        b"instanceIdentity: 'first'",
                        f"instanceIdentity: {selected['instanceIdentity']!r}".encode(),
                    )
                else:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        parent = ThreadingHTTPServer(("127.0.0.1", 0), Parent)
        parent_worker = Thread(target=parent.serve_forever, daemon=True)
        parent_worker.start()
        origin = f"http://localhost:{parent.server_port}"
        # The app server starts on the first entry; warm it without redeeming a ticket.
        running.entry(selected)
        allowed = {urlsplit(origin).netloc, urlsplit(running.backend.server.url).netloc}
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                headless=True, channel=os.getenv("OMOKAGE_E2E_CHANNEL") or None
            )
            try:
                page = browser.new_page(locale="en-US", viewport={"width": 1100, "height": 960})
                page.route(
                    "**/*",
                    lambda route: (
                        route.continue_() if urlsplit(route.request.url).netloc in allowed else route.abort()
                    ),
                )
                page.goto(origin, wait_until="domcontentloaded")
                frame = page.frame_locator("iframe")
                image = frame.locator('img[alt="inside.png"]').first
                image.wait_for(state="visible", timeout=20000)
                until(
                    lambda: image.evaluate(
                        "img => img.complete && img.naturalWidth === 6 && img.src.startsWith('blob:')"
                    )
                )
                first_blob = image.get_attribute("src")
                assert len(calls) == 1
                page.evaluate("hidePane()")
                page.locator("iframe").wait_for(state="hidden")
                page.evaluate("hidePane()")
                image.wait_for(state="visible")
                assert image.get_attribute("src") == first_blob
                assert len(calls) == 1  # attached but hidden: no ticket renewal or reload
                page.evaluate("switchSection()")
                page.get_by_text("Other section").wait_for()
                page.locator("iframe").wait_for(state="detached")
                page.evaluate("switchSection()")
                image.wait_for(state="visible", timeout=20000)
                until(
                    lambda: image.evaluate(
                        "img => img.complete && img.naturalWidth === 6 && img.src.startsWith('blob:')"
                    )
                )
                assert len(calls) == 2  # detached: one fresh scoped ticket, never the global credential
                assert image.get_attribute("src") != first_blob
                assert frame.locator('img[alt="outside.png"]').count() == 0
            finally:
                browser.close()
    finally:
        if parent is not None:
            parent.shutdown()
            parent.server_close()
            parent_worker.join(3)
        running.close()
