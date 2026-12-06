"""tools/network_inventory.py: the inventory of the shared-state layer measures what docs/RUST_NETWORK_INVENTORY.md says it measures.

Structure only (it does not pin counts): the tool must find the layer's methods, tell database-only methods from host-bound ones, and
follow `self.` calls so a method is judged by what it reaches. The generated table is not compared with the committed one (every edit to
network.py would otherwise need a regeneration)."""
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("network_inventory", ROOT / "tools" / "network_inventory.py")
inventory = importlib.util.module_from_spec(spec)
sys.modules["network_inventory"] = inventory
spec.loader.exec_module(inventory)


def rows():
    return {row["key"]: row for row in inventory.build()}


def test_the_layer_is_found_and_classified():
    found = rows()
    assert len(found) > 300 and "Network.claim_row" in found and "Store._initialize" in found
    assert {row["kind"] for row in found.values()} <= set("abcdp")
    assert all(row["lines"] > 0 and row["file"] for row in found.values())


def test_database_only_methods_are_told_from_host_bound_ones():
    found = rows()
    assert found["Network.register_agent"]["kind"] == "a" and "agents" in found["Network.register_agent"]["t_writes"]
    assert found["Network.claim_row"]["kind"] == "a" and {"claims", "events", "functions"} <= set(found["Network.claim_row"]["t_writes"])
    assert found["Network.attempt"]["kind"] == "d" and found["Network.attempt"]["t_host"], "attempt reaches the compiler through self calls"
    assert found["Network._compile"]["kind"] in "bd"


def test_a_method_inherits_what_the_methods_it_calls_touch_and_the_modules_it_reaches_are_listed():
    claim_row = rows()["Network.claim_row"]
    assert "claim_stalls" in claim_row["t_modules"] and "data_regions" in claim_row["t_modules"]
    assert "events" in claim_row["t_writes"], "_open_claim writes the claim event; claim_row reaches it through self calls"
    assert claim_row["via"], "the reason a method has what it has is named"


def test_the_gateways_own_hosted_tables_and_test_fixtures_are_not_counted_as_the_apps():
    wrote, _read = inventory.gateway_tables()
    assert "claims" not in wrote and "agents" not in wrote, "hosted.rs and window_db.rs test fixtures write their own tables"
    assert "reuse_trials" in wrote, "the deep search's records are the gateway's"


def test_the_summary_and_table_render(tmp_path):
    out = inventory.table(inventory.build()[:5])
    assert out.startswith("| method |") and out.count("\n") >= 6
    assert "total" in inventory.summary(inventory.build())
