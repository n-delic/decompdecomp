"""A release-channel install record written by upstream decompdecomp (same shared data folder) must not send this
fork's updates and gateway downloads to upstream's releases."""

import json

from decompnet.app import updates


def test_upstream_release_record_uses_this_fork(monkeypatch, tmp_path):
    info = tmp_path / "install.json"
    info.write_text(json.dumps({"channel": "release", "repo": "n-delic/decompdecomp"}))
    monkeypatch.setattr(updates, "info_file", lambda: info)
    assert updates.installed()["repo"] == updates.REPO


def test_chosen_branch_source_keeps_its_repo(monkeypatch, tmp_path):
    info = tmp_path / "install.json"
    info.write_text(json.dumps({"channel": "branch", "repo": "someone/fork", "branch": "dev", "track_branch": True}))
    monkeypatch.setattr(updates, "info_file", lambda: info)
    assert updates.installed()["repo"] == "someone/fork"
