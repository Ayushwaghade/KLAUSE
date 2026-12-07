import os
from typing import Optional
import chromadb
from chromadb.api.types import EmbeddingFunction, Documents, Embeddings
from google import genai
from loguru import logger
from app.config.config import settings


class EmbeddingUnavailableError(RuntimeError):
    """Raised when Gemini embeddings cannot be generated cleanly."""


class GeminiEmbeddingFunction(EmbeddingFunction):
    """Custom embedding function utilizing Gemini embedding API."""

    def __init__(self):
        self.api_key = os.environ.get("GEMINI_API_KEY") or getattr(settings, "gemini_api_key", None)
        self.client = None
        if self.api_key:
            try:
                self.client = genai.Client(api_key=self.api_key)
            except Exception as e:
                logger.warning(f"Failed to instantiate Gemini Client for embeddings: {e}")
        self.model = "models/text-embedding-004"
        if hasattr(settings, "ai") and settings.ai.embedding_model:
            self.model = settings.ai.embedding_model

    def __call__(self, input: Documents) -> Embeddings:
        if not self.client:
            raise EmbeddingUnavailableError("Gemini Client not connected; embeddings unavailable.")

        embeddings = []
        try:
            for text in input:
                res = self.client.models.embed_content(
                    model=self.model,
                    contents=text
                )
                if res and res.embeddings and res.embeddings[0].values:
                    embeddings.append(res.embeddings[0].values)
                else:
                    raise EmbeddingUnavailableError("Gemini embed_content returned empty embeddings.")
        except EmbeddingUnavailableError:
            raise
        except Exception as e:
            raise EmbeddingUnavailableError(f"Gemini embedding generation failed: {e}") from e
        return embeddings

class MockChromaCollection:
    def __init__(self):
        self.documents = []
        self.metadatas = []
        self.ids = []

    def add(self, documents, metadatas, ids):
        self.documents.extend(documents)
        self.metadatas.extend(metadatas)
        self.ids.extend(ids)

    def delete(self, ids=None, where=None):
        if ids:
            for idx in reversed(range(len(self.ids))):
                if self.ids[idx] in ids:
                    self.ids.pop(idx)
                    self.documents.pop(idx)
                    self.metadatas.pop(idx)

    def query(self, query_texts, n_results=5):
        limit = min(n_results, len(self.ids))
        return {
            "ids": [self.ids[:limit]],
            "documents": [self.documents[:limit]],
            "metadatas": [self.metadatas[:limit]],
            "distances": [[0.0] * limit]
        }

class ChromaStore:
    def __init__(self):
        self.chroma_path = settings.memory.chroma_path
        self.is_connected = False
        logger.info(f"Initializing local persistent ChromaDB client at: {self.chroma_path}")
        
        try:
            self.emb_fn = GeminiEmbeddingFunction()
            self.client = chromadb.PersistentClient(path=self.chroma_path)
            self.notes_collection = self.client.get_or_create_collection(
                name="notes",
                embedding_function=self.emb_fn
            )
            self.research_collection = self.client.get_or_create_collection(
                name="research",
                embedding_function=self.emb_fn
            )
            self.is_connected = True
            logger.info("ChromaDB collections 'notes' and 'research' successfully loaded/created with Gemini embeddings.")
        except Exception as e:
            logger.warning(f"Failed to initialize ChromaDB: {e}. Falling back to In-Memory Chroma client.")
            self.notes_collection = MockChromaCollection()
            self.research_collection = MockChromaCollection()

    def delete_note(self, note_id: str):
        logger.debug(f"Deleting note {note_id} from ChromaDB.")
        try:
            self.notes_collection.delete(ids=[note_id])
        except Exception as e:
            logger.warning(f"Failed to delete note {note_id} from ChromaDB: {e}")

    def delete_research(self, research_id: str):
        logger.debug(f"Deleting research {research_id} from ChromaDB.")
        try:
            self.research_collection.delete(ids=[research_id])
        except Exception as e:
            logger.warning(f"Failed to delete research {research_id} from ChromaDB: {e}")

    def add_note(self, note_id: str, content: str, metadata: dict):
        logger.debug(f"Adding note {note_id} to ChromaDB semantic index.")
        self.notes_collection.add(
            documents=[content],
            metadatas=[metadata],
            ids=[note_id]
        )

    def add_research(self, research_id: str, content: str, metadata: dict):
        logger.debug(f"Adding research {research_id} to ChromaDB semantic index.")
        self.research_collection.add(
            documents=[content],
            metadatas=[metadata],
            ids=[research_id]
        )

    def is_mock_mode(self) -> bool:
        return isinstance(self.notes_collection, MockChromaCollection)

    def embed_query(self, query: str) -> Optional[list]:
        """Embeds a single query string once so callers can reuse it across collections."""
        if not hasattr(self, "emb_fn") or self.emb_fn is None or not getattr(self.emb_fn, "client", None):
            return None
        try:
            vectors = self.emb_fn([query])
            if vectors is not None and len(vectors) > 0 and len(vectors[0]) > 0:
                return [float(x) for x in vectors[0]]
        except Exception as e:
            logger.warning(f"Query embedding failed ({e}); skipping semantic vector search.")
        return None

    def _query_collection(
        self,
        collection,
        query: str,
        limit: int,
        doc_type: str,
        query_embedding: Optional[list] = None,
    ) -> list:
        if isinstance(collection, MockChromaCollection):
            results = collection.query(query_texts=[query], n_results=limit)
            return self._format_results(results, doc_type)

        emb = query_embedding if query_embedding is not None else self.embed_query(query)
        if emb is None:
            return []

        results = collection.query(
            query_embeddings=[emb],
            n_results=limit,
        )
        return self._format_results(results, doc_type)

    def query_notes(self, query: str, limit: int = 5, query_embedding: Optional[list] = None) -> list:
        logger.debug(f"Querying ChromaDB 'notes' with semantic search: {query}")
        return self._query_collection(self.notes_collection, query, limit, "note", query_embedding=query_embedding)

    def query_research(self, query: str, limit: int = 5, query_embedding: Optional[list] = None) -> list:
        logger.debug(f"Querying ChromaDB 'research' with semantic search: {query}")
        return self._query_collection(self.research_collection, query, limit, "research", query_embedding=query_embedding)

    def _format_results(self, raw_results, doc_type: str) -> list:
        formatted = []
        if not raw_results or "ids" not in raw_results or not raw_results["ids"]:
            return formatted
            
        ids = raw_results["ids"][0]
        documents = raw_results["documents"][0]
        metadatas = raw_results["metadatas"][0]
        distances = raw_results["distances"][0] if "distances" in raw_results else [0.0] * len(ids)
        
        for idx in range(len(ids)):
            formatted.append({
                "id": ids[idx],
                "type": doc_type,
                "content": documents[idx],
                "metadata": metadatas[idx],
                "distance": distances[idx]
            })
        return formatted

# Global Chroma Store client instance
_chroma_store_inst = None

def get_chroma_store():
    global _chroma_store_inst
    if _chroma_store_inst is None:
        _chroma_store_inst = ChromaStore()
    return _chroma_store_inst
