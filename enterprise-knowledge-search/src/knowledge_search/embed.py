from collections.abc import Sequence
from typing import Protocol

import numpy as np

from .config import Settings

DIMENSIONS = 384


class Embedder(Protocol):
    def __call__(self, texts: Sequence[str]) -> list[np.ndarray]: ...


def load_embedder(settings: Settings) -> Embedder:
    """A small open model that runs on the CPU, so documents never leave your network for embedding."""
    from fastembed import TextEmbedding

    path = str(settings.embedding_path) if settings.embedding_path else None
    model = TextEmbedding(settings.embedding_model, specific_model_path=path)
    return lambda texts: list(model.embed(list(texts)))
