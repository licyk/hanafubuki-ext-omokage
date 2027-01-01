"""Run one private Omokage server and continuously reconcile host instance groups."""

import logging
import signal
from pathlib import Path
from secrets import token_urlsafe
from threading import Event, Lock, Thread
from urllib.parse import urlencode, urlsplit

from hanafubuki_sdk import HostClient
from omokage.embed import OmokageServer

from bridge import RECONCILE_INTERVAL, ProtectedApp, project_instances, watch_events
from tracking import collection_groups, tracked_groups


class Backend(ProtectedApp):
    def __init__(self, host: HostClient | None = None):
        super().__init__(host)
        # The same extension-owned state subdirectory as v1; never move or delete user files.
        self.data_dir = Path(self.host.data_dir) / "state"
        self.lock = Lock()
        self.refresh_lock = Lock()
        self.revision = 0
        self.synced_revision = -1
        self.collections = ()
        self.wake = Event()
        self.stopping = Event()
        self.worker = None
        self.events = None
        self.groups = ()
        self.server = None
        self.token = None

        @self.route("/entry", "GET")
        def open_entry(query, _host):
            if set(query) not in (set(), {"instanceId", "instanceIdentity"}) or any(
                not value or len(value) > 512 or any(ord(char) < 32 or ord(char) == 127 for char in value)
                for value in query.values()
            ):
                raise ValueError("Invalid collection scope")
            return self.entry(query.get("instanceId"), query.get("instanceIdentity"))

        @self.route("/reconcile")
        def reconcile(_payload, _host):
            self.invalidate()
            return {"ok": True}

    def start_worker(self):
        self.worker = Thread(target=self.watch, name="omokage-sync", daemon=True)
        self.events = Thread(
            target=watch_events,
            args=(self.host, self.wake, self.stopping, self.invalidate),
            name="omokage-events",
            daemon=True,
        )
        self.worker.start()
        self.events.start()

    def refresh(self):
        with self.refresh_lock:
            with self.lock:
                revision = self.revision
            try:
                values = self.host.get_settings()
                if not isinstance(values, dict):
                    raise TypeError("Invalid settings")
                instances = project_instances(self.host.instances_list())
                groups = tracked_groups(instances, values)
                collections = collection_groups(instances, values, groups)
            except (RuntimeError, OSError, ValueError, TypeError, KeyError, AttributeError):
                with self.lock:
                    self.synced_revision = -1
                    if self.server is not None:
                        self.server.pause_collections()
                return False
            with self.lock:
                if self.stopping.is_set() or revision != self.revision:
                    return False
                if self.server is not None:
                    try:
                        self.server.replace_tracked_folders(groups)
                        self.server.replace_collections(collections)
                    except ValueError:
                        self.server.pause_collections()
                        self.synced_revision = -1
                        return False
                self.groups = groups
                self.collections = collections
                self.synced_revision = revision
            return True

    def watch(self):
        reported = False
        while not self.stopping.is_set():
            self.wake.clear()
            synchronized = self.refresh()
            if not synchronized and not reported:
                logging.getLogger(__name__).warning(
                    "Could not synchronize image directories; retaining the last successful snapshot"
                )
            reported = not synchronized
            with self.lock:
                self.discard_dead_service()
            # Native host mutations do not consistently publish Bridge events in 0.5.0.
            # Always reconcile a fresh snapshot; a failed read is not an empty instance list.
            self.wake.wait(RECONCILE_INTERVAL)

    def invalidate(self):
        with self.lock:
            self.revision += 1
            if self.server is not None:
                self.server.pause_collections()
        self.wake.set()

    def entry(self, instance_id=None, identity=None):
        if (instance_id is None) != (identity is None):
            raise ValueError("Invalid collection scope")
        # Every scoped grant requires a current authoritative snapshot, not only a cached ID.
        if instance_id is not None and not self.refresh():
            raise RuntimeError("The current instance collection cannot be verified")
        with self.lock:
            if self.stopping.is_set():
                return {"ready": False}
            if instance_id is not None and self.synced_revision != self.revision:
                raise RuntimeError("The current instance collection cannot be verified")
            self.discard_dead_service()
            if self.server is None:
                if self.synced_revision < 0:
                    self.wake.set()
                    return {"ready": False}
                token = token_urlsafe(32)
                server = OmokageServer(
                    self.data_dir, host="127.0.0.1", port=0, token=token, collection_views=True
                )
                try:
                    server.replace_tracked_folders(self.groups)
                    server.replace_collections(self.collections)
                    server.start()
                    url = urlsplit(server.url)
                    if (url.scheme, url.hostname) != ("http", "127.0.0.1") or not url.port or url.path:
                        raise RuntimeError("Invalid Omokage loopback URL")
                except Exception:
                    server.stop()
                    raise
                self.server, self.token = server, token
                self.wake.set()
            if instance_id is not None:
                try:
                    ticket = self.server.issue_collection_view(instance_id, identity)
                except ValueError as exc:
                    # No fallback to a global access token for a stale/deleted/wrong-identity instance.
                    raise RuntimeError("The current instance collection cannot be verified") from exc
                query = {"collection": "1", "collection_ticket": ticket}
            else:
                query = {"tracked": "1", "access_token": self.token}
            # Keep all credentials in the fragment; they never reach HTTP access logs or Referer.
            return {"ready": True, "url": self.server.url + "/#/inspect?" + urlencode(query)}

    def discard_dead_service(self):
        if self.server is not None and (self.server.thread is None or not self.server.thread.is_alive()):
            self.close_service()

    def close_service(self):
        if self.server is not None:
            self.server.stop()
        self.server = self.token = None

    def shutdown(self):
        self.stopping.set()
        self.wake.set()
        if self.events is not None:
            self.events.join(timeout=5)
        if self.worker is not None:
            self.worker.join(timeout=35)
        with self.lock:
            self.close_service()

    def run(self, port: int | None = None):
        self.start_worker()
        try:
            super().run(port)
        finally:
            self.shutdown()


def terminate(_signum, _frame):
    raise KeyboardInterrupt


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, terminate)
    try:
        Backend().run()
    except KeyboardInterrupt:
        pass
