import json
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import uvicorn
from hanafubuki_sdk import HostClient
from PIL import Image
from websockets.sync.server import serve

from bridge import project_instances, watch_events
from main import Backend
from test_tracking import instance

TOKEN = "mock-host-token"


def snapshot(item):
    return {
        "instance": {
            "id": item["id"],
            "name": item["name"],
            "componentPaths": item["components"],
        },
        "install": {
            "type": item["type"],
            "instanceIdentity": item["instanceIdentity"],
            "lifecycle": item["lifecycle"],
        },
        "availability": item["availability"],
    }


class HostBridge:
    def __init__(self, path, instances):
        self.path = path
        self.instances = instances
        self.settings = {}
        self.failure = False
        self.operations = []
        host = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                assert self.path == "/v1/call"
                assert self.headers["Authorization"] == f"Bearer {TOKEN}"
                req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                assert req["extensionId"] == "io.github.licyk.omokage"
                method = req["method"]
                host.operations.append(method)
                if method == "instances.list":
                    result = [snapshot(item) for item in host.instances]
                    if host.failure:
                        self.send_error(503)
                        return
                elif method == "extensions.settings.get":
                    result = host.settings
                else:
                    self.send_error(404)
                    return
                body = json.dumps({"result": result}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.sdk = HostClient(
            "io.github.licyk.omokage", 0, str(path), f"http://127.0.0.1:{self.server.server_port}", TOKEN
        )

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(3)


class Running:
    def __init__(self, data_dir, items):
        self.host = HostBridge(data_dir, items)
        self.backend = Backend(self.host.sdk)
        self.http = self.backend.create_server(port=0)
        self.backend.start_worker()
        self.thread = Thread(target=self.http.serve_forever, daemon=True)
        self.thread.start()
        self.client = httpx.Client(base_url=f"http://127.0.0.1:{self.http.server_port}", trust_env=False)
        self.headers = {"Authorization": f"Bearer {TOKEN}"}

    def close(self):
        self.client.close()
        self.http.shutdown()
        self.http.server_close()
        self.backend.shutdown()
        self.backend.shutdown()
        self.host.close()
        self.thread.join(3)

    def entry(self, item=None):
        params = (
            {} if item is None else {"instanceId": item["id"], "instanceIdentity": item["instanceIdentity"]}
        )
        response = self.client.get("/entry", params=params, headers=self.headers)
        response.raise_for_status()
        assert response.headers["Cache-Control"] == "no-store"
        page = response.json()
        assert page["ready"] is True
        return page["url"]

    def reconcile(self):
        response = self.client.post("/reconcile", headers=self.headers)
        response.raise_for_status()


def until(condition):
    deadline = time.monotonic() + 10
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.03)


def url_query(url):
    parsed = urlsplit(url)
    assert parsed.scheme == "http" and parsed.hostname == "127.0.0.1" and parsed.query == ""
    return parse_qs(parsed.fragment.split("?", 1)[1])


def test_sdk_loopback_binding_and_proxy_bypass_preserve_entry_auth(tmp_path, monkeypatch):
    host = HostBridge(tmp_path, [])
    backend = Backend(host.sdk)

    def fail_lookup(*_args, **_kwargs):
        pytest.fail("Binding the literal loopback address must not resolve its name")

    try:
        monkeypatch.setattr(socket, "getfqdn", fail_lookup)
        monkeypatch.setenv("http_proxy", "http://127.0.0.1:1")
        monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
        monkeypatch.setenv("no_proxy", "")
        monkeypatch.setenv("NO_PROXY", "")
        assert host.sdk.get_settings() == {}  # SDK bypasses proxy for literal Host Bridge IP.
        server = backend.create_server(port=0)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            assert server.server_name == "127.0.0.1"
            assert server.server_address == ("127.0.0.1", server.server_port)
            with httpx.Client(base_url=f"http://127.0.0.1:{server.server_port}", trust_env=False) as client:
                assert client.get("/health").status_code == 200
                assert client.get("/entry").status_code == 403
                assert client.post("/reconcile").status_code == 403
        finally:
            server.shutdown()
            server.server_close()
            thread.join(3)
    finally:
        backend.shutdown()
        host.close()


def test_actual_service_and_snapshot_lifecycle(tmp_path):
    core = tmp_path / "instance"
    image_dir = core / "output"
    image_dir.mkdir(parents=True)
    file = image_dir / "image.png"
    Image.new("RGB", (4, 4), "red").save(file)
    image_bytes = file.read_bytes()
    item = instance(core, "builtin:comfyui", "Comfy", id="opaque/a")
    running = Running(tmp_path / "state", [item])
    host, backend = running.host, running.backend
    try:
        until(lambda: len(backend.groups) == 1)
        assert running.client.get("/health").status_code == 200
        assert running.client.get("/entry").status_code == 403
        assert running.client.post("/reconcile").status_code == 403
        assert running.client.get("/entry?instanceId=x", headers=running.headers).status_code == 400
        assert (
            running.client.get("/entry?instanceId=a&instanceId=b", headers=running.headers).status_code == 400
        )
        global_url = running.entry()
        scoped_url = running.entry(item)
        query = url_query(scoped_url)
        assert query["collection"] == ["1"] and "access_token" not in query
        assert url_query(global_url)["tracked"] == ["1"]
        service = backend.server
        base = service.url
        assert global_url.startswith(base) and scoped_url.startswith(base)
        headers = {"Authorization": f"Bearer {url_query(global_url)['access_token'][0]}"}
        with httpx.Client(base_url=base, trust_env=False) as client:
            assert client.get("/api/v1/storage/tracked").status_code == 401
            assert client.get("/api/v1/storage/tracked", headers=headers).json() == [
                {"id": "opaque/a", "label": "Comfy", "paths": [str(image_dir)]}
            ]
            grant = client.post(
                "/api/v1/collection/session",
                headers={"Authorization": "Bearer " + query["collection_ticket"][0]},
            )
            assert grant.status_code == 200
            scoped = {"Authorization": "Bearer " + grant.json()["token"]}
            assert client.get("/api/v1/collection/images", headers=scoped).json()["collectionTotal"] == 1
            assert client.get("/api/v1/storage/tracked", headers=scoped).status_code == 401
            host.failure = True
            host.instances = []
            assert not backend.refresh()
            assert len(backend.groups) == 1
            host.failure = False
            # No Bridge event: the authoritative fallback still removes the tracked group.
            until(lambda: not backend.groups)
            assert (
                client.get("/api/v1/storage/tracked", headers=headers, params={"group": "opaque/a"}).json()
                == []
            )
            assert client.get("/api/v1/collection/images", headers=scoped).status_code == 401
            assert file.read_bytes() == image_bytes
        assert running.client.get("/unknown", headers=running.headers).status_code == 404
    finally:
        running.close()
    assert service.thread is None and service.socket.fileno() == -1
    with (
        httpx.Client(trust_env=False, timeout=1) as client,
        pytest.raises((httpx.ConnectError, httpx.ConnectTimeout)),
    ):
        client.get(base + "/api/v1/health", headers=headers)


def test_dead_service_is_revoked_and_reopened(tmp_path):
    running = Running(tmp_path, [])
    try:
        until(lambda: running.backend.synced_revision >= 0)
        page = running.entry()
        service = running.backend.server
        service.stop()
        running.reconcile()
        until(lambda: running.backend.server is None)
        restarted = running.entry()
        assert restarted != page
        assert running.backend.server is not service and running.backend.server.thread.is_alive()
    finally:
        running.close()


def test_shutdown_timeout_preserves_owner_and_allows_restart(tmp_path, monkeypatch):
    host = HostBridge(tmp_path, [])
    backend = Backend(host.sdk)
    entered, release = Event(), Event()
    serve_actual = uvicorn.Server.run

    def stall_after_serving(server, *args, **kwargs):
        serve_actual(server, *args, **kwargs)
        entered.set()
        release.wait(10)

    monkeypatch.setattr(uvicorn.Server, "run", stall_after_serving)
    try:
        assert backend.refresh()
        old_entry = backend.entry()["url"]
        owner = backend.server
        token = backend.token
        thread = owner.thread
        with httpx.Client(base_url=owner.url, trust_env=False) as client:
            assert (
                client.get("/api/v1/storage/tracked", headers={"Authorization": f"Bearer {token}"}).json()
                == []
            )
        owner.server.should_exit = True
        assert entered.wait(5)
        before = time.monotonic()
        # Exercise the real published Omokage stop, with a shorter deadline just for the test.
        with monkeypatch.context() as patch:
            patch.setattr(owner, "stop", partial(owner.stop, timeout=0.05))
            with pytest.raises(TimeoutError):
                backend.close_service()
        assert time.monotonic() - before < 2
        assert backend.server is owner and backend.token == token
        assert owner.thread is thread and thread.is_alive()
        with pytest.raises(RuntimeError, match="stopping"):
            owner.start()
        release.set()
        backend.close_service()
        assert backend.server is None and backend.token is None
        assert owner.thread is None and owner.socket.fileno() == -1
        monkeypatch.setattr(uvicorn.Server, "run", serve_actual)
        new_entry = backend.entry()["url"]
        assert new_entry != old_entry and backend.server is not owner and backend.token != token
        with httpx.Client(base_url=backend.server.url, trust_env=False) as client:
            assert (
                client.get(
                    "/api/v1/storage/tracked", headers={"Authorization": f"Bearer {token}"}
                ).status_code
                == 401
            )
            assert (
                client.get(
                    "/api/v1/storage/tracked", headers={"Authorization": f"Bearer {backend.token}"}
                ).json()
                == []
            )
    finally:
        release.set()
        backend.shutdown()
        host.close()
    assert backend.server is None and backend.token is None


def test_concurrent_scoped_opens_share_service_without_leaking_groups(tmp_path):
    first_dir, second_dir = tmp_path / "first", tmp_path / "second"
    for folder in (first_dir, second_dir):
        (folder / "output").mkdir(parents=True)
        Image.new("RGB", (4, 4), "red").save(folder / "output" / f"{folder.name}.png")
    first = instance(first_dir, "builtin:comfyui", "First", id="first/a")
    second = instance(second_dir, "builtin:comfyui", "Second", id="second")
    running = Running(tmp_path / "state", [first, second])
    host, backend = running.host, running.backend
    try:
        until(lambda: len(backend.groups) == 2)
        with ThreadPoolExecutor(max_workers=2) as pool:
            pages = list(pool.map(running.entry, [first, second]))
        for query in [
            {"instanceId": "deleted", "instanceIdentity": "old"},
            {"instanceId": "first/a", "instanceIdentity": "old"},
        ]:
            response = running.client.get("/entry", params=query, headers=running.headers)
            assert response.status_code == 503
            assert "url" not in response.json()
        assert all(page.startswith(backend.server.url) for page in pages)
        queries = [url_query(page) for page in pages]
        assert all("access_token" not in query and "group" not in query for query in queries)
        with httpx.Client(base_url=backend.server.url, trust_env=False) as client:
            scoped = []
            for query, name in zip(queries, ["first.png", "second.png"]):
                response = client.post(
                    "/api/v1/collection/session",
                    headers={"Authorization": "Bearer " + query["collection_ticket"][0]},
                )
                assert response.status_code == 200, response.text
                headers = {"Authorization": "Bearer " + response.json()["token"]}
                scoped.append(headers)
                assert [
                    i["name"]
                    for i in client.get("/api/v1/collection/images", headers=headers).json()["items"]
                ] == [name]
                assert client.get("/api/v1/storage/tracked", headers=headers).status_code == 401
            host.settings = {"autoTrack": False}
            running.reconcile()
            until(lambda: not backend.groups)
            assert all(client.get("/api/v1/collection/images", headers=h).status_code == 401 for h in scoped)
            query = url_query(running.entry(first))
            response = client.post(
                "/api/v1/collection/session",
                headers={"Authorization": "Bearer " + query["collection_ticket"][0]},
            )
            assert response.status_code == 200
            page = client.get(
                "/api/v1/collection/images", headers={"Authorization": "Bearer " + response.json()["token"]}
            ).json()
            assert page["collectionTotal"] == 0 and page["issues"][0]["code"] == "tracking_disabled"
    finally:
        running.close()


def test_project_instances_matches_published_nested_snapshot(tmp_path):
    item = instance(tmp_path, "builtin:invokeai")
    assert project_instances([snapshot(item)]) == [
        {key: value for key, value in item.items() if key != "running"}
    ]
    with pytest.raises(TypeError):
        project_instances(None)


def test_host_websocket_events_trigger_invalidation():
    pending, stopping, received = Event(), Event(), Event()

    def handle(connection):
        assert connection.request.path == "/v1/events"
        assert connection.request.headers["Authorization"] == f"Bearer {TOKEN}"
        connection.send(json.dumps({"topic": "settings", "source": "another-extension"}))
        connection.send(json.dumps({"topic": "instance", "source": "host"}))
        stopping.wait(5)

    with serve(handle, "127.0.0.1", 0) as server:
        serving = Thread(target=server.serve_forever, daemon=True)
        serving.start()
        port = server.socket.getsockname()[1]
        sdk = HostClient("io.github.licyk.omokage", 0, ".", f"http://127.0.0.1:{port}", TOKEN)
        worker = Thread(target=watch_events, args=(sdk, pending, stopping, received.set), daemon=True)
        worker.start()
        try:
            assert received.wait(5) and pending.wait(5)
        finally:
            stopping.set()
            worker.join(5)
            server.shutdown()
            serving.join(3)
        assert not worker.is_alive()
