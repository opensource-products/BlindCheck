"""AnthropicLLM with a stub client: no network, checks request shape and refusal fallback."""
from types import SimpleNamespace

import pytest

from blindcheck.config import get_settings
from blindcheck.llm import AnthropicLLM, LLMError
from blindcheck.schemas import Interpretation, Requirement


class StubMessages:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def parse(self, **kwargs):
        self.calls.append(kwargs)
        return self.responses.pop(0)


def stub_client(*responses):
    return SimpleNamespace(messages=StubMessages(responses))


def ok(parsed):
    return SimpleNamespace(stop_reason="end_turn", parsed_output=parsed)


def test_interpret_uses_configured_model_and_schema():
    interp = Interpretation(requirements=[Requirement(id="R1", text="x", testable=True)])
    client = stub_client(ok(interp))
    llm = AnthropicLLM(client=client)
    assert llm.interpret("T", "body") == interp
    call = client.messages.calls[0]
    assert call["model"] == get_settings().model_interpreter == "claude-sonnet-5-5"
    assert call["output_format"] is Interpretation
    assert "<ticket>" in call["messages"][0]["content"]


def test_refusal_falls_back_then_errors():
    interp = Interpretation(requirements=[])
    client = stub_client(SimpleNamespace(stop_reason="refusal", parsed_output=None), ok(interp))
    assert AnthropicLLM(client=client).interpret("T", "b") == interp
    assert client.messages.calls[1]["model"] == get_settings().model_fallback

    client = stub_client(SimpleNamespace(stop_reason="refusal", parsed_output=None),
                         SimpleNamespace(stop_reason="refusal", parsed_output=None))
    with pytest.raises(LLMError):
        AnthropicLLM(client=client).interpret("T", "b")


def test_truncated_output_is_an_error():
    truncated = SimpleNamespace(stop_reason="max_tokens", parsed_output=None)
    client = stub_client(truncated, truncated)  # primary, then fallback model
    with pytest.raises(LLMError):
        AnthropicLLM(client=client).extract_claims("All tests pass")
