import os
import pytest
from unittest.mock import patch, MagicMock
from app.config.config import settings
from app.core.brain import Brain
from app.core.client import get_nvidia_client

def test_nvidia_client_instantiation():
    # Force settings mock
    with patch.object(settings.ai, "provider", "nvidia"), \
         patch.object(settings, "nvidia_api_key", "nvapi-test-key-xyz"):
        
        # Reset client cache
        from app.core import client
        client._shared_nvidia_client = None
        
        cli = get_nvidia_client()
        assert cli is not None
        assert cli.api_key == "nvapi-test-key-xyz"
        assert str(cli.base_url) == "https://integrate.api.nvidia.com/v1/"

def test_brain_nvidia_think_json_parsing():
    # Setup Brain with nvidia provider
    with patch.object(settings.ai, "provider", "nvidia"), \
         patch.object(settings, "nvidia_api_key", "nvapi-test-key-xyz"), \
         patch.object(settings.ai, "nvidia_model", "nvidia/nemotron-3-ultra-550b-a55b"):
        
        from app.core import client
        client._shared_nvidia_client = MagicMock()
        
        brain = Brain()
        assert brain.provider == "nvidia"
        assert brain.model_name == "nvidia/nemotron-3-ultra-550b-a55b"
        
        # Mock chat completions response
        mock_completion = MagicMock()
        mock_choice = MagicMock()
        mock_choice.message.content = '{"thought": "Deciding to complete request", "action": "FINAL", "params": {}, "response": "Hello from Nemotron!"}'
        mock_completion.choices = [mock_choice]
        brain.client.chat.completions.create.return_value = mock_completion
        
        # Run thinking loop
        res = brain.think("Hello", session_id="test_nvidia_session")
        
        # Verify result and call parameters
        assert "Hello from Nemotron!" in res
        brain.client.chat.completions.create.assert_called()
        
        # Verify JSON mode format parameter
        called_args, called_kwargs = brain.client.chat.completions.create.call_args
        assert called_kwargs["response_format"] == {"type": "json_object"}
        assert called_kwargs["model"] == "nvidia/nemotron-3-ultra-550b-a55b"

def test_brain_nvidia_quick_call():
    # Setup Brain with nvidia provider
    with patch.object(settings.ai, "provider", "nvidia"), \
         patch.object(settings, "nvidia_api_key", "nvapi-test-key-xyz"):
        
        from app.core import client
        client._shared_nvidia_client = MagicMock()
        
        brain = Brain()
        
        # Mock completions return for quick call (text-only)
        mock_completion = MagicMock()
        mock_choice = MagicMock()
        mock_choice.message.content = "none"
        mock_completion.choices = [mock_choice]
        brain.client.chat.completions.create.return_value = mock_completion
        
        res = brain._quick_llm_call("Is this complex?")
        assert res == "none"
        
        called_args, called_kwargs = brain.client.chat.completions.create.call_args
        # Enforce json should be false for quick calls
        assert "response_format" not in called_kwargs


def test_nvidia_client_timeout_and_no_retries():
    with patch.object(settings.ai, "provider", "nvidia"), \
         patch.object(settings, "nvidia_api_key", "nvapi-test-key-xyz"), \
         patch.object(settings.ai, "nvidia_timeout_seconds", 120.0), \
         patch.object(settings.ai, "nvidia_max_retries", 0), \
         patch("openai.OpenAI") as mock_openai:
        from app.core import client
        client._shared_nvidia_client = None

        get_nvidia_client()
        mock_openai.assert_called_once()
        _, kwargs = mock_openai.call_args
        assert kwargs["timeout"] == 120.0
        assert kwargs["max_retries"] == 0
        client._shared_nvidia_client = None


@pytest.mark.parametrize("exc_factory", [
    lambda: TimeoutError("Request timed out"),
    lambda: ConnectionError("Connection error to integrate.api.nvidia.com"),
    lambda: type("Status504", (Exception,), {"status_code": 504})("Gateway Timeout"),
    lambda: type("Status404", (Exception,), {"status_code": 404})("Not Found"),
])
def test_nvidia_fallback_to_gemini_smart_ladder(exc_factory):
    with patch.object(settings.ai, "provider", "nvidia"), \
         patch.object(settings, "nvidia_api_key", "nvapi-test-key-xyz"), \
         patch.object(settings, "gemini_api_key", "gemini-test-key"):
        from app.core import client
        client._shared_nvidia_client = MagicMock()

        brain = Brain()
        brain.client.chat.completions.create.side_effect = exc_factory()

        fake_resp = MagicMock()
        fake_resp.text = '{"thought": "Recovered via Gemini", "action": "FINAL", "params": {}, "response": "Done cleanly."}'

        with patch("app.core.model_ladder.call_gemini_ladder", return_value=fake_resp) as mock_ladder:
            res = brain.think("Hello", session_id="test_nv_fallback")

        assert "Done cleanly." in res
        mock_ladder.assert_called_once()
        _, lkwargs = mock_ladder.call_args
        assert lkwargs["tier"] == "smart"
        assert lkwargs["preferred_model"] is None
