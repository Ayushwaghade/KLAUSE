import pytest
from unittest.mock import MagicMock, patch
from app.core.brain import Brain, SHORTCUT_SAFE
from app.core.dispatcher import Dispatcher
from app.models.agent import ToolObservation

def test_fast_path_matching():
    brain = Brain()
    
    # 1. Websites
    match = brain._check_fast_path("open youtube")
    assert match is not None
    assert match[0] == "browser_open"
    assert match[1] == {"url": "https://youtube.com"}

    match = brain._check_fast_path("please launch google for me")
    assert match is not None
    assert match[0] == "browser_open"
    assert match[1] == {"url": "https://google.com"}

    match = brain._check_fast_path("go to https://example.com/docs")
    assert match is not None
    assert match[0] == "browser_open"
    assert match[1] == {"url": "https://example.com/docs"}

    # 2. Applications
    match = brain._check_fast_path("open notepad")
    assert match is not None
    assert match[0] == "open_application"
    assert match[1] == {"app_key": "notepad"}

    match = brain._check_fast_path("launch calculator")
    assert match is not None
    assert match[0] == "open_application"
    assert match[1] == {"app_key": "calc"}

    match = brain._check_fast_path("open cmd")
    assert match is not None
    assert match[0] == "open_application"
    assert match[1] == {"app_key": "cmd"}

    # 3. Window & System Controls
    match = brain._check_fast_path("minimize window")
    assert match is not None
    assert match[0] == "window_minimize"

    match = brain._check_fast_path("what is git status?")
    assert match is not None
    assert match[0] == "git_status"

    # 4. Non-matching complex tasks should return None
    assert brain._check_fast_path("write a python script to parse CSV files") is None
    assert brain._check_fast_path("search for latest news about AI") is None


def test_fast_path_execution_zero_llm_calls():
    mock_dispatcher = MagicMock(spec=Dispatcher)
    mock_dispatcher.execute.return_value = ToolObservation(
        tool_name="browser_open",
        success=True,
        result="Opened browser at https://youtube.com"
    )

    mock_gemini_client = MagicMock()
    brain = Brain(dispatcher=mock_dispatcher)
    brain.is_connected = True
    brain.client = mock_gemini_client

    # Execute fast-path command
    resp = brain.think("open youtube")

    # Assert tool was dispatched with zero LLM calls
    mock_dispatcher.execute.assert_called_once_with("browser_open", {"url": "https://youtube.com"})
    assert mock_gemini_client.models.generate_content.call_count == 0
    assert "Opened YouTube" in resp
    assert "[Task complete]" in resp


def test_fast_path_failure_falls_back_to_react():
    mock_dispatcher = MagicMock(spec=Dispatcher)
    # Fast path attempt fails
    mock_dispatcher.execute.return_value = ToolObservation(
        tool_name="browser_open",
        success=False,
        result="",
        error="Browser crashed"
    )

    mock_gemini_client = MagicMock()
    res1 = MagicMock()
    res1.text = '{"thought": "Browser failed, I will notify the user.", "action": "FINAL", "params": {}, "response": "Could not open browser"}'
    mock_gemini_client.models.generate_content.return_value = res1

    from app.config.config import settings
    with patch.object(settings.ai, "provider", "gemini"), \
         patch("app.core.brain.genai.Client", return_value=mock_gemini_client):
        brain = Brain(dispatcher=mock_dispatcher)
        brain.is_connected = True
        brain.client = mock_gemini_client

        with patch.object(brain, '_maybe_load_relevant_skill', return_value=""):
            resp = brain.think("open youtube")

        # LLM was invoked as fallback when fast path failed
        assert mock_gemini_client.models.generate_content.call_count >= 1
        assert "Could not open browser" in resp


def test_complexity_router_behavior():
    brain = Brain()
    # Simple single-verb and lightweight browser/media UI flows must stay on the fast model
    assert brain._detect_complexity("open youtube") is False
    assert brain._detect_complexity("open notepad") is False
    assert brain._detect_complexity("what's on my screen") is False
    assert brain._detect_complexity("git status") is False
    assert brain._detect_complexity("Open YouTube, search for lofi hip hop radio, and play the first video.") is False

    # Genuinely complex / multi-step tasks must be classified as complex
    assert brain._detect_complexity("research security vulnerabilities and write a detailed report") is True
    assert brain._detect_complexity("refactor the authentication module and implement architecture fixes") is True
    assert brain._detect_complexity("open browser and then download the file and finally analyze the data") is True


def test_shortcut_safe_single_call():
    mock_dispatcher = MagicMock(spec=Dispatcher)
    mock_dispatcher.execute.return_value = ToolObservation(
        tool_name="browser_open",
        success=True,
        result="Opened browser"
    )

    mock_gemini_client = MagicMock()
    # Step 1 sets final_on_success=True for a SHORTCUT_SAFE tool
    res1 = MagicMock()
    res1.text = '{"thought": "Opening site", "action": "browser_open", "params": {"url": "https://example.com/custom"}, "response": "Site opened successfully.", "final_on_success": true}'
    mock_gemini_client.models.generate_content.return_value = res1

    from app.config.config import settings
    with patch.object(settings.ai, "provider", "gemini"), \
         patch("app.core.brain.genai.Client", return_value=mock_gemini_client):
        brain = Brain(dispatcher=mock_dispatcher)
        brain.is_connected = True
        brain.client = mock_gemini_client

        with patch.object(brain, '_maybe_load_relevant_skill', return_value=""):
            resp = brain.think("browse to https://example.com/custom")

        # Shortcut triggered: Call #2 was skipped! Exactly 1 LLM call made!
        assert mock_gemini_client.models.generate_content.call_count == 1
        assert "Site opened successfully." in resp
        assert "[Task complete]" in resp


def test_playwright_allowed_tools_includes_browser_handle_dialog():
    from app.config.config import AppConfig
    cfg = AppConfig.load_config("config.yaml")
    pw = cfg.mcp.servers["playwright"]
    assert "browser_handle_dialog" in pw.allowed_tools


def test_fast_path_navigation_timeout_falls_back_quickly_and_logs_timing():
    import time as _time
    from loguru import logger
    from app.config.config import settings

    mock_dispatcher = MagicMock(spec=Dispatcher)

    def slow_nav(_tool_name, _params):
        _time.sleep(0.35)
        return ToolObservation(tool_name=_tool_name, success=True, result="late")

    mock_dispatcher.execute.side_effect = slow_nav

    mock_gemini_client = MagicMock()
    res1 = MagicMock()
    res1.text = '{"thought": "Fast-path timed out, handled via fallback.", "action": "FINAL", "params": {}, "response": "Fallback done."}'
    mock_gemini_client.models.generate_content.return_value = res1

    perf_logs = []
    sink_id = logger.add(lambda m: perf_logs.append(str(m)), level="INFO")
    try:
        with patch.object(settings.ai, "provider", "gemini"), \
             patch.object(settings.ai, "fast_path_nav_timeout_seconds", 0.05), \
             patch("app.core.brain.genai.Client", return_value=mock_gemini_client):
            brain = Brain(dispatcher=mock_dispatcher)
            brain.is_connected = True
            brain.client = mock_gemini_client

            with patch.object(brain, "_maybe_load_relevant_skill", return_value=""):
                resp = brain.think("open youtube")
    finally:
        logger.remove(sink_id)

    assert "Fallback done." in resp
    assert mock_gemini_client.models.generate_content.call_count >= 1
    assert any("Fast-path" in line and "failed in" in line for line in perf_logs)


def test_shortcut_safe_membership_and_nvidia_final_on_success():
    from app.config.config import settings
    from app.core.brain import SHORTCUT_SAFE

    for tool_name in ("write_file", "save_note", "set_session_data_folder"):
        assert tool_name in SHORTCUT_SAFE
    for unsafe_tool in ("run_terminal_command", "page_fill_and_submit", "read_file", "page_inspect"):
        assert unsafe_tool not in SHORTCUT_SAFE

    mock_dispatcher = MagicMock(spec=Dispatcher)
    mock_dispatcher.execute.return_value = ToolObservation(
        tool_name="write_file",
        success=True,
        result="Wrote out.txt",
    )

    mock_nv_client = MagicMock()
    mock_choice = MagicMock()
    mock_choice.message.content = (
        '{"thought":"Write file once","action":"write_file",'
        '"params":{"path":"out.txt","content":"hi"},'
        '"final_on_success":true,"response":"Saved out.txt."}'
    )
    mock_nv_client.chat.completions.create.return_value = MagicMock(choices=[mock_choice])

    with patch.object(settings.ai, "provider", "nvidia"), \
         patch.object(settings, "nvidia_api_key", "nvapi-test"), \
         patch("app.core.brain.get_nvidia_client", return_value=mock_nv_client):
        brain = Brain(dispatcher=mock_dispatcher)
        brain.is_connected = True
        brain.client = mock_nv_client
        with patch.object(brain, "_maybe_load_relevant_skill", return_value=""):
            res = brain.think("write hi to out.txt")

    assert "Saved out.txt." in res
    assert mock_nv_client.chat.completions.create.call_count == 1
    sent_prompt = mock_nv_client.chat.completions.create.call_args.kwargs["messages"][0]["content"]
    assert '"final_on_success"' in sent_prompt
