import json
import stat
from types import SimpleNamespace

import httpx
import pytest

from decompnet.app import lend_pairing
from decompnet.network import NetworkError


def reply(status, body):
    return SimpleNamespace(status_code=status, json=lambda: body)


def test_a_code_is_traded_for_a_token_that_only_its_owner_can_read(tmp_path):
    seen = []

    def post(url, **kwargs):
        seen.append((url, kwargs["json"]))
        return reply(200, {"name": "laptop", "token": "dd_secret"})

    item = lend_pairing.pair(tmp_path, "http://studio.tail.ts.net:8080/", "ABCDE-23456", "laptop", post=post)
    assert seen == [("http://studio.tail.ts.net:8080/v1/pair", {"code": "ABCDE-23456", "name": "laptop"})]
    assert item["server"] == "http://studio.tail.ts.net:8080"
    assert lend_pairing.read_pairs(tmp_path)[0]["token"] == "dd_secret"
    assert stat.S_IMODE(lend_pairing.pairs_file(tmp_path).stat().st_mode) == 0o600
    lend_pairing.pair(tmp_path, "http://studio.tail.ts.net:8080", "ABCDE-23456", "laptop", post=post)
    assert len(lend_pairing.read_pairs(tmp_path)) == 1  # pairing again replaces the old pairing
    assert lend_pairing.unpair(tmp_path, "http://studio.tail.ts.net:8080")
    assert lend_pairing.read_pairs(tmp_path) == []


def test_no_code_is_sent_for_a_computer_of_the_hosts_own_account(tmp_path):
    seen = []

    def post(url, **kwargs):
        seen.append(kwargs["json"])
        return reply(200, {"name": "mini", "token": "dd_t"})

    assert lend_pairing.pair(tmp_path, "studio", "", "mini", post=post)["server"] == "http://studio:6491"
    assert seen == [{"code": "", "name": "mini"}]


def test_a_host_that_refuses_or_is_unreachable_says_what_to_do(tmp_path):
    with pytest.raises(NetworkError, match="expired"):
        lend_pairing.pair(tmp_path, "http://h:1", "X", "n",
                          post=lambda url, **kw: reply(409, {"error": "that pairing code is wrong, already used or expired"}))

    def down(url, **kwargs):
        raise httpx.ConnectError("refused")

    with pytest.raises(NetworkError, match="tailnet"):
        lend_pairing.pair(tmp_path, "http://h:1", "X", "n", post=down)
    with pytest.raises(NetworkError, match="not a pairing"):
        lend_pairing.pair(tmp_path, "http://h:1", "X", "n", post=lambda url, **kw: reply(200, {}))
    assert lend_pairing.read_pairs(tmp_path) == []


@pytest.mark.parametrize("server", ["", "   ", "ftp://studio", "http://studio/path", "http://studio/?a=1", "a b",
                                    "http://user:pw@studio", "studio:notaport"])
def test_only_a_host_name_or_address_is_accepted(server):
    with pytest.raises(NetworkError, match="tailnet name"):
        lend_pairing.clean_server(server)


@pytest.mark.parametrize("typed, stored", [
    ("studio", "http://studio:6491"), (" Studio.my-tailnet.ts.net ", "http://Studio.my-tailnet.ts.net:6491"),
    ("100.64.0.5", "http://100.64.0.5:6491"), ("studio:7000", "http://studio:7000"),
    ("http://studio:6491/", "http://studio:6491"), ("https://studio.example", "https://studio.example"),
    ("http://studio", "http://studio")])
def test_whatever_is_typed_is_stored_as_one_address(typed, stored):
    assert lend_pairing.clean_server(typed) == stored


def test_the_host_asks_for_a_code_with_its_admin_token():
    seen = []

    def post(url, **kwargs):
        seen.append((url, kwargs["headers"]))
        return reply(200, {"code": "ABCDE-23456", "expires_in": 600.0})

    assert lend_pairing.new_code("http://h:1", "dd_admin", post=post)["code"] == "ABCDE-23456"
    assert seen == [("http://h:1/v1/pairing", {"Authorization": "Bearer dd_admin"})]


def test_the_command_pairs_lists_and_removes(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(lend_pairing.httpx, "post", lambda url, **kw: reply(200, {"name": "n", "token": "t"}))
    args = SimpleNamespace(list=False, remove=None, server="http://h:1", code="C", name="")
    assert lend_pairing.main(args, tmp_path) == 0
    assert lend_pairing.main(SimpleNamespace(list=True, remove=None, server=None, code=None, name=None), tmp_path) == 0
    assert "http://h:1  as n" in capsys.readouterr().out
    assert lend_pairing.main(SimpleNamespace(list=False, remove="http://h:1", server=None, code=None, name=None), tmp_path) == 0
    assert json.loads(lend_pairing.pairs_file(tmp_path).read_text()) == []
