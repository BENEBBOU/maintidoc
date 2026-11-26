# MaintiDoc - Étape 1 : socle documentaire et RAG textuel

Assistant de questions-réponses pour techniciens de maintenance. Il répond à partir d'un corpus PDF, **uniquement avec les documents que l'utilisateur a le droit de lire**, et **cite le document, la version et la page** de chaque information.

> MaintiDoc ne pilote aucun équipement et ne remplace pas un technicien qualifié.

| Livrable | Contenu |
|---|---|
| L1.1 | [Note de cadrage et architecture](docs/L1.1_note_cadrage_architecture.md) |
| L1.2 | Pipeline d'ingestion : [`maintidoc/ingestion/`](maintidoc/ingestion/) |
| L1.3 | Index Qdrant et métadonnées : [`maintidoc/index/`](maintidoc/index/), [doc](docs/L1.3_index_qdrant_metadonnees.md) |
| L1.4 | API FastAPI ([`maintidoc/api/main.py`](maintidoc/api/main.py)) et chaîne RAG ([`maintidoc/rag/`](maintidoc/rag/)) |
| L1.5 | Interface Streamlit : [`maintidoc/ui/app_streamlit.py`](maintidoc/ui/app_streamlit.py) |
| L1.6 | [Rapport de tests documentaires et d'accès](docs/L1.6_rapport_tests.md), tests dans [`tests/`](tests/) |

## Installation

```bash
uv sync                                   # Python 3.11, dépendances du pyproject
cp .env.example .env                      # facultatif : configuration
```

Services optionnels (Docker) : serveur Qdrant et Ollama.

```bash
docker compose up -d
docker compose exec ollama ollama pull qwen2.5:1.5b
# puis dans .env : MAINTIDOC_QDRANT_URL=http://localhost:6333
```

Sans Docker, tout fonctionne en local : Qdrant en **mode embarqué** (`data/qdrant_local/`) et Qwen2.5-Instruct exécuté avec **transformers** sur CPU. Si aucun LLM n'est disponible, MaintiDoc passe en **mode extractif** (il cite les passages pertinents).

## Utilisation

```bash
# 1. Corpus (39 PDF fictifs + catalogue de métadonnées)
uv run python -m maintidoc.corpus.generer_corpus

# 2. Ingestion : extraction PyMuPDF/OCR -> passages -> BGE-M3 -> Qdrant (incrémentale grâce au SHA-256)
uv run python -m maintidoc.ingestion.pipeline            # --recreer pour repartir de zéro

# 3. API (http://localhost:8000/docs)
uv run uvicorn maintidoc.api.main:app --port 8000

# 4. Interface (http://localhost:8501), dans un second terminal
uv run streamlit run maintidoc/ui/app_streamlit.py

# Tests et rapport L1.6 (API arrêtée si Qdrant est en mode embarqué)
uv run pytest -q
uv run python scripts/evaluer.py
```

Exemple d'appel :

```bash
curl -X POST http://localhost:8000/ask -H "X-API-Key: demo-technicien" -H "Content-Type: application/json" \
     -d '{"question": "Quel est l intervalle de graissage des roulements de la PC-80 ?"}'
```

Comptes de démonstration (en-tête `X-API-Key`) : `demo-operateur` (public), `demo-technicien` (public + technicien), `demo-expert` (tout), `demo-admin` (tout + ajout de PDF).

## Structure

```text
maintidoc/
  config.py              configuration (variables MAINTIDOC_*)
  securite.py            rôles, niveaux d'accès, comptes de démonstration
  corpus/                générateur du corpus fictif (fabricant « Atelia Industrie »)
  ingestion/             extraction.py (PyMuPDF, tableaux, OCR) · decoupage.py · pipeline.py
  index/                 embeddings.py (BGE-M3) · qdrant_store.py (collection, filtres d'accès)
  rag/                   llm.py (Ollama / transformers / extractif) · chaine.py (LangChain + citations)
  api/main.py            FastAPI
  ui/app_streamlit.py    Streamlit
scripts/evaluer.py       évaluation -> docs/L1.6_rapport_tests.md
tests/                   pytest (ingestion, accès, API)
data/                    corpus, catalogue, index local, extraits, registre, journal
```
