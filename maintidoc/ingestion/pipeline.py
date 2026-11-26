"""Pipeline d'ingestion : catalogue -> extraction (PyMuPDF / OCR) -> découpage -> BGE-M3 -> Qdrant.

Idempotent : une empreinte SHA-256 par fichier évite de réindexer un document inchangé. Un document modifié
(même doc_id + version) est supprimé de l'index puis réindexé.

Usage :
    uv run python -m maintidoc.ingestion.pipeline            # ingestion incrémentale
    uv run python -m maintidoc.ingestion.pipeline --recreer  # repart d'une collection vide
"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from maintidoc.config import get_settings
from maintidoc.index import qdrant_store
from maintidoc.index.embeddings import BGEM3Embeddings
from maintidoc.ingestion.decoupage import decouper_document
from maintidoc.ingestion.extraction import extraire_pdf

CHAMPS_OBLIGATOIRES = {"doc_id", "fichier", "titre", "version", "date_version", "niveau_acces", "famille",
                       "modele", "type_doc", "statut", "licence"}
NIVEAUX_VALIDES = {"public", "technicien", "expert"}


def sha256_fichier(chemin: Path) -> str:
    return hashlib.sha256(chemin.read_bytes()).hexdigest()


def charger_catalogue() -> list[dict]:
    return json.loads(get_settings().catalogue.read_text(encoding="utf-8"))


def valider_meta(meta: dict):
    manquants = CHAMPS_OBLIGATOIRES - meta.keys()
    if manquants:
        raise ValueError(f"{meta.get('doc_id', '?')} : métadonnées manquantes {sorted(manquants)}")
    if meta["niveau_acces"] not in NIVEAUX_VALIDES:
        raise ValueError(f"{meta['doc_id']} : niveau d'accès invalide {meta['niveau_acces']!r}")


def _registre() -> dict:
    p = get_settings().registre_ingestion
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def _sauver_registre(reg: dict):
    get_settings().registre_ingestion.write_text(json.dumps(reg, indent=2, ensure_ascii=False), encoding="utf-8")


def ingerer_document(meta: dict, embeddings: BGEM3Embeddings, registre: dict, forcer: bool = False) -> dict:
    s = get_settings()
    valider_meta(meta)
    chemin = s.dossier_corpus / meta["fichier"]
    empreinte = sha256_fichier(chemin)
    cle = f"{meta['doc_id']}|{meta['version']}"
    if not forcer and registre.get(cle, {}).get("sha256") == empreinte:
        return {"doc_id": meta["doc_id"], "version": meta["version"], "statut": "inchange"}

    t0 = time.time()
    pages = extraire_pdf(chemin)
    passages = decouper_document(pages, meta, empreinte)
    if not passages:
        raise ValueError(f"{meta['doc_id']} : aucun contenu extrait")

    # Trace lisible de l'extraction (utile pour l'audit et le débogage)
    s.dossier_extraits.mkdir(parents=True, exist_ok=True)
    (s.dossier_extraits / f"{meta['doc_id']}_v{meta['version']}.json").write_text(json.dumps(
        [{"page": p.numero, "methode": p.methode, "moteur_ocr": p.moteur_ocr, "confiance_ocr": p.confiance_ocr,
          "texte": p.texte, "tableaux": [asdict(t) for t in p.tableaux]} for p in pages],
        indent=1, ensure_ascii=False), encoding="utf-8")

    vecteurs = embeddings.embed_documents([p.texte for p in passages])
    qdrant_store.supprimer_document(meta["doc_id"], meta["version"])
    qdrant_store.inserer([p.id for p in passages], vecteurs, [p.payload() for p in passages])

    registre[cle] = {"sha256": empreinte, "passages": len(passages), "pages": len(pages),
                     "ocr": sum(p.methode == "ocr" for p in pages), "niveau_acces": meta["niveau_acces"],
                     "ingere_le": datetime.now().isoformat(timespec="seconds")}
    return {"doc_id": meta["doc_id"], "version": meta["version"], "statut": "indexe", "pages": len(pages),
            "passages": len(passages), "tableaux": sum(p.type_passage == "tableau" for p in passages),
            "ocr": registre[cle]["ocr"], "duree_s": round(time.time() - t0, 1)}


def marquer_versions(catalogue: list[dict]):
    """Un seul document « en vigueur » par doc_id : les autres versions sont marquées remplacées."""
    for meta in catalogue:
        courant = meta["statut"] == "en_vigueur"
        qdrant_store.client().set_payload(
            get_settings().qdrant_collection, payload={"est_version_courante": courant, "statut": meta["statut"]},
            points=qdrant_store.models.Filter(must=[
                qdrant_store.models.FieldCondition(key="doc_id", match=qdrant_store.models.MatchValue(value=meta["doc_id"])),
                qdrant_store.models.FieldCondition(key="version", match=qdrant_store.models.MatchValue(value=meta["version"]))]),
            wait=True)


def executer(recreer: bool = False, forcer: bool = False) -> list[dict]:
    catalogue = charger_catalogue()
    embeddings = BGEM3Embeddings()
    qdrant_store.creer_collection(embeddings.dimension, recreer=recreer)
    registre = {} if recreer else _registre()
    rapports = []
    for meta in catalogue:
        try:
            r = ingerer_document(meta, embeddings, registre, forcer=forcer)
        except Exception as e:                                   # un document en erreur n'arrête pas le lot
            r = {"doc_id": meta.get("doc_id"), "version": meta.get("version"), "statut": "erreur", "erreur": str(e)}
        rapports.append(r)
        print(" | ".join(f"{k}={v}" for k, v in r.items()), flush=True)
        _sauver_registre(registre)
    marquer_versions(catalogue)
    return rapports


def ajouter_document(fichier_pdf: Path, meta: dict) -> dict:
    """Ajoute un PDF téléversé (API / Streamlit) au catalogue puis l'indexe."""
    s = get_settings()
    catalogue = charger_catalogue()
    meta = {**meta, "fichier": fichier_pdf.name}
    valider_meta(meta)
    if meta["statut"] == "en_vigueur":           # la nouvelle version remplace les précédentes
        for m in catalogue:
            if m["doc_id"] == meta["doc_id"] and m["version"] != meta["version"]:
                m["statut"], m["remplace_par"] = "remplace", f"{meta['doc_id']} v{meta['version']}"
    catalogue = [m for m in catalogue if not (m["doc_id"] == meta["doc_id"] and m["version"] == meta["version"])]
    catalogue.append(meta)
    s.catalogue.write_text(json.dumps(catalogue, indent=2, ensure_ascii=False), encoding="utf-8")
    registre = _registre()
    r = ingerer_document(meta, BGEM3Embeddings(), registre, forcer=True)
    _sauver_registre(registre)
    marquer_versions(catalogue)
    return r


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--recreer", action="store_true", help="supprime et recrée la collection")
    ap.add_argument("--forcer", action="store_true", help="réindexe même les documents inchangés")
    a = ap.parse_args()
    t0 = time.time()
    res = executer(recreer=a.recreer, forcer=a.forcer)
    print(f"\n{sum(r['statut'] == 'indexe' for r in res)} indexés, {sum(r['statut'] == 'inchange' for r in res)} inchangés, "
          f"{sum(r['statut'] == 'erreur' for r in res)} en erreur - {time.time() - t0:.0f}s")
    print(qdrant_store.statistiques())
