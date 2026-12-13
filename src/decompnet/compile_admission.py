"""Compiler admission shared by the app and its deep search lanes."""
from __future__ import annotations

import itertools
import logging
import os
import threading
from collections import deque
from concurrent.futures import Future, TimeoutError
from contextlib import contextmanager

from . import compile_slots_client

log = logging.getLogger("decompnet.compile_admission")


class Admission:
    def __init__(self, default):
        self.default = default
        self._active = 0
        self.requests = {}
        self.condition = threading.Condition()
        self.foreground = deque()
        self.background = deque()
        self._broker: compile_slots_client.BrokerClient | None = None
        self._broker_endpoint: tuple[str, int, str] | None = None
        self._cap_ids = itertools.count(1)
        self._cap_tokens: dict[object, int] = {}
        self._group_ids = itertools.count(1)
        self._unkeyed_leases: list[Future] = []

    def attach_broker(self, host: str, port: int, token: str) -> bool:
        """Route admission through `decomp-mcp-gateway`'s Rust compile-slot broker."""
        if not compile_slots_client.enabled():
            return False
        client = compile_slots_client.BrokerClient(host, port, token)
        try:
            client.configure(self.default)
            with self.condition:
                existing = [
                    (self._cap_tokens[tok], count, reserve)
                    for tok, (count, reserve) in self.requests.items()
                    if tok in self._cap_tokens
                ]
            for cap_id, count, reserve in existing:
                client.capacity_set(cap_id, count, reserve)
        except Exception:
            client.close()
            raise
        with self.condition:
            old = self._broker
            self._broker = client
            self._broker_endpoint = (host, int(port), token)
        if old is not None:
            old.close()
        return True

    def detach_broker(self) -> None:
        with self.condition:
            old, self._broker = self._broker, None
            self._broker_endpoint = None
            self._unkeyed_leases.clear()
        if old is not None:
            old.close()

    def _live_broker(self) -> compile_slots_client.BrokerClient | None:
        broker = self._broker
        return broker if broker is not None and broker.alive() else None

    @property
    def active(self) -> int:
        if (broker := self._live_broker()) is not None:
            stats = broker.stats()
            if stats is not None:
                return int(stats["active"])
        return self._active

    @active.setter
    def active(self, value: int) -> None:
        self._active = value

    @property
    def limit(self):
        # Read under the condition: a deep search's progress reads the limit while its lanes open and close
        # capacities, and iterating the dict as one changed ended the search ("dictionary changed size during
        # iteration"). The condition's lock is reentrant, so callers already holding it may read it too.
        with self.condition:
            return max([self.default, *(count + reserve for count, reserve in self.requests.values())])

    def _background_limit(self):
        with self.condition:
            return max([self.default, *(count for count, _ in self.requests.values())])

    def group(self, limit):
        name = f"g-{os.getpid()}-{next(self._group_ids)}"
        group = Group(self, limit, name=name)
        if (broker := self._live_broker()) is not None:
            try:
                broker.group_set(name, limit)
            except compile_slots_client.BrokerError:
                pass
        return group

    def request(self, group=None, *, background=False):
        """Reserve asynchronously so a lane's message reader can keep receiving releases."""
        if (broker := self._live_broker()) is not None:
            try:
                return broker.request(
                    group=group.name if group is not None else None,
                    group_limit=group.limit if group is not None else None,
                    background=background or group is not None,
                )
            except compile_slots_client.BrokerError:
                log.debug("Compile-slot broker request failed; falling back to local admission", exc_info=True)
        ticket = Future()
        with self.condition:
            pending = self.background if background else self.foreground
            pending.append((ticket, group))
            ready = self._ready()
        for grant in ready:
            grant.set_result(None)
        return ticket

    def finish(self, ticket, group=None):
        """Release a granted ticket or cancel a pending one."""
        broker = getattr(ticket, "_broker", None)
        if broker is not None:
            broker.finish(ticket)
            return
        if not ticket.cancel():
            ticket.result()
            self.release(group)

    def _ready(self):
        ready = []
        for pending, limit in ((self.foreground, self.limit), (self.background, self._background_limit())):
            for _ in range(len(pending)):
                ticket, group = pending[0]
                if ticket.cancelled():
                    pending.popleft()
                    continue
                if self._active >= limit:
                    break
                pending.popleft()
                if group is not None and group._active >= group.limit:
                    pending.append((ticket, group))
                    continue
                if ticket.set_running_or_notify_cancel():
                    self._active += 1
                    if group is not None:
                        group._active += 1
                    ready.append(ticket)
        return ready

    def acquire(self, timeout=None):
        ticket = self.request()
        broker = getattr(ticket, "_broker", None)
        try:
            ticket.result(timeout)
        except TimeoutError:
            if broker is not None:
                broker.finish(ticket)
                return False
            if ticket.cancel():
                return False
            ticket.result()
        if broker is not None:
            with self.condition:
                self._unkeyed_leases.append(ticket)
        return True

    def release(self, group=None):
        if group is None:
            with self.condition:
                if self._unkeyed_leases:
                    ticket = self._unkeyed_leases.pop()
                else:
                    ticket = None
            if ticket is not None:
                ticket._broker.finish(ticket)
                return
        with self.condition:
            if self._active <= 0 or (group is not None and group._active <= 0):
                raise ValueError('Compiler admission released without acquisition')
            self._active -= 1
            if group is not None:
                group._active -= 1
            ready = self._ready()
        for grant in ready:
            grant.set_result(None)

    @contextmanager
    def capacity(self, count, *, foreground_reserve=0):
        token = object()
        cap_id = next(self._cap_ids)
        with self.condition:
            self.requests[token] = count, foreground_reserve
            self._cap_tokens[token] = cap_id
            ready = self._ready()
        for grant in ready:
            grant.set_result(None)
        broker = self._live_broker()
        if broker is not None:
            try:
                broker.capacity_set(cap_id, count, foreground_reserve)
            except compile_slots_client.BrokerError:
                broker = None
        try:
            yield
        finally:
            with self.condition:
                self.requests.pop(token, None)
                self._cap_tokens.pop(token, None)
            if broker is not None and broker.alive():
                try:
                    broker.capacity_clear(cap_id)
                except compile_slots_client.BrokerError:
                    pass


class Group:
    def __init__(self, admission, limit, *, name=None):
        self.admission = admission
        self.limit = limit
        self.name = name or f"g-{os.getpid()}-{id(self)}"
        self._active = 0

    @property
    def active(self) -> int:
        if (broker := self.admission._live_broker()) is not None:
            stats = broker.stats(group=self.name)
            if stats is not None:
                return int(stats["group_active"])
        return self._active

    @active.setter
    def active(self, value: int) -> None:
        self._active = value

    def broker_spec(self) -> tuple[str, int, str, str, int] | None:
        """Return `(host, port, token, group_name, limit)` when backed by a live Rust broker."""
        if not compile_slots_client.enabled():
            return None
        if self.admission._live_broker() is None or self.admission._broker_endpoint is None:
            return None
        host, port, token = self.admission._broker_endpoint
        return (host, port, token, self.name, self.limit)

    def request(self):
        return self.admission.request(self, background=True)

    def finish(self, ticket):
        self.admission.finish(ticket, self)
