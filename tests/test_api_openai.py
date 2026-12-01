import json

import httpx
import pytest

from decompnet.agents import api
from decompnet.app import agents, tools
from tests.test_agents import _game

ERROR = ("Function tools with reasoning_effort are not supported for gpt-6.2-sol in /v1/chat/completions. "
         "To use function tools, use /v1/responses or set reasoning_effort to 'none'.")


@pytest.mark.parametrize("effort", ["high", None])
def test_chat_tools_retry_at_none_for_the_rest_of_the_session(tmp_path, monkeypatch, effort):
    net = _game(tmp_path)
    manager = agents.Manager(net, tmp_path, "http://127.0.0.1:9/mcp")
    monkeypatch.setattr(manager, "prepare_session", lambda *a, **kw: None)
    monkeypatch.setattr(manager, "prompt", lambda s: "match a function")
    monkeypatch.setattr(manager, "app_instructions", lambda s: "rules")
    monkeypatch.setattr(tools, "call", lambda *args: "measured facts")
    session = agents.Session("api-a", "api", "OpenAI #1", "game", "api-a", {
        "provider": "openai", "base_url": "https://api.openai.com/v1", "model": "gpt-6.2-sol",
        "api_key": "test", "effort": effort, "max_steps": 2})
    agent, _ = net.local_agent(session.agent_name)
    sent = []

    def provider(request):
        assert request.url.path == "/v1/chat/completions"
        body = json.loads(request.content)
        sent.append(body)
        if body.get("reasoning_effort") != "none":
            return httpx.Response(400, json={"error": {"param": "reasoning_effort", "message": ERROR}})
        call = {"id": f"call-{len(sent)}", "type": "function",
                "function": {"name": "project_info", "arguments": "{}"}}
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "tool_calls": [call]}}]})

    client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(provider), **kw))
    assert api.API.run(manager, session, agent)
    assert [body.get("reasoning_effort") for body in sent] == [effort, "none", "none"]
    assert sent[1] == sent[0] | {"reasoning_effort": "none"}
    assert sent[2]["messages"][-1]["content"] == "measured facts"
    assert session.options["effort"] == effort
    assert session.usage["tool_calls"] == 2


def test_other_reasoning_errors_do_not_disable_reasoning():
    error = httpx.Response(400, json={"error": {"param": "reasoning_effort", "message": "Unsupported value: max"}})
    assert not api._tools_require_no_reasoning(error)
