from unittest.mock import MagicMock, patch
from loguru import logger

from app.config.config import settings
from app.core.brain import Brain
from app.core.model_ladder import FAST, call_gemini_ladder, cooldown_manager


def test_call_gemini_ladder_returns_actual_failover_model_and_brain_logs_it():
    cooldown_manager.reset()
    mock_client = MagicMock()
    ok_resp = MagicMock()
    ok_resp.text = '{"thought":"Recovered","action":"FINAL","params":{},"response":"Ladder ok"}'

    def side_effect(model, contents, config=None):
        if model == "gemini-flash-lite-latest":
            raise RuntimeError("503 UNAVAILABLE")
        return ok_resp

    mock_client.models.generate_content.side_effect = side_effect

    with patch.object(settings, "gemini_api_key", "AIzaMockSecretKey123456"), \
         patch("app.core.model_ladder.genai.Client", return_value=mock_client):
        resp, used_model = call_gemini_ladder(
            contents="hello",
            tier=FAST,
            preferred_model="gemini-flash-lite-latest",
            api_key="AIzaMockSecretKey123456",
        )

    assert resp is ok_resp
    assert used_model != "gemini-flash-lite-latest"
    assert used_model == "gemini-3.5-flash-lite"
    cooldown_manager.reset()

    # Verify Brain logs actual_model returned from ladder (not just configured self.model_name)
    logs = []
    sink_id = logger.add(
        lambda m: logs.append((m.record["extra"].get("request_id", "-"), str(m))),
        level="INFO",
    )
    try:
        with patch("app.core.brain.get_gemini_client", return_value=MagicMock()):
            brain = Brain(dispatcher=MagicMock())
        brain.provider = "gemini"
        brain.model_name = "gemini-3.1-flash-lite-preview"
        brain.is_connected = True

        with patch.object(brain, "_maybe_load_relevant_skill", return_value=""), \
             patch("app.core.model_ladder.call_gemini_ladder", return_value=(ok_resp, "gemini-2.5-flash")):
            res = brain.think("hi", session_id="obs_sess")
    finally:
        logger.remove(sink_id)

    assert "Ladder ok" in res
    perf_lines = [msg for _, msg in logs if "[PERF] Step 1 LLM call completed" in msg]
    assert any("gemini-2.5-flash" in line for line in perf_lines)
    # request_id is populated (not '-') across request logs
    req_ids = {rid for rid, msg in logs if "Received user goal" in msg or "Final Response:" in msg}
    assert req_ids and "-" not in req_ids


def test_final_response_log_redacts_secrets_and_truncates():
    logs = []
    sink_id = logger.add(lambda m: logs.append(str(m)), level="INFO")
    try:
        with patch("app.core.brain.get_gemini_client", return_value=MagicMock()):
            brain = Brain(dispatcher=MagicMock())
        long_secret_text = (
            "Here is key nvapi-VerySecretKey9876543210 and AIzaFakeGoogleKey9988776655 "
            + ("x" * 350)
        )
        out = brain._finalize(long_secret_text, session_id="redact_sess")
    finally:
        logger.remove(sink_id)

    assert "nvapi-VerySecretKey9876543210" in out
    final_logs = [m for m in logs if "Final Response:" in m]
    assert len(final_logs) == 1
    assert "nvapi-VerySecretKey9876543210" not in final_logs[0]
    assert "AIzaFakeGoogleKey9988776655" not in final_logs[0]
    assert "[REDACTED_SECRET]" in final_logs[0]
    assert final_logs[0].strip().endswith("...")


def test_rag_enabled_flag_replaces_pytest_sys_modules_guard():
    mock_mgr = MagicMock()
    mock_mgr.get_conversation_history.return_value = []
    mock_mgr.search_semantic_memories.return_value = []

    with patch("app.core.brain.get_gemini_client", return_value=MagicMock()):
        brain = Brain(dispatcher=MagicMock())
    brain.is_connected = True

    with patch.object(settings.ai, "rag_enabled", True), \
         patch("app.core.brain.get_memory_manager", return_value=mock_mgr), \
         patch.object(brain, "_maybe_load_relevant_skill", return_value=""), \
         patch.object(brain, "_generate_text_or_json", return_value='{"thought":"done","action":"FINAL","params":{},"response":"ok"}'):
        brain.think("remember what we discussed yesterday", session_id="rag_flag_sess")

    mock_mgr.search_semantic_memories.assert_called_once()
