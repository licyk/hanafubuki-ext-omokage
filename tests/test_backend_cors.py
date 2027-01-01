"""A real browser must preflight the headers attached to host SDK 0.5.4 requests."""

import os
from http.server import BaseHTTPRequestHandler
from threading import Thread

from hanafubuki_sdk import HostClient
from hanafubuki_sdk.server import LoopbackThreadingHTTPServer
from playwright.sync_api import sync_playwright

from main import Backend


def test_sdk_backend_headers_preflight_and_auth(tmp_path, monkeypatch):
    host = HostClient(
        "io.github.licyk.omokage", 0, str(tmp_path), "http://127.0.0.1:1", "fixture-legacy-token"
    )
    extension = Backend(host)
    # The production HTTP server performs authorization, CORS and scope parsing;
    # keep the fixture independent of app startup, credentials and model downloads.
    monkeypatch.setattr(extension, "entry", lambda *scope: {"ready": True, "scope": list(scope)})
    server = extension.create_server(port=0)
    base_handler = server.RequestHandlerClass
    preflights = []

    class CapturePreflight(base_handler):
        def do_OPTIONS(self):
            preflights.append(self.headers.get("Access-Control-Request-Headers", "").lower())
            super().do_OPTIONS()

    server.RequestHandlerClass = CapturePreflight
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    endpoint = (
        f"http://127.0.0.1:{server.server_port}/entry?instanceId=fixture&instanceIdentity=fixture-identity"
    )

    # Serve a real loopback document rather than a synthetic intercepted
    # navigation, so Chromium's Local Network Access permission is not involved.
    class Parent(BaseHTTPRequestHandler):
        def do_GET(self):
            body = b"<!doctype html><title>Host fixture</title>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    parent = LoopbackThreadingHTTPServer(("127.0.0.1", 0), Parent)
    parent_worker = Thread(target=parent.serve_forever, daemon=True)
    parent_worker.start()
    parent_origin = f"http://127.0.0.1:{parent.server_port}"
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                headless=True,
                channel=os.getenv("HF_TEST_BROWSER_CHANNEL") or None,
                args=["--no-proxy-server", "--disable-background-networking"],
            )
            try:
                page = browser.new_page()
                page.goto(parent_origin)
                result = page.evaluate(
                    """async (url) => {
                        const auth = {Authorization: 'Bearer fixture-legacy-token'};
                        const added = {'X-Hanafubuki-Extension-Token': 'fixture-extension-token'};
                        const call = (headers) => fetch(url, {headers, redirect:'error', cache:'no-store'});
                        const both = await call({...auth, ...added});
                        const legacy = await call(auth);
                        const onlyExtra = await call({'X-Hanafubuki-Extension-Token': 'fixture-legacy-token'});
                        const wrong = await call({Authorization:'Bearer wrong', ...added});
                        let unknownRejected = false;
                        try { await call({...auth, ...added, 'X-Not-A-SDK-Header': 'fixture'}); }
                        catch (error) { unknownRejected = error instanceof TypeError; }
                        return {both:both.status, body:await both.json(), legacy:legacy.status,
                                onlyExtra:onlyExtra.status, wrong:wrong.status, unknownRejected};
                    }""",
                    endpoint,
                )
                assert result == {
                    "both": 200,
                    "body": {"ready": True, "scope": ["fixture", "fixture-identity"]},
                    "legacy": 200,
                    "onlyExtra": 403,
                    "wrong": 403,
                    "unknownRejected": True,
                }
                assert any(
                    set(value.replace(" ", "").split(","))
                    == {"authorization", "x-hanafubuki-extension-token"}
                    for value in preflights
                )
            finally:
                browser.close()
    finally:
        parent.shutdown()
        parent.server_close()
        parent_worker.join(timeout=3)
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)
