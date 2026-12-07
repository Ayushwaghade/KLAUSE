from pathlib import Path
from unittest.mock import patch

import pytest

from app.config.config import MCPServerConfig, MCPSettings, settings
from app.core.mcp_manager import MCPManager
from app.tools.base import tool_registry, unregister_tools_by_source

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PLAYWRIGHT_CLI = PROJECT_ROOT / "mcp_servers" / "node_modules" / "@playwright" / "mcp" / "cli.js"


@pytest.mark.skipif(not PLAYWRIGHT_CLI.exists(), reason="@playwright/mcp not installed in mcp_servers/")
def test_playwright_mcp_live_contract_and_navigation(tmp_path):
    """
    Live integration + contract test against @playwright/mcp:
    1. Spawns real headless Playwright MCP server via MCPManager.
    2. Verifies every tool in config.yaml allowed_tools exists on live server.
    3. Navigates to an offline data:text/html URL and verifies untrusted snapshot text.
    4. Cleanly stops server and verifies all tools are unregistered.
    """
    mgr = MCPManager()
    pw_cfg = settings.mcp.servers.get("playwright")
    allowed = list(pw_cfg.allowed_tools) if pw_cfg else ["browser_navigate", "browser_snapshot"]

    live_cfg = MCPSettings(
        enabled=True,
        default_timeout_seconds=30.0,
        servers={
            "playwright": MCPServerConfig(
                enabled=True,
                command="node",
                args=[
                    str(PLAYWRIGHT_CLI),
                    "--headless",
                    "--browser",
                    "chrome",
                    "--user-data-dir",
                    str(tmp_path / "pw_profile"),
                    "--output-dir",
                    str(tmp_path / "shots"),
                ],
                group="browser",
                allowed_tools=allowed,
                destructive_tools=["browser_file_upload"],
                untrusted_output=True,
                timeout_seconds=30.0,
                tool_timeouts={"browser_navigate": 45.0},
            )
        },
    )

    try:
        with patch.object(settings, "mcp", live_cfg):
            mgr.start_all(wait_seconds=25.0)
            status = mgr.get_status()
            assert status["playwright"]["status"] == "connected", f"Playwright failed to connect: {status}"

            # Contract check: every allowlisted tool in config exists on live Playwright MCP
            for raw_tool in allowed:
                namespaced = f"mcp__playwright__{raw_tool}"
                assert namespaced in tool_registry, f"Allowlisted tool missing from live @playwright/mcp: {raw_tool}"

            assert tool_registry["mcp__playwright__browser_file_upload"].destructive is True

            # Real offline navigation test (no internet dependency)
            nav_res = tool_registry["mcp__playwright__browser_navigate"].func(
                url="data:text/html,<html><title>KLAUSE Test</title><body><h1>Hello Playwright MCP</h1></body></html>"
            )
            assert "[UNTRUSTED EXTERNAL DATA from mcp__playwright__browser_navigate" in nav_res
            assert "Hello Playwright MCP" in nav_res

            snap_res = tool_registry["mcp__playwright__browser_snapshot"].func()
            assert "Hello Playwright MCP" in snap_res

            mgr.stop_all(timeout=8.0)
            assert mgr.get_status()["playwright"]["status"] == "stopped"
            assert "mcp__playwright__browser_navigate" not in tool_registry
    finally:
        mgr.stop_all(timeout=5.0)
        unregister_tools_by_source("mcp:playwright")
