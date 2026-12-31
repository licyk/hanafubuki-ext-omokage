"""Run one private Omokage server and continuously reconcile host instance groups."""

from pathlib import Path
from secrets import token_urlsafe
from threading import Event, Lock, Thread
from urllib.parse import urlencode, urlsplit

from hanafubuki_extension import INVALID_PARAMS, REQUEST_FAILED, Handler, RpcError, run_guest
from omokage.embed import OmokageServer
from tracking import tracked_groups


class Backend(Handler):
    def __init__(self):
        self.lock = Lock()
        self.wake = Event()
        self.stopping = Event()
        self.worker = None
        self.groups = ()
        self.server = None
        self.service_id = None
        self.token = None

    def activate(self, host, state=None):
        self.data_dir = Path(host.storage_path()["path"]) / "state"
        host.events_subscribe({"topics": ["instance", "settings"]})
        # Subscribe before the first full snapshot so changes cannot be missed.
        self.worker = Thread(target=self.watch, args=(host,), daemon=True)
        self.worker.start()

    def refresh(self, host):
        try:
            values = host.settings_get()["values"]
            instances = host.instances_list()["instances"]
            groups = tracked_groups(instances, values)
        except (RpcError, OSError, ValueError):
            return False
        with self.lock:
            if self.stopping.is_set():
                return False
            if self.server is not None:
                try:
                    self.server.replace_tracked_folders(groups)
                except ValueError:
                    return False
            self.groups = groups
        return True

    def watch(self, host):
        reported = False
        while not self.stopping.is_set():
            self.wake.clear()
            synchronized = self.refresh(host)
            if not synchronized and not reported:
                host.log(
                    "warn", "Could not synchronize image directories; retaining the last successful snapshot"
                )
            reported = not synchronized
            # A failed read is not an empty instance list. Retry even if no more events arrive.
            self.wake.wait(None if synchronized else 5)

    def notification(self, host, method, params):
        if method == "event" and params.get("topic") in {"instance", "settings"}:
            self.wake.set()

    def frame_call(self, host, frame, method, params, context):
        if frame != "omokage" or method != "open":
            raise RpcError(INVALID_PARAMS, "Unknown Omokage frame action")
        # Scoping comes only from the host's mounted frame context, not a caller-supplied ID.
        instance_id = context.get("instanceId")
        with self.lock:
            if self.stopping.is_set():
                raise RpcError(REQUEST_FAILED, "Omokage is stopping")
            if self.server is None:
                token = token_urlsafe(32)
                server = OmokageServer(self.data_dir, token=token)
                try:
                    server.replace_tracked_folders(self.groups)
                    server.start()
                    service_id = host.webview_register_service(urlsplit(server.url).port)
                except Exception:
                    server.stop()
                    raise
                self.server, self.service_id, self.token = server, service_id, token
            query = {"group": instance_id} if instance_id is not None else {"tracked": "1"}
            query["access_token"] = self.token
            return {"serviceId": self.service_id, "relativePath": "/#/inspect?" + urlencode(query)}

    def shutdown(self, host):
        self.stopping.set()
        self.wake.set()
        with self.lock:
            if self.service_id is not None:
                try:
                    host.webview_unregister_service(self.service_id)
                except RpcError:
                    pass
            if self.server is not None:
                self.server.stop()
            self.server = self.service_id = self.token = None
        if self.worker is not None:
            self.worker.join(timeout=3)

    def deactivate(self, host):
        self.shutdown(host)


if __name__ == "__main__":
    run_guest(Backend())
