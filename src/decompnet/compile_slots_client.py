"""Client for the Rust compile-slot broker inside `decomp-mcp-gateway` (`gateway/src/compile_slots.rs`).

Workers (`py-deep-lanes`) and the main app process connect over a persistent loopback TCP socket
with `TCP_NODELAY` and exchange newline-delimited JSON messages. When a worker process exits or
is killed, the OS closes its socket and the Rust broker immediately releases all slots it held.
"""
from __future__ import annotations

import itertools
import json
import logging
import os
import socket
import threading
from concurrent.futures import Future, InvalidStateError

log = logging.getLogger("decompnet.compile_slots")

DISABLED = ("0", "off", "false", "no")


def enabled() -> bool:
    """Whether cross-process compile-slot brokering should use the Rust gateway."""
    return os.environ.get("DECOMP_RUST_COMPILE_SLOTS", "").strip().lower() not in DISABLED


class BrokerError(RuntimeError):
    """Raised when the compile-slot broker connection fails or closes."""


class BrokerClient:
    """Persistent, thread-safe client to `decomp-mcp-gateway`'s compile-slot broker."""

    def __init__(self, host: str, port: int, token: str | None = None, *, timeout: float = 5.0):
        self.host = host
        self.port = int(port)
        self.token = token or ""
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._lease_ids = itertools.count(1)
        self._req_ids = itertools.count(1)
        self._pending: dict[int, Future] = {}
        self._stats_pending: dict[int, Future] = {}
        self._closed = False

        sock = socket.create_connection((self.host, self.port), timeout=timeout)
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            sock.settimeout(timeout)
            reader = sock.makefile("rb")
            if self.token:
                payload = (json.dumps({"op": "auth", "token": self.token}) + "\n").encode()
                sock.sendall(payload)
                line = reader.readline()
                if not line:
                    raise BrokerError("compile-slot broker closed connection during auth")
                reply = json.loads(line)
                if reply.get("op") != "ok":
                    raise BrokerError(reply.get("message") or "compile-slot broker rejected auth")
            sock.settimeout(None)
        except Exception:
            sock.close()
            raise

        self._sock = sock
        self._reader = reader
        self._thread = threading.Thread(target=self._read_loop, daemon=True, name="compile-slots-reader")
        self._thread.start()

    def alive(self) -> bool:
        with self._lock:
            return not self._closed

    def _send(self, message: dict) -> None:
        data = (json.dumps(message, separators=(",", ":")) + "\n").encode()
        with self._write_lock:
            if self._closed:
                raise BrokerError("compile-slot broker connection is closed")
            try:
                self._sock.sendall(data)
            except OSError as error:
                self._mark_closed(BrokerError(f"compile-slot broker send failed: {error}"))
                raise BrokerError(f"compile-slot broker send failed: {error}") from error

    def _read_loop(self) -> None:
        reason = BrokerError("compile-slot broker disconnected")
        try:
            while True:
                line = self._reader.readline()
                if not line:
                    break
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                op = message.get("op")
                if op == "grant":
                    key = message.get("lease")
                    with self._lock:
                        ticket = self._pending.get(key)
                    if ticket is not None and not ticket.done():
                        try:
                            ticket.set_result(None)
                        except InvalidStateError:
                            pass
                elif op == "stats":
                    req_id = message.get("id")
                    with self._lock:
                        fut = self._stats_pending.pop(req_id, None)
                    if fut is not None and not fut.done():
                        try:
                            fut.set_result(message)
                        except InvalidStateError:
                            pass
        except OSError as error:
            reason = BrokerError(f"compile-slot broker read failed: {error}")
        finally:
            self._mark_closed(reason)

    def _mark_closed(self, reason: Exception) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            pending = list(self._pending.values())
            self._pending.clear()
            stats = list(self._stats_pending.values())
            self._stats_pending.clear()
        for ticket in pending:
            if not ticket.done():
                try:
                    ticket.set_exception(reason)
                except InvalidStateError:
                    pass
        for fut in stats:
            if not fut.done():
                try:
                    fut.set_exception(reason)
                except InvalidStateError:
                    pass

    def configure(self, default_limit: int) -> None:
        self._send({"op": "configure", "default_limit": max(1, int(default_limit))})

    def group_set(self, group: str, limit: int) -> None:
        self._send({"op": "group_set", "group": group, "limit": max(1, int(limit))})

    def group_delete(self, group: str) -> None:
        self._send({"op": "group_delete", "group": group})

    def capacity_set(self, cap_id: int, count: int, foreground_reserve: int = 0) -> None:
        self._send({
            "op": "capacity_set",
            "id": int(cap_id),
            "count": max(1, int(count)),
            "foreground_reserve": max(0, int(foreground_reserve)),
        })

    def capacity_clear(self, cap_id: int) -> None:
        self._send({"op": "capacity_clear", "id": int(cap_id)})

    def request(
        self,
        *,
        group: str | None = None,
        group_limit: int | None = None,
        background: bool = False,
    ) -> Future:
        ticket: Future = Future()
        with self._lock:
            if self._closed:
                raise BrokerError("compile-slot broker connection is closed")
            key = next(self._lease_ids)
            self._pending[key] = ticket
        ticket.key = key
        ticket._broker = self
        payload: dict = {"op": "acquire", "lease": key, "background": bool(background)}
        if group is not None:
            payload["group"] = group
        if group_limit is not None:
            payload["group_limit"] = max(1, int(group_limit))
        try:
            self._send(payload)
        except BrokerError:
            with self._lock:
                self._pending.pop(key, None)
            raise
        return ticket

    def finish(self, ticket: Future) -> None:
        key = getattr(ticket, "key", None)
        if key is None:
            return
        with self._lock:
            removed = self._pending.pop(key, None)
        if removed is None:
            return
        ticket.cancel()
        try:
            self._send({"op": "release", "lease": key})
        except BrokerError:
            pass

    def stats(self, group: str | None = None, *, timeout: float = 2.0) -> dict | None:
        fut: Future = Future()
        with self._lock:
            if self._closed:
                return None
            req_id = next(self._req_ids)
            self._stats_pending[req_id] = fut
        payload: dict = {"op": "stats", "id": req_id}
        if group is not None:
            payload["group"] = group
        try:
            self._send(payload)
            return fut.result(timeout=timeout)
        except Exception:
            with self._lock:
                self._stats_pending.pop(req_id, None)
            return None

    def close(self) -> None:
        self._mark_closed(BrokerError("compile-slot broker client closed"))
        try:
            self._sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self._reader.close()
        except OSError:
            pass
        try:
            self._sock.close()
        except OSError:
            pass


class BrokerSlots:
    """`RemoteSlots`-compatible adapter used by `py-deep-lanes` to acquire slots directly from Rust."""

    def __init__(self, host: str, port: int, token: str | None = None, *,
                 group: str | None = None, limit: int | None = None):
        self.host = host
        self.port = int(port)
        self.token = token or ""
        self.group = group
        self.limit = limit or 1
        self._lock = threading.Lock()
        self._client: BrokerClient | None = BrokerClient(self.host, self.port, self.token)

    def _ensure_client(self) -> BrokerClient | None:
        with self._lock:
            if self._client is not None and self._client.alive():
                return self._client
            try:
                self._client = BrokerClient(self.host, self.port, self.token)
                return self._client
            except Exception:
                self._client = None
                return None

    @property
    def active(self) -> int:
        client = self._ensure_client()
        if client is None:
            return 0
        info = client.stats(group=self.group)
        if info is None:
            return 0
        return int(info["group_active"] if self.group else info["active"])

    def request(self) -> Future:
        client = self._ensure_client()
        if client is None:
            ticket: Future = Future()
            ticket.set_result(None)
            return ticket
        try:
            return client.request(group=self.group, group_limit=self.limit, background=True)
        except BrokerError:
            client = self._ensure_client()
            if client is None:
                ticket = Future()
                ticket.set_result(None)
                return ticket
            return client.request(group=self.group, group_limit=self.limit, background=True)

    def finish(self, ticket: Future) -> None:
        broker = getattr(ticket, "_broker", None)
        if broker is not None:
            broker.finish(ticket)

    def close(self) -> None:
        with self._lock:
            client, self._client = self._client, None
        if client is not None:
            client.close()
