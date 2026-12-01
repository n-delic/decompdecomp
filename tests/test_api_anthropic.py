"""The API helper's native Anthropic route (agents/api_anthropic.py): Anthropic's OpenAI-compatible endpoint has no
prompt caching and ignores the effort setting, so an endpoint at api.anthropic.com speaks the Messages API, translated
at the edge from and to the chat-completions conversation the helper's loop keeps."""

import json
import threading

import httpx
import pytest

from decompnet.agents import api
from decompnet.agents import api_anthropic as native

TOOLS = [{"type": "function", "function": {"name": "claim_function", "description": "Claim one.",
                                           "parameters": {"type": "object", "properties": {"function": {"type": "string"}}}}}]


def chat(messages, model="claude-opus-5-5", **kw):
    return {"model": model, "messages": messages, "tools": TOOLS, "tool_choice": "auto"} | kw


def test_an_anthropic_address_is_native_whatever_its_path():
    assert native.is_native({"provider": "anthropic"})
    assert native.is_native({"provider": "custom", "base_url": "https://api.anthropic.com/v1/messages"})
    assert not native.is_native({"provider": "openai", "base_url": "https://api.openai.com/v1"})
    assert native.base_url("https://api.anthropic.com/v1/messages/") == "https://api.anthropic.com/v1"
    assert native.base_url("https://api.anthropic.com/v1") == "https://api.anthropic.com/v1"


def test_a_request_caches_its_prefix_and_takes_the_effort_setting():
    body = native.request(chat([{"role": "system", "content": "rules"}, {"role": "user", "content": "go"}],
                               reasoning_effort="minimal"))
    assert body["system"] == [{"type": "text", "text": "rules", "cache_control": {"type": "ephemeral"}}]
    assert body["cache_control"] == {"type": "ephemeral"}  # the automatic breakpoint at the conversation's end
    assert body["messages"] == [{"role": "user", "content": [{"type": "text", "text": "go"}]}]
    assert body["tools"] == [{"name": "claim_function", "description": "Claim one.", "input_schema": TOOLS[0]["function"]["parameters"]}]
    assert body["tool_choice"] == {"type": "auto"} and body["output_config"] == {"effort": "low"}
    assert body["thinking"] == {"type": "adaptive", "display": "summarized",
                                "block_binding": {"prefix_mismatch_behavior": "drop_block"}}
    assert body["fallbacks"] == "default" and body["max_tokens"] >= native.MAX_TOKENS
    assert "temperature" not in body and "reasoning_effort" not in body
    h = native.headers("sk-ant-x", "claude-opus-5-5")
    assert h["x-api-key"] == "sk-ant-x" and "authorization" not in {k.lower() for k in h}
    assert set(h["anthropic-beta"].split(",")) == {native.BINDING_BETA, native.FALLBACK_BETA}


def test_older_models_get_no_thinking_settings_they_would_refuse():
    for model in ("claude-haiku-4-5-20251001", "claude-sonnet-4-5", "claude-3-7-sonnet-20250219"):
        body = native.request(chat([{"role": "user", "content": "go"}], model=model))
        assert "thinking" not in body and "fallbacks" not in body, model
        assert "anthropic-beta" not in native.headers("k", model)
    body = native.request(chat([{"role": "user", "content": "go"}], model="claude-opus-4-6"))
    assert body["thinking"] == {"type": "adaptive", "display": "summarized"}  # adaptive, not bound to the conversation


def answer(*blocks, stop="tool_use"):
    return {"id": "msg_1", "model": "claude-opus-5-5", "stop_reason": stop, "content": list(blocks),
            "usage": {"input_tokens": 10, "cache_read_input_tokens": 900, "cache_creation_input_tokens": 50, "output_tokens": 7}}


THINK = {"type": "thinking", "thinking": "Easiest first.", "signature": "sig=="}
CALL = {"type": "tool_use", "id": "toolu_1", "name": "claim_function", "input": {"function": "f"}}


def test_thinking_goes_back_verbatim_until_its_turn_is_trimmed():
    out = native.reply(answer(THINK, {"type": "text", "text": "Claiming."}, CALL))
    msg = out["choices"][0]["message"]
    assert msg["content"] == "Claiming." and msg["reasoning_content"] == "Easiest first."
    assert json.loads(msg["tool_calls"][0]["function"]["arguments"]) == {"function": "f"}
    assert api.api_usage(out["usage"]) == {"input": 10, "cache_read": 900, "cache_write": 50, "output": 7, "turns": 1}
    convo = [{"role": "system", "content": "rules"}, {"role": "user", "content": "go"}, msg,
             {"role": "tool", "tool_call_id": "toolu_1", "content": "claimed f"}]
    sent = native.request(chat(convo))["messages"]
    assert sent[1] == {"role": "assistant", "content": [THINK, {"type": "text", "text": "Claiming."}, CALL]}
    assert sent[2] == {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_1", "content": "claimed f"}]}
    msg["content"] = "Clai[... trimmed]"  # fit() shortened an old turn: its thinking no longer fits it
    sent = native.request(chat(convo))["messages"]
    assert [b["type"] for b in sent[1]["content"]] == ["text", "tool_use"]


def test_tool_results_pair_with_their_calls():
    calls = [{"id": i, "type": "function", "function": {"name": "claim_function", "arguments": "{}"}} for i in ("a", "b")]
    convo = [{"role": "user", "content": "go"}, {"role": "assistant", "content": None, "tool_calls": calls},
             {"role": "tool", "tool_call_id": "a", "content": "error: no such function"},
             {"role": "user", "content": "Resume after interruption."},
             {"role": "tool", "tool_call_id": "zzz", "content": "orphan"}]
    sent = native.request(chat(convo))["messages"]
    assert len(sent) == 3 and sent[2]["role"] == "user"
    blocks = sent[2]["content"]
    assert [(b["type"], b.get("tool_use_id")) for b in blocks] == [("tool_result", "a"), ("tool_result", "b"), ("text", None)]
    assert blocks[0]["is_error"] and blocks[1]["is_error"] and "interrupted" in blocks[1]["content"]


def test_a_compaction_without_tools_reads_calls_as_text():
    calls = [{"id": "a", "type": "function", "function": {"name": "claim_function", "arguments": "{}"}}]
    convo = [{"role": "system", "content": "rules"}, {"role": "user", "content": "go"},
             {"role": "assistant", "content": None, "tool_calls": calls}, {"role": "tool", "tool_call_id": "a", "content": "ok"},
             {"role": "user", "content": "Compact the focused work."}]
    body = native.request({"model": "claude-opus-5-5", "messages": convo, "max_tokens": 1600})
    assert "tools" not in body
    kinds = {b["type"] for m in body["messages"] for b in m["content"]}
    assert kinds == {"text"}


def test_a_refusal_says_so():
    msg = native.reply(answer(stop="refusal") | {"stop_details": {"category": "cyber", "explanation": None}})["choices"][0]["message"]
    assert "declined" in msg["content"] and "cyber" in msg["content"] and "tool_calls" not in msg


def test_the_messages_endpoint_is_called_and_a_refused_thinking_block_is_dropped():
    seen = []

    def handler(r: httpx.Request) -> httpx.Response:
        body = json.loads(r.content)
        seen.append((str(r.url), dict(r.headers), body))
        if any(b.get("type") == "thinking" for m in body["messages"] for b in m["content"]):
            return httpx.Response(400, json={"type": "error", "error": {"type": "invalid_request_error", "message":
                "messages.1.content.0: Invalid `signature` in `thinking` block. The block is bound to a different conversation."}})
        return httpx.Response(200, json=answer({"type": "text", "text": "Done."}, stop="end_turn"))

    old = native.reply(answer(THINK, CALL))["choices"][0]["message"]
    convo = [{"role": "user", "content": "go"}, old, {"role": "tool", "tool_call_id": "toolu_1", "content": "ok"}]
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        r = api._complete(client, "https://api.anthropic.com/v1", native.headers("sk-ant-x", "claude-opus-5-5"),
                          chat(convo), threading.Event(), native=True)
    assert r.status_code == 200 and r.json()["choices"][0]["message"]["content"] == "Done."
    assert [u for u, _, _ in seen] == ["https://api.anthropic.com/v1/messages"] * 2
    assert seen[0][1]["x-api-key"] == "sk-ant-x" and seen[0][1]["anthropic-version"] == native.VERSION
    assert [b["type"] for b in seen[1][2]["messages"][1]["content"]] == ["tool_use"]


def test_the_estimate_counts_a_reply_once():
    msg = native.reply(answer({"type": "text", "text": "x" * 3000}, stop="end_turn"))["choices"][0]["message"]
    assert api._tokens(msg) < api._tokens({"role": "assistant", "content": "x" * 3000}) + 50


def test_the_helper_loop_runs_through_the_messages_api(tmp_path, monkeypatch):
    """The whole loop with no compiler: each step goes to /v1/messages, the model's thinking goes back with the calls it
    made, the effort setting is sent, and cache reads are counted."""
    from decompnet.app import agents, tools
    from tests.test_agents import _game
    net = _game(tmp_path)
    manager = agents.Manager(net, tmp_path, "http://127.0.0.1:9/mcp")
    monkeypatch.setattr(manager, "prepare_session", lambda *a, **kw: None)
    monkeypatch.setattr(manager, "prompt", lambda s: "match a function")
    monkeypatch.setattr(manager, "app_instructions", lambda s: "rules")
    s = agents.Session("api-a", "api", "Anthropic #1", "game", "api-a", {
        "provider": "custom", "base_url": "https://api.anthropic.com/v1/messages", "model": "claude-opus-5-5",
        "api_key": "sk-ant-test", "effort": "xhigh", "max_steps": 3})
    agent, _ = net.local_agent(s.agent_name)
    seen = []

    def provider(r: httpx.Request) -> httpx.Response:
        body = json.loads(r.content)
        seen.append((r.url.path, r.headers.get("x-api-key"), body))
        n = len(seen)
        blocks = [{"type": "thinking", "thinking": f"step {n}", "signature": f"sig{n}"},
                  {"type": "tool_use", "id": f"toolu_{n}", "name": "project_info", "input": {}}]
        return httpx.Response(200, json={"id": f"msg_{n}", "model": "claude-opus-5-5", "stop_reason": "tool_use",
                                         "content": blocks, "usage": {"input_tokens": 3, "cache_read_input_tokens": 1000,
                                                                      "cache_creation_input_tokens": 20, "output_tokens": 9}})

    real = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(provider), **kw))
    monkeypatch.setattr(tools, "call", lambda *args: "measured facts")
    assert api.API.run(manager, s, agent)
    assert [(path, key) for path, key, _ in seen] == [("/v1/messages", "sk-ant-test")] * 3
    last = seen[-1][2]
    assert last["output_config"] == {"effort": "xhigh"} and last["system"][0]["text"] == "rules"
    turns = last["messages"]
    assert [t["role"] for t in turns] == ["user", "assistant", "user", "assistant", "user"]
    assert turns[1]["content"][0] == {"type": "thinking", "thinking": "step 1", "signature": "sig1"}
    assert turns[4]["content"] == [{"type": "tool_result", "tool_use_id": "toolu_2", "content": "measured facts"}]
    assert s.usage["cache_read"] == 3000 and s.usage["cache_write"] == 60 and s.usage["input"] == 9


def test_every_model_with_server_side_fallbacks_asks_for_them():
    """Fable 5 has them too: the pattern took only 5.1 and 5.2. Haiku 5.5 has none."""
    for model in ("claude-fable-5", "claude-fable-5-1", "claude-fable-5-2", "claude-opus-5", "claude-opus-5-5",
                  "claude-sonnet-5-5"):
        assert native.request(chat([{"role": "user", "content": "go"}], model=model))["fallbacks"] == "default", model
        assert native.FALLBACK_BETA in native.headers("k", model)["anthropic-beta"], model
    for model in ("claude-haiku-5-5", "claude-sonnet-5", "claude-opus-4-8"):
        assert "fallbacks" not in native.request(chat([{"role": "user", "content": "go"}], model=model)), model


def test_a_request_streams_with_room_for_thinking():
    body = native.request(chat([{"role": "user", "content": "go"}], reasoning_effort="max"))
    assert body["stream"] is True and body["max_tokens"] == native.MAX_TOKENS == 64000
    old = native.request(chat([{"role": "user", "content": "go"}], model="claude-haiku-4-5"))
    assert old["stream"] is True and old["max_tokens"] == native.OLD_MAX_TOKENS


def events(message, end=True):
    """A Messages answer as the API streams it, its text, thinking and tool input in pieces."""
    out = [{"type": "message_start", "message": message | {"content": [], "stop_reason": None, "usage":
            message["usage"] | {"output_tokens": 1}}}, {"type": "ping"}]
    for i, b in enumerate(message["content"]):
        deltas, start = [], dict(b)
        for key, kind in (("text", "text_delta"), ("thinking", "thinking_delta"), ("signature", "signature_delta")):
            if key in b:
                start[key] = ""
                half = len(b[key]) // 2
                deltas += [{"type": kind, key: b[key][:half]}, {"type": kind, key: b[key][half:]}]
        if b["type"] == "tool_use":
            start["input"] = {}
            text = b["input"] if isinstance(b["input"], str) else json.dumps(b["input"])
            deltas += [{"type": "input_json_delta", "partial_json": t} for t in ("", text[:5], text[5:])]
        out += [{"type": "content_block_start", "index": i, "content_block": start},
                *({"type": "content_block_delta", "index": i, "delta": d} for d in deltas),
                {"type": "content_block_stop", "index": i}]
    out.append({"type": "message_delta", "delta": {"stop_reason": message["stop_reason"],
                                                   "stop_details": message.get("stop_details")},
                "usage": {"output_tokens": message["usage"]["output_tokens"], "input_tokens": None}
                | {k: v for k, v in message["usage"].items() if k == "iterations"}})
    return out + [{"type": "message_stop"}] * end


def sse(items):
    text = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in items)
    return httpx.Response(200, headers={"content-type": "text/event-stream; charset=utf-8"}, text=text)


def ask(answers, monkeypatch, stop=None):
    """What `_complete` returns when the server gives `answers` in turn, and how many it took."""
    monkeypatch.setattr(api, "API_RETRY_WAIT", 0)
    left = list(answers)
    with httpx.Client(transport=httpx.MockTransport(lambda r: left.pop(0))) as client:
        r = api._complete(client, "https://api.anthropic.com/v1", {}, chat([{"role": "user", "content": "go"}]),
                          stop or threading.Event(), native=True)
    return r, len(answers) - len(left)


def test_a_streamed_answer_reads_as_a_whole_one(monkeypatch):
    whole = answer(THINK, {"type": "text", "text": "Claiming."}, CALL, CALL | {"id": "toolu_2", "input": {}})
    r, _ = ask([sse(events(whole))], monkeypatch)
    assert r.status_code == 200
    assert r.json() == native.reply(whole)


def test_a_broken_stream_is_asked_again(monkeypatch):
    whole = answer({"type": "text", "text": "Done."}, stop="end_turn")
    overloaded = {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}
    cut = httpx.Response(200, headers={"content-type": "text/event-stream"}, text='data: {"type": "message_st')
    r, asked = ask([sse(events(whole)[:4] + [overloaded]), sse(events(whole, end=False)), cut, sse(events(whole))],
                   monkeypatch)
    assert asked == 4 and r.json()["choices"][0]["message"]["content"] == "Done."
    limited = {"type": "error", "error": {"type": "rate_limit_error", "message": "slow down"}}
    r, asked = ask([sse([limited])], monkeypatch)
    assert (r.status_code, asked) == (429, 1) and "slow down" in r.text


def test_stopping_a_helper_ends_its_streaming_reply(monkeypatch):
    stop = threading.Event()
    stop.set()
    r, asked = ask([sse(events(answer(CALL)))], monkeypatch, stop)
    assert (r.status_code, asked) == (api.STOPPED, 1)


def test_a_call_cut_off_or_declined_is_not_run(monkeypatch):
    cut = answer(THINK, CALL, CALL | {"id": "toolu_2", "input": '{"function": "f'}, stop="max_tokens")
    msg = ask([sse(events(cut))], monkeypatch)[0].json()["choices"][0]["message"]
    assert [c["id"] for c in msg["tool_calls"]] == ["toolu_1"] and msg[native.NATIVE] == [THINK, CALL]
    msg = native.reply(answer(THINK, CALL, stop="refusal"))["choices"][0]["message"]
    assert "tool_calls" not in msg and "declined" in msg["content"]


def test_a_fallback_partway_sends_back_only_what_the_api_takes():
    """The declined model's thinking and calls don't go back and its calls aren't run; the `fallback` block stays."""
    switch = {"type": "fallback", "from": {"model": "claude-opus-5-5"}, "to": {"model": "claude-opus-4-8"},
              "trigger": {"type": "refusal", "category": "cyber"}}
    after = [THINK | {"signature": "other"}, CALL | {"id": "toolu_9"}]
    msg = native.reply(answer(THINK, {"type": "text", "text": "First"}, CALL, switch, *after))["choices"][0]["message"]
    kept = [{"type": "text", "text": "First"}, switch, *after]
    assert msg[native.NATIVE] == kept and [c["id"] for c in msg["tool_calls"]] == ["toolu_9"]
    sent = native.request(chat([{"role": "user", "content": "go"}, msg,
                                {"role": "tool", "tool_call_id": "toolu_9", "content": "ok"}]))["messages"]
    assert sent[1]["content"] == kept


@pytest.mark.parametrize("category, wrote, spent", [
    ("cyber", 0, {"input": 400, "output": 60}),  # declined before any output: reported, not billed
    ("bio", 0, {"input": 900, "output": 60}),  # ... billed in this category
    (None, 8, {"input": 900, "output": 68}),  # declined partway: billed
])
def test_spend_counts_the_billed_attempts(category, wrote, spent):
    switch = {"type": "fallback", "from": {}, "to": {}, "trigger": {"type": "refusal", "category": category}}
    body = answer(switch, {"type": "text", "text": "ok"}, stop="end_turn") | {"usage": {
        "input_tokens": 400, "output_tokens": 60, "iterations": [
            {"type": "message", "input_tokens": 500, "output_tokens": wrote},
            {"type": "fallback_message", "input_tokens": 400, "output_tokens": 60}]}}
    used = api.api_usage(native.reply(body)["usage"])
    assert {k: used[k] for k in spent} == spent and used["turns"] == 1


def run_loop(tmp_path, monkeypatch, answers):
    from decompnet.app import agents, tools
    from tests.test_agents import _game
    net = _game(tmp_path)
    manager = agents.Manager(net, tmp_path, "http://127.0.0.1:9/mcp")
    monkeypatch.setattr(manager, "prepare_session", lambda *a, **kw: None)
    monkeypatch.setattr(manager, "prompt", lambda s: "match a function")
    monkeypatch.setattr(manager, "app_instructions", lambda s: "rules")
    monkeypatch.setattr(tools, "call", lambda *args: "measured facts")
    s = agents.Session("api-a", "api", "Anthropic #1", "game", "api-a", {
        "provider": "anthropic", "base_url": "https://api.anthropic.com/v1", "model": "claude-opus-5-5", "api_key": "k"})
    agent, _ = net.local_agent(s.agent_name)
    left, real = list(answers), httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(lambda r: left.pop(0)), **kw))
    return api.API.run(manager, s, agent), s


REFUSED = answer(stop="refusal") | {"stop_details": {"category": "bio", "explanation": "It could enable harm."}}
WORK = answer({"type": "tool_use", "id": "toolu_1", "name": "project_info", "input": {}})


@pytest.mark.parametrize("before", [[], [WORK]], ids=["first turn", "after a tool call"])
@pytest.mark.parametrize("last, said", [(REFUSED, "It could enable harm."),
                                        (answer(THINK, stop="max_tokens"), "lower effort")], ids=["refusal", "max_tokens"])
def test_the_loop_says_why_a_reply_stopped(tmp_path, monkeypatch, before, last, said):
    """A declined or cut-off first reply was reported as a model that can't call tools, and five of them paused the
    helper with that; after a tool call, as a session that ended without compiling anything."""
    ok, s = run_loop(tmp_path, monkeypatch, [sse(events(a)) for a in [*before, last]])
    assert ok is False and said in s.error and "without calling a tool" not in s.error


def test_an_answer_that_is_no_message_names_the_messages_address(tmp_path, monkeypatch):
    for n, page in enumerate((httpx.Response(200, text="<html>proxy</html>"), httpx.Response(200, json={"ok": True}))):
        (home := tmp_path / str(n)).mkdir()
        with monkeypatch.context() as m:
            ok, s = run_loop(home, m, [page])
        assert ok is False and "https://api.anthropic.com/v1/messages answered" in s.error
        assert "LM Studio" not in s.error and "chat/completions" not in s.error


@pytest.mark.parametrize("last", [
    sse(events(REFUSED)), sse(events(answer({"type": "text", "text": "Best score 40, tried"}, stop="max_tokens"))),
    sse(events(answer({"type": "text", "text": "Best"}, stop="end_turn"), end=False))],
    ids=["declined", "cut off", "broken stream"])
def test_a_compaction_that_failed_keeps_the_history(last):
    """Its text ("The model declined this request", half a summary) would replace everything the helper had done."""
    from types import SimpleNamespace
    work = [native.reply(WORK)["choices"][0]["message"], {"role": "tool", "tool_call_id": "toolu_1", "content": "facts"}]
    messages = [{"role": "system", "content": "rules"}, {"role": "user", "content": "go"}, *work * 4]
    before = json.loads(json.dumps(messages))
    session = SimpleNamespace(record=None, push=lambda *a: None)
    manager = SimpleNamespace(account=lambda *a: None)
    for reply, done in ((last, False), (sse(events(answer({"type": "text", "text": "Best score 40."}, stop="end_turn"))), True)):
        with httpx.Client(transport=httpx.MockTransport(lambda r, reply=reply: reply)) as client:
            assert api.compact_focus(client, "https://api.anthropic.com/v1", {}, "claude-opus-5-5", messages, 10000,
                                     manager, session, native=True) is done
        assert (messages == before) is not done
    assert "Best score 40." in messages[2]["content"]
