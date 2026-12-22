"""The GUI's own logic, run in node against a stand-in for the page (tests/gui_polls.js): no browser needed."""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

NODE = shutil.which("node")
GUI_TIMEOUT_SECONDS = 60


def test_the_game_picker_stays_above_existing_project_cards():
    """Returning users need to see the new game's details without scrolling past their projects."""
    static = Path(__file__).resolve().parent.parent / "src" / "decompnet" / "app" / "static"
    html = (static / "index.html").read_text(encoding="utf-8")
    home = html.split('<main id="home"', 1)[1].split('</main>', 1)[0]
    assert home.index('class="hero"') < home.index('id="recent"')
    css = (static / "app.css").read_text(encoding="utf-8")
    for selector, declarations in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        if "#recent" in selector or ".hero" in selector:
            assert not re.search(r"(?:^|;)\s*order\s*:", declarations), selector


def test_local_matching_owns_search_tools_and_settings_keeps_configuration():
    static = Path(__file__).resolve().parent.parent / "src" / "decompnet" / "app" / "static"
    html = (static / "index.html").read_text(encoding="utf-8")
    assert '<a data-ptab="matching">Local Matching</a>' in html
    matching, settings = html.split('data-pane="matching"', 1)[1].split('data-pane="settings"', 1)
    for panel in ["deepSweepPanel", "crossGamePanel"]:
        assert f'id="{panel}"' in matching
        assert f'id="{panel}"' not in settings
        assert html.count(f'id="{panel}"') == 1
    variants = html.split('data-pane="variants"', 1)[1].split('</section>\n\n', 1)[0]
    assert 'id="releasePanel"' in variants and 'id="releasePanel"' not in settings
    steering = (static / "js" / "project-settings.js").read_text(encoding="utf-8")
    settings_render = steering.split("async function renderProjectSettings(", 1)[1].split("function renderScope(", 1)[0]
    assert "renderDeepSweep()" not in settings_render
    if NODE is None:
        pytest.skip("needs node to run the GUI's scripts")
    subprocess.run([NODE, str(Path(__file__).with_name("gui_local_matching.js"))], check=True,
                   capture_output=True, text=True, encoding="utf-8", timeout=GUI_TIMEOUT_SECONDS)


def test_local_search_options_preserve_edits_and_focus_in_the_shared_drawer():
    if NODE is None:
        pytest.skip("needs node to run the GUI's scripts")
    subprocess.run([NODE, str(Path(__file__).with_name("gui_local_matching_options.js"))], check=True,
                   capture_output=True, text=True, encoding="utf-8", timeout=GUI_TIMEOUT_SECONDS)


def test_a_long_target_assembly_line_scrolls_inside_its_column():
    """#292: the target assembly column took its width from its longest line (a grid track's default minimum is its
    content's), squishing the C beside it until it was unreadable. Both columns share the drawer's width now, and the
    assembly scrolls sideways in its own box like the C does."""
    static = Path(__file__).resolve().parent.parent / "src" / "decompnet" / "app" / "static"
    css = (static / "app.css").read_text(encoding="utf-8")
    rules = list(re.findall(r"([^{}]+)\{([^{}]*)\}", css))
    tracks = [re.search(r"grid-template-columns\s*:\s*([^;]+)", body).group(1)
              for selector, body in rules if ".code-cols" in selector and "grid-template-columns" in body]
    assert tracks, "app.css sets no .code-cols columns"
    for value in tracks:  # the two side by side, and the one on a narrow screen
        assert all(track.startswith("minmax(0,") for track in re.findall(r"minmax\([^)]*\)|\S+", value)), value
    item = next(body for selector, body in rules if selector.strip() == ".code-cols > *")
    assert re.search(r"(?:^|;)\s*min-width\s*:\s*0(?:px)?\s*;", item), item
    code = next(body for selector, body in rules if selector.strip() == ".code")
    assert re.search(r"(?:^|;)\s*overflow(?:-x)?\s*:\s*auto\s*;", code), code


def test_foreground_progress_covers_delayed_starts_and_clears_on_every_outcome():
    if NODE is None:
        pytest.skip("needs node to run the GUI's scripts")
    subprocess.run([NODE, str(Path(__file__).with_name("gui_progress.js"))], check=True,
                   capture_output=True, text=True, encoding="utf-8", timeout=GUI_TIMEOUT_SECONDS)


def test_log_boxes_colour_lines_like_a_terminal_without_changing_their_text():
    if NODE is None:
        pytest.skip("needs node to run the GUI's scripts")
    subprocess.run([NODE, str(Path(__file__).with_name("gui_joblog.js"))], check=True,
                   capture_output=True, text=True, encoding="utf-8", timeout=GUI_TIMEOUT_SECONDS)


def test_saved_project_dialog_preserves_state_and_cancels_pending_requests():
    if NODE is None:
        pytest.skip("needs node to run the GUI's scripts")
    subprocess.run([NODE, str(Path(__file__).with_name("gui_restore.js"))], check=True,
                   capture_output=True, text=True, encoding="utf-8", timeout=GUI_TIMEOUT_SECONDS)


def test_the_home_screen_picks_games_from_the_rom_library_or_sets_it_up():
    """No ROM library yet: the home screen's button sets one up; then it lists the games as a job with Stop, and a
    game's Start opens the path import with that file."""
    if NODE is None:
        pytest.skip("needs node to run the GUI's scripts")
    subprocess.run([NODE, str(Path(__file__).with_name("gui_rom_library_pick.js"))], check=True,
                   capture_output=True, text=True, encoding="utf-8", timeout=GUI_TIMEOUT_SECONDS)


def test_a_removed_compiler_range_can_be_reverted_where_it_was_listed():
    """The Remove button left no way back; the part stays greyed in the list with a Revert that adds the same range,
    compiler and flags again, and says the functions it reopened stay open for agents."""
    if NODE is None:
        pytest.skip("needs node to run the GUI's scripts")
    subprocess.run([NODE, str(Path(__file__).with_name("gui_compiler.js"))], check=True,
                   capture_output=True, text=True, encoding="utf-8", timeout=GUI_TIMEOUT_SECONDS)


def test_a_projects_header_shows_the_compiler_name_its_overview_gives():
    """A PC project's header read "CodeWarrior MSVC/14.16": the chip shows the overview's compiler_label, so a PC
    game's names its Visual C++ and a DS game's its CodeWarrior, as their consoles name them."""
    if NODE is None:
        pytest.skip("needs node to run the GUI's scripts")
    subprocess.run([NODE, str(Path(__file__).with_name("gui_header.js"))], check=True,
                   capture_output=True, text=True, encoding='utf-8', timeout=GUI_TIMEOUT_SECONDS)


def test_launcher_keeps_single_and_multiple_model_modes_for_every_provider():
    if NODE is None:
        pytest.skip("needs node to run the GUI's scripts")
    subprocess.run([NODE, str(Path(__file__).with_name("gui_launcher.js"))], check=True,
                   capture_output=True, text=True, encoding='utf-8', timeout=GUI_TIMEOUT_SECONDS)


def test_a_big_games_map_redraws_what_changed_and_polls_dont_pile_up():
    """A poll that brought one better score redrew all of a big game's map (28,900 cells), and every frame of the
    working functions' pulse copied the whole canvas; the project list's asks piled up behind a slow one, and the live
    poll went on in a minimised window. The compiler answer says a project without a map has none, and not that it
    reads MIPS code only. The map's hover tip says a function compiled with no best was tried, not "not started", and
    that one set aside is (tests/gui_map.js)."""
    if NODE is None:
        pytest.skip("needs node to run the GUI's scripts")
    subprocess.run([NODE, str(Path(__file__).with_name("gui_map.js"))], check=True,
                   capture_output=True, text=True, encoding='utf-8', timeout=GUI_TIMEOUT_SECONDS)


def test_deep_permuter_results_and_navigation():
    """The function drawer's Deep permuter tab (upstream's deep-permuter.js): its scores, gain, progress and chart, a
    stopped search's state, and an old function's search never painting another function's tab."""
    if NODE is None:
        pytest.skip("needs node to run the GUI's scripts")
    subprocess.run([NODE, str(Path(__file__).with_name("gui_deep_permuter.js"))], check=True,
                   capture_output=True, text=True, timeout=GUI_TIMEOUT_SECONDS)


def test_the_function_view_opens_on_best_and_switches_to_latest_after_a_manual_compile():
    """A DS game's function drawer had no latest/best switch: every fork's function was hidden from it. It shows
    wherever a best attempt differs from the source now, opens on the best (what someone fixing a function builds
    on), and switches to the source now after their own compile (tests/gui_function.js)."""
    if NODE is None:
        pytest.skip("needs node to run the GUI's scripts")
    subprocess.run([NODE, str(Path(__file__).with_name("gui_function.js"))], check=True,
                   capture_output=True, text=True, encoding='utf-8', timeout=GUI_TIMEOUT_SECONDS)


@pytest.fixture(scope="module")
def gui():
    if NODE is None:
        pytest.skip("needs node to run the GUI's scripts")
    from decompnet import consoles
    env = {**os.environ, 'GUI_CONSOLES':json.dumps([console.describe() for console in consoles.CONSOLES])}
    out = subprocess.run([NODE, str(Path(__file__).with_name("gui_polls.js"))], capture_output=True, text=True, encoding="utf-8",
                         timeout=GUI_TIMEOUT_SECONDS, check=True, env=env)
    result = json.loads(out.stdout)
    assert result["errors"] == []
    return result


def test_a_project_whose_folder_is_missing_says_so_and_can_be_removed(gui):
    """A project the user deleted from disk used to have no way to its Settings: its home card now says the folder is
    missing and removes its database records (never a folder that isn't there) after a confirmation."""
    missing = gui["checks"]["missingProject"]
    assert 'data-remove-project="gone"' in missing["html"] and "Gone &lt;Game&gt;" in missing["html"]
    assert "folder is missing" in missing["html"]
    assert missing["title"] == "Remove project" and "Gone &lt;Game&gt;" in missing["text"] and "records" in missing["text"]
    assert missing["calls"][0] == ["/api/delete", {"method": "POST", "body": {"slug": "gone"}}]
    assert ["home"] in missing["calls"] and ["nav"] in missing["calls"]
    assert missing["notes"] == ["Project removed from decompdecomp."]


def test_a_ds_rom_is_told_by_its_header_as_the_server_tells_it(gui):
    nds = gui["checks"]["nds"]
    assert nds["good"] == ["nds", "ADQE", "DEMOQUESTDS"]
    assert nds["broken"] is None and "checksum" in nds["said"]
    xbox = gui["checks"]["xbox"]
    assert xbox["good"] == ["xbox", "Xbox program (XBE)"] and xbox["misaligned"] is None
    assert xbox["iso"] == xbox["dump"] == "xbox" and xbox["plain"] is None
    assert xbox["x360"] == ["xbox360", "Xbox 360 program (XEX2)"]
    assert "doesn't look like an XEX2" in xbox["x360bad"]
    assert gui["checks"]["x360Drop"] == ["xbox360", ["game.functions.jsonl"]]


def test_a_ps3_program_is_taken_and_its_encrypted_eboot_says_what_to_do(gui):
    ps3 = gui["checks"]["ps3"]
    assert ps3["good"] == ["ps3", "ELF program", 0x13000] and ps3["self"] is None
    assert "SELF" in ps3["said"] and "decrypt your own copy" in ps3["said"] and "EBOOT.ELF" in ps3["said"]


def test_a_gba_rom_is_told_by_its_header_as_the_server_tells_it(gui):
    gba = gui["checks"]["gba"]
    assert gba["good"] == ["gba", "ADQE", "DEMOQUEST"]
    assert gba["broken"] is None and "Game Boy Advance" in gba["said"]


def test_an_effort_goes_only_to_an_agent_that_offers_it(gui):
    assert gui["checks"]["efforts"] == ["opus#xhigh", "deepseek/v4", "m"]


def test_opening_another_project_shows_nothing_from_before(gui):
    """Two games with agents at work: opening the second one flooded it with notifications. The first game's poll,
    slow under load, kept the second one's first poll from running, and its next poll took the last 60 events as
    new. A project's poll toasts nothing now: news is the notification centre's, which starts where the feed was
    when the window opened, so the 60 old matches never show."""
    assert gui["toasts"] == []
    assert len(gui["notes"]) == 2  # only the news below


def test_the_notification_centre_tells_each_projects_news_in_one_line_per_burst(gui):
    """One feed for the whole app: the project's name, the agent and what happened; 14 matches in a row are one line
    that counts up ("+13 more matches"), and another project's paused helper is a line of its own."""
    matches, paused = gui["notes"]
    assert matches.startswith("Ridge Racer V") and "claude-2 matched func_200" in matches and "+13 more matches" in matches
    assert paused.startswith("Demo Quest 64") and "claude-1 paused: the provider is out of credit" in paused
    assert gui["unread"] == 2


def test_fork_and_join_say_what_is_wrong_before_anything_starts(gui):
    """A fork of "hello" reached git, and a join with the link "hello" showed an empty box: the page checks the
    shapes the app accepts first, says what's wrong in a sentence, and keeps the button off until it's right."""
    empty, word, ssh, other_host, github, gitlab = gui["checks"]["repo"]
    assert github == gitlab == ""
    assert "https://github.com/owner/repo" in word and "https address" in ssh and "GitHub, GitLab, Codeberg" in other_host
    assert empty and "Username" not in word
    bad_link, invite, bare_room = gui["checks"]["invite"]
    assert bad_link.startswith("That isn't an invite link") and invite == bare_room == ""
    no_copy, bad_name, ready = gui["checks"]["join"]
    assert "copy of the game" in no_copy and "letters, digits" in bad_name and ready == ""


def test_the_autopilots_run_and_its_summary_are_one_notification(gui):
    """The autopilot's matches and its summary ("20 of 95 functions matched from machine drafts") were two lines saying
    the same thing. The summary ends the run's line; an agent's match after it is a line of its own."""
    run, agent, alone = gui["checks"]["autopilot"]
    assert run == "Autopilot: 2 of 95 functions matched from machine drafts"
    assert agent == "claude-1 matched func_3" and alone.startswith("Autopilot: 0 of 1")


def test_stopped_helpers_claims_do_not_read_as_agents_working(gui):
    """#99: the permuter claims a function for half an hour and its claim outlives the helper and a restart, so the
    header still said "1 agent working" with every helper stopped. The app's own workers (the permuter, the
    autopilot, decompdecomp, and a room host's) aren't agents anyone started; another computer's helper still is."""
    agents = gui["checks"]["agents"]
    assert agents["ownOnly"] == agents["nameless"] == 0
    assert agents["outside"] == 1


def test_a_helper_going_between_waiting_and_working_does_not_reorder_the_rows(gui):
    """#99: with four API helpers on one project the rows jumped every time one went from waiting to working (or
    back), so following one agent with the eye was impossible. Live helpers keep their name order; only starting or
    stopping one moves it, and decompiling helpers still come before polishing ones."""
    agents = gui["checks"]["agents"]
    assert agents["flipped"] == agents["again"] == ["alpha", "beta"]
    assert agents["rows"] == ["working-one", "stopped-one", "polishing", "paused-one"]


def test_searching_functions_looks_at_names_and_addresses_before_the_segment(gui):
    """Searching "ma" listed every function of the segment "main". A ROM's segment counts only when no name or address
    has the text; a fork's source file is shown in the list, so it always counts there."""
    rom_ma, fork_main, _, nothing, folder, filed, unfiled = gui["checks"]["search"]
    assert rom_ma == ["main_loop"]
    assert fork_main == ["func_80000400", "lerp", "main_loop"] and nothing == []
    # a ROM function filed in a folder shows, and is found by, its exported file, as a fork's does
    assert folder == ["play_sfx"]
    assert "src/audio/sfx/play_sfx.c" in filed and "80000700" in filed.upper()
    assert "src/" not in unfiled


def test_the_project_can_choose_which_functions_helpers_take_first(gui):
    """#205: the owner's order is a select beside the instructions, saved to the project; a refused save puts the
    server's value back instead of leaving the page showing an order that isn't in force."""
    static = Path(__file__).resolve().parent.parent / "src" / "decompnet" / "app" / "static"
    html = (static / "index.html").read_text(encoding="utf-8")
    for value, label in [("", "Default"), ("easiest", "Smallest first"), ("hardest", "Largest first"),
                         ("closest", "Closest to matching first"), ("untried", "Not yet tried first")]:
        assert f'<option value="{value}">{label}' in html, value
    order = gui["checks"]["claimOrder"]
    assert order["saved"] == {"url": "/api/claim-order", "body": {"slug": "a", "order": "untried"},
                              "value": "untried"}
    assert order["reverted"] == "untried" and "nobody has tried yet" in order["text"]
    assert any("read-only" in note for note in order["notes"])


def test_the_theme_button_goes_round_system_light_and_dark(gui):
    """The sidebar's button only flipped light and dark: once pressed, the system's choice was gone for good."""
    assert gui["checks"]["themes"] == ["light", "dark", ""]
    assert gui["checks"]["systemThemes"] == ["", "light", "dark", ""]


def test_model_advice_is_dismissed_by_model_for_a_day_and_stays_hidden_as_its_counts_move(gui):
    """#131: the advice box came back on every poll, with every model's paragraph, and pushed the helpers off the
    screen. Its close button remembers the models it dismissed for that project: their advice stays away while its
    live counts change, another model's advice still shows, another project has its own dismissals, and after a day
    the advice may show again."""
    advice = gui["checks"]["advice"]
    assert advice["shown"]["hidden"] is False and "100 compiles" in advice["shown"]["text"]
    assert advice["dismissed"]["hidden"] is True
    assert list(advice["dismissed"]["stored"]) == ["model-a"]
    assert isinstance(advice["dismissed"]["stored"]["model-a"], (int, float))
    assert advice["sameModel"] == {"hidden": True, "text": ""}
    assert advice["otherProject"]["hidden"] is False and "900 compiles" in advice["otherProject"]["text"]
    assert advice["otherModel"]["hidden"] is False and "stronger model" in advice["otherModel"]["text"]
    assert advice["expired"]["hidden"] is False and "900 compiles" in advice["expired"]["text"]


def test_an_unknown_compiler_says_the_project_was_made_with_another_tool(gui):
    """#118: a project from another tool names a compiler decompdecomp doesn't have. The banner called it a compiler
    with no build for this computer; it says what it is and where to pick one decompdecomp has."""
    said = gui["checks"]["unknownCompiler"]
    assert said["hidden"] is False and said["className"] == "notice bad"
    assert "msvcxx-x86_64 isn't a compiler decompdecomp has" in said["text"] and "another tool" in said["text"]
    assert "Settings" in said["text"] and "no build for this computer" not in said["text"]


def test_the_drop_zone_takes_playstation_programs_and_leaves_a_discs_console_to_its_system_cnf(gui):
    """A PS-X EXE is the PS1's; a disc image could be any PlayStation's until the server reads it."""
    assert gui["checks"]["dropped"] == ["ps", "playstation", "PlayStation 1, 2 or PSP", None]


def test_the_drop_zone_tells_psp_games_from_the_ps2s_and_says_what_to_do_with_what_it_cant_read(gui):
    """A PSP's UMD image starts like a PS2 disc and its programs are MIPS ELFs like the PS2's, and a .cso starts with
    CISO like a compressed GameCube disc: the drop zone reads further, so a PSP game isn't taken for another
    console's. A .cso is a PlayStation disc whose console the server reads inside it; a .zso or an EBOOT.PBP (not
    readable yet) says what to drop instead."""
    psp = gui["checks"]["psp"]
    # a UMD image, a PS2 disc, a GameCube CISO, a .cso, a PRX module, an Allegrex program, a PS2 program
    assert psp["platforms"] == ["psp", "playstation", "gcwii", "playstation", "psp", "psp", "ps2"]
    assert psp["cso"] == "CSO disc image"
    zso, pbp = psp["said"]
    assert "ZSO" in zso and "decompress it to .iso" in zso
    assert "EBOOT.PBP" in pbp and "encrypted" in pbp and ".iso" in pbp
    assert psp["name"] == "PlayStation 1, 2 or PSP"


def test_the_drop_zone_takes_64_bit_programs_and_tells_arm_and_dos_ones_apart(gui):
    """It said "a 64-bit or non-x86 Windows program (or a DOS one)" for all three: it says which, before uploading
    hundreds of megabytes the import would refuse. 64-bit games start now: a 64-bit program is the PC console's,
    its entry above 4 GB shown whole, offered the pack of 2017's 64-bit compiler (the server's pack_x64)."""
    x64, arm, x86, dos, damaged = gui["checks"]["windows"]
    assert x64[0] == "win32" and x64[2] == ["64-bit Windows program (.exe)", "0x140001000", "msvc2015", "msvc2015",
                                                "x64"]
    assert arm[0] is None and "ARM" in arm[1] and "32-bit or 64-bit x86" in arm[1]
    assert x86[0] == "win32"  # a 32-bit x86 one is the PC console's (notSupported is asked only otherwise)
    assert dos[0] is None and "DOS program" in dos[1]
    assert damaged[0] is None and "header is damaged" in damaged[1]


def test_each_computer_in_a_room_has_one_colour_on_every_screen(gui):
    """In a room, every agent's name had the same look whoever ran it. Each computer has a colour now, the same on
    the host's screen and every guest's: the host's first, then the members in the order they joined."""
    c = gui["checks"]["computers"]
    # the host's, alex's, kim's own (kim's screen), the autopilot (none), the host's with a dot in its model's name
    assert c["guest"] == [0, 1, 2, None, 0]
    assert c["host"] == [0, 1, 2, 0]  # the same colours on the host's screen
    assert c["alone"] is None  # no room, no colours


def test_polish_is_offered_once_half_the_games_own_code_matches(gui):
    """An Xbox game had all 33 of its own functions matched and no Polish to choose: the launcher weighed them against
    all 274, its 241 set-aside ones (library code, assembly) included, which the header leaves out."""
    assert gui["checks"]["polish"] == [True, False, False, False]


def test_the_import_offers_every_compiler_of_the_games_console(gui):
    """The import's compiler test can only try what's installed: a game linked by CodeWarrior was guessed right only
    because its GCC was there. The import offers the console's missing compilers, every PlayStation's for a disc."""
    assert gui["checks"]["missing"] == [["ee-gcc-2.96", "mwcps2-3.0.1"], 3, 0]


def test_helper_cards_show_polished_counts_separately_from_matches(gui):
    assert gui["checks"]["helperResults"] == ['<b class="ok">2 polished</b>', '<b class="ok">0 polished</b>',
                                               '<b class="ok">9 matched</b> · <span title="Distinct functions where this agent beat the previous best matching score. Includes matches; repeated improvements to the same function count once. An initial candidate must improve on 0%.">4 improved</span>']


def test_public_project_settings_show_compiler_and_per_file_flags(gui):
    facts, rom, missing = gui["checks"]["projectCompiler"]
    assert ["Compiler (declared)", "IDO 5.3"] in facts
    assert ["OPT_FLAGS (declared)", "-O2"] in facts
    assert ["Per-file flags (declared)", "src/audio/%.o: OPT_FLAGS = -O3"] in facts
    assert ["Compiler settings read from", "Makefile. Declared settings"] in facts
    assert rom == missing == []
def test_a_dropped_pc_game_is_offered_the_visual_cpp_pack_its_program_names(gui):
    """A game of 2005-2010 was offered the 6.0-7.1 pack, and its import then asked for 2005-2010's: the drop reads the
    Rich header (or the linker's version) as the import does, and offers the pack the import will build with."""
    from decompnet.consoles.pc import scratch

    packs = gui["checks"]["pcPack"]
    for head, pack, offered, target in packs:
        built = scratch.describe(bytes.fromhex(head))
        assert pack == offered == scratch.compiler_pack(built.pack_version), (head, built)
        assert target == "x86" and built.machine == scratch.X86
    assert [p for _, p, _, _ in packs] == ["msvc2005", "msvc", "msvc", "msvc2005", "msvc2005", "msvc",
                                          "msvc2015", "msvc2015", "msvc2005", "msvc2015", "msvc2015"]


def test_the_drop_zone_knows_the_visual_cpp_ids_the_import_knows():
    """home.js reads a dropped program's Rich header for the pack to offer (pcPack): its ids are scratch's."""
    from decompnet.consoles.pc import scratch

    text = (Path(__file__).resolve().parent.parent / "src" / "decompnet" / "app" / "static" / "js" / "home.js").read_text()
    table = re.search(r"const RICH_COMPILERS = \{(.*?)\};", text, re.S).group(1)
    js = {v: {i for lo, hi in re.findall(r"\[(0x[0-9a-f]+), (0x[0-9a-f]+)\]", ranges) for i in range(int(lo, 16),
                                                                                                    int(hi, 16))}
          for v, ranges in re.findall(r'"([\d.]+)": (\[\[.*?\]\])', table)}
    assert js == {v: {*compilers, *glued} for v, compilers, glued in scratch.RICH_COMPILERS}
    linkers = re.search(r"const RICH_LINKERS = \[(.*?)\];", text, re.S).group(1)
    assert {int(x, 16) for x in re.findall(r"0x[0-9a-f]+", linkers)} == scratch.RICH_LINKERS


def test_grouped_name_hints_and_rename_refresh():
    if NODE is None:
        pytest.skip("needs node to run the GUI's scripts")
    subprocess.run([NODE, str(Path(__file__).with_name("gui_name_hints.js"))], check=True,
                   capture_output=True, text=True, encoding="utf-8", timeout=GUI_TIMEOUT_SECONDS)


def test_work_selection_keeps_zero_and_blank_distinct_and_validates_the_threshold(gui):
    assert gui["checks"]["selection"] == [
        {"strategy": "hardest", "match_below": 80}, {"strategy": "untried", "match_below": None}, True, True]


def test_transfer_results_filter_successes_and_explain_mismatch_scores():
    if NODE is None:
        pytest.skip('needs node to run GUI scripts')
    subprocess.run([NODE, str(Path(__file__).with_name('gui_transfers.js'))], check=True,
                   capture_output=True, text=True, encoding="utf-8", timeout=GUI_TIMEOUT_SECONDS)


def test_work_selection_attempt_cap_is_optional_and_requires_whole_number(gui):
    assert gui["checks"]["selectionStall"] == [
        {"strategy": "", "match_below": None, "stall_compiles": 30},
        {"strategy": "", "match_below": None}, True, True]
    assert gui["checks"]["selectionCap"] == [{"strategy": "hardest", "match_below": None, "max_tries": 12}, True, True]


def test_local_importer_groups_searches_and_preserves_filtered_selection():
    if NODE is None:
        pytest.skip('needs node to run GUI scripts')
    subprocess.run([NODE, str(Path(__file__).with_name('gui_local_import.js'))], check=True,
                   capture_output=True, text=True, encoding="utf-8", timeout=GUI_TIMEOUT_SECONDS)


def test_agent_cards_sort_metrics_and_handle_unavailable_rates(gui):
    cards = gui['checks']['agentCards']
    assert cards['sorts'] == [['b', 'a', 'c'], ['a', 'b', 'c'], ['a', 'b', 'c'],
                              ['b', 'c', 'a'], ['b', 'a', 'c']]
    assert cards['elapsed'] == 300 and cards['stopped'] == 0
    assert cards['rate'] == 5000 and cards['empty'] is None
    assert 'since latest start' in cards['html']
    assert 'matched' in cards['html'] and 'improved' in cards['html']
    assert cards['least']


def test_token_breakdown_distinguishes_cache_and_missing_usage():
    if NODE is None:
        pytest.skip('needs node')
    source = (Path(__file__).parents[1] / 'src/decompnet/app/static/js/agents.js').read_text()
    function = source[source.index('function tokenBreakdown('):source.index('async function renderCosts(')]
    script = function + "\nconst assert=require('node:assert/strict');\n" + "assert.match(tokenBreakdown({input_tokens:1000,cache_read_tokens:9000,output_tokens:500}), /1.0k uncached input.*9.0k cache reads.*0.5k output/);\nassert.equal(tokenBreakdown({}), 'Token breakdown unavailable');"
    subprocess.run([NODE, '-e', script], check=True, capture_output=True, text=True, timeout=GUI_TIMEOUT_SECONDS)


def test_compiler_results_apply_selected_profile_and_guard_function():
    if NODE is None:
        pytest.skip('needs node to run GUI scripts')
    subprocess.run([NODE, str(Path(__file__).with_name('gui_compiler_results.js'))], check=True,
                   capture_output=True, text=True, encoding="utf-8", timeout=GUI_TIMEOUT_SECONDS)


def test_linux_vm_setup_shows_readiness_and_uses_progress():
    if NODE is None:
        pytest.skip('needs node to run GUI scripts')
    subprocess.run([NODE, str(Path(__file__).with_name('gui_linuxvm.js'))], check=True,
                   capture_output=True, text=True, encoding='utf-8', timeout=GUI_TIMEOUT_SECONDS)


def test_compiler_summary_and_job_log_respect_reader_scroll():
    if NODE is None:
        pytest.skip("needs node to run the GUI's scripts")
    subprocess.run([NODE, str(Path(__file__).with_name("gui_compiler_progress.js"))], check=True,
                   capture_output=True, text=True, encoding="utf-8", timeout=GUI_TIMEOUT_SECONDS)


def test_unchanged_output_limit_preserves_default_disable_and_validation(gui):
    assert gui['checks']['selectionUnchanged'] == [
        {'strategy': '', 'match_below': None},
        {'strategy': '', 'match_below': None, 'unchanged_compiles': 0},
        {'strategy': '', 'match_below': None, 'unchanged_compiles': 8},
        [True, True, True, True], True,
    ]

def test_function_recency_and_model_filter_controls():
    if NODE is None:
        pytest.skip('needs node')
    subprocess.run([NODE, str(Path(__file__).with_name('gui_function_recency.js'))], check=True,
                   capture_output=True, text=True, timeout=GUI_TIMEOUT_SECONDS)


def test_compact_agent_cards_keep_results_and_secondary_actions_accessible():
    if NODE is None:
        pytest.skip('needs node')
    subprocess.run([NODE, str(Path(__file__).with_name('gui_compact_agents.js'))], check=True,
                   capture_output=True, text=True, encoding='utf-8', timeout=GUI_TIMEOUT_SECONDS)


def test_deep_metrics_history_and_reset():
    if not NODE:
        pytest.skip('needs node')
    subprocess.run([NODE, str(Path(__file__).with_name('gui_deep_metrics.js'))], check=True,
                   cwd=Path(__file__).resolve().parents[1])


def test_deep_trial_outcomes_and_followup_summary_are_visible():
    if NODE is None:
        pytest.skip('needs node')
    source = (Path(__file__).parents[1] / 'src/decompnet/app/static/js/deep-sweep.js').read_text()
    function = source[source.index('function renderDeepSweepResults('):source.index('async function renderDeepSweep(')]
    script = """const assert=require('node:assert/strict');
const S={slug:'game'}, boxes={}; function $(id) { return boxes[id] ||= {dataset:{},innerHTML:'',querySelector:()=>null,querySelectorAll:()=>[]}; }
function esc(x){return String(x)}; function openFn(){}; function renderDeepMetricDrawer(){}; let deepMetricRows=[];
""" + (Path(__file__).parents[1] / "src/decompnet/app/static/js/rewrite-performance.js").read_text() + function + """
renderDeepSweepResults({measurements:[{family:'typed_temporary',phase:'local repairs after random improvement',attempted:5,compile_failed:1,unscored:1,unchanged:1,worse:0,improved:2,matched:1,elapsed_ms:1500,score_gain:40}]});
assert.match(boxes.deepSweepRecipes.innerHTML,/typed temporary/);
assert.match(boxes.deepSweepRecipes.innerHTML,/Rewrite performance/);
assert.match(boxes.deepSweepRecipes.innerHTML,/1.5s/);
// a run with thousands of compound rewrites draws a bounded table
renderDeepSweepResults({has_activity:true,recipes:Array.from({length:5000},(_,i)=>({family:'a+b'+i,tested:1,improvements:i,score_gain:i}))});
assert.equal((boxes.deepSweepRecipes.innerHTML.match(/<tr>/g)||[]).length,201);
assert.match(boxes.deepSweepRecipes.innerHTML,/Showing the first 200 of 5,000/);
"""
    subprocess.run([NODE, '-e', script], check=True, capture_output=True, text=True, timeout=GUI_TIMEOUT_SECONDS)


def test_deep_pass_is_project_scoped_and_keeps_table_scroll():
    if NODE is None:
        pytest.skip('needs node')
    subprocess.run([NODE, str(Path(__file__).with_name('gui_deep_pass_ui.js'))], check=True,
                   cwd=Path(__file__).resolve().parents[1], timeout=GUI_TIMEOUT_SECONDS)


def test_agent_toolbar_has_remove_paused_control():
    html = (Path(__file__).parents[1] / 'src/decompnet/app/static/index.html').read_text()
    assert 'id="removePaused"' in html


def test_compiler_range_grouping_preserves_distinct_settings():
    if NODE is None:
        pytest.skip("needs node to run the GUI scripts")
    subprocess.run([NODE, str(Path(__file__).with_name("gui_compiler_groups.js"))],
                   cwd=Path(__file__).resolve().parents[1], check=True, timeout=GUI_TIMEOUT_SECONDS)


def test_copy_target_assembly_preserves_labels_and_operands():
    if NODE is None:
        pytest.skip("needs node to run the GUI scripts")
    subprocess.run([NODE, str(Path(__file__).with_name("gui_copy_assembly.js"))],
                   cwd=Path(__file__).resolve().parents[1], check=True, timeout=GUI_TIMEOUT_SECONDS)


def test_candidate_link_and_export_diagnostics_preserve_exact_verdict_and_escape_text():
    if NODE is None:
        pytest.skip('needs node')
    subprocess.run([NODE, str(Path(__file__).with_name('gui_candidate_checks.js'))], check=True,
                   capture_output=True, text=True, timeout=GUI_TIMEOUT_SECONDS)


def test_navigation_clears_stale_views_and_ignores_out_of_order_responses():
    if NODE is None:
        pytest.skip("needs node to run the GUI scripts")
    subprocess.run([NODE,str(Path(__file__).with_name('gui_navigation.js'))],check=True,
                   capture_output=True,text=True,timeout=GUI_TIMEOUT_SECONDS)


def test_manual_mcp_setup_shows_server_tools_and_copyable_configuration():
    if NODE is None:
        pytest.skip('needs node')
    subprocess.run([NODE, str(Path(__file__).with_name('gui_manual_mcp.js'))], check=True,
                   capture_output=True, text=True, timeout=GUI_TIMEOUT_SECONDS)


def test_parallel_deep_activity_keeps_cards_logs_and_expansion_scoped():
    if NODE is None:
        pytest.skip('needs node')
    subprocess.run([NODE, str(Path(__file__).with_name('gui_deep_activity.js'))], check=True,
                   capture_output=True, text=True, timeout=GUI_TIMEOUT_SECONDS)


def test_fork_update_source_ui_saves_validated_source_and_handles_errors():
    if NODE is None:
        pytest.skip('needs node')
    subprocess.run([NODE, str(Path(__file__).with_name('gui_update_source.js'))], check=True,
                   capture_output=True, text=True, timeout=GUI_TIMEOUT_SECONDS)


def test_restart_button_appears_for_new_code_and_waits_for_the_app_to_return():
    if NODE is None:
        pytest.skip('needs node')
    subprocess.run([NODE, str(Path(__file__).with_name('gui_code_restart.js'))], check=True,
                   capture_output=True, text=True, timeout=GUI_TIMEOUT_SECONDS)


def test_rewrite_metrics_merge_sort_and_csv_round_trip():
    import csv
    import io

    if NODE is None:
        pytest.skip('needs node')
    result = subprocess.run([NODE, str(Path(__file__).with_name('gui_rewrite_performance.js'))], check=True,
                            capture_output=True, text=True, timeout=GUI_TIMEOUT_SECONDS)
    rows = list(csv.DictReader(io.StringIO(result.stdout)))
    assert len(rows) == 2
    assert rows[0]['family'] == 'comma,"quote"\nnext'
    assert rows[0]['elapsed_ms'] == '' and rows[0]['compile_failed'] == ''
    assert rows[0]['tested'] == '100'
    assert rows[1]['family'] == "'=SUM(A1)"
    assert rows[1]['timing_coverage'] == 'partial'
    assert rows[1]['mean_ms'] == '125'
    assert rows[1]['project'] == 'example' and rows[1]['build'] == 'abc123'


def test_manual_mcp_panel_is_a_collapsed_native_disclosure():
    html = (Path(__file__).parent.parent / 'src/decompnet/app/static/index.html').read_text()
    start = html.index('<details class="panel manual-mcp settings-disclosure"')
    panel = html[start:html.index('<details class="panel settings-disclosure" open>', start)]
    assert 'open' not in panel.split('>', 1)[0]
    assert '<summary class="panel-head"><h2 id="mcpHeading">Connect another AI tool with MCP' in panel
    assert 'id="mcpCreate"' in panel and panel.rstrip().endswith('</details>')


def test_function_call_cards_keep_all_links_and_separate_directions():
    if NODE is None:
        pytest.skip("needs node to run the GUI's scripts")
    subprocess.run([NODE, str(Path(__file__).with_name("gui_function_calls.js"))], check=True,
                   capture_output=True, text=True, timeout=GUI_TIMEOUT_SECONDS)


def test_function_suggestion_card_shows_narrow_scope():
    if NODE is None:
        pytest.skip('needs node to run GUI scripts')
    subprocess.run([NODE, str(Path(__file__).with_name('gui_function_suggestion.js'))], check=True,
                   capture_output=True, text=True, encoding='utf-8', timeout=GUI_TIMEOUT_SECONDS)


def test_retry_paused_dialog_validates_allowance_and_cleans_up_progress():
    if NODE is None:pytest.skip('needs node')
    subprocess.run([NODE,str(Path(__file__).with_name('gui_retry_paused.js'))],check=True,capture_output=True,text=True,timeout=GUI_TIMEOUT_SECONDS)


def test_function_note_cards_escape_source_and_explain_score_outcomes():
    if NODE is None:
        pytest.skip("needs node to run the GUI's scripts")
    subprocess.run([NODE, str(Path(__file__).with_name('gui_function_notes.js'))], check=True,
                   capture_output=True, text=True, timeout=GUI_TIMEOUT_SECONDS)


def test_activity_feed_shows_recorded_score_improvements():
    if NODE is None:
        pytest.skip("needs node to run the GUI's scripts")
    subprocess.run([NODE, str(Path(__file__).with_name('gui_activity_improvements.js'))], check=True,
                   capture_output=True, text=True, timeout=GUI_TIMEOUT_SECONDS)


def test_agent_blocker_review_cards_show_evidence_and_retry_context():
    if NODE is None:
        pytest.skip("needs node to run the GUI's scripts")
    subprocess.run([NODE, str(Path(__file__).with_name('gui_agent_blocker_reviews.js'))], check=True,
                   capture_output=True, text=True, timeout=GUI_TIMEOUT_SECONDS)


def test_repository_folder_restores_checkout_without_overwriting_edits_or_other_projects():
    if NODE is None:
        pytest.skip("needs node to run the GUI's scripts")
    subprocess.run([NODE, str(Path(__file__).with_name("gui_repository_folder.js"))], check=True,
                   capture_output=True, text=True, timeout=GUI_TIMEOUT_SECONDS)


def test_boundary_review_preview_shows_original_extent_and_escapes_evidence():
    if NODE is None:
        pytest.skip('needs node')
    subprocess.run([NODE,str(Path(__file__).with_name('gui_boundary_repairs.js'))],check=True,
                   capture_output=True,text=True,timeout=GUI_TIMEOUT_SECONDS)


def test_agent_proposals_drawer_sorts_escapes_and_acknowledges_approval_at_once():
    if NODE is None:
        pytest.skip('needs node')
    subprocess.run([NODE,str(Path(__file__).with_name('gui_agent_proposals.js'))],check=True,
                   capture_output=True,text=True,timeout=GUI_TIMEOUT_SECONDS)


def test_machine_draft_refresh_has_progress_cancellation_and_error_cleanup():
    if NODE is None:
        pytest.skip('needs node to run the GUI scripts')
    subprocess.run([NODE,str(Path(__file__).with_name('gui_machine_drafts.js'))],check=True,
                   capture_output=True,text=True,timeout=GUI_TIMEOUT_SECONDS)


def test_local_match_library_lists_shared_games_and_empty_state():
    if NODE is None:
        pytest.skip('node is required')
    subprocess.run([NODE,str(Path(__file__).with_name('gui_match_library.js'))],check=True,
                   cwd=Path(__file__).parents[1],timeout=GUI_TIMEOUT_SECONDS)


def test_maintenance_tools_use_shared_disclosure_cards():
    html = (Path(__file__).parents[1] / 'src/decompnet/app/static/index.html').read_text()
    for panel_id, action_id in [('machineDraftPanel', 'regenerateMachineDrafts'),
                                ('savedMatchRecoveryPanel', 'recoverSavedMatches')]:
        start = html.index(f'<details class="panel settings-disclosure" id="{panel_id}">')
        next_card = html.find('<details class="panel settings-disclosure"', start+1)
        card = html[start:next_card if next_card >= 0 else len(html)]
        assert '<summary class="panel-head"><h2>' in card
        assert 'disclosure-context' in card
        assert 'class="pad maintenance-body"' in card
        assert f'id="{action_id}"' in card
        assert 'Local CPU · No AI tokens' in card
        assert 'class="joblog" hidden' in card
        assert ' open' not in card.split('>', 1)[0]
    assert '<label class="field"><span>Time limit (seconds)</span><input id="savedMatchSeconds"' in html
    assert '<label class="field"><span>Compile limit</span><input id="savedMatchAttempts"' in html
    assert '<details class="transfer-advanced" id="savedMatchLimits">' in html
    for field in ('savedMatchSeconds', 'savedMatchAttempts'):
        input_tag = html[html.index(f'<input id="{field}"'):].split('>', 1)[0]
        assert 'value=' not in input_tag and 'placeholder="No limit"' in input_tag
    assert '>Recover all saved matches</button>' in html


def test_database_cleanup_preview_save_progress_stop_and_error_controls():
    if NODE is None:pytest.skip('needs node to run the GUI scripts')
    subprocess.run([NODE,str(Path(__file__).with_name('gui_database_cleanup.js'))],check=True,
                   capture_output=True,text=True,timeout=GUI_TIMEOUT_SECONDS)


def test_header_storage_controls_preview_cleanup_compaction_and_stop():
    if NODE is None:pytest.skip('needs node to run the GUI scripts')
    subprocess.run([NODE,str(Path(__file__).with_name('gui_header_storage.js'))],check=True,
                   capture_output=True,text=True,timeout=GUI_TIMEOUT_SECONDS)



def test_deep_permuter_reset_is_visible_without_expanding_more_actions():
    html = (Path(__file__).parents[1] / 'src/decompnet/app/static/index.html').read_text()
    start = html.index('<div class="deep-sweep-tools">')
    tools = html[start:html.index('</div>', start)]
    assert '<button id="deepSweepReset" type="button" class="ghost small-btn">Reset metrics…</button>' in tools
    assert 'deep-sweep-more' not in tools
    assert '<summary>More actions</summary>' not in tools


def test_routine_saved_progress_checks_stay_in_the_header():
    if NODE is None:
        pytest.skip('needs node to run the GUI scripts')
    subprocess.run([NODE, str(Path(__file__).with_name('gui_quiet_sync.js'))], check=True,
                   capture_output=True, text=True, timeout=GUI_TIMEOUT_SECONDS)


def test_compiler_profile_drawer_uses_scope_and_one_progress_display():
    if NODE is None:
        pytest.skip('needs node to run GUI scripts')
    subprocess.run([NODE, str(Path(__file__).with_name('gui_profile_test.js'))], check=True,
                   capture_output=True, text=True, timeout=GUI_TIMEOUT_SECONDS)


def test_function_drawer_shows_existing_focused_agents_and_live_controls():
    if NODE is None:
        pytest.skip('needs node to run GUI scripts')
    subprocess.run([NODE, str(Path(__file__).with_name('gui_function_focus.js'))], check=True,
                   capture_output=True, text=True, timeout=GUI_TIMEOUT_SECONDS)


def test_settings_panels_restore_server_jobs_without_restarting_work():
    if NODE is None:pytest.skip('needs node to run the GUI scripts')
    subprocess.run([NODE,str(Path(__file__).with_name('gui_settings_jobs.js'))],check=True,
                   capture_output=True,text=True,timeout=GUI_TIMEOUT_SECONDS)


def test_repository_push_counts_errors_and_project_switches():
    if NODE is None:pytest.skip('needs node')
    subprocess.run([NODE, str(Path(__file__).with_name('gui_repository_push.js'))], check=True,
                   capture_output=True, text=True, timeout=GUI_TIMEOUT_SECONDS)


@pytest.mark.skipif(not NODE, reason='node is not installed')
def test_save_repository_setup_and_project_switches():
    subprocess.run([NODE, str(Path(__file__).with_name('gui_repository_setup.js'))], check=True,
                   capture_output=True, text=True)


@pytest.mark.skipif(not NODE, reason='node is not installed')
def test_auto_push_preferences_defaults_errors_and_project_switches():
    subprocess.run([NODE, str(Path(__file__).with_name('gui_auto_push.js'))], check=True,
                   capture_output=True, text=True)


def test_function_chart_cursor_shows_compile_scores():
    if NODE is None:
        pytest.skip('needs node')
    subprocess.run([NODE, str(Path(__file__).with_name('gui_function_chart.js'))], check=True,
                   cwd=Path(__file__).resolve().parents[1], timeout=GUI_TIMEOUT_SECONDS)


@pytest.mark.skipif(not NODE, reason='node is not installed')
def test_score_commit_preferences_defaults_errors_and_project_switches():
    subprocess.run([NODE, str(Path(__file__).with_name('gui_score_commits.js'))], check=True,
                   capture_output=True, text=True)


@pytest.mark.skipif(not NODE, reason='node is not installed')
def test_function_attempt_stages_reattach_and_preserve_edits():
    subprocess.run([NODE, str(Path(__file__).with_name('gui_function_attempt.js'))], check=True,
                   cwd=Path(__file__).resolve().parents[1], timeout=GUI_TIMEOUT_SECONDS)


def test_rom_explorer_navigation_jobs_sorting_and_annotations():
    if NODE is None:
        pytest.skip('needs node to run the GUI scripts')
    subprocess.run([NODE,str(Path(__file__).with_name('gui_rom_explorer.js'))],check=True,
                   capture_output=True,text=True,timeout=GUI_TIMEOUT_SECONDS)


def test_asset_agent_queue_and_review_ui():
    if not NODE:pytest.skip('node is not installed')
    subprocess.run([NODE,str(Path(__file__).with_name('gui_asset_agents.js'))],check=True,
                   capture_output=True,text=True,timeout=30)


def test_port_readiness_panel_reads_only_when_open_and_ignores_stale_replies():
    if NODE is None:
        pytest.skip('needs node to run the GUI scripts')
    subprocess.run([NODE,str(Path(__file__).with_name('gui_port.js'))],check=True,
                   capture_output=True,text=True,timeout=GUI_TIMEOUT_SECONDS)


def test_port_options_card_saves_on_change_and_ignores_stale_replies():
    if NODE is None:
        pytest.skip('needs node to run the GUI scripts')
    subprocess.run([NODE,str(Path(__file__).with_name('gui_port_options.js'))],check=True,
                   capture_output=True,text=True,timeout=GUI_TIMEOUT_SECONDS)


def test_asset_browser_infinite_scroll_usage_cancellation_and_explicit_animation():
    if NODE is None:
        pytest.skip('needs node to run the GUI scripts')
    subprocess.run([NODE,str(Path(__file__).with_name('gui_rom_textures.js'))],check=True,
                   capture_output=True,text=True,timeout=GUI_TIMEOUT_SECONDS)


def test_native_audio_choices_show_evidence_and_do_not_autoplay():
    if NODE is None:
        pytest.skip('needs node to run the GUI scripts')
    subprocess.run([NODE,str(Path(__file__).with_name('gui_rom_audio.js'))],check=True,
                   capture_output=True,text=True,timeout=GUI_TIMEOUT_SECONDS)


def test_audio_browser_cancellation_errors_and_explicit_playback():
    if NODE is None:
        pytest.skip('needs node to run the GUI scripts')
    subprocess.run([NODE,str(Path(__file__).with_name('gui_rom_audio_browser.js'))],check=True,
                   capture_output=True,text=True,timeout=GUI_TIMEOUT_SECONDS)


@pytest.mark.skipif(not NODE,reason='node is not installed')
def test_rom_model_browser_merges_split_regions():
    subprocess.run([NODE,str(Path(__file__).with_name('gui_rom_model_browser.js'))],check=True,
                   capture_output=True,text=True)


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_polishing_checklist_keeps_pending_saves_and_errors_scoped_to_the_game():
    subprocess.run([NODE, str(Path(__file__).with_name("gui_polish_checklist.js"))], check=True,
                   capture_output=True, text=True, timeout=GUI_TIMEOUT_SECONDS)


def test_other_releases_panel_links_and_brings_names_with_its_progress_bar():
    if not NODE:
        pytest.skip('node is not installed')
    subprocess.run([NODE, str(Path(__file__).with_name('gui_releases.js'))], check=True,
                   capture_output=True, text=True, timeout=GUI_TIMEOUT_SECONDS)


def test_rom_model_gltf_preserves_geometry_materials_and_source_limits():
    if NODE is None:
        pytest.skip('needs node to run the GUI scripts')
    subprocess.run([NODE,str(Path(__file__).with_name('gui_rom_model_export.js'))],check=True,
                   capture_output=True,text=True,timeout=GUI_TIMEOUT_SECONDS)


@pytest.mark.skipif(not NODE,reason='node is not installed')
def test_rom_model_surface_preserves_texture_wrapping_per_axis():
    subprocess.run([NODE,str(Path(__file__).with_name('gui_rom_model_surface.js'))],check=True,
                   capture_output=True,text=True,timeout=GUI_TIMEOUT_SECONDS)


def test_variant_jobs_acknowledge_delays_reattach_stop_and_ignore_stale_views():
    if NODE is None:
        pytest.skip('needs node to run the GUI scripts')
    subprocess.run([NODE, str(Path(__file__).with_name('gui_variants.js'))], check=True,
                   capture_output=True, text=True, timeout=GUI_TIMEOUT_SECONDS)

def test_ps4_decrypted_executables_are_accepted_but_other_elfs_are_not(gui):
    assert gui["checks"]["ps4"] == ["ps4", "ps4", None, None]


def test_a_ps4_drop_never_requests_codewarrior_and_explains_host_restrictions(gui):
    for drop in gui["checks"]["ps4Drop"]["drops"]:
        assert drop["pack"] == "" and not drop["consent"] and not drop["disabled"]
        assert "free" in drop["note"] and "Clang 5.0.2" in drop["note"]
        assert drop["extras"] == ["game.functions.jsonl"]
    unsupported = gui["checks"]["ps4Drop"]["unsupported"]
    assert unsupported["disabled"] and not unsupported["consent"] and "WSL 2" in unsupported["note"]




def test_following_a_job_survives_a_lost_or_stalled_poll():
    """A 502 from the window's proxy ended Commit saved progress's follow while its job ran on."""
    if NODE is None:pytest.skip('needs node to run the GUI scripts')
    for script in ('gui_job_poll_retry.js', 'gui_job_poll_timeout.js', 'gui_restore_poll_retry.js'):
        subprocess.run([NODE, str(Path(__file__).with_name(script))], check=True, cwd=Path(__file__).resolve().parents[1],
                       capture_output=True, text=True, timeout=GUI_TIMEOUT_SECONDS)


@pytest.mark.skipif(NODE is None, reason="needs node to run the GUI's scripts")
def test_overview_groups_deep_permuter_workers():
    subprocess.run([NODE, str(Path(__file__).with_name("gui_match_attribution.js"))], check=True,
                   capture_output=True, text=True, timeout=GUI_TIMEOUT_SECONDS)


def test_restart_all_agents_feedback_survives_polling_and_navigation():
    html = (Path(__file__).parents[1] / 'src/decompnet/app/static/index.html').read_text()
    assert 'id="restartAll"' in html
    if NODE is None:
        pytest.skip('needs node')
    subprocess.run([NODE, str(Path(__file__).with_name('gui_restart_agents.js'))], check=True,
                   cwd=Path(__file__).resolve().parents[1], timeout=GUI_TIMEOUT_SECONDS)


def test_community_directory_filters_and_shows_rom_matches():
    if NODE is None:
        pytest.skip("needs node to run the GUI's scripts")
    subprocess.run([NODE, str(Path(__file__).with_name("gui_fork_directory.js"))], check=True,
                   capture_output=True, text=True, encoding="utf-8", timeout=GUI_TIMEOUT_SECONDS)


def test_deep_pass_stops_drawing_and_polls_slowly_while_hidden():
    if NODE is None:
        pytest.skip('needs node')
    js = Path(__file__).parents[1] / 'src/decompnet/app/static/js'
    base, steering = (js / 'base.js').read_text(), (js / 'deep-sweep.js').read_text()
    follow = base[base.index('async function followJob('):base.index('// Polls in a row')]
    callback = steering[steering.index('if (S.slug !== slug || deepSweepFollowing !== following) return;'):steering.index('renderDeepActivity((state.state')]
    script = """const assert=require('node:assert/strict');
const JOB_POLL_MS=500, JOB_POLL_RETRIES=5; const S={slug:'g',tab:'matching'}; const sleeps=[]; let polls=0;
const document={hidden:true}; const sleep=ms=>{sleeps.push(ms);return Promise.resolve();};
function transientPoll(){return false;}
const api=async()=>({state:++polls>=3?'done':'running',log:[],progress:{},result:1});
""" + follow + """
(async()=>{
  await followJob('j',null,()=>{});
  assert.deepEqual(sleeps,[5000,5000]);
})();
"""
    subprocess.run([NODE, '-e', script], check=True, capture_output=True, text=True, timeout=GUI_TIMEOUT_SECONDS)
    # the callback's guard, as source: hidden window or another tab returns before drawing or fetching
    guard = callback[callback.index('if (document.hidden'):]
    assert 'document.hidden' in guard and 'S.tab !== "matching"' in guard


def test_compiler_profile_compares_with_a_chosen_profile():
    if NODE is None:
        pytest.skip("needs node to run the GUI scripts")
    subprocess.run([NODE, str(Path(__file__).with_name("gui_profile_compare.js"))],
                   cwd=Path(__file__).resolve().parents[1], check=True, timeout=GUI_TIMEOUT_SECONDS)


def test_similar_step_table_sorts_and_opens_each_steps_close_misses():
    """The results drawer's step table: sortable headings (missing rates last), and the close-miss count opens those
    functions with links, read from the server's report."""
    if not NODE:
        pytest.skip("needs node to run the GUI's scripts")
    text = (Path(__file__).parents[1] / "src/decompnet/app/static/js/steering.js").read_text()
    block = text[text.index("const crossStepView"):text.index("function renderCrossGameProgress")]
    script = block + r"""
const box = {innerHTML: '', onclick: null};
const $ = id => box;
const esc = s => String(s);
let opened = null;
const openNoted = (slug, fn) => { opened = [slug, fn]; };
const report = {steps: [
  {step: 'transfer', label: 'Donor C as it is', functions: 10, matched: 2, rate: 20, close: 1, unbuilt: 0, checks: 12},
  {step: 'fields', label: 'Struct fields moved', functions: 3, matched: 3, rate: null, close: 0, unbuilt: 1, checks: 3}],
  close: [{step: 'transfer', function: 'func_80001000', percent: 96.5, similarity: 98, donor: 'old', donor_slug: 'a', game: 'A'}]};
renderCrossGameSteps({slug: 'g'}, report);
const first = box.innerHTML.indexOf('Struct fields moved') < box.innerHTML.indexOf('Donor C as it is');
const target = sel => ({closest: s => s === sel[0] ? {dataset: sel[1]} : null});
box.onclick({target: target(['[data-cross-step-sort]', {crossStepSort: 'rate'}])});
const rateDesc = box.innerHTML.indexOf('Donor C as it is') < box.innerHTML.indexOf('Struct fields moved');
box.onclick({target: target(['[data-cross-step-close]', {crossStepClose: 'transfer'}])});
const listed = box.innerHTML.includes('func_80001000') && box.innerHTML.includes('96.5%');
box.onclick({target: target(['button[data-transfer-function]', {slug: 'g', transferFunction: 'func_80001000'}])});
console.log(JSON.stringify({first, rateDesc, listed, opened}));
"""
    out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == {"first": True, "rateDesc": True, "listed": True, "opened": ["g", "func_80001000"]}


def test_job_follower_fetches_log_only_while_disclosure_is_open():
    if NODE is None:
        pytest.skip('needs node')
    js = Path(__file__).parents[1] / 'src/decompnet/app/static/js'
    base = (js / 'base.js').read_text()
    follow = base[base.index('async function followJob('):base.index('// Polls in a row')]
    script = """const assert=require('node:assert/strict');
const JOB_POLL_MS=500, JOB_POLL_RETRIES=5, document={hidden:false};
let open=false, polls=0, writes=0; const urls=[];
const log={get textContent(){return '';},set textContent(v){writes++;},scrollTop:0,scrollHeight:0,clientHeight:0};
const sleep=async()=>{open=true;};
const api=async url=>{urls.push(url);polls++;if(polls===3)open=false;
return {state:polls===3?'done':'running',log:['text'],progress:{}};};
""" + follow + """
(async()=>{await followJob('j',log,()=>{},()=>true,()=>open);
assert.deepEqual(urls,['/api/job?id=j&log=0','/api/job?id=j','/api/job?id=j']);
assert.equal(writes,1);})();
"""
    subprocess.run([NODE, '-e', script], check=True, capture_output=True, text=True, timeout=GUI_TIMEOUT_SECONDS)



def test_local_matching_settings_panels_fill_when_local_matching_opens():
    static = Path(__file__).resolve().parent.parent / "src" / "decompnet" / "app" / "static"
    html = (static / "index.html").read_text(encoding="utf-8")
    matching, settings = html.split('data-pane="matching"', 1)[1].split('data-pane="settings"', 1)
    for panel in ["sdkPanel", "sourcePrepPanel"]:
        assert f'id="{panel}"' in matching and f'id="{panel}"' not in settings
    assert matching.index('id="sdkPanel"') < matching.index('id="sourcePrepPanel"')
    project = (static / "js" / "project.js").read_text(encoding="utf-8")
    assert 'if (tab === "matching") {' in project
    assert "renderLocalMatchingSettings()" in project.split('if (tab === "matching") {', 1)[1].split("}", 1)[0]


def test_function_drawer_groups_secondary_actions_in_one_menu():
    """The drawer's header showed five buttons in a row (rename, next, source folder, set aside, hand over) and a
    stray one below it. The occasional ones are in the shared overflow menu now (tests/gui_function_menu.js)."""
    if NODE is None:
        pytest.skip("needs node to run the GUI's scripts")
    subprocess.run([NODE, str(Path(__file__).with_name('gui_function_menu.js'))], check=True,
                   capture_output=True, text=True, encoding='utf-8', timeout=GUI_TIMEOUT_SECONDS)


def test_function_editor_marks_compiler_errors_and_handles_indent_keys():
    """The editor showed a failed compile only as text under it, coloured `*p = 3;` as a comment and had no way
    to outdent. Errors are marked on their lines now, for the source that was compiled
    (tests/gui_function_editor.js)."""
    if NODE is None:
        pytest.skip("needs node to run the GUI's scripts")
    subprocess.run([NODE, str(Path(__file__).with_name('gui_function_editor.js'))], check=True,
                   capture_output=True, text=True, encoding='utf-8', timeout=GUI_TIMEOUT_SECONDS)


def test_overview_next_step_counts_what_waits_for_the_user():
    """Once agents ran, the Overview's next step hid, and what they left for the user to decide was only at the
    foot of the Agents view and in Settings (tests/gui_overview_next.js)."""
    if NODE is None:
        pytest.skip("needs node to run the GUI's scripts")
    subprocess.run([NODE, str(Path(__file__).with_name('gui_overview_next.js'))], check=True,
                   capture_output=True, text=True, encoding='utf-8', timeout=GUI_TIMEOUT_SECONDS)


def test_the_sidebar_remembers_the_chosen_project_sort_order():
    """The sort order of the project list reset to the first option on every launch: the choice is now stored and
    restored (only when it still names an option) before the list first renders."""
    from pathlib import Path
    source = (Path(__file__).parents[1] / "src/decompnet/app/static/js/sidebar.js").read_text()
    assert 'localStorage.getItem(NAV_SORT_KEY)' in source
    assert 'localStorage.setItem(NAV_SORT_KEY, $("navSort").value)' in source
    assert source.index("localStorage.getItem(NAV_SORT_KEY)") < source.index("async function navTick")
