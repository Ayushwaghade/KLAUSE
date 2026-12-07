import asyncio
import time
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.config.config import MCPServerConfig, MCPSettings
from app.core.brain import Brain
from app.core.dispatcher import Dispatcher
from app.core.mcp_manager import MCPManager, _resolve_server_command
from app.models.agent import ToolObservation
from app.tools.base import (
    BaseTool,
    get_tool_definitions_for_groups,
    register_tool,
    tool_registry,
    unregister_tools_by_source,
)


def _make_fake_mcp_tool(name: str, props: dict, required: list[str] | None = None, desc: str = ""):
    return SimpleNamespace(
        name=name,
        description=desc or f"Tool {name}",
        inputSchema={
            "type": "object",
            "properties": props,
            "required": required or [],
        },
    )


def test_windows_command_shim_resolution():
    with patch("app.core.mcp_manager.sys.platform", "win32"):
        cmd, args = _resolve_server_command("npx", ["-y", "@playwright/mcp"])
        assert cmd == "cmd"
        assert args[:2] == ["/c", "npx"]

        cmd2, args2 = _resolve_server_command("playwright-mcp.cmd", ["--headless"])
        assert cmd2 == "cmd"
        assert args2 == ["/c", "playwright-mcp.cmd", "--headless"]

        cmd3, args3 = _resolve_server_command("node", ["mcp_servers/node_modules/@playwright/mcp/cli.js"])
        assert cmd3 == "node"
        assert args3[0].endswith("cli.js")
        assert "mcp_servers" in args3[0]


def test_base_tool_schema_formatting_and_brain_rebuild():
    source_tag = "mcp:test_schema"
    unregister_tools_by_source(source_tag)
    try:
        brain = Brain()
        assert "custom_mcp_urls" not in brain.schema["properties"]["params"]["properties"]

        register_tool(
            BaseTool(
                name="mcp__test__upload",
                description="Upload files.",
                func=lambda **kwargs: "ok",
                destructive=True,
                group="browser",
                source=source_tag,
                input_schema={
                    "type": "object",
                    "properties": {
                        "custom_mcp_urls": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "List of URLs",
                        },
                        "timeout_ms": {"type": "integer", "default": 5000},
                    },
                    "required": ["custom_mcp_urls"],
                },
            )
        )

        # Prompt formatting uses JSON schema rather than **kwargs
        formatted = get_tool_definitions_for_groups(["browser"])
        assert "mcp__test__upload(custom_mcp_urls, timeout_ms=5000) (DESTRUCTIVE)" in formatted

        # Brain schema rebuild picks up dynamic MCP params and preserves array items
        brain.rebuild_schema()
        params_props = brain.schema["properties"]["params"]["properties"]
        assert "custom_mcp_urls" in params_props
        assert params_props["custom_mcp_urls"]["type"] == "array"
        assert params_props["custom_mcp_urls"]["items"] == {"type": "string"}
        assert params_props["timeout_ms"]["type"] == "integer"
    finally:
        unregister_tools_by_source(source_tag)


def test_dispatcher_filters_mcp_params_and_enforces_destructive():
    source_tag = "mcp:test_disp"
    unregister_tools_by_source(source_tag)
    received_calls = []

    def fake_mcp_fn(**kwargs):
        received_calls.append(kwargs)
        return "Uploaded cleanly"

    try:
        register_tool(
            BaseTool(
                name="mcp__playwright__browser_file_upload",
                description="Upload file",
                func=fake_mcp_fn,
                destructive=True,
                group="browser",
                source=source_tag,
                input_schema={
                    "type": "object",
                    "properties": {"paths": {"type": "array", "items": {"type": "string"}}},
                    "required": ["paths"],
                },
            )
        )

        # Rejected destructive confirmation blocks execution
        reject_disp = Dispatcher(confirm_fn=lambda prompt: False)
        obs_reject = reject_disp.execute(
            "mcp__playwright__browser_file_upload",
            {"paths": ["C:/secret.txt"], "hallucinated_arg": "drop_me"},
        )
        assert obs_reject.success is False
        assert "rejected by user" in (obs_reject.error or "")
        assert len(received_calls) == 0

        # Approved execution filters hallucinated params before invoking MCP callable
        allow_disp = Dispatcher(confirm_fn=lambda prompt: True)
        obs_ok = allow_disp.execute(
            "mcp__playwright__browser_file_upload",
            {"paths": ["C:/safe.txt"], "hallucinated_arg": "drop_me"},
        )
        assert obs_ok.success is True
        assert received_calls == [{"paths": ["C:/safe.txt"]}]
    finally:
        unregister_tools_by_source(source_tag)


def test_mcp_manager_lifecycle_untrusted_framing_and_timeout_and_crash():
    mgr = MCPManager()
    call_log = []
    attempt_counter = {"sessions": 0}

    class FakeSession:
        def __init__(self, *args, **kwargs):
            attempt_counter["sessions"] += 1
            self.session_num = attempt_counter["sessions"]

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def initialize(self):
            return None

        async def list_tools(self):
            return SimpleNamespace(
                tools=[
                    _make_fake_mcp_tool("browser_navigate", {"url": {"type": "string"}}, ["url"]),
                    _make_fake_mcp_tool("browser_snapshot", {}, []),
                    _make_fake_mcp_tool("noisy_ignored_tool", {}, []),
                ]
            )

        async def call_tool(self, name, arguments=None, read_timeout_seconds=None):
            call_log.append((self.session_num, name, arguments))
            if name == "browser_snapshot" and (arguments or {}).get("mode") == "timeout":
                await asyncio.sleep(read_timeout_seconds.total_seconds() + 0.5)
                raise TimeoutError("RPC timed out")
            if name == "browser_snapshot" and (arguments or {}).get("mode") == "crash":
                raise BrokenPipeError("Child pipe died")
            return SimpleNamespace(
                isError=False,
                content=[SimpleNamespace(text=f"Visited {arguments.get('url', '')} (session {self.session_num})")],
            )

    @asynccontextmanager
    async def fake_stdio_client(params, errlog=None):
        yield ("r", "w")

    fake_cfg = MCPSettings(
        enabled=True,
        default_timeout_seconds=2.0,
        servers={
            "playwright": MCPServerConfig(
                enabled=True,
                command="node",
                args=["fake.js"],
                group="browser",
                allowed_tools=["browser_navigate", "browser_snapshot"],
                untrusted_output=True,
                timeout_seconds=0.5,
            )
        },
    )

    from app.config import config as cfg_mod

    try:
        with patch.object(cfg_mod.settings, "mcp", fake_cfg), \
             patch("app.core.mcp_manager.stdio_client", side_effect=fake_stdio_client), \
             patch("app.core.mcp_manager.ClientSession", side_effect=FakeSession):
            mgr.start_all(wait_seconds=5.0)
            status = mgr.get_status()
            assert status["playwright"]["status"] == "connected"
            assert "mcp__playwright__browser_navigate" in tool_registry
            assert "mcp__playwright__browser_snapshot" in tool_registry
            assert "mcp__playwright__noisy_ignored_tool" not in tool_registry

            # Normal call wraps output as untrusted
            res = tool_registry["mcp__playwright__browser_navigate"].func(url="https://example.com")
            assert "[UNTRUSTED EXTERNAL DATA from mcp__playwright__browser_navigate" in res
            assert "https://example.com" in res

            # Timeout call fails fast without wedging status or crashing session
            timeout_res = tool_registry["mcp__playwright__browser_snapshot"].func(mode="timeout")
            assert timeout_res.startswith("Error:")
            assert mgr.get_status()["playwright"]["status"] == "connected"

            # Transport crash mid-call triggers reconnect cleanly
            crash_res = tool_registry["mcp__playwright__browser_snapshot"].func(mode="crash")
            assert crash_res.startswith("Error:")
            assert mgr.wait_until_connected(timeout=5.0) is True
            assert attempt_counter["sessions"] >= 2

            # Works again after automatic reconnect
            recovered = tool_registry["mcp__playwright__browser_navigate"].func(url="https://recovered.test")
            assert "https://recovered.test" in recovered

            mgr.stop_all(timeout=5.0)
            assert mgr.get_status()["playwright"]["status"] == "stopped"
            assert "mcp__playwright__browser_navigate" not in tool_registry
    finally:
        mgr.stop_all(timeout=3.0)
        unregister_tools_by_source("mcp:playwright")


def test_brain_compresses_older_browser_snapshots():
    mock_dispatcher = MagicMock(spec=Dispatcher)
    long_snap_1 = "PAGE_1_START " + ("x" * 1800) + " PAGE_1_END"
    long_snap_2 = "PAGE_2_START " + ("y" * 2800) + " PAGE_2_END"

    mock_dispatcher.execute.side_effect = [
        ToolObservation(tool_name="mcp__playwright__browser_snapshot", success=True, result=long_snap_1),
        ToolObservation(tool_name="mcp__playwright__browser_snapshot", success=True, result=long_snap_2),
    ]

    captured_prompts = []
    mock_gemini_client = MagicMock()

    def _fake_generate(*args, **kwargs):
        captured_prompts.append(kwargs.get("contents", ""))
        step_idx = len(captured_prompts)
        resp = MagicMock()
        if step_idx in (1, 2):
            resp.text = '{"thought": "Snapshot", "action": "mcp__playwright__browser_snapshot", "params": {}, "response": null}'
        else:
            resp.text = '{"thought": "Done", "action": "FINAL", "params": {}, "response": "Completed."}'
        return resp

    mock_gemini_client.models.generate_content.side_effect = _fake_generate

    from app.config.config import settings
    from app.core.context import context
    prev_session_folder = context.session_data_folder
    try:
        with patch.object(settings.ai, "provider", "gemini"), \
             patch.object(settings.ai, "routing_enabled", False), \
             patch("app.core.brain.genai.Client", return_value=mock_gemini_client):
            brain = Brain(dispatcher=mock_dispatcher)
            brain.is_connected = True
            brain.client = mock_gemini_client
            with patch.object(brain, "_maybe_load_relevant_skill", return_value=""), \
                 patch.object(brain, "_detect_complexity", return_value=False):
                out = brain.think("Inspect page snapshots")
    finally:
        context.session_data_folder = prev_session_folder

    assert "[Task complete]" in out
    assert len(captured_prompts) == 3
    final_prompt = captured_prompts[2]
    assert "Earlier browser snapshot omitted" in final_prompt
    assert "PAGE_1_END" not in final_prompt
    assert "PAGE_2_START" in final_prompt
    assert "PAGE_2_END" in final_prompt


def test_api_mcp_status_endpoint_and_lifespan():
    from fastapi.testclient import TestClient
    from app.api.security import get_or_generate_token
    from app.api.server import app
    from app.config import config as cfg_mod

    token = get_or_generate_token()
    disabled_cfg = MCPSettings(enabled=False, servers={})
    with patch.object(cfg_mod.settings, "mcp", disabled_cfg):
        with TestClient(app) as client:
            resp = client.get("/api/mcp/status", headers={"Authorization": f"Bearer {token}"})
            assert resp.status_code == 200
            data = resp.json()
            assert data["enabled"] is False
            assert isinstance(data["servers"], dict)

