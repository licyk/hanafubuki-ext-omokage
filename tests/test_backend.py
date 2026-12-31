import time
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from hanafubuki_extension import REQUEST_FAILED, RpcError
from main import Backend
from test_tracking import instance


class Host:
    def __init__(self, path, instances):
        self.path = path
        self.instances = instances
        self.settings = {}
        self.failure = False
        self.operations = []
        self.port = None

    def storage_path(self):
        return {"path": str(self.path)}

    def events_subscribe(self, params):
        self.operations.append(("subscribe", params))

    def settings_get(self):
        return {"values": self.settings}

    def instances_list(self):
        self.operations.append(("list",))
        if self.failure:
            raise RpcError(REQUEST_FAILED, "test failure")
        return {"instances": self.instances}

    def webview_register_service(self, port):
        self.port = port
        self.operations.append(("register", port))
        number = sum(item[0] == "register" for item in self.operations)
        return "registered-service-id" if number == 1 else f"registered-service-id-{number}"

    def webview_unregister_service(self, service_id):
        self.operations.append(("unregister", service_id))

    def log(self, level, message):
        self.operations.append(("log", level, message))


def until(condition):
    deadline = time.monotonic() + 10
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.03)


def test_actual_service_and_snapshot_lifecycle(tmp_path):
    core = tmp_path / "instance"
    image_dir = core / "output"
    image_dir.mkdir(parents=True)
    file = image_dir / "image.png"
    file.write_bytes(b"image")
    item = instance(core, "builtin:comfyui", "Comfy")
    item["id"] = "opaque/a"
    host = Host(tmp_path / "state", [item])
    backend = Backend()
    backend.activate(host)
    try:
        until(lambda: len(backend.groups) == 1)
        assert host.operations[0] == ("subscribe", {"topics": ["instance", "settings"]})
        global_page = backend.frame_call(host, "omokage", "open", {}, {})
        scoped_page = backend.frame_call(
            host, "omokage", "open", {"instanceId": "ignore"}, {"instanceId": "opaque/a"}
        )
        assert global_page["serviceId"] == scoped_page["serviceId"] == "registered-service-id"
        fragment = urlsplit(scoped_page["relativePath"]).fragment
        query = parse_qs(fragment.split("?", 1)[1])
        assert query["group"] == ["opaque/a"]
        assert parse_qs(urlsplit(global_page["relativePath"]).fragment.split("?", 1)[1])["tracked"] == ["1"]
        assert urlsplit(scoped_page["relativePath"]).query == ""
        service = backend.server
        assert host.port is not None
        base = f"http://127.0.0.1:{host.port}"
        headers = {"Authorization": f"Bearer {query['access_token'][0]}"}
        with httpx.Client(base_url=base, trust_env=False) as client:
            assert client.get("/api/v1/storage/tracked").status_code == 401
            assert client.get("/api/v1/storage/tracked", headers=headers).json() == [
                {"id": "opaque/a", "label": "Comfy", "paths": [str(image_dir)]}
            ]
            host.failure = True
            host.instances = []
            assert not backend.refresh(host)
            assert len(backend.groups) == 1
            host.failure = False
            backend.notification(
                host, "event", {"topic": "instance", "data": {"id": "opaque/a", "removed": True}}
            )
            until(lambda: not backend.groups)
            assert (
                client.get("/api/v1/storage/tracked", headers=headers, params={"group": "opaque/a"}).json()
                == []
            )
            assert file.read_bytes() == b"image"
        with pytest.raises(RpcError):
            backend.frame_call(host, "another-frame", "open", {}, {})
    finally:
        backend.shutdown(host)
        backend.shutdown(host)
    assert len([item for item in host.operations if item[0] == "register"]) == 1
    assert ("unregister", "registered-service-id") in host.operations
    assert service.thread is None and service.socket.fileno() == -1
    with (
        httpx.Client(trust_env=False, timeout=1) as client,
        pytest.raises((httpx.ConnectError, httpx.ConnectTimeout)),
    ):
        client.get(base + "/api/v1/health", headers=headers)


def test_dead_service_is_revoked_and_reopened(tmp_path):
    host = Host(tmp_path, [])
    backend = Backend()
    backend.activate(host)
    try:
        page = backend.frame_call(host, "omokage", "open", {}, {})
        service = backend.server
        service.stop()
        backend.notification(host, "event", {"topic": "instance"})
        until(lambda: backend.server is None)
        assert ("unregister", page["serviceId"]) in host.operations
        restarted = backend.frame_call(host, "omokage", "open", {}, {})
        assert restarted["serviceId"] != page["serviceId"]
        assert restarted["relativePath"] != page["relativePath"]
        assert backend.server is not service and backend.server.thread.is_alive()
    finally:
        backend.shutdown(host)


def test_concurrent_scoped_opens_share_service_without_leaking_groups(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    first_dir, second_dir = tmp_path / "first", tmp_path / "second"
    first_dir.mkdir()
    second_dir.mkdir()
    first = instance(first_dir, "builtin:comfyui", "First", id="first/a")
    second = instance(second_dir, "builtin:comfyui", "Second", id="second")
    host = Host(tmp_path / "state", [first, second])
    backend = Backend()
    backend.activate(host)
    try:
        until(lambda: len(backend.groups) == 2)
        with ThreadPoolExecutor(max_workers=2) as pool:
            one = pool.submit(
                backend.frame_call,
                host,
                "omokage",
                "open",
                {"instanceId": "second"},
                {"instanceId": "first/a"},
            )
            two = pool.submit(backend.frame_call, host, "omokage", "open", {}, {"instanceId": "second"})
            pages = [one.result(), two.result()]
        empty = backend.frame_call(host, "omokage", "open", {}, {"instanceId": "deleted"})
        assert len({page["serviceId"] for page in [*pages, empty]}) == 1
        assert sum(item[0] == "register" for item in host.operations) == 1
        queries = [
            parse_qs(urlsplit(page["relativePath"]).fragment.split("?", 1)[1]) for page in [*pages, empty]
        ]
        assert [query["group"][0] for query in queries] == ["first/a", "second", "deleted"]
        assert all("tracked" not in query for query in queries)
        headers = {"Authorization": f"Bearer {queries[0]['access_token'][0]}"}
        with httpx.Client(base_url=f"http://127.0.0.1:{host.port}", trust_env=False) as client:
            for group, name in [("first/a", "First"), ("second", "Second")]:
                assert [
                    item["label"]
                    for item in client.get(
                        "/api/v1/storage/tracked", params={"group": group}, headers=headers
                    ).json()
                ] == [name]
            assert (
                client.get("/api/v1/storage/tracked", params={"group": "deleted"}, headers=headers).json()
                == []
            )
            host.settings = {"autoTrack": False}
            assert backend.refresh(host)
            assert (
                client.get("/api/v1/storage/tracked", params={"group": "first/a"}, headers=headers).json()
                == []
            )
    finally:
        backend.shutdown(host)
