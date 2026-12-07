"""End-to-end tests for Rust compile-slot brokering in `decomp-mcp-gateway`."""
import json
import socket
import time
from pathlib import Path

import httpx
import pytest

from decompnet import compile_slots_client
from decompnet.app import deep_lanes, mcp_gateway
from decompnet.app.engine import RomNetwork
from decompnet.compile_admission import Admission

pytestmark = pytest.mark.skipif(
    mcp_gateway.built() is None,
    reason="the gateway isn't built (run `uv sync` or `cargo build --release` in gateway/)",
)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def gateway(tmp_path):
    port = _free_port()
    gw = mcp_gateway.Gateway(
        mcp_gateway.built(),
        f"http://127.0.0.1:{port}/mcp",
        tmp_path / "gateway.log",
        call_deadline=1.0,
        meta_deadline=1.5,
    )
    gw.start()
    yield gw
    gw.stop()


@pytest.fixture
def net(tmp_path):
    network = RomNetwork(str(tmp_path / "app.db"), Path(tmp_path))
    (tmp_path / "game.z64").write_bytes(b"\0" * 64)
    cfg = {
        "kind": "rom",
        "platform": "n64",
        "big_endian": True,
        "rom": {"file": "game.z64", "sha1": "0" * 40},
        "segments": [],
        "compiler": {"toolchain": "gcc-2.7.2-kmc", "flags": ["-O2"]},
    }
    with network.store.tx() as db:
        db.execute(
            "INSERT INTO projects(id,slug,name,arch,big_endian,root,config) VALUES(1,'game','Game','mips',1,?,?)",
            (str(tmp_path), json.dumps(cfg)),
        )
    yield network
    network.store.conn.close()


def test_gateway_exposes_slots_port_and_health(gateway):
    assert gateway.slots_port is not None
    assert gateway.slots_secret is not None
    reply = httpx.get(f"http://127.0.0.1:{gateway.port}/health", timeout=5, trust_env=False)
    reply.raise_for_status()
    slots = reply.json()["compile_slots"]
    assert slots["port"] == gateway.slots_port
    assert slots["active"] == 0


def test_rejects_wrong_broker_secret(gateway):
    with pytest.raises(compile_slots_client.BrokerError, match="unauthorized"):
        compile_slots_client.BrokerClient("127.0.0.1", gateway.slots_port, "wrong-secret")


def test_admission_attached_to_rust_broker_enforces_limits_reserve_groups_and_cancel(gateway):
    gate = Admission(2)
    assert gate.attach_broker("127.0.0.1", gateway.slots_port, gateway.slots_secret)
    try:
        g1 = gate.group(1)
        g2 = gate.group(1)

        # g1 gets 1 slot; second g1 waiter blocks, but g2 gets the second global slot immediately.
        t1 = g1.request()
        t1.result(timeout=2)
        t1_blocked = g1.request()
        t2 = g2.request()
        t2.result(timeout=2)
        assert not t1_blocked.done()
        assert gate.active == 2
        assert g1.active == 1
        assert g2.active == 1

        # Cancel the pending g1 waiter; it must not leak a slot when t1 finishes.
        g1.finish(t1_blocked)

        # capacity(2, foreground_reserve=1) lets a foreground compile run while 2 background slots are occupied.
        with gate.capacity(2, foreground_reserve=1):
            fg = gate.request(background=False)
            fg.result(timeout=2)
            assert gate.active == 3
            gate.finish(fg)

        g1.finish(t1)
        g2.finish(t2)
        assert gate.active == 0
        assert g1.active == 0
        assert g2.active == 0
    finally:
        gate.detach_broker()


def test_deep_lanes_broker_directly_with_rust_and_cleans_up_on_kill(net, gateway, monkeypatch):
    """Two worker children share 1 slot directly through the Rust gateway without touching Lane._read."""
    worker = """
import json
import os
import sys
import threading

from decompnet import compile_slots_client, compiler

args = sys.argv[1:]
broker = args[args.index('--slots-broker') + 1]
group = args[args.index('--slots-group') + 1]
limit = int(args[args.index('--slots-group-limit') + 1])
host, _, port = broker.rpartition(':')
slots = compile_slots_client.BrokerSlots(host, int(port), os.environ['DECOMP_SLOTS_BROKER_TOKEN'],
                                         group=group, limit=limit)
finish = threading.Event()

def compile_one():
    with compiler.shared_slots(slots), compiler._slot():
        print(json.dumps({'kind': 'admitted'}), flush=True)
        finish.wait()

thread = threading.Thread(target=compile_one)
thread.start()
for line in sys.stdin:
    message = json.loads(line)
    if message.get('action') == 'shutdown':
        finish.set()
        break
thread.join()
slots.close()
"""
    spawn = deep_lanes.subprocess.Popen
    spawned_argvs = []

    def launch(argv, **kwargs):
        spawned_argvs.append(list(argv))
        extra = argv[argv.index("--child") + 3 :]
        return spawn([argv[0], "-c", worker, *extra], **kwargs)

    monkeypatch.setattr(deep_lanes.subprocess, "Popen", launch)

    gate = Admission(4)
    assert gate.attach_broker("127.0.0.1", gateway.slots_port, gateway.slots_secret)
    try:
        group = gate.group(1)
        lanes = deep_lanes.Lanes(net, 4, 1, shared_slots=group)
        first = lanes._take(lambda: None)
        try:
            # Verify Rust broker flags were used instead of pipe-based --shared-compiles.
            assert "--slots-broker" in spawned_argvs[0]
            assert "--shared-compiles" not in spawned_argvs[0]
            assert first.shared_slots is None

            assert first.messages.get(timeout=10)["kind"] == "admitted"
            second = lanes._take(lambda: None)
            try:
                with pytest.raises(deep_lanes.queue.Empty):
                    second.messages.get(timeout=0.15)
                assert group.active == 1

                # SIGKILL first child: OS closes its TCP socket and Rust immediately frees its slot.
                first.process.kill()
                assert second.messages.get(timeout=10)["kind"] == "admitted"
                assert group.active == 1
            finally:
                second.close()
        finally:
            first.close()

        # Wait briefly for EOF cleanup on second child.
        deadline = time.monotonic() + 3
        while gate.active != 0 and time.monotonic() < deadline:
            time.sleep(0.02)
        assert group.active == 0
        assert gate.active == 0

        health = httpx.get(f"http://127.0.0.1:{gateway.port}/health", timeout=5, trust_env=False).json()
        assert health["compile_slots"]["disconnect_cleanups"] >= 1
    finally:
        gate.detach_broker()


def test_fallback_to_pipe_remote_slots_when_disabled(net, gateway, monkeypatch, tmp_path):
    monkeypatch.setenv("DECOMP_RUST_COMPILE_SLOTS", "off")
    assert not compile_slots_client.enabled()

    gate = Admission(4)
    assert not gate.attach_broker("127.0.0.1", gateway.slots_port, gateway.slots_secret)
    group = gate.group(2)
    assert group.broker_spec() is None

    # A Gateway started with DECOMP_RUST_COMPILE_SLOTS=off does not bind a slots listener.
    gw2 = mcp_gateway.Gateway(
        mcp_gateway.built(),
        f"http://127.0.0.1:{_free_port()}/mcp",
        tmp_path / "gw2.log",
    )
    gw2.start()
    try:
        assert gw2.slots_port is None
    finally:
        gw2.stop()
