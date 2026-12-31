import time
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from hanafubuki_extension import REQUEST_FAILED, RpcError
from main import Backend
from PIL import Image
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
    Image.new("RGB", (4, 4), "red").save(file)
    image_bytes = file.read_bytes()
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
            host,
            "omokage",
            "open",
            {"instanceId": "ignore"},
            {"instanceId": "opaque/a", "instanceIdentity": item["instanceIdentity"]},
        )
        assert global_page["serviceId"] == scoped_page["serviceId"] == "registered-service-id"
        fragment = urlsplit(scoped_page["relativePath"]).fragment
        query = parse_qs(fragment.split("?", 1)[1])
        assert query["collection"] == ["1"] and "access_token" not in query
        assert parse_qs(urlsplit(global_page["relativePath"]).fragment.split("?", 1)[1])["tracked"] == ["1"]
        assert urlsplit(scoped_page["relativePath"]).query == ""
        service = backend.server
        assert host.port is not None
        base = f"http://127.0.0.1:{host.port}"
        global_query = parse_qs(urlsplit(global_page["relativePath"]).fragment.split("?", 1)[1])
        headers = {"Authorization": f"Bearer {global_query['access_token'][0]}"}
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
            assert file.read_bytes() == image_bytes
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
    for folder in (first_dir, second_dir):
        (folder / "output").mkdir(parents=True)
        Image.new("RGB", (4, 4), "red").save(folder / "output" / f"{folder.name}.png")
    first = instance(first_dir, "builtin:comfyui", "First", id="first/a")
    second = instance(second_dir, "builtin:comfyui", "Second", id="second")
    host = Host(tmp_path / "state", [first, second])
    backend = Backend()
    backend.activate(host)
    try:
        until(lambda: len(backend.groups) == 2)
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [
                pool.submit(
                    backend.frame_call,
                    host,
                    "omokage",
                    "open",
                    {"instanceId": "ignored"},
                    {"instanceId": i["id"], "instanceIdentity": i["instanceIdentity"]},
                )
                for i in [first, second]
            ]
            pages = [f.result() for f in futures]
        for context in [{"instanceId": "deleted", "instanceIdentity": "old"}, {"instanceId": "first/a"}]:
            with pytest.raises(RpcError):
                backend.frame_call(host, "omokage", "open", {}, context)
        assert len({page["serviceId"] for page in pages}) == 1
        assert sum(item[0] == "register" for item in host.operations) == 1
        queries = [parse_qs(urlsplit(page["relativePath"]).fragment.split("?", 1)[1]) for page in pages]
        assert all("access_token" not in query and "group" not in query for query in queries)
        with httpx.Client(base_url=f"http://127.0.0.1:{host.port}", trust_env=False) as client:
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
            backend.notification(host, "event", {"topic": "settings"})
            until(lambda: not backend.groups)
            assert all(client.get("/api/v1/collection/images", headers=h).status_code == 401 for h in scoped)
            empty = backend.frame_call(
                host,
                "omokage",
                "open",
                {},
                {"instanceId": first["id"], "instanceIdentity": first["instanceIdentity"]},
            )
            query = parse_qs(urlsplit(empty["relativePath"]).fragment.split("?", 1)[1])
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
        backend.shutdown(host)
