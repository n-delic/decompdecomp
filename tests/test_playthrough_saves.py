"""Playthrough scripts in the progress folder (app/playthrough_saves.py): published on store/reset and full save,
owned by progress commits, restored on open, and auto-committed when automatic commits are enabled."""

import json
import subprocess

import pytest

from decompnet.app import playthrough_saves, rebuildable_repository, repository_progress, saves
from decompnet.network import NetworkError
from decompnet.port import playthrough
from tests.test_data_units import build


def _home(tmp_path, name):
    (tmp_path / name).mkdir()
    return build(tmp_path / name)


def _git(cwd, *args):
    res = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)
    return res.stdout.strip()


@pytest.fixture
def project(tmp_path, monkeypatch):
    net = _home(tmp_path, "home")
    folder = tmp_path / "progress"
    folder.mkdir()
    (folder / saves.MANIFEST).write_text(json.dumps({"functions": {}, "headers": {}}), encoding="utf-8")
    net.save_folder = folder
    monkeypatch.setattr(saves, "default_folder", lambda net_, slug: folder)
    yield net
    if hasattr(net, "autosave"):
        net.autosave.close()


def test_store_publishes_immediately_and_restore_recovers_playthroughs(project, tmp_path):
    net, folder = project, project.save_folder
    created = playthrough.create(net, "game", "Story run")
    created["inputs"] = "120:START,140:"
    created["milestones"] = [{"name": "Title cleared", "vi": 200, "checks": [], "note": "ok", "final": False}]
    created["notes"] = ["[timing] START at 120"]
    playthrough.store(net, "game", created, playthrough_id=created["id"])

    index = json.loads((folder / playthrough_saves.INDEX).read_text(encoding="utf-8"))
    entry = index["playthroughs"][created["id"]]
    assert entry["name"] == "Story run"
    saved_file = folder / entry["file"]
    assert saved_file.is_file()
    assert {playthrough_saves.INDEX, entry["file"]} <= repository_progress.owned({"functions": {}, "headers": {}}, folder)

    other = _home(tmp_path, "other")
    try:
        lines = []
        result = playthrough_saves.restore(other, "game", folder, lines.append)
        assert result == {"restored": 1, "saved": 1}
        restored = playthrough.read(other, "game", created["id"])
        assert restored["name"] == "Story run"
        assert restored["inputs"] == "120:START,140:"
        assert len(restored["milestones"]) == 1
        assert restored["notes"] == ["[timing] START at 120"]
    finally:
        if hasattr(other, "autosave"):
            other.autosave.close()

    # Resetting the last playthrough removes the saved index and file.
    playthrough.reset(net, "game", created["id"])
    assert not (folder / playthrough_saves.INDEX).exists()
    assert not saved_file.exists()


def test_rebuildable_repositories_allow_playthrough_json_only():
    assert rebuildable_repository.public("progress/playthroughs.json")
    assert rebuildable_repository.public("progress/playthrough/default.json")
    assert not rebuildable_repository.public("progress/playthrough/shot.png")
    assert "!/progress/playthroughs.json" in rebuildable_repository.ignore()
    assert "!/progress/playthrough/*.json" in rebuildable_repository.ignore()


def test_broken_index_raises_actionable_error(project, tmp_path):
    net, folder = project, project.save_folder
    assert not playthrough_saves.publish(net, "game", tmp_path / "nowhere")
    (folder / playthrough_saves.INDEX).write_text("{not json", encoding="utf-8")
    with pytest.raises(NetworkError, match="Fix playthroughs.json"):
        playthrough_saves.owned(folder)
    with pytest.raises(NetworkError, match="can't be read"):
        playthrough_saves.restore(net, "game", folder)


def test_auto_commit_pending_commits_add_update_and_delete(project):
    net, folder = project, project.save_folder
    _git(folder, "init", "-b", "main")
    _git(folder, "config", "user.name", "Test User")
    _git(folder, "config", "user.email", "test@example.com")
    _git(folder, "add", saves.MANIFEST)
    _git(folder, "commit", "-m", "Initial progress")

    net._update_cfg("game", lambda cfg: cfg.update(
        auto_commit_matches=True,
        auto_commit_folder=str(folder),
        auto_commit_branch="refs/heads/main",
    ))

    # No playthroughs yet -> no commit.
    assert playthrough_saves.commit_pending(net, "game") is None

    # Create a playthrough -> auto-commits playthroughs.json + playthrough/default.json.
    pt = playthrough.create(net, "game", "Main run")
    pt["inputs"] = "60:START,80:"
    playthrough.store(net, "game", pt, playthrough_id=pt["id"])

    sha1 = playthrough_saves.commit_pending(net, "game")
    assert sha1 is not None
    committed_files = set(_git(folder, "ls-tree", "-r", "--name-only", "HEAD").splitlines())
    assert {playthrough_saves.INDEX, f"{playthrough_saves.FOLDER}/{pt['id']}.json"} <= committed_files
    assert "Update playthrough scripts (1 playthrough, 0 milestones)" in _git(folder, "log", "-1", "--pretty=%B")

    # Idempotent: calling again with no changes makes no new commit.
    assert playthrough_saves.commit_pending(net, "game") is None

    # Adding a milestone creates a follow-up commit.
    pt["milestones"] = [{"name": "Entered hub", "vi": 300, "checks": [], "note": "", "final": False}]
    playthrough.store(net, "game", pt, playthrough_id=pt["id"])
    sha2 = playthrough_saves.commit_pending(net, "game")
    assert sha2 is not None and sha2 != sha1
    assert "1 milestone" in _git(folder, "log", "-1", "--pretty=%B")

    # Deleting the playthrough commits its removal from HEAD.
    playthrough.reset(net, "game", pt["id"])
    sha3 = playthrough_saves.commit_pending(net, "game")
    assert sha3 is not None and sha3 != sha2
    committed_after = set(_git(folder, "ls-tree", "-r", "--name-only", "HEAD").splitlines())
    assert playthrough_saves.INDEX not in committed_after
    assert f"{playthrough_saves.FOLDER}/{pt['id']}.json" not in committed_after
    assert "Remove playthrough scripts" in _git(folder, "log", "-1", "--pretty=%B")
