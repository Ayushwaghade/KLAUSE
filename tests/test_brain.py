import pytest
from unittest.mock import MagicMock, patch
from app.tools.base import tool_registry
from app.core.dispatcher import Dispatcher
from app.core.brain import Brain
from app.models.agent import ToolObservation

def test_tool_registration():
    # Verify that Phase 1 tools are successfully registered
    assert "read_file" in tool_registry
    assert "write_file" in tool_registry
    assert "web_search" in tool_registry

def test_dispatcher_confirm_callback():
    confirm_called = []
    def dummy_confirm(prompt: str) -> bool:
        confirm_called.append(prompt)
        return True

    dispatcher = Dispatcher(confirm_fn=dummy_confirm)
    
    # Case A: Writing to a new file (should NOT trigger confirmation)
    with patch("os.path.exists", return_value=False):
        with patch("builtins.open", MagicMock()):
            obs = dispatcher.execute("write_file", {"path": "new_file.txt", "content": "hello"})
            assert obs.success is True
            assert len(confirm_called) == 0

    # Case B: Overwriting an existing file (should trigger confirmation)
    with patch("os.path.exists", return_value=True):
        with patch("builtins.open", MagicMock()):
            obs = dispatcher.execute("write_file", {"path": "existing_file.txt", "content": "hello"})
            assert obs.success is True
            assert len(confirm_called) == 1
            assert "already exists" in confirm_called[0]

def test_brain_react_loop():
    # Setup mock dispatcher
    mock_dispatcher = MagicMock(spec=Dispatcher)
    mock_dispatcher.execute.return_value = ToolObservation(
        tool_name="write_file",
        success=True,
        result="Success: Content written to test.txt"
    )

    # Setup mock responses for Gemini
    mock_gemini_client = MagicMock()
    
    # Step 1: Brain decides to write file
    res1 = MagicMock()
    res1.text = '{"thought": "I need to write to the file.", "action": "write_file", "params": {"path": "test.txt", "content": "hello"}, "response": null}'
    
    # Step 2: Brain determines task is completed
    res2 = MagicMock()
    res2.text = '{"thought": "File is written. I will respond to the user.", "action": "FINAL", "params": {}, "response": "I successfully created the file test.txt."}'
    
    mock_gemini_client.models.generate_content.side_effect = [res1, res2]

    from app.config.config import settings
    # Patch the Client class initialization to return our mocked client
    with patch.object(settings.ai, "provider", "gemini"), \
         patch("app.core.brain.genai.Client", return_value=mock_gemini_client):
        brain = Brain(dispatcher=mock_dispatcher)
        # Force connected state for unit testing
        brain.is_connected = True
        brain.client = mock_gemini_client
        
        # Patch skill detection so it doesn't consume a mock response
        with patch.object(brain, '_maybe_load_relevant_skill', return_value=""):
            response = brain.think("Create file test.txt containing hello")
        
        assert response == "I successfully created the file test.txt. [Task complete]"
        mock_dispatcher.execute.assert_called_once_with("write_file", {"path": "test.txt", "content": "hello"})
        assert mock_gemini_client.models.generate_content.call_count == 2

def test_brain_self_healing_parameters():
    mock_dispatcher = MagicMock(spec=Dispatcher)
    mock_dispatcher.execute.return_value = ToolObservation(
        tool_name="write_file",
        success=True,
        result="Success: Content written to test.txt"
    )

    mock_gemini_client = MagicMock()
    
    # Step 1: Brain outputs arguments at the ROOT level of JSON (missing params block)
    res1 = MagicMock()
    res1.text = '{"thought": "I need to write.", "action": "write_file", "path": "test.txt", "content": "hello"}'
    
    res2 = MagicMock()
    res2.text = '{"thought": "Done.", "action": "FINAL", "params": {}, "response": "Finished"}'
    
    mock_gemini_client.models.generate_content.side_effect = [res1, res2]

    from app.config.config import settings
    with patch.object(settings.ai, "provider", "gemini"), \
         patch("app.core.brain.genai.Client", return_value=mock_gemini_client):
        brain = Brain(dispatcher=mock_dispatcher)
        brain.is_connected = True
        brain.client = mock_gemini_client
        
        # Patch skill detection so it doesn't consume a mock response
        with patch.object(brain, '_maybe_load_relevant_skill', return_value=""):
            response = brain.think("Create file test.txt containing hello")
        
        assert response == "Finished [Task complete]"
        mock_dispatcher.execute.assert_called_once_with("write_file", {"path": "test.txt", "content": "hello"})
        assert mock_gemini_client.models.generate_content.call_count == 2

@patch("urllib.request.urlopen")
def test_web_search_success(mock_urlopen):
    mock_response = MagicMock()
    mock_response.read.return_value = (
        b"<html><body>"
        b"<a href='https://test.com' class='result-link'>Test Title</a>"
        b"<td class='result-snippet'>Test Snippet</td>"
        b"</body></html>"
    )
    mock_urlopen.return_value.__enter__.return_value = mock_response
    
    from app.tools.system_tools import web_search
    res = web_search("query")
    assert "Test Title" in res
    assert "https://test.com" in res
    assert "Test Snippet" in res

@patch("urllib.request.urlopen")
def test_download_file_success(mock_urlopen):
    from unittest.mock import mock_open
    mock_response = MagicMock()
    mock_response.read.return_value = b"file-content"
    mock_urlopen.return_value.__enter__.return_value = mock_response
    
    with patch("builtins.open", mock_open()) as mock_file:
        with patch("os.makedirs") as mock_makedirs:
            with patch("os.path.exists", return_value=False):
                from app.tools.system_tools import download_file
                res = download_file("https://example.com/file.txt", "dest/file.txt")
                assert "Success" in res
                assert "12" in res
                mock_makedirs.assert_called_once_with("dest", exist_ok=True)


def test_codebase_context_excludes_env_and_secret_files(tmp_path):
    from app.core.brain import Brain
    (tmp_path / ".env").write_text("GEMINI_API_KEY=supersecret", encoding="utf-8")
    (tmp_path / ".env.local").write_text("NVIDIA_API_KEY=secret2", encoding="utf-8")
    (tmp_path / ".server_token").write_text("tok-123", encoding="utf-8")
    (tmp_path / "secrets.json").write_text('{"api": "123"}', encoding="utf-8")
    (tmp_path / "credentials.yaml").write_text("pass: 123", encoding="utf-8")
    (tmp_path / "api_key.txt").write_text("key-xyz", encoding="utf-8")
    (tmp_path / "app_main.py").write_text("def hello():\n    return 'world'\n", encoding="utf-8")

    brain = Brain(dispatcher=MagicMock())
    ctx = brain._get_codebase_context(str(tmp_path))

    assert "app_main.py" in ctx
    assert "supersecret" not in ctx
    assert "secret2" not in ctx
    assert "tok-123" not in ctx
    assert "secrets.json" not in ctx
    assert "credentials.yaml" not in ctx
    assert "api_key.txt" not in ctx
    assert ".env" not in ctx


def test_reflection_block_uses_mcp_input_schema_properties():
    from app.core.brain import Brain
    from app.tools.base import BaseTool

    def _invoke(**kwargs):
        return "err"

    mcp_tool = BaseTool(
        name="mcp__playwright__browser_type_test",
        description="Type text into element",
        func=_invoke,
        group="browser",
        source="mcp:playwright",
        input_schema={
            "type": "object",
            "properties": {
                "ref": {"type": "string"},
                "text": {"type": "string"},
                "submit": {"type": "boolean"},
            },
            "required": ["ref", "text"],
        },
    )

    brain = Brain(dispatcher=MagicMock())
    with patch("app.tools.base.tool_registry", {"mcp__playwright__browser_type_test": mcp_tool}):
        block = brain._build_reflection_block(2, "mcp__playwright__browser_type_test")

    assert "ref (required)" in block
    assert "text (required)" in block
    assert "submit" in block
    assert "parameters: []" not in block


def test_repeat_call_breaker_blocks_failed_retry_and_third_identical_call():
    from app.core.brain import Brain
    from app.models.agent import ToolObservation

    mock_dispatcher = MagicMock()
    mock_dispatcher.execute.side_effect = [
        ToolObservation(tool_name="fake_tool", success=False, result="", error="bad param"),
        ToolObservation(tool_name="good_tool", success=True, result="ok", error=None),
        ToolObservation(tool_name="good_tool", success=True, result="ok", error=None),
    ]

    with patch("app.core.brain.get_gemini_client", return_value=MagicMock()):
        brain = Brain(dispatcher=mock_dispatcher)
    brain.is_connected = True

    llm_outputs = [
        '{"thought":"try 1","action":"fake_tool","params":{"a":1},"response":null}',
        '{"thought":"retry identical fail","action":"fake_tool","params":{"a":1},"response":null}',
        '{"thought":"switch tool 1","action":"good_tool","params":{"x":2},"response":null}',
        '{"thought":"switch tool 2","action":"good_tool","params":{"x":2},"response":null}',
        '{"thought":"repeat 3rd identical","action":"good_tool","params":{"x":2},"response":null}',
        '{"thought":"finish after repeat block","action":"FINAL","params":{},"response":"Finished cleanly."}',
    ]

    observations_seen = []
    def capture_cb(ev):
        if ev.get("type") == "observation":
            observations_seen.append(ev["observation"])

    with patch.object(brain, "_maybe_load_relevant_skill", return_value=""), \
         patch.object(brain, "_generate_text_or_json", side_effect=llm_outputs):
        res = brain.think("test repeats", session_id="repeat_breaker_sess", step_callback=capture_cb)

    assert "Finished cleanly." in res
    # dispatcher.execute called ONLY 3 times (not 5): step 2 and step 5 were blocked!
    assert mock_dispatcher.execute.call_count == 3
    assert observations_seen[1]["success"] is False
    assert "REPEAT_BLOCKED" in (observations_seen[1]["error"] or "")
    assert observations_seen[4]["success"] is False
    assert "REPEAT_BLOCKED" in (observations_seen[4]["error"] or "")


def test_c2_tree_summary_history_repeats_and_gated_disposition(tmp_path):
    from app.config.config import AppConfig
    from app.core.brain import Brain

    cfg = AppConfig.load_config("config.yaml")
    assert 12 <= cfg.memory.max_conversation_history <= 15

    # 1. Tree + symbol summary replaces raw dump and keeps size compact
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "mod.py").write_text(
        "class Worker:\n    def run(self):\n        return 'SECRET_BODY_NOT_DUMPED'\n\ndef helper():\n    pass\n",
        encoding="utf-8",
    )
    with patch("app.core.brain.get_gemini_client", return_value=MagicMock()):
        brain = Brain(dispatcher=MagicMock())
    ctx = brain._get_codebase_context(str(tmp_path))
    assert "mod.py" in ctx
    assert "class Worker(run)" in ctx
    assert "def helper()" in ctx
    assert "SECRET_BODY_NOT_DUMPED" not in ctx
    assert "read_file" in ctx

    # 2. Repeats like "try again" stay in history + non-coding task omits coding disposition directives
    captured_prompts = []

    def fake_llm(prompt, enforce_json=True):
        captured_prompts.append(prompt)
        return '{"thought":"Done","action":"FINAL","params":{},"response":"Ok"}'

    mock_mgr = MagicMock()
    mock_mgr.get_conversation_history.return_value = [
        {"role": "user", "content": "try again"},
        {"role": "assistant", "content": "Failed earlier."},
    ]
    brain.is_connected = True
    with patch("app.core.brain.get_memory_manager", return_value=mock_mgr), \
         patch.object(brain, "_maybe_load_relevant_skill", return_value=""), \
         patch.object(brain, "_generate_text_or_json", side_effect=fake_llm):
        brain.think("try again", session_id="repeat_hist_sess")
        brain.think("edit the python file", session_id="coding_disp_sess")

    assert len(captured_prompts) == 2
    assert "User: try again" in captured_prompts[0]
    assert "PART 6 — DISPOSITION DIRECTIVES" not in captured_prompts[0]
    assert "PART 6 — DISPOSITION DIRECTIVES" in captured_prompts[1]


def test_think_keeps_provider_model_and_client_local_without_mutating_self():
    from app.config.config import settings
    from app.core.brain import Brain

    orig_client = MagicMock()
    routed_client = MagicMock()
    with patch("app.core.brain.get_nvidia_client", return_value=orig_client), \
         patch("app.core.brain.get_gemini_client", return_value=orig_client):
        brain = Brain(dispatcher=MagicMock())
    brain.provider = "nvidia"
    brain.model_name = "nvidia/nemotron-3-ultra-550b-a55b"
    brain.client = orig_client
    brain.is_connected = True

    fake_gemini_resp = MagicMock()
    fake_gemini_resp.text = '{"thought":"Fast reply","action":"FINAL","params":{},"response":"Fast ok."}'

    with patch.object(settings.ai, "routing_enabled", True), \
         patch.object(settings.ai, "fast_provider", "gemini"), \
         patch.object(settings.ai, "fast_model", "gemini-3.1-flash-lite-preview"), \
         patch("app.core.brain.get_gemini_client", return_value=routed_client), \
         patch("sys.modules", {k: v for k, v in __import__("sys").modules.items() if k != "pytest"}), \
         patch("app.core.model_ladder.call_gemini_ladder", return_value=fake_gemini_resp) as mock_ladder:
        res = brain.think("say hi", session_id="local_state_sess")

    assert "Fast ok." in res
    assert mock_ladder.called
    # Self attributes must remain completely untouched
    assert brain.provider == "nvidia"
    assert brain.model_name == "nvidia/nemotron-3-ultra-550b-a55b"
    assert brain.client is orig_client


def test_c5_prompt_deadwood_removed():
    from app.core.brain import Brain
    from app.core.context import context

    prompts = []

    def cap(prompt, enforce_json=True):
        prompts.append(prompt)
        return '{"thought":"Done","action":"FINAL","params":{},"response":"Ok"}'

    with patch("app.core.brain.get_gemini_client", return_value=MagicMock()):
        brain = Brain(dispatcher=MagicMock())
    brain.is_connected = True

    old_folder = context.session_data_folder
    context.session_data_folder = "E:/KLAUSE/data/session_files"
    try:
        with patch("app.tools.desktop_tools.is_macro_enabled", return_value=False), \
             patch.object(brain, "_maybe_load_relevant_skill", return_value=""), \
             patch.object(brain, "_generate_text_or_json", side_effect=cap):
            brain.think("open youtube via search", session_id="c5_test_sess")
    finally:
        context.session_data_folder = old_folder

    assert len(prompts) == 1
    p = prompts[0]
    assert "desktop_macro(" not in p
    assert "voice       —" not in p
    assert "Use the get_session_data_folder" not in p
    assert p.count("TIER 0") == 1
    assert p.count("BREVITY") == 1
    print(f"C5_PROMPT_LEN={len(p)}")
