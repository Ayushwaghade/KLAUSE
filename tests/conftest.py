import pytest
from unittest.mock import patch
from app.config.config import settings


@pytest.fixture(autouse=True)
def _disable_live_routing_and_rag_by_default():
    """
    Keeps unit tests deterministic without inspecting 'pytest' in sys.modules.
    Tests verifying routing or RAG explicitly opt in via patch.object(settings.ai, ...).
    """
    with patch.object(settings.ai, "routing_enabled", False), \
         patch.object(settings.ai, "rag_enabled", False):
        yield
