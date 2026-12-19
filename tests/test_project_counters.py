"""Spend and the saved-progress revision are kept beside a project's settings, not in them (app/project_counters.py)."""
import json

from decompnet.app import saves
from tests.test_agent_workflow_efficiency import game


def config(net):
    return net.project_store("game").one("SELECT config FROM projects WHERE slug='game'")["config"]


def test_usage_reports_add_up_without_rewriting_the_settings(tmp_path):
    net, *_ = game(tmp_path)
    net._update_cfg("game", lambda cfg: cfg.__setitem__("spend", {"usd": 1.0, "tokens": 10}))  # (from before)
    before = config(net)
    net.add_spend("game", 0.5, 5)
    net.add_spend("game", 0.25, 1)
    assert config(net) == before
    assert net.spend("game") == {"usd": 1.75, "tokens": 16}


def test_a_saved_revision_is_remembered_without_rewriting_the_settings(tmp_path):
    net, *_ = game(tmp_path)
    proj = net._project("game")
    net._update_cfg("game", lambda cfg: cfg.__setitem__("progress_revision", 4))  # (from before)
    before = config(net)
    saves._remember_revision(net, "game", {"revision": 7})
    saves._remember_revision(net, "game", {"revision": 5})  # (an older manifest: kept at 7)
    assert config(net) == before and saves._stored_revision(net, proj) == 7
    # A database whose settings hold a higher one (restored, or written before the move) is never taken back.
    net._update_cfg("game", lambda cfg: cfg.__setitem__("progress_revision", 9))
    assert saves._stored_revision(net, net._project("game")) == 9
    assert json.loads(config(net)).get("spend") is None
