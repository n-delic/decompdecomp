"""A dev boot for a port (port/dev_boot.py, app/dev_boot_agents.py, the host's PORT_DEV_BOOT reader): a recipe is data in
the project and is accepted only when a run of the port with it reaches the state and a run without it doesn't."""
import re
import shutil
import subprocess
import types
from contextlib import contextmanager
from pathlib import Path

import pytest

from decompnet.app import dev_boot_agents, tool_policy
from decompnet.network import NetworkError
from decompnet.port import dev_boot

HOST = Path(__file__).resolve().parents[1] / "src/decompnet/consoles/n64/port_wasm/host.c"
RECIPE = {"state": "gameplay", "redirect": {"from": "0x80123450", "to": "0x80145670"},
          "writes": [{"address": "0x800F1230", "size": 4, "value": "0x3", "at": 120}],
          "reach": {"vi": 600, "checks": [{"address": "0x800F1234", "size": 4, "equals": "0x2"}]}, "note": "level 3"}


class Net:
    """The few things the module asks of the network: a project folder, `progress.view()` and the console's kit."""

    def __init__(self, root, kit="kit"):
        self.root, self.kit = root, kit
        self.progress = types.SimpleNamespace(view=contextmanager(lambda: (yield)))
        self.agents = types.SimpleNamespace()

    def _project(self, slug):
        return {"root": str(self.root), "slug": slug}

    project_row = _project

    def is_rom(self, proj):
        return True

    def console(self, proj):
        return types.SimpleNamespace(port_kit=self.kit)

    def instructions(self, slug):
        return ""


def ram(**words):
    """A RAM image with 32-bit big-endian words at the addresses given (name = 8 hex digits)."""
    image = bytearray(0x800000)
    for address, value in words.items():
        at = int(address[1:], 16) - 0x80000000
        image[at:at + 4] = value.to_bytes(4, "big")
    return bytes(image)


def runner(with_recipe, without=None, seen=None):
    """A stand-in port: the dumps a run writes, by retrace, for a script (None: no recipe)."""
    def run(text, inputs, points):
        if seen is not None:
            seen.append((text, inputs, list(points)))
        image = with_recipe if text is not None else without
        return {} if image is None else {p: image for p in points}
    return run


def test_a_recipe_is_validated_and_written_in_one_form():
    recipe = dev_boot.parse(RECIPE)
    assert recipe["redirect"] == {"from": "0x80123450", "to": "0x80145670"}
    assert recipe["writes"] == [{"address": "0x800F1230", "size": 4, "value": "0x00000003", "at": 120}]
    assert recipe["reach"]["checks"] == [{"address": "0x800F1234", "size": 4, "equals": "0x00000002"}]
    assert dev_boot.script(recipe) == "# dev boot: gameplay\nR 80123450 80145670\nW 120 800F1230 4 00000003\n"
    bad = [({**RECIPE, "writes": [], "redirect": None}, "starts the game as it always does"),
           ({**RECIPE, "redirect": {"from": "0x1000", "to": "0x80145670"}}, "isn't an address"),
           ({**RECIPE, "redirect": {"from": "0x90000000", "to": "0x80145670"}}, "isn't in the game's RAM"),
           ({**RECIPE, "writes": [{"address": "0x800F1230", "size": 3, "value": "1"}]}, "size is 1, 2 or 4"),
           ({**RECIPE, "writes": [{"address": "0x800F1230", "size": 1, "value": "0x100"}]}, "doesn't fit in 1 byte"),
           ({**RECIPE, "reach": {"vi": 600, "checks": []}}, "reach.checks is empty"),
           ({**RECIPE, "reach": {"vi": 0, "checks": RECIPE["reach"]["checks"]}}, "reach.vi"),
           ("gameplay", "is an object")]
    for data, message in bad:
        with pytest.raises(NetworkError, match=message):
            dev_boot.parse(data)


def test_checks_compare_a_word_with_its_mask():
    image = ram(a80001230=0x0000ABCD)
    ok = dev_boot.holds(image, [{"address": "0x80001230", "size": 4, "equals": "0x0000ABCD"},
                                {"address": "0x80001230", "size": 4, "equals": "0x00000B0D", "mask": "0x00000F0F"},
                                {"address": "0x80001230", "size": 2, "equals": "0xABCD"},
                                {"address": "0x80001230", "size": 1, "equals": "0xAB"}])
    assert [r["ok"] for r in ok] == [True, True, False, False]  # (the half word and byte are at 0x80001230: 0x0000, 0x00)
    assert dev_boot.holds(b"", [{"address": "0x80001230", "size": 4, "equals": "0x0"}])[0]["value"] is None


def test_a_recipe_is_accepted_only_when_the_run_with_it_reaches_the_state_and_the_run_without_it_does_not():
    recipe = dev_boot.parse(RECIPE)
    state, menu = ram(a800F1234=2), ram(a800F1234=0)
    seen = []
    verdict = dev_boot.judge(recipe, runner(state, menu, seen))
    assert verdict["status"] == "accepted" and verdict["baseline_reached"] is False
    assert seen[0] == (dev_boot.script(recipe), "", [600, 600 + dev_boot.HOLD]) and seen[1] == (None, "", [600])

    # the title screen has the same word: the recipe proves nothing
    same = dev_boot.judge(recipe, runner(state, state))
    assert same["status"] == "rejected" and "already in that state" in same["reason"]
    # the state never came: the refusal names the word and its value
    never = dev_boot.judge(recipe, runner(menu, menu))
    assert never["status"] == "rejected" and "0x800F1234 is 0x00000000, wanted 0x00000002" in never["reason"]
    # the run died before the retrace
    assert "stopped or crashed" in dev_boot.judge(recipe, runner(None))["reason"]

    # a flash: there at the retrace, gone later
    def flash(text, inputs, points):
        return {600: state, 600 + dev_boot.HOLD: menu} if text is not None else {600: menu}
    assert "gone 120 retraces later" in dev_boot.judge(recipe, flash)["reason"]


def test_only_an_accepted_recipe_becomes_the_projects_dev_boot(tmp_path):
    net = Net(tmp_path)
    assert dev_boot.read(net, "game") == {"recipe": None, "verdict": None, "tries": []}
    text = dev_boot.record(net, "game", RECIPE, run=runner(ram(a800F1234=0), ram(a800F1234=0)))
    assert text.startswith("Not accepted:") and dev_boot.read(net, "game")["recipe"] is None
    assert len(dev_boot.read(net, "game")["tries"]) == 1
    text = dev_boot.record(net, "game", RECIPE, run=runner(ram(a800F1234=2), ram(a800F1234=0)))
    assert text.startswith("Accepted:")
    saved = dev_boot.read(net, "game")
    assert saved["recipe"]["reach"]["vi"] == 600 and saved["verdict"]["status"] == "accepted" and len(saved["tries"]) == 2
    assert (tmp_path / dev_boot.FILE).is_file()
    assert "calls to 0x80123450 go to 0x80145670" in dev_boot.summary(saved)
    env = dev_boot.environment(net, "game", tmp_path)
    assert Path(env["PORT_DEV_BOOT"]).read_text().splitlines()[1] == "R 80123450 80145670"
    # a rebuilt port that no longer gets there: the recipe is dropped, its tries stay
    result = dev_boot.retest(net, "game", run=runner(ram(a800F1234=0), ram(a800F1234=0)))
    assert result["status"] == "rejected" and dev_boot.read(net, "game")["recipe"] is None
    with pytest.raises(NetworkError, match="no dev boot yet"):
        dev_boot.environment(net, "game", tmp_path)
    with pytest.raises(NetworkError, match="no port kit"):
        dev_boot.record(Net(tmp_path, kit=None), "game", RECIPE, run=runner(None))


def test_the_agent_task_sees_only_its_tools_and_records_through_the_judge(tmp_path, monkeypatch):
    monkeypatch.setattr(tool_policy, "ensure", lambda net: None)
    monkeypatch.setattr(tool_policy, "disabled", lambda net: set())
    net = Net(tmp_path)
    net.selection = lambda slug, name: {}
    agent = types.SimpleNamespace(id=7, name="a")

    class Session:
        options = {"task": "boot"}
    assert dev_boot_agents.scope(net, agent) is None
    dev_boot_agents.bind(net, Session(), agent)
    assert dev_boot_agents.scope(net, agent)
    with pytest.raises(NetworkError, match="isn't one of their tools"):
        dev_boot_agents.guard(net, agent, "game", "edit_context", {})
    with pytest.raises(NetworkError, match="isn't one of their tools"):
        dev_boot_agents.guard(net, agent, "game", "compile_and_diff", {})
    dev_boot_agents.guard(net, agent, "game", "record_dev_boot", {})
    assert not {"edit_context", "edit_file", "fix_for_pc", "compile_and_diff"} & dev_boot_agents.TOOLS  # no edits at all
    assert tool_policy.connection_required(net, agent) == dev_boot_agents.REQUIRED
    names = ["project_info", "get_dev_boot", "record_dev_boot", "edit_context", "get_function", "compile_and_diff"]
    assert tool_policy.visible(net, "game", names, agent) == ["project_info", "get_dev_boot", "record_dev_boot",
                                                              "get_function"]
    assert dev_boot_agents.left(net, "game") == 1
    assert "No dev boot is recorded" in dev_boot_agents.get(net, "game")
    reply = dev_boot_agents.record(net, agent, "game", dict(RECIPE), run=runner(ram(a800F1234=2), ram(a800F1234=0)))
    assert reply.startswith("Accepted:")
    assert dev_boot_agents.left(net, "game") == 0
    assert "```json" in dev_boot_agents.get(net, "game")
    with pytest.raises(ValueError, match="dev boot already"):
        dev_boot_agents.configure(net, "game", {"task": "boot"}, 1)
    assert dev_boot_agents.configure(net, "game", {"task": "port"}, 1) == {"task": "port"}
    with pytest.raises(NetworkError, match="isn't JSON"):
        dev_boot_agents.record(net, agent, "game", "not json")


@pytest.mark.skipif(not (shutil.which("cc") or shutil.which("clang")), reason="no C compiler")
def test_the_host_applies_a_script_to_the_games_ram_and_redirects_one_entry(tmp_path):
    """The host's reader (host.c dev_boot_*), compiled alone against a RAM image: writes happen at their retrace, in
    the game's big-endian order, and only the named entry is redirected."""
    text = HOST.read_text()
    start = text.index("#define DEV_BOOT_MAX")
    end = text.index("/* The function at a console address")
    block = text[start:end]
    assert "dev_boot_redirect" in text[end:end + 400] or "address = dev_boot_redirect(address);" in text
    assert re.search(r"dev_boot_retrace\(vi_count\);", text)
    program = tmp_path / "t.c"
    program.write_text("""#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static uint8_t RAM[0x800000], *M;
static inline uint32_t gv(uint32_t a) { return a; }
static void wbe32(uint32_t a, uint32_t v) { v = __builtin_bswap32(v); memcpy(M + gv(a), &v, 4); }
static void wbe16(uint32_t a, uint16_t v) { v = __builtin_bswap16(v); memcpy(M + gv(a), &v, 2); }
""" + block + """
int main(void) {
    M = (uint8_t *)((uintptr_t)RAM - (uintptr_t)0x80000000u);
    dev_boot_retrace(1);
    printf("%02X%02X%02X%02X\\n", M[0x800F1230], M[0x800F1231], M[0x800F1232], M[0x800F1233]);
    dev_boot_retrace(119);
    printf("%02X\\n", M[0x800F1240]);
    dev_boot_retrace(120);
    printf("%02X%02X%02X%02X %02X%02X %02X\\n", M[0x800F1230], M[0x800F1231], M[0x800F1232], M[0x800F1233],
           M[0x800F1250], M[0x800F1251], M[0x800F1260]);
    printf("%08X %08X\\n", dev_boot_redirect(0x80123450), dev_boot_redirect(0x80123454));
    return 0;
}
""")
    script = tmp_path / "boot.txt"
    script.write_text("# comment\nR 80123450 80145670\nW 120 800F1230 4 00000003\nW 120 800F1250 2 BEEF\nW 120 800F1260 1 7F\n"
                      "W 0 800F1240 1 55\n")
    exe = tmp_path / "t"
    cc = shutil.which("cc") or shutil.which("clang")
    subprocess.run([cc, "-Wall", "-Werror", "-Wno-unused-function", str(program), "-o", str(exe)], check=True)
    out = subprocess.run([str(exe)], env={"PORT_DEV_BOOT": str(script)}, capture_output=True, text=True, check=True)
    assert out.stdout.splitlines() == ["00000000", "55", "00000003 BEEF 7F", "80145670 80123454"]
    assert "dev boot: wrote 800F1230 (4 bytes) at retrace 120" in out.stderr
    unset = subprocess.run([str(exe)], env={}, capture_output=True, text=True, check=True)
    assert unset.stdout.splitlines()[-1] == "80123450 80123454"


def test_the_emulator_gets_the_same_start_as_the_port():
    """Playing beside the console: the redirect becomes `j to; nop` at the entry, the settings keep their retraces."""
    recipe = dev_boot.parse({**RECIPE, "writes": [
        {"address": "0x800F1232", "size": 2, "value": "0xBEEF", "at": 300},
        {"address": "0x800F1230", "size": 4, "value": "0x3", "at": 120}]})
    patches, writes = dev_boot.emulator_start(recipe)
    assert patches == {0x80123450: 0x08000000 | (0x80145670 >> 2 & 0x03FFFFFF), 0x80123454: 0}
    assert writes == [(120, 0x800F1230, 4, 3), (300, 0x800F1232, 2, 0xBEEF)]
    assert dev_boot.emulator_start({**recipe, "redirect": None})[0] == {}
    from decompnet.consoles.n64 import emulator
    assert emulator.writes_env(writes) == "120:800F1230:4:3,300:800F1232:2:BEEF"


def test_the_frontends_writer_places_parts_of_a_word(tmp_path):
    """frontend.c's apply_writes, compiled alone against a RAM array (the same trick as the host's reader test)."""
    import re
    import shutil
    import subprocess
    cc = shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")
    if not cc:
        pytest.skip("no C compiler")
    from decompnet.consoles.n64 import emulator
    source = (Path(emulator.__file__).parent / "frontend.c").read_text()
    body = re.search(r"static void apply_writes\(unsigned int vi\) \{.*?\n\}\n", source, re.S).group(0)
    program = tmp_path / "w.c"
    program.write_text('#include <stdio.h>\n#include <stdlib.h>\n#include <stdint.h>\n#include <string.h>\n'
                       "static uint32_t ram[16]; static int expansion;\n"
                       "#define M64P_DBG_PTR_RDRAM 0\nstatic uint32_t *mem_pointer(int k) { (void)k; return ram; }\n"
                       + body + "int main(void) { ram[1] = 0x11223344u; apply_writes(5); printf(\"%08X\\n\", ram[1]);\n"
                       "apply_writes(120); printf(\"%08X %08X\\n\", ram[1], ram[2]); ram[2] = 0; apply_writes(121);\n"
                       "printf(\"%08X\\n\", ram[2]); return 0; }\n")
    exe = tmp_path / "w"
    subprocess.run([cc, str(program), "-o", str(exe)], check=True, capture_output=True)
    env = {"EMU_WRITES": "120:80000004:2:BEEF,120:80000006:1:AA,120:80000008:4:5,200:8000000C:4:9"}
    out = subprocess.run([str(exe)], env=env, capture_output=True, text=True, check=True).stdout.split("\n")
    assert out[0] == "11223344"  # before its retrace nothing is written
    assert out[1] == "BEEFAA44 00000005"  # 16 bits at the high half; the byte at offset 6 (0x33) replaced
    assert out[2] == "00000000"  # once only
