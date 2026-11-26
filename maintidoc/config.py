"""Configuration centralisée (variables d'environnement ou fichier .env)."""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

RACINE = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=RACINE / ".env", env_prefix="MAINTIDOC_", extra="ignore")

    # Données
    dossier_corpus: Path = RACINE / "data" / "corpus"
    catalogue: Path = RACINE / "data" / "catalogue.json"
    dossier_extraits: Path = RACINE / "data" / "extraits"
    registre_ingestion: Path = RACINE / "data" / "registre_ingestion.json"

    # Qdrant : URL du serveur (ex. http://localhost:6333 avec Docker) ; si vide, mode embarqué dans `qdrant_chemin_local`
    # (le mode embarqué n'autorise qu'un seul processus à la fois : l'API, ou le script d'ingestion)
    qdrant_url: str = ""
    qdrant_chemin_local: Path = RACINE / "data" / "qdrant_local"
    qdrant_collection: str = "maintidoc_passages"

    # Embeddings
    modele_embeddings: str = "BAAI/bge-m3"
    longueur_max_embeddings: int = 512
    taille_lot_embeddings: int = 8

    # Découpage
    taille_passage: int = 1000          # caractères
    chevauchement_passage: int = 150

    # LLM open source. backend_llm : auto | ollama | transformers | extractif
    #   auto : Ollama s'il répond, sinon Qwen local via transformers, sinon extractif (sans LLM)
    backend_llm: str = "auto"
    ollama_url: str = "http://localhost:11434"
    modele_ollama: str = "qwen2.5:1.5b"
    modele_transformers: str = "Qwen/Qwen2.5-0.5B-Instruct"
    temperature_llm: float = 0.1
    max_tokens_reponse: int = 350

    # Recherche
    k_defaut: int = 5
    score_min: float = 0.45             # en dessous : passage jugé non pertinent

    # API
    api_url: str = "http://localhost:8000"


@lru_cache
def get_settings() -> Settings:
    return Settings()
