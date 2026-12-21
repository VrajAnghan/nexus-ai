"""Gemini embedding generation using official google-genai SDK."""

from typing import List

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from app.core.config import Settings, get_settings


class EmbeddingServiceError(Exception):
    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class EmbeddingService:
    BATCH_SIZE = 50

    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()
        self._client: genai.Client | None = None

    def _get_client(self) -> genai.Client:
        if not self.settings.is_api_key_configured():
            raise EmbeddingServiceError(
                "GEMINI_API_KEY is not configured in nexus-ai/backend/.env.",
                status_code=503,
            )
        if self._client is None:
            self._client = genai.Client(api_key=self.settings.GEMINI_API_KEY)
        return self._client

    def _map_api_error(self, exc: Exception) -> EmbeddingServiceError:
        msg = str(exc).lower()
        if isinstance(exc, genai_errors.APIError):
            code = getattr(exc, "code", None)
            if code in (401, 403) or "api key" in msg or "permission" in msg:
                return EmbeddingServiceError("Invalid or unauthorized Gemini API key.", status_code=401)
            if code == 429 or "quota" in msg or "rate" in msg or "resource_exhausted" in msg:
                return EmbeddingServiceError("Gemini embedding quota exceeded. Please try again shortly.", status_code=429)
            if code == 404 or "not found" in msg:
                return EmbeddingServiceError(
                    f"Embedding model '{self.settings.GEMINI_EMBEDDING_MODEL}' not found.", status_code=502
                )
            return EmbeddingServiceError("Gemini embedding service returned an error.", status_code=502)
        if "timeout" in msg or "timed out" in msg:
            return EmbeddingServiceError("Embedding request timed out.", status_code=504)
        return EmbeddingServiceError("Failed to generate embeddings.", status_code=502)

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        if not texts:
            return []
        client = self._get_client()
        embeddings: List[List[float]] = []
        for i in range(0, len(texts), self.BATCH_SIZE):
            batch = texts[i : i + self.BATCH_SIZE]
            try:
                response = client.models.embed_content(
                    model=self.settings.GEMINI_EMBEDDING_MODEL,
                    contents=batch,
                    config=types.EmbedContentConfig(task_type="RETRIEVAL_DOCUMENT"),
                )
            except EmbeddingServiceError:
                raise
            except Exception as exc:
                raise self._map_api_error(exc) from exc
            if not response or not getattr(response, "embeddings", None):
                raise EmbeddingServiceError("Gemini returned an empty embedding response.", status_code=502)
            for emb in response.embeddings:
                values = getattr(emb, "values", None)
                if not values:
                    raise EmbeddingServiceError("Invalid embedding vector returned.", status_code=502)
                embeddings.append(list(values))
        if len(embeddings) != len(texts):
            raise EmbeddingServiceError("Mismatch between chunks and embeddings.", status_code=502)
        return embeddings

    def embed_query(self, query: str) -> List[float]:
        if not query or not query.strip():
            raise EmbeddingServiceError("Cannot embed an empty query.", status_code=400)
        client = self._get_client()
        try:
            response = client.models.embed_content(
                model=self.settings.GEMINI_EMBEDDING_MODEL,
                contents=query.strip(),
                config=types.EmbedContentConfig(task_type="RETRIEVAL_QUERY"),
            )
        except EmbeddingServiceError:
            raise
        except Exception as exc:
            raise self._map_api_error(exc) from exc
        if not response or not getattr(response, "embeddings", None):
            raise EmbeddingServiceError("Gemini returned an empty query embedding.", status_code=502)
        values = getattr(response.embeddings[0], "values", None)
        if not values:
            raise EmbeddingServiceError("Invalid query embedding vector.", status_code=502)
        return list(values)
