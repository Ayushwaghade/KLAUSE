from unittest.mock import MagicMock, patch
import pytest

from app.core.brain import Brain
from app.core.tool_router import classify_request


@pytest.fixture
def brain():
    with patch("app.core.brain.get_gemini_client", return_value=MagicMock()):
        return Brain(dispatcher=MagicMock())


def test_table_3_4_phrasings_routing_and_complexity(brain):
    # 1. open youtube
    assert classify_request("open youtube") == ["browser", "core"]
    assert brain._detect_complexity("open youtube") is False

    # 2. Open YouTube, search for lofi hip hop radio, and play the first video.
    p2 = "Open YouTube, search for lofi hip hop radio, and play the first video."
    assert classify_request(p2) == ["browser", "core"]
    assert brain._detect_complexity(p2) is False

    # 3. Word boundary prevents "everything" from matching "every" -> automation-only bug fixed
    p3 = "i want everything so that i can study better"
    g3 = classify_request(p3)
    assert g3 != ["automation", "core"]
    assert "browser" in g3 and "memory" in g3  # safety net loads all groups
    assert brain._detect_complexity(p3) is False

    # 4. "next" in prose should not trigger complexity
    p4 = "whats the next interview question"
    assert brain._detect_complexity(p4) is False

    # 5. Explicit complex model request honored (and explicit fast override honored)
    assert brain._detect_complexity("use the complex model nemotron for this") is True
    assert brain._detect_complexity("use fast model for this research report") is False

    # 6. Short vague request stays fast
    assert brain._detect_complexity("hey i want a sull report on E:/KLASUE") is False

    # 7. "email" routes to browser (instead of blind all-groups)
    g7 = classify_request("check my email and summarize unread messages")
    assert "browser" in g7
    assert brain._detect_complexity("check my email and summarize unread messages") is False

    # 8. "playing" doesn't restrict to browser-only via substring "play" -> safety net keeps window/vision available
    g8 = classify_request("what song is playing?")
    assert "window" in g8
    assert brain._detect_complexity("what song is playing?") is False

    # 9. VS Code editing
    g9 = classify_request("what file am i editing in vscode?")
    assert set(["core", "filesystem", "terminal"]).issubset(g9)
    assert brain._detect_complexity("what file am i editing in vscode?") is False

    # 10. "kill", "process", "pid" route to terminal
    assert classify_request("kill the background python server") == ["core", "terminal"]
    assert classify_request("check process pid 1234") == ["core", "terminal"]
    assert brain._detect_complexity("kill the background python server") is False

    # 11. screenshot + analyze
    assert classify_request("take a screenshot and analyze the layout") == ["core", "vision"]
    assert brain._detect_complexity("take a screenshot and analyze the layout") is False

    # 12. download + save to session folder
    g12 = classify_request("download this pdf and save it to session folder")
    assert set(["core", "filesystem", "memory"]).issubset(g12)
    assert brain._detect_complexity("download this pdf and save it to session folder") is False

    # 13. click submit button -> browser + desktop + vision + window ("click" is in both browser and desktop)
    assert classify_request("click the submit button") == ["browser", "core", "desktop", "vision", "window"]

    # 14. fill google form
    assert classify_request("fill out this google form") == ["browser", "core"]

    # 15. open notepad and type hello world
    g15 = classify_request("open notepad and type hello world")
    assert set(["core", "desktop", "vision", "window", "browser"]).issubset(g15)

    # 16. open calculator -> includes window group (where open_application lives)
    g16 = classify_request("open calculator and do 10 + 10")
    assert "window" in g16
    assert "browser" in g16

    # 17. create folder and move file
    assert classify_request("create a new folder and move report.md into it") == ["core", "filesystem"]
    assert brain._detect_complexity("create a new folder and move report.md into it") is False

    # 18. deep analytical task
    assert classify_request("research security audit and write a report") == ["core", "filesystem", "memory"]
    assert brain._detect_complexity("research security audit and write a report") is True

    # 19. Long prompt (>160 chars) with light verbs no longer triggers complex model on length alone
    long_prose = (
        "explain how auth works in this project and where the token validation lives so I can open the right file "
        "and read the implementation details carefully before starting my review today"
    )
    assert len(long_prose) > 160
    assert brain._detect_complexity(long_prose) is False

    # 20. run git status and check diff
    assert classify_request("run git status and check diff") == ["core", "terminal"]
    assert brain._detect_complexity("run git status and check diff") is False

    # 21. play bairan song
    assert classify_request("play bairan song") == ["browser", "core"]
    assert brain._detect_complexity("play bairan song") is False

    # 22. every time Chrome opens, minimize it -> genuine "every" still triggers automation!
    g22 = classify_request("every time Chrome opens, minimize it")
    assert set(["automation", "core", "window"]).issubset(g22)
    assert brain._detect_complexity("every time Chrome opens, minimize it") is False
