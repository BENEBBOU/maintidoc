import hashlib
import json

import pytest

from maintidoc.config import get_settings


@pytest.fixture(scope="session")
def catalogue():
    return {(m["doc_id"], m["version"]): m for m in json.loads(get_settings().catalogue.read_text(encoding="utf-8"))}


@pytest.fixture(scope="session")
def corpus():
    return get_settings().dossier_corpus


def faux_vecteur(texte: str, dim: int = 32) -> list[float]:
    """Embedding déterministe (pour tester le filtrage sans charger BGE-M3)."""
    h = hashlib.sha256(texte.encode()).digest()
    v = [(b - 128) / 128 for b in h[:dim]]
    n = sum(x * x for x in v) ** 0.5
    return [x / n for x in v]


@pytest.fixture()
def qdrant_temporaire(tmp_path, monkeypatch):
    """Collection Qdrant embarquée dans un dossier temporaire (isolée de l'index réel)."""
    from maintidoc.index import qdrant_store
    monkeypatch.setenv("MAINTIDOC_QDRANT_URL", "")
    monkeypatch.setenv("MAINTIDOC_QDRANT_CHEMIN_LOCAL", str(tmp_path / "qdrant"))
    monkeypatch.setenv("MAINTIDOC_QDRANT_COLLECTION", "test_passages")
    get_settings.cache_clear()
    qdrant_store.client.cache_clear()
    qdrant_store.creer_collection(32, recreer=True)
    yield qdrant_store
    qdrant_store.client().close()
    qdrant_store.client.cache_clear()
    get_settings.cache_clear()
