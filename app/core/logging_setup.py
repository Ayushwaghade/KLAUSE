import os
import re
import sys
from loguru import logger
from app.config.config import settings

_SECRET_PATTERN = re.compile(r"(AIza[0-9A-Za-z\-_]{10,}|nvapi-[0-9A-Za-z\-_]{10,}|Bearer\s+[0-9A-Za-z\-_.]{8,})")


def redact_secrets(text: str) -> str:
    """Redacts configured API keys and recognizable token patterns from log strings."""
    if not text:
        return text
    out = str(text)
    for key_val in (
        os.environ.get("GEMINI_API_KEY"),
        getattr(settings, "gemini_api_key", None),
        os.environ.get("NVIDIA_API_KEY"),
        getattr(settings, "nvidia_api_key", None),
        os.environ.get("PLAYWRIGHT_MCP_EXTENSION_TOKEN"),
    ):
        if key_val and len(str(key_val)) > 5 and str(key_val) in out:
            out = out.replace(str(key_val), "[REDACTED_API_KEY]")
    out = _SECRET_PATTERN.sub("[REDACTED_SECRET]", out)
    return out


def setup_logging(cli_mode: bool = False):
    # Remove default handler
    logger.remove()

    def patcher(record):
        record["extra"].setdefault("request_id", "-")
        record["message"] = redact_secrets(record["message"])

    logger.configure(extra={"request_id": "-"}, patcher=patcher)
    
    # Ensure Windows console streams support UTF-8 without charmap errors
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

    # If in interactive CLI mode, only log WARNING or higher to stderr
    # to avoid polluting the chat conversation.
    stdout_level = "WARNING" if cli_mode else settings.log_level
    
    # Add stdout handler with rich coloring
    logger.add(
        sys.stdout,
        level=stdout_level,
        format="<green>{time:YYYY-MM-DD HH:mm:ss}</green> | <level>{level: <8}</level> | <magenta>{extra[request_id]}</magenta> | <cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - <level>{message}</level>",
    )
    
    # Add file handler with rotation and compression
    log_file = f"{settings.paths.logs}/klause.log"
    logger.add(
        log_file,
        level=settings.log_level,
        rotation="10 MB",
        retention="1 week",
        compression="zip",
        encoding="utf-8",
        format="{time:YYYY-MM-DD HH:mm:ss} | {level: <8} | {extra[request_id]} | {name}:{function}:{line} - {message}",
    )
    
    logger.info(f"Logging initialized. CLI Mode: {cli_mode}")
