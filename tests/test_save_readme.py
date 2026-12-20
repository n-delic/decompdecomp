"""Saving progress refreshes generated sections while keeping people's project guide and notes."""

import xml.etree.ElementTree as ET
from collections import Counter

import pytest

from decompnet.app import save_readme, saves
from decompnet.app.engine import RomNetwork


@pytest.fixture(autouse=True)
def port_section_in_place(monkeypatch):
    """The README's porting section is made on its own thread in the app; here, in the save that asks for it."""
    monkeypatch.setattr(save_readme, "_start", lambda work: work())
    monkeypatch.setattr(save_readme, "_port_texts", {})
    monkeypatch.setattr(save_readme, "_port_making", set())


@pytest.fixture
def project(tmp_path):
    net = RomNetwork(tmp_path / "app.db", tmp_path / "workspace")
    root = tmp_path / "workspace" / "project"
    root.mkdir(parents=True)
    (root / "objdiff.json").write_text('{"units": []}')
    net.forks._register("p", "Project", "fork", root, {"kind": "fork", "platform": "nds", "ready": True}, "x")
    with net.store.tx() as db:
        for name, status, meta in [("matched", "matched", "{}"), ("open<&", "open", "{}"),
                                   ("assembly", "asm", "{}"), ("library", "matched", '{"set_aside":"library"}'),
                                   ("gone", "open", '{"gone":true}')]:
            db.execute("INSERT INTO functions(project_id,name,status,size,n_insns,meta) VALUES(1,?,?,4,1,?)",
                       (name, status, meta))
    return net, root / "progress"


def test_a_save_creates_a_guide_and_refreshes_only_its_tagged_sections(project):
    net, folder = project
    saves.save(net, "p")
    path = folder / "README.md"
    first = path.read_text(encoding="utf-8")
    assert first.startswith("# Project") and "closest C" in first
    assert "1 / 2 functions (50.0%)" in first and "2 set aside" in first
    before, after = "# My project\n\n[Chat](https://example.com)\n\n", "\n## Notes\nKeep my research: café.\n"
    path.write_text(before + first + after, encoding="utf-8")
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='matched' WHERE name='open<&'")
    saves.save(net, "p")
    updated = path.read_text(encoding="utf-8")
    assert updated.startswith(before) and updated.endswith(after)
    assert "2 / 2 functions (100.0%)" in updated and "50.0%" not in updated
    assert updated.count("decompdecomp:progress:start") == 1
    assert updated.count("decompdecomp:visuals:start") == 1
    saves.save(net, "p")
    assert path.read_text(encoding="utf-8") == updated


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
@pytest.mark.parametrize("counter", ["- **Progress:** 2,920 matching functions; 3,760 best attempts",
                                      "- **Progress:** 1 matching function(s), 2 best attempt(s)",
                                      "- **Progress:** 1 matching function, 2 best attempts — my notes"])
def test_an_existing_guide_is_preserved_when_adopting_its_progress_counter(project, newline, counter):
    net, folder = project
    folder.mkdir()
    prefix = "# My guide\n\n[Discord](https://example.com)\nCompiler notes: café.\n"
    suffix = "\n\n## My notes\nKeep all of this.\n"
    path = folder / "README.md"
    path.write_bytes((prefix + counter + suffix).replace("\n", newline).encode("utf-8"))
    saves.save(net, "p")
    updated = path.read_bytes().decode("utf-8")
    assert updated.startswith(prefix.replace("\n", newline))
    assert suffix.replace("\n", newline) in updated
    if "my notes" in counter:
        assert counter in updated
    else:
        assert counter not in updated
    saves.save(net, "p")
    assert path.read_bytes().decode("utf-8") == updated
    if newline == "\r\n":
        assert "\r\r\n" not in updated
        assert "\n" not in updated.replace("\r\n", "")


def test_the_map_shows_actual_function_states_and_escapes_names(project):
    net, folder = project
    saves.save(net, "p")
    image = (folder / save_readme.CARD).read_text(encoding="utf-8")
    svg = ET.fromstring(image)
    assert "1 / 2 functions matched (50.0%)" in image
    assert "open&lt;&amp;" in image and "gone" not in image
    assert "nds" in image
    tiles = svg.findall(".//{*}g/{*}g")
    assert len(tiles) == 4
    assert "set-aside" in image


def test_an_empty_project_and_a_large_map_have_valid_bounded_images(project):
    net, folder = project
    with net.store.tx() as db:
        db.execute("DELETE FROM functions")
    saves.save(net, "p")
    image = (folder / save_readme.CARD).read_text(encoding="utf-8")
    assert "0 / 0 functions matched (0.0%)" in image
    ET.fromstring(image)
    states = [("name", "matched"), ("other", "open")] * save_readme.MAX_TILES
    image = save_readme._card(states, Counter(state for _, state in states), len(states), 50)
    svg = ET.fromstring(image)
    assert len(svg.findall(".//{*}g/{*}g")) == save_readme.MAX_TILES
    assert "2 function(s) per tile" in image


def test_incomplete_tags_do_not_swallow_project_notes(project):
    net, folder = project
    folder.mkdir()
    original = "# My guide\n<!-- decompdecomp:progress:start -->\nMy notes must survive.\n"
    path = folder / "README.md"
    path.write_text(original, encoding="utf-8")
    saves.save(net, "p")
    assert path.read_text(encoding="utf-8").startswith(original)


def test_a_rom_save_updates_tagged_compiler_details_and_preserves_notes(project, monkeypatch):
    net, folder = project
    cfg = {"platform": "n64", "compiler": {"toolchain": "original-compiler"}}
    monkeypatch.setattr(net, "is_rom", lambda proj: True)
    monkeypatch.setattr(net, "cfg", lambda proj: cfg)
    monkeypatch.setattr(net, "_unit_contexts", lambda pid: set())
    monkeypatch.setattr(net, "_context", lambda pid, unit: {"header": "/* Shared declarations */"})
    with net.store.tx() as db:
        db.execute("UPDATE functions SET matched_source='void matched(void) {}' WHERE name='matched'")
    saves.save(net, "p")
    path = folder / "README.md"
    first = path.read_text(encoding="utf-8")
    assert "**Compiler:** original-compiler" in first
    assert "**Progress:** 1 matching function(s), 0 best attempt(s)" in first
    assert "src/<function>.c" in first and "decompdecomp.json" in first
    path.write_text(first + "\n## My research\nKeep this.\n", encoding="utf-8")
    cfg["compiler"]["toolchain"] = "another-compiler"
    saves.save(net, "p")
    updated = path.read_text(encoding="utf-8")
    assert "**Compiler:** another-compiler" in updated and "original-compiler" not in updated
    assert updated.endswith("\n## My research\nKeep this.\n")


def test_large_progress_map_preserves_order_and_bounds_native_row_handoffs(project, monkeypatch):
    net, folder = project
    store = net.project_store(1)
    with store.tx() as db:
        db.execute("DELETE FROM functions")
        for index in reversed(range(513)):
            # Tied addresses, empty units, Unicode/HTML and a zero score exercise
            # ordering and state precedence across packet boundaries.
            db.execute("""INSERT INTO functions(project_id,name,vram,unit,status,best_score,meta)
                VALUES(1,?,?,?,?,?,?)""", (f"f{index:04d}<&é", index // 8,
                '' if index % 2 else 'unit',
                'matched' if index % 4 == 0 else 'asm' if index % 4 == 1 else 'open',
                0 if index % 4 == 2 else None,
                '{"set_aside":"library"}' if index == 0 else '{}'))
        db.execute("""INSERT INTO functions(project_id,name,status,meta)
            VALUES(1,'gone','matched','{"gone":true}')""")
    expected = []
    for group in range(65):
        indices = range(group * 8, min(group * 8 + 8, 513))
        for index in sorted(indices, key=lambda i: (i % 2 == 0, i)):
            state = 'aside' if index == 0 or index % 4 == 1 else (
                'matched' if index % 4 == 0 else 'attempt' if index % 4 == 2 else 'open')
            expected.append((f"f{index:04d}<&é", state, '' if index % 2 else 'unit', 0))
    returned = []
    original = store.all
    def read(sql, *args):
        rows = original(sql, *args)
        if 'json_group_array(json_array(ordinal,name,state,unit,size))' in sql:
            returned.append(len(rows))
        return rows
    monkeypatch.setattr(store, 'all', read)
    captured = []
    original_card = save_readme._card
    def card(states, *args, **kwargs):
        captured.extend(states)
        return original_card(states, *args, **kwargs)
    monkeypatch.setattr(save_readme, '_card', card)
    folder.mkdir()
    save_readme.update(net, net._project('p'), folder, '# Guide\n', 0)
    assert captured == expected
    assert max(returned) <= 5  # 513 functions fit in five bounded native packets.
    svg = ET.fromstring((folder / save_readme.CARD).read_text())
    assert len(svg.findall('.//{*}g/{*}g')) == 2  # 'unit' and '(unassigned)' tiles
    assert 'gone' not in (folder / save_readme.CARD).read_text()


def test_treemap_groups_by_directory_and_sizes_by_bytes(project):
    net, folder = project
    with net.store.tx() as db:
        db.execute("DELETE FROM functions")
        for name, unit, size, status, score in [
            ("hud_draw", "src/round/round_hud.c", 4096, "matched", None),
            ("hud_init", "src/round/round_hud.c", 2048, "matched", None),
            ("turn_step", "src/round/turn.c", 3072, "open", 120),
            ("menu_open", "src/menu/main_menu.c", 1024, "open", None),
        ]:
            db.execute(
                "INSERT INTO functions(project_id,name,unit,size,n_insns,status,best_score,meta) VALUES(1,?,?,?,?,?,?,?)",
                (name, unit, size, size // 4, status, score, "{}"),
            )
    saves.save(net, "p")
    image = (folder / save_readme.CARD).read_text(encoding="utf-8")
    svg = ET.fromstring(image)
    assert "Project" in image
    assert "6,144 / 10,240 bytes" in image
    assert "src/round · 9.0 KB" in image
    assert "src/menu" in image
    assert "round_hud" in image
    tiles = svg.findall(".//{*}g/{*}g")
    assert len(tiles) == 3  # round_hud.c, turn.c, main_menu.c
    grid = (folder / save_readme.GRID_CARD).read_text(encoding="utf-8")
    grid_svg = ET.fromstring(grid)
    assert "Function map: up to 1 function(s) per tile" in grid
    assert len(grid_svg.findall(".//{*}g/{*}g")) == 4
    readme = (folder / "README.md").read_text(encoding="utf-8")
    assert save_readme.CARD in readme and save_readme.GRID_CARD in readme


def test_a_rebuildable_repository_root_readme_shows_the_progress_map_and_compiler(project):
    """The root README is what visitors see: it carries the details, counts and map of progress/ and stays current."""
    net, folder = project
    root = folder.parent
    (root / "build.json").write_text("{}")
    (root / "README.md").write_text("# Project\n\nBuild it with build.py.\n", encoding="utf-8")
    saves.save(net, "p")
    text = (root / "README.md").read_text(encoding="utf-8")
    assert text.startswith("# Project\n") and "Build it with build.py." in text
    assert "progress/decompdecomp-progress.svg" in text and "**Compiler:**" in text
    assert "1 / 2 functions (50.0%)" in text
    assert "## Porting progress" in text and "Compiles for a PC" in text and text.count("decompdecomp:port:start") == 1
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='matched' WHERE name='open<&'")
    saves.save(net, "p")
    updated = (root / "README.md").read_text(encoding="utf-8")
    assert "2 / 2 functions (100.0%)" in updated and "50.0%" not in updated
    assert updated.count("decompdecomp:port:start") == 1
    assert updated.count("decompdecomp:visuals:start") == 1 and "Build it with build.py." in updated


def test_the_readme_checklist_skips_the_rest_of_the_port_report(project, monkeypatch):
    """A save may write the README under the project's lock: its porting section builds only the four steps, never
    the full report (calls, recompile, behaviour, the whole image), which held a game's lock for over a minute."""
    from decompnet.port import readiness
    net, folder = project
    root = folder.parent
    (root / "build.json").write_text("{}")
    (root / "README.md").write_text("# Project\n", encoding="utf-8")
    full = readiness.readiness(net, "p")
    lean = readiness.checklist(net, "p")
    assert {k: full[k] for k in ("mode", "code", "pc", "link", "assets", "runtimes")} == lean
    assert readiness.steps_done(lean) == readiness.steps_done(full)

    def refuse(*args, **kwargs):
        raise AssertionError("the README built the full port report")
    for name in ("_calls", "_recomp", "_behaviour", "_pictures", "_rom_data", "_state", "_sound", "_playthrough"):
        monkeypatch.setattr(readiness, name, refuse)
    saves.save(net, "p")
    assert "## Porting progress" in (root / "README.md").read_text(encoding="utf-8")


def test_archived_functions_leave_the_readme_counts_like_the_database():
    """An archived padding entry (gone) stays in the layout but not in the README's counts: the layout counted it
    as set aside (88) while save_readme.update's IN_BUILD query didn't (87), so the README flipped between them."""
    import json

    from decompnet.app import saves
    layout = [{"name": "f", "status": "open"}, {"name": "asm_a", "status": "asm"},
              {"name": "pad_1", "status": "asm", "gone": True}]
    manifest = {"layout": layout, "functions": {"f": {"matched_by": "x"}}}
    states = saves._readme_key(manifest)[3]
    assert states == (("f", "matched"), ("asm_a", "aside"))
    assert saves._gone({"meta": json.dumps({"gone": True})})
    assert not saves._gone({"meta": json.dumps({"asm_code": "gone missing"})})
    assert not saves._gone({"meta": None}) and not saves._gone({"meta": "not json gone"})


def test_a_save_never_makes_the_porting_section_itself(project, monkeypatch):
    """A save writes the README under the project's lock: the porting section is made on its own thread and written
    by a later save. The README keeps the section it has meanwhile."""
    net, folder = project
    root = folder.parent
    (root / "build.json").write_text("{}")
    (root / "README.md").write_text("# Project\n", encoding="utf-8")
    started = []
    monkeypatch.setattr(save_readme, "_start", started.append)
    saves.save(net, "p")
    assert len(started) == 1 and "## Porting progress" not in (root / "README.md").read_text(encoding="utf-8")
    saves.save(net, "p")
    assert len(started) == 1  # (one at a time)
    started[0]()  # the thread finishes
    saves.save(net, "p")
    assert "## Porting progress" in (root / "README.md").read_text(encoding="utf-8") and len(started) == 1
