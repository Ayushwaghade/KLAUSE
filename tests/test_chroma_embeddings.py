from unittest.mock import MagicMock, patch
import pytest
from loguru import logger

from app.config.config import settings
from app.memory.chroma_store import (
    ChromaStore,
    EmbeddingUnavailableError,
    GeminiEmbeddingFunction,
)
from app.memory.memory_manager import MemoryManager


def test_embedding_function_uses_settings_key_when_env_missing(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with patch.object(settings, "gemini_api_key", "settings-key-123"), \
         patch("app.memory.chroma_store.genai.Client") as mock_client_cls:
        ef = GeminiEmbeddingFunction()
        assert ef.api_key == "settings-key-123"
        mock_client_cls.assert_called_once_with(api_key="settings-key-123")


def test_embedding_function_raises_instead_of_zero_vectors(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with patch.object(settings, "gemini_api_key", None):
        ef = GeminiEmbeddingFunction()
        assert ef.client is None
        with pytest.raises(EmbeddingUnavailableError):
            ef(["hello world"])


def test_search_semantic_memories_skips_rag_and_logs_once_when_unavailable(monkeypatch, tmp_path):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    warnings = []
    sink_id = logger.add(lambda m: warnings.append(str(m)), level="WARNING")
    try:
        mock_chroma_client = MagicMock()
        mock_notes = MagicMock()
        mock_research = MagicMock()
        mock_chroma_client.get_or_create_collection.side_effect = [mock_notes, mock_research]

        with patch.object(settings, "gemini_api_key", None), \
             patch.object(settings.memory, "chroma_path", str(tmp_path / "chroma")), \
             patch("app.memory.chroma_store.chromadb.PersistentClient", return_value=mock_chroma_client):
            store = ChromaStore()
            mgr = object.__new__(MemoryManager)
            mgr.db = MagicMock()
            mgr.chroma = store

            res = mgr.search_semantic_memories("my query", limit=5)
            assert res == []
            mock_notes.query.assert_not_called()
            mock_research.query.assert_not_called()
            skip_logs = [w for w in warnings if "skipping RAG" in w or "Embeddings unavailable" in w]
            assert len(skip_logs) == 1
    finally:
        logger.remove(sink_id)


def test_search_semantic_memories_embeds_once_for_both_collections(monkeypatch, tmp_path):
    monkeypatch.setenv("GEMINI_API_KEY", "env-key-999")
    mock_genai_client = MagicMock()
    mock_embed_resp = MagicMock()
    mock_embed_resp.embeddings = [MagicMock(values=[0.25, 0.75, 0.5])]
    mock_genai_client.models.embed_content.return_value = mock_embed_resp

    mock_notes = MagicMock()
    mock_notes.query.return_value = {
        "ids": [["n1"]],
        "documents": [["note content"]],
        "metadatas": [[{"title": "N1"}]],
        "distances": [[0.2]],
    }
    mock_research = MagicMock()
    mock_research.query.return_value = {
        "ids": [["r1"]],
        "documents": [["research content"]],
        "metadatas": [[{"title": "R1"}]],
        "distances": [[0.4]],
    }
    mock_chroma_client = MagicMock()
    mock_chroma_client.get_or_create_collection.side_effect = [mock_notes, mock_research]

    with patch("app.memory.chroma_store.genai.Client", return_value=mock_genai_client), \
         patch.object(settings.memory, "chroma_path", str(tmp_path / "chroma")), \
         patch("app.memory.chroma_store.chromadb.PersistentClient", return_value=mock_chroma_client):
        store = ChromaStore()
        mgr = object.__new__(MemoryManager)
        mgr.db = MagicMock()
        mgr.chroma = store

        results = mgr.search_semantic_memories("vector reuse test", limit=5)
        assert len(results) == 2
        assert results[0]["id"] == "n1"
        assert results[1]["id"] == "r1"
        assert mock_genai_client.models.embed_content.call_count == 1
        assert mock_notes.query.call_args.kwargs["query_embeddings"] == [[0.25, 0.75, 0.5]]
        assert mock_research.query.call_args.kwargs["query_embeddings"] == [[0.25, 0.75, 0.5]]
