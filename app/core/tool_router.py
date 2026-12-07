"""
Tool Router — classifies user requests and returns relevant tool groups.
Reduces prompt noise by filtering 110 tools down to ~25-40 relevant ones.
"""
import re
from typing import List, Optional
from loguru import logger

# Tool group keyword mappings
GROUP_KEYWORDS = {
    "terminal": [
        "run", "execute", "terminal", "command", "shell", "git", "commit",
        "push", "pull", "branch", "merge", "build", "npm", "pip", "install",
        "compile", "deploy", "code", "vscode", "kill", "process", "processes", "pid"
    ],
    "filesystem": [
        "file", "files", "folder", "folders", "directory", "read", "write", "copy", "move",
        "delete", "rename", "create file", "clipboard", "paste"
    ],
    "browser": [
        "open", "search", "browse", "website", "url", "youtube", "google",
        "play", "watch", "navigate", "webpage", "link", "click", "fill",
        "login", "sign in", "tab", "instagram", "twitter", "github.com",
        "gmail", "email", "emails", "web"
    ],
    "memory": [
        "save", "note", "notes", "remember", "research", "knowledge", "vault",
        "obsidian", "search memory", "recall", "what do you know",
        "sync vault", "document"
    ],
    "vision": [
        "screen", "screenshot", "ocr", "look at", "see", "read screen",
        "what's on", "capture", "visual", "monitor"
    ],
    "automation": [
        "schedule", "cron", "rule", "automate", "recurring", "timer",
        "every", "daily", "hourly", "skill"
    ],
    "window": [
        "window", "windows", "focus", "minimize", "maximize", "switch window",
        "bring up", "foreground", "app", "application", "launch", "calculator", "calc"
    ],
    "desktop": [
        "click", "type", "drag", "scroll", "hotkey", "shortcut",
        "mouse", "cursor", "keyboard", "press", "key", "macro",
        "desktop", "gui", "pixel", "ctrl+", "alt+", "win+",
    ],
}

# Fallback escalation chains: if tools in group A fail, inject group B
FALLBACK_CHAINS = {
    "browser": "vision",
    "terminal": "filesystem",
    "filesystem": "terminal",
    "desktop": "vision",
}


def _keyword_matches(kw: str, text: str) -> bool:
    """Matches keyword with word boundaries so substrings like 'every' in 'everything' don't misfire."""
    prefix = r"(?<!\w)"
    suffix = r"(?!\w)" if kw and kw[-1].isalnum() else ""
    return bool(re.search(prefix + re.escape(kw) + suffix, text))


def classify_request(user_input: str) -> List[str]:
    """
    Scans user input for keywords and returns matching tool group names.
    Always includes 'core'. Returns all groups if no specific match found.
    """
    text = user_input.lower()
    matched_groups = set()

    for group, keywords in GROUP_KEYWORDS.items():
        for kw in keywords:
            if _keyword_matches(kw, text):
                matched_groups.add(group)
                break

    # If no specific groups matched, include all groups (safety net)
    if not matched_groups:
        matched_groups = set(GROUP_KEYWORDS.keys())
        logger.debug(f"ToolRouter: No specific group matched for '{user_input[:50]}', including all groups.")
    else:
        logger.info(f"ToolRouter: Classified request into groups: {sorted(matched_groups)}")

    # Co-activation: desktop automation works hand-in-hand with vision and window management
    if "desktop" in matched_groups:
        matched_groups.add("vision")
        matched_groups.add("window")

    # Always include core
    matched_groups.add("core")
    return sorted(matched_groups)


def escalate_group(failed_group: str) -> Optional[str]:
    """
    Returns the fallback group name for a group whose tools are failing.
    Returns None if no fallback chain exists.
    """
    fallback = FALLBACK_CHAINS.get(failed_group)
    if fallback:
        logger.info(f"ToolRouter: Escalating from '{failed_group}' → '{fallback}'")
    return fallback


def get_tool_group(tool_name: str) -> str:
    """
    Returns the group name for a given tool.
    """
    from app.tools.base import tool_registry
    tool_inst = tool_registry.get(tool_name)
    if tool_inst:
        return tool_inst.group
    return "core"
