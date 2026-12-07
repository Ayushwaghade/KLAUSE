from pathlib import Path
from unittest.mock import patch

import pytest

from app.config.config import MCPServerConfig, MCPSettings, settings
from app.core.brain import Brain
from app.core.mcp_manager import mcp_manager
from app.tools.fast_browser_tools import (
    page_fill_and_submit,
    page_inspect,
    web_search_open,
    youtube_play,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PLAYWRIGHT_CLI = PROJECT_ROOT / "mcp_servers" / "node_modules" / "@playwright" / "mcp" / "cli.js"


def test_youtube_play_unit():
    calls = []

    def fake_call_tool(server_name, raw_tool_name, arguments=None, **kwargs):
        calls.append((server_name, raw_tool_name, arguments))
        if raw_tool_name == "browser_navigate":
            return f"Navigated to {arguments['url']}"
        if raw_tool_name == "browser_evaluate":
            if "ytd-video-renderer" in arguments["function"]:
                return '### Result\n{"url": "https://www.youtube.com/watch?v=abc123", "title": "Lofi Hip Hop Radio"}\n### Ran Playwright code'
            return "### Result\ntrue"
        return ""

    with patch("app.tools.fast_browser_tools.mcp_manager.get_status", return_value={"playwright": {"status": "connected"}}), \
         patch("app.tools.fast_browser_tools.mcp_manager.call_tool", side_effect=fake_call_tool):
        out = youtube_play("lofi hip hop radio")

    assert out.startswith("Success: Now playing YouTube video 'Lofi Hip Hop Radio'")
    assert "https://www.youtube.com/watch?v=abc123" in out
    nav_urls = [c[2]["url"] for c in calls if c[1] == "browser_navigate"]
    assert nav_urls == [
        "https://www.youtube.com/results?search_query=lofi+hip+hop+radio",
        "https://www.youtube.com/watch?v=abc123",
    ]


def test_page_inspect_and_fill_and_submit_unit():
    def fake_call_tool(server_name, raw_tool_name, arguments=None, **kwargs):
        if raw_tool_name == "browser_navigate":
            return f"Navigated to {arguments['url']}"
        if raw_tool_name == "browser_evaluate":
            fn = arguments["function"]
            if "iframes" in fn:
                return (
                    '### Result\n'
                    '{"title": "Mock Login", "url": "https://example.test/login", '
                    '"iframes": ["https://docs.google.com/forms/d/e/REAL_ID/viewform"], '
                    '"controls": [{"tag": "input", "type": "text", "selector": "#username", "label": "Username"}], '
                    '"links": [{"text": "Home", "href": "https://example.test/"}], '
                    '"text": "Sign in below."}'
                )
            return (
                '### Result\n'
                '{"filled": ["#username", "#password"], "missing": [], "submitted": true, '
                '"url": "https://example.test/secure", "title": "Secure Area", "text": "You logged into a secure area!"}'
            )
        return ""

    with patch("app.tools.fast_browser_tools.mcp_manager.get_status", return_value={"playwright": {"status": "connected"}}), \
         patch("app.tools.fast_browser_tools.mcp_manager.call_tool", side_effect=fake_call_tool):
        insp = page_inspect("https://example.test/login")
        assert "[UNTRUSTED EXTERNAL DATA from page_inspect" in insp
        assert "https://docs.google.com/forms/d/e/REAL_ID/viewform" in insp
        assert "#username" in insp

        fill_out = page_fill_and_submit("{'#username': 'tomsmith', '#password': 'secret'}", submit_selector="Login")
        assert "[UNTRUSTED EXTERNAL DATA from page_fill_and_submit" in fill_out
        assert "Submitted: True" in fill_out
        assert "You logged into a secure area!" in fill_out

        # Submit-only call (no fields dict) works cleanly too
        submit_only = page_fill_and_submit(fields=None, submit_selector="Login")
        assert "Submitted: True" in submit_only


def test_navigate_tab_retries_once_on_detach():
    from app.tools.fast_browser_tools import _navigate_tab

    responses = [
        "Error: ### Error\nError: browserBackend.callTool: Protocol error (Page.navigate): Detached while handling command.",
        "Navigated cleanly",
    ]
    with patch("app.tools.fast_browser_tools.mcp_manager.call_tool", side_effect=responses) as mock_call:
        out = _navigate_tab("https://www.youtube.com/results?search_query=believer")
    assert out == "Navigated cleanly"
    assert mock_call.call_count == 2


def test_page_fill_and_submit_fails_on_validation_error_or_open_compose():
    from app.core.dispatcher import Dispatcher

    def fake_validation_fail(server_name, raw_tool_name, arguments=None, **kwargs):
        if raw_tool_name == "browser_evaluate":
            fn = arguments["function"]
            if "validationErrors" in fn:
                return (
                    '### Result\n'
                    '{"url": "https://example.test/form", "title": "Form", "text": "Required", '
                    '"validationErrors": ["email: Please fill out this field."], '
                    '"composeStillOpen": false, "formStillPresent": true}'
                )
            return '### Result\n{"filled": ["#name"], "missing": [], "submitted": true, "url": "https://example.test/form", "title": "Form"}'
        return ""

    with patch("app.tools.fast_browser_tools.mcp_manager.get_status", return_value={"playwright": {"status": "connected"}}), \
         patch("app.tools.fast_browser_tools.mcp_manager.call_tool", side_effect=fake_validation_fail), \
         patch("app.tools.fast_browser_tools.time.sleep"):
        obs = Dispatcher().execute("page_fill_and_submit", {"fields": {"#name": "Alice"}, "submit_selector": "Submit"})
    assert obs.success is False
    assert "validation" in obs.error.lower()

    def fake_compose_open(server_name, raw_tool_name, arguments=None, **kwargs):
        if raw_tool_name == "browser_evaluate":
            fn = arguments["function"]
            if "composeStillOpen" in fn:
                return (
                    '### Result\n'
                    '{"url": "https://mail.google.com/mail/u/0/#inbox?compose=new", "title": "Inbox", "text": "Send", '
                    '"validationErrors": [], "composeStillOpen": true, "formStillPresent": true}'
                )
            return '### Result\n{"filled": ["Subject"], "missing": [], "submitted": true, "url": "https://mail.google.com/mail/u/0/#inbox?compose=new", "title": "Inbox"}'
        return ""

    with patch("app.tools.fast_browser_tools.mcp_manager.get_status", return_value={"playwright": {"status": "connected"}}), \
         patch("app.tools.fast_browser_tools.mcp_manager.call_tool", side_effect=fake_compose_open), \
         patch("app.tools.fast_browser_tools.time.sleep"):
        obs2 = Dispatcher().execute("page_fill_and_submit", {"fields": {"Subject": "Hi"}, "submit_selector": "Send"})
    assert obs2.success is False
    assert "compose" in obs2.error.lower()

    from app.core.brain import SHORTCUT_SAFE
    assert "page_fill_and_submit" not in SHORTCUT_SAFE


def test_brain_group_filtering_never_leaks_legacy_browser_when_mcp_active():
    brain = Brain()
    groups = ["browser", "vision", "core"]

    with_mcp_str, _ = brain._filter_tools_for_groups(groups, use_playwright_mcp=True)
    assert "- youtube_play(" in with_mcp_str
    assert "- page_inspect(" in with_mcp_str
    assert "- page_fill_and_submit(" in with_mcp_str
    assert "- web_search_open(" in with_mcp_str
    assert "- browser_fill(" not in with_mcp_str
    assert "- browser_open(" not in with_mcp_str
    assert "- desktop_open_url(" in with_mcp_str

    without_mcp_str, _ = brain._filter_tools_for_groups(groups, use_playwright_mcp=False)
    assert "- browser_fill(" in without_mcp_str
    assert "- youtube_play(" not in without_mcp_str
    assert "- page_inspect(" not in without_mcp_str


@pytest.mark.skipif(not PLAYWRIGHT_CLI.exists(), reason="@playwright/mcp not installed in mcp_servers/")
def test_live_fast_browser_inspect_and_form_fill(tmp_path):
    """
    Live integration test using real @playwright/mcp@0.0.86 Chrome instance:
    Verifies page_inspect extracts iframe + selectors and page_fill_and_submit fills + submits in 1 step.
    """
    html = (
        "data:text/html,"
        "<html><head><title>Login & Embed</title></head><body>"
        "<main><h1>Demo Form</h1><p id='msg'>Waiting</p>"
        "<form onsubmit=\"event.preventDefault(); document.getElementById('msg').innerText='LOGGED_IN:' + document.getElementById('username').value;\">"
        "<label for='username'>Username</label><input id='username' name='username' type='text'/>"
        "<label for='password'>Password</label><input id='password' name='password' type='password'/>"
        "<button type='submit'>Login</button>"
        "</form>"
        "<iframe src='https://example.com/embedded-quiz'></iframe>"
        "</main></body></html>"
    )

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
                    str(tmp_path / "pw_fast_profile"),
                ],
                group="browser",
                allowed_tools=["browser_navigate", "browser_snapshot", "browser_click", "browser_type"],
                untrusted_output=True,
                timeout_seconds=30.0,
            )
        },
    )

    try:
        with patch.object(settings, "mcp", live_cfg):
            mcp_manager.start_all(wait_seconds=25.0)
            assert mcp_manager.get_status()["playwright"]["status"] == "connected"

            insp = page_inspect(url=html)
            assert "https://example.com/embedded-quiz" in insp
            assert "#username" in insp
            assert "#password" in insp

            res = page_fill_and_submit(
                fields={"#username": "tomsmith", "#password": "SuperSecretPassword!"},
                submit_selector="Login",
            )
            assert "Submitted: True" in res
            assert "LOGGED_IN:tomsmith" in res

            # Also verify Google Forms-style nested listitem + aria-labelledby + radiogroup + listbox + checkbox + select + contenteditable
            gforms_html = (
                "data:text/html,"
                "<html><body>"
                "<p id='out'></p>"
                "<div role='listitem'><div role='heading' id='h1'>Full Name</div><div><input type='text' aria-labelledby='h1'/></div></div>"
                "<div role='listitem'><div role='heading' id='h2'>Email</div><div><input type='email' aria-labelledby='h2'/></div></div>"
                "<div role='listitem'><div role='heading'>Year</div>"
                "  <div role='radiogroup' aria-label='Year'>"
                "    <div role='radio' aria-checked='false' aria-label='3rd Year' onclick=\"this.parentNode.querySelectorAll('[role=radio]').forEach(x=>x.setAttribute('aria-checked','false')); this.setAttribute('aria-checked','true');\">3rd Year</div>"
                "    <div role='radio' aria-checked='false' aria-label='4th Year' onclick=\"this.parentNode.querySelectorAll('[role=radio]').forEach(x=>x.setAttribute('aria-checked','false')); this.setAttribute('aria-checked','true');\">4th Year</div>"
                "  </div>"
                "</div>"
                "<div role='listitem'><div role='heading'>Branch</div>"
                "  <div role='listbox' aria-label='Branch' onclick=\"document.getElementById('menu').style.display='block';\">Choose</div>"
                "  <div id='menu' style='display:none'>"
                "    <div role='option' data-value='CS' onclick=\"this.setAttribute('aria-selected','true');\">CS</div>"
                "    <div role='option' data-value='Information Technology (IT)' onclick=\"this.setAttribute('aria-selected','true');\">Information Technology (IT)</div>"
                "  </div>"
                "</div>"
                "<div role='listitem'><div role='heading'>Topics</div>"
                "  <div role='checkbox' aria-checked='false' aria-label='AI' onclick=\"this.setAttribute('aria-checked', this.getAttribute('aria-checked')==='true'?'false':'true');\">AI</div>"
                "  <div role='checkbox' aria-checked='false' aria-label='Systems' onclick=\"this.setAttribute('aria-checked', this.getAttribute('aria-checked')==='true'?'false':'true');\">Systems</div>"
                "</div>"
                "<label for='country'>Country</label><select id='country'><option value='IN'>India</option><option value='US'>USA</option></select>"
                "<label for='bio'>Bio</label><div id='bio' role='textbox' contenteditable='true'></div>"
                "<div role='button' onclick=\""
                "const inps=[...document.querySelectorAll('input')].map(i=>i.value).join('|');"
                "const yr=document.querySelector('[role=radio][aria-checked=true]')?.getAttribute('aria-label')||'';"
                "const br=document.querySelector('[role=option][aria-selected=true]')?.getAttribute('data-value')||'';"
                "const ch=[...document.querySelectorAll('[role=checkbox][aria-checked=true]')].map(x=>x.getAttribute('aria-label')).join(',');"
                "const ct=document.getElementById('country').value;"
                "const bio=document.getElementById('bio').innerText;"
                "document.getElementById('out').innerText=['GF:'+inps,yr,br,ch,ct,bio].join(';');"
                "\">Submit</div>"
                "</body></html>"
            )
            gf_insp = page_inspect(url=gforms_html)
            assert "label='Full Name'" in gf_insp
            assert "label='Email'" in gf_insp
            assert "[radiogroup]" in gf_insp
            assert "4th Year" in gf_insp
            assert "[dropdown]" in gf_insp
            assert "[select]" in gf_insp

            gf_res = page_fill_and_submit(
                fields={
                    "Full Name": "Ayush Waghade",
                    "Email": "ayush@example.com",
                    "Year": "4th Year",
                    "Branch": "IT",
                    "Topics": ["AI", "Systems"],
                    "Country": "India",
                    "Bio": "Building KLAUSE",
                },
                submit_selector="Submit",
            )
            assert "Submitted: True" in gf_res
            assert "GF:Ayush Waghade|ayush@example.com;4th Year;Information Technology (IT);AI,Systems;IN;Building KLAUSE" in gf_res
    finally:
        mcp_manager.stop_all(timeout=5.0)
