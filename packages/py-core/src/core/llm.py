"""Single entry point for model construction. Swap providers via env, not code."""

from functools import lru_cache

from langchain.chat_models import init_chat_model
from langchain.embeddings import init_embeddings
from langchain_core.embeddings import Embeddings
from langchain_core.language_models import BaseChatModel

from core.config import get_settings


class FastEmbedEmbeddings(Embeddings):
    """Local ONNX embeddings via fastembed. The model downloads on first use."""

    def __init__(self, model_name: str) -> None:
        from fastembed import TextEmbedding

        self._model = TextEmbedding(model_name)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [v.tolist() for v in self._model.embed(texts)]

    def embed_query(self, text: str) -> list[float]:
        return next(iter(self._model.query_embed(text))).tolist()


@lru_cache
def get_chat_model() -> BaseChatModel:
    s = get_settings()
    return init_chat_model(s.chat_model, temperature=s.chat_temperature, timeout=s.chat_timeout_s)


@lru_cache
def get_vision_model() -> BaseChatModel:
    """Photo intake. Temperature 0: the same photo should get the same description."""
    s = get_settings()
    return init_chat_model(
        s.recovery_vision_model, temperature=0, timeout=s.recovery_vision_timeout_s
    )


@lru_cache
def get_embeddings() -> Embeddings:
    spec = get_settings().embedding_model
    provider, _, model = spec.partition(":")
    if provider == "fastembed":
        return FastEmbedEmbeddings(model)
    return init_embeddings(spec)
