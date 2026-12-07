from unittest.mock import MagicMock, patch
from app.core.dispatcher import Dispatcher


def test_dispatcher_success_appends_dropped_param_names():
    dispatcher = Dispatcher()
    mock_tool = MagicMock()
    mock_tool.destructive = False
    mock_tool.input_schema = None
    mock_tool.func = lambda url: f"Opened {url}"

    with patch("app.core.dispatcher.tool_registry", {"mock_open": mock_tool}):
        obs = dispatcher.execute("mock_open", {"url": "https://example.com", "timeout": 10, "extraFlag": True})

    assert obs.success is True
    assert "Opened https://example.com" in obs.result
    assert "timeout" in obs.result
    assert "extraFlag" in obs.result


def test_dispatcher_missing_required_reports_missing_and_dropped_did_you_mean():
    dispatcher = Dispatcher()
    mock_tool = MagicMock()
    mock_tool.destructive = False
    mock_tool.input_schema = {
        "type": "object",
        "properties": {
            "ref": {"type": "string"},
            "text": {"type": "string"},
            "element": {"type": "string"},
        },
        "required": ["ref", "text"],
    }
    invoked = []
    mock_tool.func = lambda **kw: invoked.append(kw) or "ok"

    with patch("app.core.dispatcher.tool_registry", {"mcp__playwright__browser_type": mock_tool}):
        obs = dispatcher.execute(
            "mcp__playwright__browser_type",
            {"ref": "e1", "textGone": "hello"},
        )

    assert obs.success is False
    assert invoked == []  # Should not even invoke MCP tool with missing required param
    assert "text" in obs.error
    assert "textGone" in obs.error
    assert "did you mean 'text'" in obs.error


def test_dispatcher_catches_leading_error_variants():
    dispatcher = Dispatcher()
    for msg in (
        "Failed to list directory /nope",
        "Observation: Failed to launch widget",
        "[UNTRUSTED EXTERNAL DATA from page_fill_and_submit]\nFailed: Form validation failed",
    ):
        mock_tool = MagicMock()
        mock_tool.destructive = False
        mock_tool.input_schema = None
        mock_tool.func = lambda m=msg: m

        with patch("app.core.dispatcher.tool_registry", {"fake_tool": mock_tool}):
            obs = dispatcher.execute("fake_tool", {})
        assert obs.success is False
        assert obs.error is not None
