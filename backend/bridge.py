"""Small adapters for the published Hanafubuki v2 Host Bridge and HTTP SDK."""

from __future__ import annotations

import hmac
import json
import logging
import threading
from urllib.parse import parse_qs, urlsplit

from hanafubuki_sdk import ExtensionApp, HostClient
from websockets.sync.client import connect

# The released host sends bridge events for bridge-driven imports/settings, but
# not every native UI mutation. Snapshot reconciliation covers those changes,
# failed connections and missed events without discarding the last good roots.
RECONCILE_INTERVAL = 2


def project_instances(snapshots: list[dict]) -> list[dict]:
    """Reduce v2 WebUiInstanceSnapshot to the original, narrow tracking contract."""
    if not isinstance(snapshots, list):
        raise TypeError("Invalid host snapshot")
    result = []
    seen = set()
    for row in snapshots:
        instance, install = row["instance"], row["install"]
        fields = (instance["id"], instance["name"], install["type"], install["instanceIdentity"])
        if any(not isinstance(value, str) or not value for value in fields):
            raise TypeError("Invalid host instance")
        if instance["id"] in seen:
            raise ValueError("Duplicate host instance")
        seen.add(instance["id"])
        result.append(
            {
                "id": instance["id"],
                "name": instance["name"],
                "type": install["type"],
                "instanceIdentity": install["instanceIdentity"],
                "components": instance.get("componentPaths") or {},
                "lifecycle": install["lifecycle"],
                "availability": row["availability"],
            }
        )
    return result


def watch_events(
    host: HostClient, pending: threading.Event, stopping: threading.Event, invalidate=None
) -> None:
    """Wake reconciliation on events; reconnect quietly with a bounded delay."""
    try:
        url = urlsplit(host.host_url)
        if (
            url.scheme != "http"
            or url.hostname != "127.0.0.1"
            or not url.port
            or url.username
            or url.password
            or url.path
            or url.query
            or url.fragment
            or not host.host_token
        ):
            return
    except ValueError:
        return
    while not stopping.is_set():
        try:
            with connect(
                f"ws://127.0.0.1:{url.port}/v1/events",
                additional_headers={"Authorization": f"Bearer {host.host_token}"},
                proxy=None,
                open_timeout=3,
                close_timeout=1,
                max_size=128 * 1024,
            ) as socket:
                pending.set()
                while not stopping.is_set():
                    try:
                        message = json.loads(socket.recv(timeout=1))
                    except TimeoutError:
                        continue
                    except (ValueError, UnicodeError):
                        continue
                    if not isinstance(message, dict):
                        continue
                    if message.get("topic") == "instance" or (
                        message.get("topic") == "settings" and message.get("source") in (host.ext_id, "host")
                    ):
                        if invalidate is not None:
                            invalidate()
                        pending.set()
        except Exception:  # noqa: BLE001 - bounded snapshot fallback, never log URLs or tokens
            stopping.wait(RECONCILE_INTERVAL)


class ProtectedApp(ExtensionApp):
    """Health stays public; every other endpoint needs the current Bridge token."""

    def create_server(self, port: int | None = None):
        server = super().create_server(port)
        app = self
        base = server.RequestHandlerClass

        class Handler(base):
            def _send_json(self, status: int, data) -> None:
                raw = json.dumps(data).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header(
                    "Access-Control-Allow-Headers",
                    "Authorization, Content-Type, X-Hanafubuki-Extension-Token",
                )
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def authorized(self) -> bool:
                token = self.headers.get("Authorization", "")
                if app.host.host_token and hmac.compare_digest(token, "Bearer " + app.host.host_token):
                    return True
                self._send_json(403, {"error": "forbidden"})
                return False

            def do_GET(self) -> None:
                parsed = urlsplit(self.path)
                if parsed.path == "/health":
                    super().do_GET()
                    return
                if not self.authorized():
                    return
                fn = app._routes.get(("GET", parsed.path))
                if fn is None:
                    self._send_json(404, {"error": "route not found"})
                    return
                try:
                    query = parse_qs(parsed.query, keep_blank_values=True, max_num_fields=4)
                    if any(len(values) != 1 for values in query.values()):
                        raise ValueError("Duplicate query parameter")
                    data = fn({k: v[0] for k, v in query.items()}, app.host)
                    self._send_json(200, data)
                except ValueError:
                    self._send_json(400, {"error": "invalid query"})
                except Exception:  # noqa: BLE001 - don't return secret-bearing exceptions
                    logging.getLogger(__name__).warning("Extension GET handler failed")
                    self._send_json(503, {"error": "temporarily unavailable"})

            def do_POST(self) -> None:
                if not self.authorized():
                    return
                # A reconciliation request only invalidates the snapshot. No
                # caller-supplied payload may override authoritative settings.
                parsed = urlsplit(self.path)
                if parsed.path != "/reconcile" or parsed.query:
                    self._send_json(404, {"error": "route not found"})
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 0 <= length <= 4096:
                        raise ValueError("invalid length")
                    if length:
                        self.connection.settimeout(3)
                        self.rfile.read(length)
                    fn = app._routes[("POST", parsed.path)]
                    self._send_json(200, fn({}, app.host))
                except Exception:  # noqa: BLE001
                    self._send_json(400, {"error": "invalid reconciliation request"})

        server.RequestHandlerClass = Handler
        return server
