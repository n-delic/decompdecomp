from decompnet.agents.antigravity import Antigravity


def test_claude_and_gemini_use_distinct_limit_scopes():
    agent = Antigravity()
    assert agent.limit_scope("claude-opus-5-5-medium") == ("claude",)
    assert agent.limit_scope("claude-sonnet-4-6") == ("claude",)
    assert agent.limit_scope("gemini-4-hydrogen-medium") == ("gemini",)
    assert agent.limit_scope("gemini-4-neon-medium") == ("gemini",)
    assert agent.limit_scope("gemini-3.8-flash-high") == ("gemini",)
    assert agent.limit_scope("claude-opus-5-5-medium") != agent.limit_scope("gemini-4-hydrogen-medium")


def test_limit_scope_handles_case_empty_and_unknown_models():
    agent = Antigravity()
    assert agent.limit_scope("CLAUDE-OPUS") == ("claude",)
    assert agent.limit_scope("Gemini-4-Argon") == ("gemini",)
    assert agent.limit_scope("") == ()
    assert agent.limit_scope("   ") == ()
    assert agent.limit_scope("custom-model-v1") == ("custom",)
