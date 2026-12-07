import asyncio
import threading
import time
from unittest.mock import MagicMock, patch

from app.config.config import settings
from app.core.brain import Brain
from app.core.context import SessionContext, context


def test_clear_interrupt_at_entry_and_check_before_skill_load():
    mock_dispatcher = MagicMock()
    mock_client = MagicMock()
    with patch("app.core.brain.get_gemini_client", return_value=mock_client):
        brain = Brain(dispatcher=mock_dispatcher)
    brain.is_connected = True

    sid = "interrupt_test_session"
    call_order = []

    def fake_skill_load(user_input, is_complex=False):
        call_order.append("skill_load")
        # Simulate user clicking Stop/Interrupt DURING skill loading
        context.interrupt_session(sid)
        return ""

    # Pre-seed an old stale interrupt to confirm request entry clears it first
    context.interrupt_session(sid)

    with patch.object(brain, "_maybe_load_relevant_skill", side_effect=fake_skill_load), \
         patch.object(brain, "_generate_text_or_json") as mock_llm:
        res = brain.think("do something", session_id=sid)

    assert call_order == ["skill_load"]
    assert "interrupted" in res.lower()
    mock_llm.assert_not_called()
    context.clear_interrupt(sid)


def test_interrupt_checked_before_skill_load():
    mock_dispatcher = MagicMock()
    with patch("app.core.brain.get_gemini_client", return_value=MagicMock()):
        brain = Brain(dispatcher=mock_dispatcher)
    brain.is_connected = True

    sid = "interrupt_before_skill"

    def fake_complex(_prompt):
        # Interrupt arrives right after fast-path / during entry prep before skill load
        context.interrupt_session(sid)
        return False

    with patch.object(brain, "_detect_complexity", side_effect=fake_complex), \
         patch.object(brain, "_maybe_load_relevant_skill") as mock_skill:
        res = brain.think("organize files", session_id=sid)

    assert "interrupted" in res.lower()
    mock_skill.assert_not_called()
    context.clear_interrupt(sid)


def test_confirmation_timeout_returns_denied_and_stops_loop():
    sid = "confirm_timeout_sess"
    ctx = SessionContext()
    loop = asyncio.new_event_loop()
    mock_ws = MagicMock()
    ctx.set_connection(sid, mock_ws, loop)

    with patch.object(settings.ai, "confirmation_timeout_seconds", 0.05), \
         patch("asyncio.run_coroutine_threadsafe"):
        approved = ctx.request_confirmation(sid, "Confirm action?")

    loop.close()
    assert approved is False
    assert ctx.was_confirmation_timed_out(sid) is True

    # Verify brain.think ends the task on confirmation timeout instead of prompting again
    mock_dispatcher = MagicMock()

    def exec_with_timeout(tool_name, params):
        # Simulate Dispatcher triggering request_confirmation timeout on the global context
        context._timed_out_confirmations.add(sid)
        from app.models.agent import ToolObservation
        return ToolObservation(tool_name=tool_name, success=False, result="", error="rejected")

    mock_dispatcher.execute.side_effect = exec_with_timeout
    with patch("app.core.brain.get_gemini_client", return_value=MagicMock()):
        brain = Brain(dispatcher=mock_dispatcher)
    brain.is_connected = True

    with patch.object(brain, "_maybe_load_relevant_skill", return_value=""), \
         patch.object(brain, "_generate_text_or_json", return_value='{"thought":"run","action":"run_terminal_command","params":{"command":"dir"},"response":null}') as mock_llm:
        res = brain.think("run dir", session_id=sid)

    assert "denied" in res.lower() or "timed out" in res.lower()
    # Crucially: Step 2 LLM call never fired!
    assert mock_llm.call_count == 1


def test_confirmation_auto_denied_on_ws_close():
    ctx = SessionContext()
    sid = "ws_close_sess"
    loop = asyncio.new_event_loop()
    ctx.set_connection(sid, MagicMock(), loop)

    result_box = {}

    def wait_confirm():
        with patch.object(settings.ai, "confirmation_timeout_seconds", 5.0), \
             patch("asyncio.run_coroutine_threadsafe"):
            result_box["approved"] = ctx.request_confirmation(sid, "Proceed?")

    t = threading.Thread(target=wait_confirm)
    t.start()
    time.sleep(0.05)
    assert ctx.has_active_confirmation(sid) is True

    # WebSocket closes -> auto-deny immediately
    ctx.remove_connection(sid)
    t.join(timeout=1.0)
    loop.close()

    assert result_box["approved"] is False
    assert ctx.has_active_confirmation(sid) is False
