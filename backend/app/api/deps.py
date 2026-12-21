"""Shared FastAPI service dependency providers."""

from functools import lru_cache

from app.core.config import get_settings
from app.services.ai.orchestrator import UnifiedAIOrchestrator
from app.services.knowledge.embedding_service import EmbeddingService
from app.services.knowledge.rag_pipeline import RAGPipeline
from app.services.knowledge.vector_store import VectorStore


@lru_cache()
def get_vector_store() -> VectorStore:
    return VectorStore(settings=get_settings())


@lru_cache()
def get_embedding_service() -> EmbeddingService:
    return EmbeddingService(settings=get_settings())


@lru_cache()
def get_rag_pipeline() -> RAGPipeline:
    return RAGPipeline(
        embedding_service=get_embedding_service(),
        vector_store=get_vector_store(),
        settings=get_settings(),
    )


@lru_cache()
def get_orchestrator() -> UnifiedAIOrchestrator:
    return UnifiedAIOrchestrator(
        vector_store=get_vector_store(),
        rag_pipeline=get_rag_pipeline(),
        settings=get_settings(),
    )
