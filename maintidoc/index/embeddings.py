"""Embeddings denses BGE-M3 (BAAI/bge-m3, open source, multilingue, 1024 dimensions)."""
from __future__ import annotations

from functools import lru_cache

from langchain_core.embeddings import Embeddings

from maintidoc.config import get_settings


@lru_cache(maxsize=1)
def _modele():
    from sentence_transformers import SentenceTransformer
    s = get_settings()
    m = SentenceTransformer(s.modele_embeddings, device="cpu")
    m.max_seq_length = s.longueur_max_embeddings
    return m


class BGEM3Embeddings(Embeddings):
    """Interface LangChain autour de BGE-M3 (vecteurs normalisés : cosinus = produit scalaire)."""

    def embed_documents(self, textes: list[str]) -> list[list[float]]:
        s = get_settings()
        return _modele().encode(textes, batch_size=s.taille_lot_embeddings, normalize_embeddings=True,
                                show_progress_bar=len(textes) > 32).tolist()

    def embed_query(self, texte: str) -> list[float]:
        # BGE-M3 n'a pas besoin de préfixe d'instruction pour les requêtes
        return _modele().encode([texte], normalize_embeddings=True)[0].tolist()

    @property
    def dimension(self) -> int:
        return _modele().get_sentence_embedding_dimension()
