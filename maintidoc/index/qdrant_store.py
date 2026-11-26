"""Index Qdrant : création de la collection, index de payload, insertion et recherche filtrée par droits."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from qdrant_client import QdrantClient, models

from maintidoc.config import get_settings
from maintidoc.securite import Utilisateur

CHAMPS_INDEXES = {
    "doc_id": models.PayloadSchemaType.KEYWORD,
    "famille": models.PayloadSchemaType.KEYWORD,
    "modele": models.PayloadSchemaType.KEYWORD,
    "type_doc": models.PayloadSchemaType.KEYWORD,
    "niveau_acces": models.PayloadSchemaType.KEYWORD,
    "version": models.PayloadSchemaType.KEYWORD,
    "est_version_courante": models.PayloadSchemaType.BOOL,
    "sha256_document": models.PayloadSchemaType.KEYWORD,
    "page": models.PayloadSchemaType.INTEGER,
}


@lru_cache(maxsize=1)
def client() -> QdrantClient:
    s = get_settings()
    if s.qdrant_url:
        return QdrantClient(url=s.qdrant_url, timeout=60)
    s.qdrant_chemin_local.mkdir(parents=True, exist_ok=True)
    return QdrantClient(path=str(s.qdrant_chemin_local))     # mode embarqué (sans serveur)


def creer_collection(dimension: int, recreer: bool = False):
    c, nom = client(), get_settings().qdrant_collection
    if recreer and c.collection_exists(nom):
        c.delete_collection(nom)
    if not c.collection_exists(nom):
        c.create_collection(nom, vectors_config=models.VectorParams(size=dimension, distance=models.Distance.COSINE))
        for champ, schema in CHAMPS_INDEXES.items():
            c.create_payload_index(nom, field_name=champ, field_schema=schema)


def supprimer_document(doc_id: str, version: str | None = None):
    conditions = [models.FieldCondition(key="doc_id", match=models.MatchValue(value=doc_id))]
    if version:
        conditions.append(models.FieldCondition(key="version", match=models.MatchValue(value=version)))
    client().delete(get_settings().qdrant_collection,
                    points_selector=models.FilterSelector(filter=models.Filter(must=conditions)), wait=True)


def inserer(ids: list[str], vecteurs: list[list[float]], payloads: list[dict], taille_lot: int = 64):
    for i in range(0, len(ids), taille_lot):
        client().upsert(get_settings().qdrant_collection, wait=True, points=models.Batch(
            ids=ids[i:i + taille_lot], vectors=vecteurs[i:i + taille_lot], payloads=payloads[i:i + taille_lot]))


def filtre_acces(utilisateur: Utilisateur, famille: str | None = None, modele: str | None = None,
                 inclure_versions_remplacees: bool = False, doc_ids: list[str] | None = None) -> models.Filter:
    """Filtre appliqué DANS la requête Qdrant : un passage non autorisé n'est jamais renvoyé."""
    must = [models.FieldCondition(key="niveau_acces", match=models.MatchAny(any=list(utilisateur.niveaux_autorises)))]
    if not inclure_versions_remplacees:
        must.append(models.FieldCondition(key="est_version_courante", match=models.MatchValue(value=True)))
    if famille:
        must.append(models.FieldCondition(key="famille", match=models.MatchAny(any=[famille, "general"])))
    if modele:
        must.append(models.FieldCondition(key="modele", match=models.MatchAny(any=[modele, "tous"])))
    if doc_ids:
        must.append(models.FieldCondition(key="doc_id", match=models.MatchAny(any=doc_ids)))
    return models.Filter(must=must)


@dataclass
class Resultat:
    id: str
    score: float
    payload: dict


def rechercher(vecteur: list[float], filtre: models.Filter, k: int = 5) -> list[Resultat]:
    reponse = client().query_points(get_settings().qdrant_collection, query=vecteur, query_filter=filtre,
                                    limit=k, with_payload=True)
    return [Resultat(str(p.id), p.score, p.payload) for p in reponse.points]


def statistiques() -> dict:
    c, nom = client(), get_settings().qdrant_collection
    if not c.collection_exists(nom):
        return {"collection": nom, "existe": False}
    info = c.get_collection(nom)
    return {"collection": nom, "existe": True, "points": info.points_count,
            "dimension": info.config.params.vectors.size, "distance": str(info.config.params.vectors.distance),
            "index_payload": sorted(info.payload_schema.keys())}
