from types import SimpleNamespace

from decompnet.app.forkengine import ForkEngine


def _unit(name: str, src: str, matched: bool = True) -> dict:
    return {
        "name": name,
        "metadata": {"source_path": src},
        "measures": {
            "total_code": 100,
            "matched_code": 100 if matched else 50,
            "total_data": 0,
            "matched_data": 0,
        },
    }


def _engine(cfg: dict | None) -> ForkEngine:
    eng = object.__new__(ForkEngine)
    eng.net = SimpleNamespace(config=lambda _proj: cfg)
    eng._held = lambda _proj, _name: False
    return eng


def test_link_candidates_skips_known_link_failed_sources():
    eng = _engine({"link_failed": {"src/broken.c": "multiply-defined"}})
    fp = SimpleNamespace(
        link_states=lambda: {
            "src/broken.c": ("NonMatching",),
            "src/clean.c": ("NonMatching",),
            "src/already.c": ("Matching",),
        }
    )
    rep = {
        "units": [
            _unit("main/broken", "src/broken.c", matched=True),
            _unit("main/clean", "src/clean.c", matched=True),
            _unit("main/already", "src/already.c", matched=True),
        ]
    }
    assert eng.link_candidates({"id": 1}, fp, rep) == ["src/clean.c"]


def test_link_candidates_handles_missing_or_malformed_config():
    for cfg in (None, {}, {"link_failed": None}, {"link_failed": ["not-a-dict"]}):
        eng = _engine(cfg)
        fp = SimpleNamespace(link_states=lambda: {"src/clean.c": ("NonMatching",)})
        rep = {"units": [_unit("main/clean", "src/clean.c", matched=True)]}
        assert eng.link_candidates({"id": 1}, fp, rep) == ["src/clean.c"]
