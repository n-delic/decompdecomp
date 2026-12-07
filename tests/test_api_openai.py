import json

import httpx
import pytest

from decompnet.agents import api
from decompnet.app import agents, tools
from tests.test_agents import _game

ERROR = ("Function tools with reasoning_effort are not supported for gpt-6.2-sol in /v1/chat/completions. "
         "To use function tools, use /v1/responses or set reasoning_effort to 'none'.")


@pytest.mark.parametrize("effort", ["high", None])
@pytest.mark.parametrize("direct", [False, True])
def test_reasoning_tools_use_responses_for_the_rest_of_the_session(tmp_path, monkeypatch, effort, direct):
    net = _game(tmp_path)
    manager = agents.Manager(net, tmp_path, "http://127.0.0.1:9/mcp")
    monkeypatch.setattr(manager, "prepare_session", lambda *a, **kw: None)
    monkeypatch.setattr(manager, "prompt", lambda s: "match a function")
    monkeypatch.setattr(manager, "app_instructions", lambda s: "rules")
    monkeypatch.setattr(tools, "call", lambda *args: "measured facts")
    model = "gpt-6.2-sol" if direct else "another-reasoning-model"
    session = agents.Session("api-a", "api", "OpenAI #1", "game", "api-a", {
        "provider": "openai", "base_url": "https://api.openai.com/v1", "model": model,
        "api_key": "test", "effort": effort, "max_steps": 2})
    agent, _ = net.local_agent(session.agent_name)
    sent = []
    reasoning = {"id": "rs_1", "type": "reasoning", "summary": [], "encrypted_content": "opaque"}
    call = {"id": "fc_1", "type": "function_call", "call_id": "call_1", "name": "project_info", "arguments": "{}"}

    def provider(request):
        body = json.loads(request.content)
        sent.append((request.url.path, body))
        assert request.headers["authorization"] == "Bearer test"
        if request.url.path == "/v1/chat/completions":
            assert body.get("reasoning_effort") == effort
            return httpx.Response(400, json={"error": {"param": "reasoning_effort", "message": ERROR}})
        assert request.url.path == "/v1/responses"
        assert body.get("reasoning") == ({"effort": effort} if effort else None)
        assert body["store"] is False
        assert body["input"][0] == {"role": "developer", "content": "rules"}
        assert all(tool["type"] == "function" and tool["strict"] is False for tool in body["tools"])
        if len(body["input"]) > 2:
            assert body["input"][-3:] == [reasoning, call, {
                "type": "function_call_output", "call_id": "call_1", "output": "measured facts"}]
            output = [{"type": "message", "content": [{"type": "output_text", "text": "Done"}]}]
        else:
            output = [reasoning, call]
        return httpx.Response(200, json={
            "status": "completed", "output": output,
            "usage": {"input_tokens": 20, "input_tokens_details": {"cached_tokens": 5}, "output_tokens": 3}})

    client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(provider), **kw))
    assert api.API.run(manager, session, agent)
    initial = [] if direct else ["/v1/chat/completions"]
    assert [path for path, _ in sent] == initial + ["/v1/responses"] * 2
    assert session.options["effort"] == effort
    assert session.usage["tool_calls"] == 1
    assert session.usage["cache_read"] == 10 and session.usage["input"] == 30 and session.usage["output"] == 6


def test_other_reasoning_errors_do_not_switch_endpoints():
    error = httpx.Response(400, json={"error": {"param": "reasoning_effort", "message": "Unsupported value: max"}})
    assert not api._tools_require_responses(error)
