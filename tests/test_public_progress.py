"""The public progress page (app/public_progress.py): only matches go, only what changed, and C only without a
repository."""

import json
import subprocess
import types

from decompnet.app import public_progress
from decompnet.store import Store


def _net(tmp_path):
    store = Store(tmp_path / "p.db")
    with store.tx() as db:
        db.execute("CREATE TABLE IF NOT EXISTS functions (project_id, name, unit, size, meta, status)")
    proj = {"id": 1, "slug": "g", "name": "G", "root": str(tmp_path / "root")}
    net = types.SimpleNamespace(_project=lambda slug: proj, cfg=lambda p: {"platform": "n64"},
                                project_store=lambda p: store, is_rom=lambda p: True)
    return net, store


def _git(folder, *args):
    subprocess.run(["git", "-C", str(folder), *args], check=True, capture_output=True)


def test_only_changes_are_sent_and_lost_matches_come_down(tmp_path, monkeypatch):
    net, _ = _net(tmp_path)
    functions = {f"k{i}": {"key": f"k{i}", "name": f"f{i}", "size": 4, "link": "", "code": ""} for i in range(90)}
    monkeypatch.setattr(public_progress, "collect", lambda *a: ({"title": "G", "functions": 100, "bytes": 400},
                                                                dict(functions)))
    monkeypatch.setattr(public_progress, "repository", lambda *a: {"kind": "none"})
    monkeypatch.setattr(public_progress, "_folders", lambda *a: [])
    monkeypatch.setattr(public_progress, "details", lambda *a: {})
    monkeypatch.setattr(public_progress, "send_bundle", lambda *a: None)
    public_progress.configure(tmp_path, "g", published=True)
    _signed_in(tmp_path)
    sent = []
    def post(url, token, data):
        sent.append(data)
    run = lambda: public_progress.publish(net, tmp_path, "g", lambda line: None, post=post)
    run()
    assert [len(d["upsert"]) for d in sent] == [40, 40, 10] and [d["done"] for d in sent] == [False, False, True]
    sent.clear()
    del functions["k1"]
    functions["k2"] = {**functions["k2"], "size": 8}
    run()
    assert [f["key"] for f in sent[0]["upsert"]] == ["k2"] and sent[0]["remove"] == ["k1"]
    sent.clear()
    run()
    assert sent == []  # nothing changed: nothing goes to the page
    assert "s3cret" not in public_progress.status(tmp_path, "g").values()  # the session never reaches the page


def test_a_pushed_file_of_a_public_repository_gets_a_link(tmp_path):
    origin, work = tmp_path / "origin.git", tmp_path / "work"
    subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True)
    subprocess.run(["git", "clone", "-q", str(origin), str(work)], check=True, capture_output=True)
    (work / "src").mkdir()
    for name in ("a.c", "b.c"):
        (work / "src" / name).write_text("int a;\n")
    _git(work, "add", ".")
    _git(work, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x")
    _git(work, "push", "-q", "-u", "origin", "HEAD")
    _git(work, "remote", "set-url", "origin", "https://github.com/me/game.git")
    (work / "src" / "b.c").write_text("int changed;\n")  # not pushed: no link
    found = public_progress.repository([work], is_public=lambda url: True)
    assert found["url"] == "https://github.com/me/game"
    assert found["files"]["src/a.c"].startswith("https://github.com/me/game/blob/")
    assert "src/b.c" not in found["files"]
    assert public_progress.repository([work], is_public=lambda url: False) == {"kind": "private"}
    assert public_progress.repository([tmp_path / "none"]) == {"kind": "none"}
    # A fork's own branch, with no upstream: links at the commit it left the default branch at.
    base = subprocess.run(["git", "-C", str(work), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    _git(work, "checkout", "-q", "-b", "decomp-wtf")
    found = public_progress.repository([work], is_public=lambda url: True)
    assert found["files"]["src/a.c"] == f"https://github.com/me/game/blob/{base}/src/a.c"
    assert "src/b.c" not in found["files"]


def _signed_in(home):
    public_progress.sign_in(home, lambda line: None, config={"client_id": "c"}, wait=lambda s: None,
                            github=lambda url, form: {"user_code": "AB", "device_code": "d", "access_token": "gh"},
                            post=lambda url, session, data: {"session": "s3cret", "login": "me"})


def test_signing_in_keeps_the_pages_session_and_drops_it_for_another_page(tmp_path, monkeypatch):
    public_progress.configure(tmp_path, "g")
    _signed_in(tmp_path)
    saved = (tmp_path / "public-progress.json").read_text()
    assert "s3cret" in saved and '"gh"' not in saved  # GitHub's token isn't kept
    assert public_progress.status(tmp_path, "g")["login"] == "me"
    monkeypatch.setenv("DECOMP_PUBLIC_PROGRESS_URL", "https://other.test")
    assert public_progress.status(tmp_path, "g")["login"] == ""


def test_todays_limit_leaves_the_rest_for_later(tmp_path, monkeypatch):
    net, _ = _net(tmp_path)
    functions = {f"k{i}": {"key": f"k{i}", "name": f"f{i}", "size": 4, "link": "", "code": ""} for i in range(90)}
    monkeypatch.setattr(public_progress, "collect", lambda *a: ({"title": "G"}, dict(functions)))
    monkeypatch.setattr(public_progress, "repository", lambda *a: {"kind": "none"})
    monkeypatch.setattr(public_progress, "_folders", lambda *a: [])
    monkeypatch.setattr(public_progress, "details", lambda *a: {})
    monkeypatch.setattr(public_progress, "send_bundle", lambda *a: None)
    public_progress.configure(tmp_path, "g", published=True)
    _signed_in(tmp_path)
    sent = []

    def post(url, session, data):
        sent.append(data)
        return {"accepted": min(10, len(data["upsert"]))}

    result = public_progress.publish(net, tmp_path, "g", lambda line: None, post=post)
    assert result["published"] == 10 and result["limited"]
    assert [len(d["upsert"]) for d in sent] == [40, 0] and sent[-1]["done"]
    sent.clear()
    public_progress.publish(net, tmp_path, "g", lambda line: None, post=post)
    assert sent[0]["upsert"][0]["key"] == "k10"  # carries on where it stopped


def test_a_real_projects_matches_are_collected(tmp_path):
    """The queries against the app's own tables."""
    from decompnet.app.engine import RomNetwork

    net = RomNetwork(tmp_path / "decomp.db", tmp_path)
    store = net.store
    with store.tx() as db:
        db.execute("INSERT INTO projects (id,slug,name,description,arch,big_endian,root,config) "
                   "VALUES (1,'g','G','','mips',1,?,?)",
                   (str(tmp_path / "root"), json.dumps({"kind": "rom", "platform": "n64"})))
        for i, status in enumerate(("matched", "open", "asm")):
            db.execute("INSERT INTO functions (project_id, name, unit, vram, size, n_insns, status, matched_source) "
                       "VALUES (1, ?, 'u', ?, 16, 4, ?, ?)", (f"f{i}", i, status, "int x;" if status == "matched" else None))
    game, functions = public_progress.collect(net, "g", True, {"kind": "none"})
    assert game["functions"] == 2 and [f["name"] for f in functions.values()] == ["f0"]
    assert list(functions.values())[0]["code"] == "int x;"
    _, numbers = public_progress.collect(net, "g", False, {"kind": "none"})
    assert list(numbers.values())[0]["name"] == "" and list(numbers.values())[0]["code"] == ""


def test_the_map_is_in_address_order_and_names_only_published_matches(tmp_path):
    from decompnet.app.engine import RomNetwork

    net = RomNetwork(tmp_path / "decomp.db", tmp_path)
    with net.store.tx() as db:
        db.execute("INSERT INTO projects (id,slug,name,description,arch,big_endian,root,config) "
                   "VALUES (1,'g','G','','mips',1,?,'{}')", (str(tmp_path / "root"),))
        for name, vram, status, meta in (("todo", 30, "open", "{}"), ("done", 10, "matched", "{}"),
                                         ("asm", 20, "asm", "{}"),
                                         ("sdk", 40, "asm", json.dumps({"verified_assembly": {"kind": "sdk"}}))):
            db.execute("INSERT INTO functions (project_id, name, unit, vram, size, n_insns, status, meta) "
                       "VALUES (1, ?, 'u', ?, 16, 4, ?, ?)", (name, vram, status, meta))
    key = public_progress.hashlib.sha256(b"u\0done").hexdigest()[:24]
    rows = public_progress.function_rows(net, "g", {key}, True)["rows"]
    assert [r[0] for r in rows] == ["m", "a", ".", "s"] and [r[1] for r in rows] == [10, 20, 30, 40]
    assert [r[3] for r in rows] == ["done", "asm", "todo", "sdk"] and rows[0][6] == key and rows[2][6] == ""
    assert [r[3] for r in public_progress.function_rows(net, "g", set(), False)["rows"]] == ["", "", "", ""]
    assert public_progress.global_rows(net, "g", False)["rows"] == []
    assert public_progress._count_globals(net, net._project("g")) == 0


def test_the_header_chips_follow_the_apps():
    ov = {"platform_name": "Nintendo 64", "rom": {"game_code": "NABC", "region": "USA"},
          "compiler": {"name": "IDO 7.1", "flags": ["-O2", "-g3"]}}
    net = types.SimpleNamespace(overview=lambda slug, quick: ov)
    assert public_progress.about(net, "g") == {"console": "Nintendo 64", "code": "NABC", "region": "USA",
                                               "compiler": "IDO 7.1", "flags": "-O2 -g3"}
    assert public_progress.about(types.SimpleNamespace(), "g") == {}
    fork = {"kind": "fork", "origin": "repository", "platform_name": "Nintendo 64"}
    assert public_progress.about(types.SimpleNamespace(overview=lambda slug, quick: fork), "g")["public"] is True


def test_publish_all_publishes_every_project_and_reports_failures(tmp_path):
    from decompnet.app.engine import RomNetwork

    net = RomNetwork(tmp_path / "decomp.db", tmp_path)
    with net.store.tx() as db:
        for i, name in enumerate(("B game", "A game")):
            db.execute("INSERT INTO projects (id,slug,name,description,arch,big_endian,root,config) "
                       "VALUES (?,?,?,'','mips',1,'','{}')", (i + 1, f"p{i}", name))
    _signed_in(tmp_path)
    tried = []

    def one(slug):
        tried.append(slug)
        if slug == "p0":
            raise public_progress.NetworkError("no")

    result = public_progress.publish_all(net, tmp_path, lambda line: None, publish_one=one)
    assert tried == ["p1", "p0"] and result == {"published": 1, "failed": ["B game"]}
    assert public_progress.status(tmp_path, "p0")["published"] and public_progress.status(tmp_path, "p1")["published"]

    tried.clear()

    def full(slug):  # the page's database used its day: Publish all stops at the first game, not every game
        tried.append(slug)
        raise public_progress.OutOfAllowance("used")

    result = public_progress.publish_all(net, tmp_path, lambda line: None, publish_one=full)
    assert tried == ["p1"] and result == {"published": 0, "failed": []}


def test_publish_all_reports_which_project_of_how_many(tmp_path, monkeypatch):
    """Publish all showed only the current project's "117 / 117", never how many projects were done or which one."""
    from decompnet.app.engine import RomNetwork

    net = RomNetwork(tmp_path / "decomp.db", tmp_path)
    with net.store.tx() as db:
        for i, name in enumerate(("B game", "A game")):
            db.execute("INSERT INTO projects (id,slug,name,description,arch,big_endian,root,config) "
                       "VALUES (?,?,?,'','mips',1,'','{}')", (i + 1, f"p{i}", name))
    _signed_in(tmp_path)
    reports = []

    def log(line):
        pass
    log.progress = reports.append

    def publish(net_, home, slug, inner):  # a project's own publish reports its own count through the log it's given
        public_progress._progress(inner, 1, 2)
    monkeypatch.setattr(public_progress, "publish", publish)
    public_progress.publish_all(net, tmp_path, log)
    project = {"step_name": "Project", "steps": 2}
    assert reports == [{"phase": "Publishing", "step": 1, "game": "A game", **project},
                       {"phase": "Publishing matches", "done": 1, "total": 2, "step": 1, "game": "A game", **project},
                       {"phase": "Publishing", "step": 2, "game": "B game", **project},
                       {"phase": "Publishing matches", "done": 1, "total": 2, "step": 2, "game": "B game", **project}]


def test_a_busy_page_is_waited_out_not_given_up(monkeypatch):
    """Publish all hit the page's rate limit halfway through games, which then showed 0%."""
    import io
    import urllib.error
    calls, waits = [], []

    def urlopen(request, **_):
        calls.append(request)
        if len(calls) < 3:
            raise urllib.error.HTTPError(request.full_url, 429, "busy", {}, io.BytesIO(b"Too many requests"))
        return io.BytesIO(b'{"accepted": 40}')

    monkeypatch.setattr(public_progress.urllib.request, "urlopen", urlopen)
    assert public_progress._post("https://x/api/sync", "s", {}, wait=waits.append) == {"accepted": 40}
    assert len(calls) == 3 and waits == [5, 15]

    def refused(request, **_):
        raise urllib.error.HTTPError(request.full_url, 403, "no", {}, io.BytesIO(b"Another account"))

    monkeypatch.setattr(public_progress.urllib.request, "urlopen", refused)
    try:
        public_progress._post("https://x/api/sync", "s", {}, wait=waits.append)
    except public_progress.NetworkError as error:
        assert "Another account" in str(error)
    else:
        raise AssertionError("a refusal is not retried")


def test_the_pages_used_up_day_is_not_retried(monkeypatch):
    import io
    import urllib.error
    calls = []

    def urlopen(request, **_):
        calls.append(request)
        raise urllib.error.HTTPError(request.full_url, 507, "full", {}, io.BytesIO(b"today's allowance"))

    monkeypatch.setattr(public_progress.urllib.request, "urlopen", urlopen)
    try:
        public_progress._post("https://x/api/sync", "s", {}, wait=lambda s: None)
    except public_progress.OutOfAllowance:
        assert len(calls) == 1
    else:
        raise AssertionError("507 is the day's end")


def test_a_rom_projects_page_is_named_by_the_roms_sha1(tmp_path):
    """An existing page is renamed on the site; a second project of the same ROM keeps its own id."""
    sha1 = "ab" * 20
    public_progress.configure(tmp_path, "g", published=True)
    public_progress.configure(tmp_path, "h", published=True)
    _signed_in(tmp_path)
    data = public_progress.settings(tmp_path)
    old = data["projects"]["g"]["id"]
    sent = tmp_path / "public-progress" / f"{old}.json"
    sent.parent.mkdir(exist_ok=True)
    sent.write_text("{}")
    calls = []
    post = lambda url, token, body: calls.append((url.rsplit("/", 1)[1], body))
    cfg = {"rom": {"sha1": sha1.upper()}}
    assert public_progress.rom_sha1(None, {}, cfg) == sha1
    project = public_progress._rom_id(tmp_path, data, "g", sha1, print, post)
    assert project["id"] == sha1 and calls == [("rename", {"from": old, "to": sha1})]
    assert (sent.parent / f"{sha1}.json").exists() and not sent.exists()
    assert public_progress.settings(tmp_path)["projects"]["g"]["id"] == sha1
    data = public_progress.settings(tmp_path)
    keep = data["projects"]["h"]["id"]
    assert public_progress._rom_id(tmp_path, data, "h", sha1, print, post)["id"] == keep  # the address is taken
    assert public_progress._rom_id(tmp_path, data, "h", "", print, post)["id"] == keep  # no ROM yet


def test_a_forks_page_is_named_by_the_rom_in_its_folder(tmp_path):
    """A built fork names no file to provide: its folder is searched, an expected hash first, a decompressed image
    and build output last."""
    import hashlib
    big = lambda tag: tag * (1 << 20)
    (tmp_path / "build").mkdir()
    (tmp_path / "build" / "out.z64").write_bytes(big(b"b"))
    (tmp_path / "baserom-decompressed.z64").write_bytes(big(b"d"))
    (tmp_path / "game.z64").write_bytes(big(b"g"))
    console = types.SimpleNamespace(identity=lambda p: None, library_candidate=lambda p, n: True)
    digest = lambda tag: hashlib.sha1(big(tag)).hexdigest()
    assert public_progress.fork_rom_sha1(tmp_path, console, {}) == digest(b"g")
    assert public_progress.fork_rom_sha1(tmp_path, console, {"sha1": digest(b"b")}) == digest(b"b")
    assert public_progress.fork_rom_sha1(tmp_path, console, {"path": "build/out.z64"}) == digest(b"b")
    empty = tmp_path / "empty"
    empty.mkdir()
    assert public_progress.fork_rom_sha1(empty, console, {"sha1": "AB" * 20}) == "ab" * 20  # not placed yet
    assert public_progress.fork_rom_sha1(empty, console, {}) == ""


def test_two_projects_of_one_rom_are_one_page(tmp_path, monkeypatch):
    """The second project's matches join the first's page at the addresses it hasn't matched; its own page comes down."""
    sha1 = "cd" * 20
    stores = {}
    for slug, rows in {"a": [("f1", 0x100), ("f2", 0x200)], "b": [("x1", 0x100), ("x3", 0x300)]}.items():
        store = Store(tmp_path / f"{slug}.db")
        with store.tx() as db:
            for name, at in rows:
                db.execute("INSERT INTO functions (project_id, name, unit, vram, size, meta, status) "
                           "VALUES (1, ?, '', ?, 4, '{}', 'matched')", (name, at))
        stores[slug] = store
    projs = {s: {"id": 1, "slug": s, "name": s.upper(), "root": str(tmp_path)} for s in stores}
    net = types.SimpleNamespace(_project=projs.__getitem__, cfg=lambda p: {"platform": "n64", "rom": {"sha1": sha1}},
                                project_store=lambda pid: None, is_rom=lambda p: True)
    current = {}
    net.project_store = lambda pid: stores[current["slug"]]
    real_project = net._project
    def project(slug):
        current["slug"] = slug
        return real_project(slug)
    net._project = project
    def collect(net_, slug, names, repo):
        rows = stores[slug].all("SELECT name, unit FROM functions")
        import hashlib
        return {"title": slug, "functions": 3, "bytes": 12}, {
            hashlib.sha256(f"\0{r['name']}".encode()).hexdigest()[:24]: {"key": hashlib.sha256(f"\0{r['name']}".encode()).hexdigest()[:24], "name": r["name"], "size": 4, "link": "", "code": ""} for r in rows}
    monkeypatch.setattr(public_progress, "collect", collect)
    monkeypatch.setattr(public_progress, "repository", lambda *a: {"kind": "none"})
    monkeypatch.setattr(public_progress, "_folders", lambda *a: [])
    monkeypatch.setattr(public_progress, "details", lambda *a: {})
    monkeypatch.setattr(public_progress, "send_bundle", lambda *a: None)
    _signed_in(tmp_path)
    for slug in ("a", "b"):
        public_progress.configure(tmp_path, slug, published=True)
    data = public_progress.settings(tmp_path)
    old_b = data["projects"]["b"]["id"]
    (tmp_path / "public-progress").mkdir(exist_ok=True)
    (tmp_path / "public-progress" / f"{old_b}.json").write_text("{}")
    sent = []
    post = lambda url, token, body: sent.append((url.rsplit("/", 1)[1], body)) or {}
    public_progress.publish(net, tmp_path, "a", print, post=post)
    sent.clear()
    public_progress.publish(net, tmp_path, "b", print, post=post)
    assert ("remove", {"id": old_b}) in sent
    names = {f["name"] for kind, body in sent if kind == "sync" for f in body["upsert"]}
    assert names == {"x3"}  # f1/f2 were sent already; x1 is at f1's address; x3 is new
    assert all(body["game"]["id"] == sha1 for kind, body in sent if kind == "sync")


def _bundle_net(tmp_path, monkeypatch):
    import hashlib
    store = Store(tmp_path / "b.db")
    rows = [("f1", "src/a", 0x100, "int f1(void) { return 1; }"), ("f2", "src/b", 0x200, "int f2(void) { return 2; }")]
    with store.tx() as db:
        for name, unit, at, _ in rows:
            db.execute("INSERT INTO functions (project_id, name, unit, vram, size, meta, status) "
                       "VALUES (1, ?, ?, ?, 4, '{}', 'matched')", (name, unit, at))
        db.execute("INSERT INTO functions (project_id, name, unit, vram, size, meta, status, best_score) "
                   "VALUES (1, 'f3', 'src/c', 768, 4, '{}', 'open', 12)")

    def function_rows(net, pid, sources, names):
        out = [{"name": n, "unit": u, "vram": a, "status": "matched", "matched_source": c} for n, u, a, c in rows]
        out.append({"name": "f3", "unit": "src/c", "vram": 0x300, "status": "open", "matched_source": None,
                    "best_source": "int f3(void) { return 0; }", "best_score": 12})
        return [r for r in out if r["name"] in names]
    monkeypatch.setattr(public_progress.saves, "_function_rows", function_rows)
    proj = {"id": 1, "slug": "g", "name": "G", "root": str(tmp_path)}
    net = types.SimpleNamespace(_project=lambda slug: proj, project_store=lambda pid: store,
                                _context=lambda pid, unit: {"header": "typedef int s32;"} if unit == "" else None)
    keys = {hashlib.sha256(f"{u}\0{n}".encode()).hexdigest()[:24] for n, u, _, _ in rows}
    return net, keys


def test_a_bundle_goes_up_once_and_comes_back_whole(tmp_path, monkeypatch):
    """Others' matches for a ROM: content-named parts, sent once, checked on the way back."""
    net, keys = _bundle_net(tmp_path, monkeypatch)
    parts, manifest = public_progress.bundle(net, "g", keys)
    assert manifest["functions"] == 2 and manifest["attempts"] == 1 and sorted(parts) == manifest["parts"]
    page = {}

    def get(url):
        if url.endswith("/bundle"):
            return manifest
        return {"data": page.get(url.rsplit("/", 1)[1], "")}

    page.update(parts)
    found = public_progress.download("https://x", "ab" * 20, get=get)
    assert sorted(f["name"] for f in found["functions"]) == ["f1", "f2"] and found["headers"] == {"": "typedef int s32;"}
    assert [(f["name"], f["score"]) for f in found["attempts"]] == [("f3", 12)]
    assert len(parts) == 3  # matches, attempts and headers each in parts of their own
    import base64
    import gzip
    forged = base64.b64encode(gzip.compress(b'{"functions":[{"name":"f1","vram":256,"code":"evil"}]}')).decode()
    page.update({d: forged for d in parts})  # not what the list names: not used
    assert public_progress.download("https://x", "ab" * 20, get=get)["functions"] == []
    sent, kept = [], {}
    post = lambda url, session, body: sent.append(body) or {}
    data = {"url": "https://x", "session": "s"}
    public_progress.send_bundle(net, "g", data, {"id": "g"}, keys, kept, post, lambda: None)
    assert sent and sent[-1]["keep"] == manifest["parts"] and sent[-1]["blob"]["kind"] == "bundle"
    sent.clear()
    public_progress.send_bundle(net, "g", data, {"id": "g"}, keys, kept, post, lambda: None)
    assert sent == []  # nothing changed: nothing sent


def test_adopting_judges_every_function_here(tmp_path, monkeypatch):
    """Downloaded C counts only when this game's judge says it matches; a failing one doesn't stop the rest."""
    sha1 = "cd" * 20
    store = Store(tmp_path / "a.db")
    with store.tx() as db:
        for name, at, best in (("f1", 0x100, None), ("mine", 0x200, None), ("f3", 0x300, None),
                               ("a1", 0x400, 50), ("a2", 0x500, 5)):
            db.execute("INSERT INTO functions (project_id, name, unit, vram, size, meta, status, best_score) "
                       "VALUES (1, ?, '', ?, 4, '{}', 'open', ?)", (name, at, best))
    judged = []

    def attempt(agent, name, code, slug):
        judged.append(name)
        if name == "f3":
            raise public_progress.NetworkError("no verdict")
        with store.tx() as db:
            if code == "good":
                db.execute("UPDATE functions SET status='matched' WHERE name=?", (name,))
            elif code.startswith("try"):
                db.execute("UPDATE functions SET best_score=? WHERE name=?", (int(code[3:]), name))
        return {"matched": code == "good"}

    proj = {"id": 1, "slug": "g", "root": str(tmp_path)}
    net = types.SimpleNamespace(_project=lambda slug: proj, cfg=lambda p: {"rom": {"sha1": sha1}},
                                project_store=lambda pid: store, attempt=attempt, _syms={},
                                attribution_agent=lambda name: types.SimpleNamespace(id=7),
                                _next_version=lambda db, pid: 1)
    found = {"functions": [{"name": "f1", "vram": 0x100, "code": "good"},
                           {"name": "f2", "vram": 0x200, "code": "good"},  # renamed here: found by its address
                           {"name": "f3", "vram": 0x300, "code": "bad"}], "headers": {},
             "attempts": [{"name": "a1", "vram": 0x400, "code": "try20", "score": 20},  # beats ours (50)
                          {"name": "a2", "vram": 0x500, "code": "try9", "score": 9},  # ours is better (5)
                          {"name": "f1", "vram": 0x100, "code": "try3", "score": 3}]}  # matched just above
    monkeypatch.setattr(public_progress, "download", lambda url, s, get=None: found)
    result = public_progress.adopt(net, tmp_path, "g", lambda line: None)
    assert judged == ["f1", "mine", "f3", "a1"] and result == {"matched": 2, "tried": 4, "improved": 1}


def test_a_page_of_links_points_to_its_repository_instead_of_saying_nothing(tmp_path, monkeypatch):
    """A page published from a fork has no bundle, only links: adopting names the decomp to continue."""
    sha1, repo = "ef" * 20, "https://github.com/someone/some-decomp"
    proj = {"id": 1, "slug": "g", "root": str(tmp_path)}
    net = types.SimpleNamespace(_project=lambda slug: proj, cfg=lambda p: {"rom": {"sha1": sha1}})
    page = {f"https://x/g/{sha1}/data/functions": {"rows": [["m", None, 4, "f", -1, 0, "k1"], [".", None, 4, "g", -1, 0, ""],
                                                            ["p", None, 4, "h", -1, 0, "k2"]]},
            f"https://x/g/{sha1}/code/k1": {"code": "", "link": repo + "/blob/abc/src/f.c", "repo": repo}}
    monkeypatch.setattr(public_progress, "settings", lambda home: {"url": "https://x"})
    said = []
    result = public_progress.adopt(net, tmp_path, "g", said.append, get=page.get)
    assert result == {"matched": 0, "tried": 0}
    assert "2 matches" in said[-1] and repo in said[-1] and "Continue a community decomp" in said[-1]
    page.pop(f"https://x/g/{sha1}/data/functions")  # no page at all: nothing published
    public_progress.adopt(net, tmp_path, "g", said.append, get=page.get)
    assert said[-1] == "No one has published matches for this game yet."


def test_the_rom_map_is_the_saved_scans_regions_with_groups_as_one(monkeypatch):
    from decompnet.app import view_cache
    report = {"available": True, "size": 64, "regions": [
        {"id": 1, "start": 0, "end": 16, "kind": "code", "functions": ["main"]},
        {"id": 2, "start": 16, "end": 32, "kind": "image", "annotation": {"name": "logo"}},
        {"id": 3, "start": 32, "end": 48, "kind": "image"}],
        "asset_groups": [{"label": "Textures", "region_ids": [2, 3], "start": 16, "end": 48}]}
    monkeypatch.setattr(view_cache, "load", lambda net, proj, name: report if name == "rom-explorer" else None)
    net = types.SimpleNamespace(_project=lambda slug: {"id": 1})
    assert public_progress.rom_rows(net, "g", True)["rows"] == [[0, 16, "code", "main", 0], [16, 48, "image", "Textures", 1]]
    assert all(r[3] == "" for r in public_progress.rom_rows(net, "g", False)["rows"])
    monkeypatch.setattr(view_cache, "load", lambda *a: None)
    assert public_progress.rom_rows(net, "g", True) == {"rows": []}


def test_review_judges_each_submission_here_and_sends_the_verdict(monkeypatch, tmp_path):
    monkeypatch.setenv("DECOMP_PUBLIC_PROGRESS_URL", "https://page")
    public_progress._write(tmp_path / "public-progress.json", {
        "url": "https://page", "session": "s", "projects": {"game": {"id": "a" * 40, "published": True}}})
    tried, verdicts, published = [], [], []
    agent = types.SimpleNamespace(id=7)

    class Store:
        def tx(self):
            import contextlib
            return contextlib.nullcontext(types.SimpleNamespace(execute=lambda *a: None))

    def attempt(who, name, source, slug):
        tried.append((name, source, slug))
        return {"matched": source == "good"}
    net = types.SimpleNamespace(attribution_agent=lambda name: agent, attempt=attempt,
                                _project=lambda slug: {"id": 1}, project_store=lambda pid: Store())
    answers = {"https://page/api/review/games": {"games": [{"game": "a" * 40, "n": 2}, {"game": "b" * 40, "n": 1}]},
               f"https://page/api/review/pending?game={'a' * 40}&limit=200": {"pending": [
                   {"id": 1, "name": "f", "source": "good", "login": "x"}, {"id": 2, "name": "g", "source": "bad", "login": "y"}]}}
    monkeypatch.setattr(public_progress, "publish", lambda net, home, slug, log: published.append(slug))
    result = public_progress.review(net, tmp_path, lambda m: None, get=answers.get,
                                    post=lambda url, session, data: verdicts.append(data) or {})
    assert result == {"judged": 2, "matched": 1}
    assert [v["score"] for v in verdicts] == [0, None] and [v["id"] for v in verdicts] == [1, 2]
    assert tried[0] == ("f", "good", "game") and published == ["game"]


def test_the_work_list_has_open_functions_and_symbols_never_bytes(monkeypatch):
    rows = [{"name": "done", "unit": "a", "vram": 0x80001000, "rom_offset": 0x1000, "size": 8, "relocs": None,
             "status": "matched", "meta": None, "target": b"x", "best_score": 0},
            {"name": "open", "unit": "a", "vram": 0x80001008, "rom_offset": 0x1008, "size": 16,
             "relocs": "[[4, 4, 2147487744]]", "status": "open", "meta": None, "target": b"x", "best_score": 12}]
    store = types.SimpleNamespace(all=lambda sql, *a: rows)
    cfg = {"platform": "N64", "compiler": {"toolchain": "ido-7.1", "flags": ["-O2"]}}
    net = types.SimpleNamespace(_project=lambda slug: {"id": 1, "arch": "mips", "big_endian": 1}, is_rom=lambda p: True,
                                cfg=lambda p: cfg, project_store=lambda pid: store)
    monkeypatch.setattr(public_progress, "global_rows", lambda net, slug, names: {"rows": [[0x80200000, "gData", "gData", "s32", 4]]})
    work = public_progress.work_rows(net, "g", True)
    assert [r[1] for r in work["rows"]] == ["open"]
    assert work["rows"][0][3:] == [0x80001008, 0x1008, 16, 0, [[4, 4, 0x80001000]], 12]
    assert work["compilers"] == [{"toolchain": "ido-7.1", "flags": ["-O2"]}]
    assert work["symbols"] == {"done": [0x80001000, 8], "open": [0x80001008, 16], "gData": [0x80200000, 4]}
    assert "x" not in json.dumps(work["rows"])
    assert public_progress.work_rows(net, "g", False)["rows"] == []
