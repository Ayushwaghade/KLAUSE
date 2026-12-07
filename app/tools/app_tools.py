import os
import subprocess
import time
from typing import Optional
from loguru import logger
from app.tools.base import tool
from app.config.config import settings
from app.core.context import context


def _get_visible_titles() -> set:
    try:
        import pygetwindow as gw
        return {t.strip() for t in gw.getAllTitles() if t and t.strip()}
    except Exception:
        return set()


def _is_process_running(target: str) -> bool:
    exe_name = os.path.basename(target.strip().strip('"'))
    if not exe_name or os.name != "nt":
        return False
    try:
        res = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {exe_name}", "/NH"],
            capture_output=True,
            text=True,
            timeout=2,
        )
        return exe_name.lower() in (res.stdout or "").lower()
    except Exception:
        return False


def _confirm_app_launch(
    app_key: str,
    target: str,
    proc: Optional[subprocess.Popen] = None,
    baseline_titles: Optional[set] = None,
    timeout: float = 2.0,
) -> bool:
    """Polls briefly to verify the launched app's process or window actually appeared."""
    deadline = time.monotonic() + timeout
    base = baseline_titles or set()
    key_lower = app_key.lower()
    stem = os.path.splitext(os.path.basename(target))[0].lower()

    while time.monotonic() < deadline:
        if proc is not None and proc.poll() is None:
            return True
        titles = _get_visible_titles()
        if any(key_lower in t.lower() or (stem and stem in t.lower()) for t in titles):
            return True
        if titles - base:
            return True
        if _is_process_running(target):
            return True
        time.sleep(0.25)
    return False


@tool(
    name="open_application",
    group="window",
    description="Launches a registered desktop application from the allowed list. Argument: app_key (str).",
    destructive=False
)
def open_application(app_key: str) -> str:
    """
    Launches an application if it is configured on the whitelist inside config.yaml,
    and waits briefly to confirm the process or window appeared.
    """
    logger.info(f"App Tool: Request to launch application key '{app_key}'")
    
    # Retrieve allowlist mapping from configuration
    allowed_apps = settings.allowed_applications or {}
    
    if app_key not in allowed_apps:
        logger.warning(f"Blocked attempt to launch unlisted application: {app_key}")
        allowed_list = ", ".join(allowed_apps.keys()) if allowed_apps else "none"
        return f"Error: Application '{app_key}' is not in the allowed applications list. Registered apps: [{allowed_list}]."
        
    target = allowed_apps[app_key]
    logger.info(f"Launching application key '{app_key}' targeting: {target}")
    baseline_titles = _get_visible_titles()
    launched_proc: Optional[subprocess.Popen] = None
    via_shell = False

    try:
        # Use os.startfile on Windows for standard document/app launch
        started = False
        if hasattr(os, "startfile"):
            try:
                os.startfile(target)
                started = True
            except Exception as start_err:
                logger.debug(f"os.startfile failed: {start_err}. Falling back to subprocess.Popen.")

        if not started:
            # Subprocess fallback (crucial for console CLI apps or custom PATH lookups)
            launched_proc = subprocess.Popen(target, shell=True)
            via_shell = True

        confirmed = _confirm_app_launch(app_key, target, proc=launched_proc, baseline_titles=baseline_titles)
        if not confirmed:
            return (
                f"Error: Application '{app_key}' was launched but not confirmed "
                f"(no matching process or window appeared within timeout)."
            )
        suffix = " via subprocess shell" if via_shell else ""
        return f"Observation: Successfully launched '{app_key}'{suffix}."
    except Exception as e:
        logger.error(f"Failed to launch application '{app_key}': {e}")
        return f"Error: Failed to launch application '{app_key}': {e}"


@tool(
    name="request_user_confirmation",
    group="window",
    description="Ask the user for explicit confirmation or permission to perform an action. Returns 'User approved: Yes' or 'User approved: No'. Use this before critical or destructive actions, or if rules mandate user approval.",
    destructive=False
)
def request_user_confirmation(prompt: str = "", message: Optional[str] = None) -> str:
    """
    Suspends KLAUSE's thread execution and triggers a modal dialog on the user's UI.
    """
    actual_prompt = prompt or message or "Do you want to proceed?"
    session_id = context.session_id
    logger.info(f"Requesting user confirmation for session {session_id}: {actual_prompt}")
    
    approved = context.request_confirmation(session_id, actual_prompt)
    
    if approved:
        return "User approved: Yes"
    if context.was_confirmation_timed_out(session_id):
        return "Error: Confirmation denied (timed out waiting for user response)."
    return "User approved: No"

